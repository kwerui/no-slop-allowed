# UNFLAT Recovery 02 — Execution Reliability and Infrastructure

| | |
|---|---|
| **Status** | **PARTIAL**: investigation complete; 10 defects reproduced deterministically, 4 confirmed by code inspection only; no production code changed |
| **Baseline** | `8af2b9faed9efc7d3626ee6f505db953b5022a79` (`main`, 2026-11-28 15:59 UTC) |
| **Branch** | `codex/recovery-critical-02-execution` (isolated worktree) |
| **Scope** | brief → plan → first render → measure → decide → repair/revise → package, plus `agent/cli.py` process model |
| **Out of scope (other owners)** | Agent 01: creative model selection and generation semantics. Agent 04: audiovisual rendering behaviour (`rendering/`). Defects here only name *execution contracts* those modules must honour. |
| **Evidence** | [`02_execution_evidence/`](02_execution_evidence/): `test_exe_regressions.py` (20 tests plus an import guard), `pytest_run.txt`, `extract_stage_latencies.py`, `stage_latencies.txt` |
| **Provider calls made** | none (fake `fal_client`, fake renderer, fake evaluators) |

**Why PARTIAL rather than PASS:** the cause of three historical slow-downs cannot be established from the repository. Those are fal queue latency, CPU contention on the Raspberry Pi, and the reason video clips were missing. The traces record no host metrics, no fal request IDs and no code version (EXE-012). Those findings are therefore reported as historical, with stated confidence, rather than as confirmed defects.

---

## 1. Summary

The harness has **no single deadline**. Each `run_brief` gets a *relative* budget, and only the **revision** render is clipped to it. The following are never clipped:

- the planner;
- the first render;
- every provider call inside a stage;
- measurement, which has a fixed 150 s cap;
- repair, which has a fixed 240 s cap followed by a full-budget fallback.

Provider timeouts are enforced with `asyncio.wait_for` on coroutines or worker threads. That cancels only the local await: the remote fal job keeps running and keeps holding account concurrency slots. The cancelled call also disappears from `traces.json` and from the cost total. Synchronous provider calls in worker threads become zombies that starve the shared default executor. Nothing limits concurrency at any level (per render, per process or per machine). Twelve processes ran on one Raspberry Pi 5.

The committed hidden-brief traces show the consequences:

- **Planning took 1,208 s** on a 720 s budget.
- **The first decision happened after the deadline** in 2 of 3 measured runs (`time_left_s` −528 and −997).
- **Revisions: 0 rounds** in every run.
- **Semantic and OCR evaluation timed out** in 5 of 6 evaluator slots, with 0 tool calls recorded.
- **No image-to-video call appears in any measured run.** Every measured cut was rendered from still keyframes only (`s*.jpg`). No trace marks the run as degraded.

---

## 2. Critical execution path (baseline)

```
agent/cli.py main()                              one process per invocation; N briefs -> asyncio.gather (cli.py:42-43)
 └─ core.pipeline.run_brief(budget_s)            t_end = now + budget_s   (pipeline.py:102)   ← relative, per process
     ├─ textcheck.warmup  (fire-and-forget thread, default executor)       (pipeline.py:110)
     ├─ plan_fn  ── NO TIMEOUT ──────────────────────────────────────────── (pipeline.py:112)
     │    └─ agent.planner._llm × 2 sequential: fal_client.subscribe (sync, no client/start timeout) (planner.py:74, 116, 124)
     ├─ round 0: creative.render ── wait_for(job, None) = NO TIMEOUT ─────── (pipeline.py:131,149)
     │    └─ creative._render
     │        ├─ gather( 8× _make_shot , _music )  ── unbounded fan-out ─── (creative/__init__.py:182-183)
     │        │    ├─ keyframe  _fal(IMG_APP)      NO TIMEOUT; fallback flux/dev NO TIMEOUT        (:105,:107)
     │        │    ├─ _get(url) urllib.urlretrieve  SYNC in event loop, NO TIMEOUT                  (:62-64,:110,:131)
     │        │    ├─ i2v  wait_for(150) -> fallback wait_for(90) -> still image (silent)            (:121,:125-130)
     │        │    └─ (local cancel only; remote fal job continues)
     │        ├─ _music  wait_for(60)                                                               (:140-142)
     │        └─ rendering.render_storyboard  to_thread, internal deadline 300 s (Agent 04)         (:210-214)
     ├─ measure (parallel):
     │    ├─ vision.measure      wait_for(150) on to_thread; internal fal calls bounded 20 s + remote cancel ✔ (vision/fal_geometry.py:24-50)
     │    ├─ semantic.measure    wait_for(150) on to_thread; fal_client.subscribe sync, NO TIMEOUT (semantic/multimodal.py:129)
     │    └─ textcheck.measure   wait_for(150) on to_thread; per-shot sequential fal subscribe, NO TIMEOUT (textcheck/__init__.py:44)
     ├─ decide  can_revise = left > slowest*1.2 + 30                       (pipeline.py:177)
     ├─ _package (checkpoint)  sync copy / sync urlretrieve on the loop     (pipeline.py:203-232)
     └─ round k≥1: limit = max(30, t_end-now-30)                            (pipeline.py:131)  ← 30 s floor can overrun
          ├─ vision.apply                         wait_for(limit)
          └─ semantic.repair  wait_for(min(limit,240)) → on failure: render wait_for(limit [stale])   (pipeline.py:139-149)
```

**Measured critical path (no-slop-allowed-2):** plan 1,208 s → render 358 s → measure 150 s (the OCR cap) → decide at −997 s. In louis-vuitton-1 the path was plan 460 s → render 638 s → measure 150 s.

---

## 3. Recorded stage latencies (historical, from committed traces)

Source: `outputs/*/traces.json` at the baseline SHA, extracted by `02_execution_evidence/extract_stage_latencies.py`. Full output: `stage_latencies.txt`. Nothing below was measured live during this investigation.

| Run (28 Nov) | Budget | Plan | First render | measure_visual | measure_semantic | measure_text_ocr | time_left at 1st decide | Rounds | Q |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| louis-vuitton-1 | 720 s | 460 s (LLM 222 s + 238 s) | 638 s | 48 s | **150 s timeout** | **150 s timeout** | **−528 s** | 1 | 0.650 |
| louis-vuitton-3 (backup, template plan, `max_rounds=0`) | 600 s | 0 s | 424 s | 49 s | **60 s timeout** | **60 s timeout** | 116 s | 1 | 0.661 |
| no-slop-allowed-2 | 720 s | **1,208 s** (LLM 523 s + 685 s) | 358 s | 30 s | 27 s | **150 s timeout** | **−997 s** | 1 | 0.698 |
| drake-1, louis-vuitton-2, no-slop-allowed-1 | n/a | n/a | renderer output only | — | — | — | aborted | 0 | — |

Provider-level detail from the render steps:

| Call | Recorded latency | Note |
|---|---|---|
| `fal-ai/flux/schnell` keyframes | 101–177 s each; the 7 calls in one render completed **~1 s apart** | completion pattern indicates server-side serialisation of our requests (queue), not inference time |
| `fal-ai/stable-audio` | 108 s, 356 s, 371 s | 356/371 s exceed the 60 s `MUSIC_TIMEOUT_S` in the baseline source, so the executed code differed from the baseline (see EXE-012) |
| `fal-ai/ltx-video-13b-distilled/image-to-video` | **no call recorded in any measured run** | the render inputs are `s1.jpg…s7.jpg` + `music.wav` only: every cut was stills |
| ffmpeg (single call, max) | 231 s (LV-1) vs 19 s (LV-3, NSA-2) | consistent with CPU contention while 12 runs shared one Pi 5; no host metrics exist |
| `fal-ai/any-llm/vision` (vision critic) | 17–21 s; two hit the 20 s bounded timeout and were **cancelled remotely** | the only remote-cancelling path in the codebase |

The LV-3 trace also shows `SLON_MEASURE_TIMEOUT=60` (60 s caps), so runs were configured through environment variables that `traces.json` does not record.

---

## 4. Verification of previously reported issues

| # | Reported issue | Verdict | Evidence | Confidence |
|---|---|---|---|---|
| H1 | Planning exceeding 20 minutes | **Confirmed (historical) + root-cause code defect EXE-001** | NSA-2 `plan` step 1,208 s with 2 LLM calls (523 s + 685 s), both *successful*: this was latency, not provider failure. Code: no timeout at `pipeline.py:112` / `planner.py:74` | High (trace + code) |
| H2 | No global timeout for the first render | **Confirmed: code defect EXE-002** | `limit = … if lineage else None` (`pipeline.py:131`); reproduced (2,000 s render on a 720 s budget completes at 2,000 s) | High |
| H3 | Parallel executions overloaded the infrastructure | **Partially confirmed.** Code: no limit exists at any level (EXE-007, EXE-011). Load itself: historical | SUBMISSION.md says 12 runs on one Pi 5 (6 + 6 backups); drake/LV-2/NSA-1 traces say "RenderTimeout in the renderer's post-render step while 12 runs shared one CPU"; ffmpeg 231 s vs 19 s; keyframes serialised server-side. No CPU/memory/GPU telemetry was recorded (Pi 5 has no CUDA GPU; GPU contention is N/A locally) | Code: High. Overload as cause: Medium. fal account-slot saturation as cause: Medium |
| H4 | Evaluation timeouts | **Confirmed (historical) + contributing code defects EXE-003, EXE-006, EXE-009** | 5 of 6 semantic/OCR slots in measured runs hit their cap with **0 tool calls recorded**. We cannot tell a slow provider from a call that never started (thread starvation, reproduced in EXE-009), because timed-out calls are not recorded (EXE-006) | Timeouts happened: High. Cause: Low–Medium |
| H5 | No time for self-correction | **Confirmed** | All measured runs `rounds=1`; `time_left_s` at first decide −528 / 116 / −997 s; LV-3 was also configured `max_rounds=0`. Self-correction never ran on a hidden brief | High |
| H6 | *(new)* Video generation silently degraded to stills | **Confirmed (historical); mechanism inferred** | no i2v ToolCall in any measured trace; render inputs all `.jpg`. Code path: i2v `wait_for` timeout → `CancelledError` bypasses `except Exception` in `_fal` → nothing recorded → still image (`creative/__init__.py:76,121-130`). Reproduced in isolation as EXE-006 | Stills used: High. Timeout as the reason: Medium |

---

## 5. Defects

Severity: **S1** = loses the deadline or the output; **S2** = degrades a result or wastes budget/capacity; **S3** = observability/hygiene.
Confidence: **C-high** = reproduced deterministically; **C-med** = confirmed by code reading, not executed.
Reproduce every defect with: `python -m pytest -p no:cacheprovider -q -rxX docs/recovery/critical/02_execution_evidence`. Each defect has a `characterise` test, which passes and proves the defect is present, and an `acceptance` test (`xfail(strict=True, raises=AssertionError)`). The acceptance test turns into a hard failure the moment the fix lands, so its marker must then be removed.

### EXE-001 — Planner is not bounded by any deadline · S1 · C-high
- **Where:** `core/pipeline.py:112` (`await call(plan_fn, …)` without `wait_for`); `agent/planner.py:74` (`fal_client.subscribe` with no `client_timeout`/`start_timeout`); two sequential LLM calls at `planner.py:116` and `:124`.
- **Expected:** planning ends by `min(plan_cap, remaining − reserve)` and falls back to `template_plan`, keeping enough time for at least one render.
- **Actual:** the run waits indefinitely. Historically this took 1,208 s against a 720 s budget.
- **Root cause:** the deadline is only applied to revision renders; the planner is synchronous and sits in a thread with no cap; the slop-critic call gets no budget of its own.
- **Minimal fix:** `plan = await budget.run("plan", call(plan_fn, …), cap=90, on_timeout=template_plan)`. Give the critic call `min(45, remaining)`; skip it and keep the draft when the budget runs out. Use the async fal client with `client_timeout` so the remote LLM request is cancelled too.
- **Regression:** `test_EXE_001_*`. Fake clock, planner stalls for 1,208 virtual seconds, budget 720 s.
- **Acceptance:** run wall time ≤ budget + 15 s jitter (virtual); the trace records `planner="template", reason="plan_timeout"`.

### EXE-002 — First render has no timeout · S1 · C-high
- **Where:** `core/pipeline.py:131` (`limit = … if lineage else None`) → `:149` `wait_for(job, None)`; inside creative, keyframe calls have no timeout (`creative/__init__.py:105,107`).
- **Expected:** the first render is bounded by `remaining − measure_reserve − package_reserve`. On timeout the run either packages a degraded fallback or ends in an explicit `FAILED_NO_CANDIDATE` state.
- **Actual:** the run waits for as long as the render takes (2,000 s in the repro; 638 s historically).
- **Root cause:** "no lineage, so nothing to protect" treats the first render as exempt, although it is the step that most needs a deadline.
- **Minimal fix:** compute `limit` for every round from one `Deadline`. Pass `deadline=` into the module contract so that creative's internal calls (Agent 01) can clip themselves.
- **Regression:** `test_EXE_002_*` (also asserts that `wait_for` was asked for `timeout=None`).
- **Acceptance:** wall time ≤ budget + jitter; the trace records `render_timeout` with an explicit state.

### EXE-003 — Measurement timeout is a constant, not the remaining time · S1 · C-high
- **Where:** `core/pipeline.py:31` (`MEASURE_TIMEOUT_S = 150`), `:67`, `:88`.
- **Expected:** `measure_cap = min(150, remaining − package_reserve)`. If less than a minimum useful window is left, skip measurement and mark the dimensions `not_measured`.
- **Actual:** with 20 s left the run still waits 150 s (repro: ends at 430 s on a 300 s budget). Historically, LV-1 decided at −528 s.
- **Root cause:** per-stage caps are tuned in isolation and never related to `t_end`.
- **Minimal fix:** `Deadline.clip(150)` for every evaluator; one shared measure budget for the `gather`.
- **Regression:** `test_EXE_003_*`.
- **Acceptance:** wall time ≤ budget + jitter.

### EXE-004 — Semantic-repair fallback re-uses a stale limit · S1 · C-high
- **Where:** `core/pipeline.py:139-149`. `limit` is computed once; repair gets `min(limit, 240)`, and the fallback render then gets the **full original** `limit`. The 30 s floor in `max(30.0, …)` (`:131`) can also overrun.
- **Expected:** repair and its fallback share one round budget; the floor never exceeds `remaining − package_reserve`.
- **Actual:** one round takes 10 + 240 + 560 = 810 s on a 600 s budget (repro).
- **Root cause:** the limit is captured before the first awaited operation and not recomputed.
- **Minimal fix:** recompute `deadline.remaining()` before each awaited operation. Give repair its own operation budget (§7.6) and run the fallback only if `remaining ≥ p50(render)`; otherwise package the parent.
- **Regression:** `test_EXE_004_*` (drifted preservation → `route_to="semantic"`, the repair hangs, the fallback hangs).
- **Acceptance:** wall time ≤ budget + jitter.

### EXE-005 — No trace and no failure state before the first candidate · S1 · C-high
- **Where:** `core/pipeline.py:153` (`if not lineage: raise`). `_package` and `tracer.write` run only after a candidate exists.
- **Expected:** every run ends with `traces.json` and an explicit terminal state (`FAILED_PLAN`, `FAILED_NO_CANDIDATE`, `DEGRADED_*`, `ACCEPTED`, `REJECTED_BEST_AVAILABLE`).
- **Actual:** the exception propagates and no `traces.json` is written (repro). Historically, three runs needed traces reconstructed by hand afterwards (`source_kind: "renderer output (run aborted after render)"`).
- **Minimal fix:** `try/finally` around `run_brief` that always writes the trace with a `state` field. Checkpoint the plan before rendering.
- **Regression:** `test_EXE_005_*`.
- **Acceptance:** `traces.json` exists, with `state="FAILED_NO_CANDIDATE"` and the error.

### EXE-006 — Local timeout does not cancel the remote job, and the call vanishes from telemetry · S1 · C-high
- **Where:** `creative/__init__.py:67-80` (`subscribe_async` with no `client_timeout`; `except Exception` does not catch `CancelledError`), wrapped by `wait_for` at `:121`, `:125`, `:140`. `fal_client` 1.0.3 (`client.py:1932-1946`) cancels remotely **only** on its own `client_timeout`, not on external cancellation. `Candidate.fal_request_ids` (`core/schemas.py:95`) is never populated.
- **Expected:** on timeout or cancellation, the request is cancelled remotely (`handle.cancel()`) and a ToolCall with `status="timeout"`, `request_id` and `cost_at_risk` is recorded.
- **Actual:** the remote job stays `IN_PROGRESS` and the `calls` list stays empty (repro). Historically, no i2v call appears in any trace although every shot attempted one, and the code comment at `creative/__init__.py:31-32` already notes abandoned Kling jobs holding concurrent slots.
- **Root cause:** cancellation semantics are delegated to `asyncio.wait_for`, which knows nothing about remote state. `vision/fal_geometry.py:24-50` already implements the correct pattern, but it is not shared.
- **Minimal fix:** one `ProviderGateway.call()` (§7.3) used by every module. Use `submit()` → remember `request_id` → `await handle.get()` under the timeout → `finally: if not done: await handle.cancel()`, and record the outcome in all cases, including `CancelledError`.
- **Regression:** `test_EXE_006_*`.
- **Acceptance:** `remote_cancels == 1`, and exactly one recorded ToolCall with a timeout status.

### EXE-007 — Unbounded provider fan-out · S2 · C-high
- **Where:** `creative/__init__.py:182-183`: all shots plus the music bed are submitted at once. There is no limit per process (`agent/cli.py:42-43`) or per machine.
- **Expected:** at most `P` in-flight requests per endpoint class per *machine*, with queuing happening locally where it can be observed and cancelled.
- **Actual:** 9 requests in flight from one render (repro). Twelve processes could therefore hold up to about 108. Historically, keyframes finished ~1 s apart after 100–177 s, consistent with server-side serialisation.
- **Minimal fix:** a semaphore per endpoint class inside `ProviderGateway`, backed by a machine-wide slot file (§7.4). Order shots by priority (hook first) so that whatever finishes first is most valuable.
- **Regression:** `test_EXE_007_*` (8-shot plan, fake provider counts concurrency).
- **Acceptance:** `max_inflight ≤ 4` (proposed default; configurable).

### EXE-008 — Synchronous network and disk I/O inside async code blocks every brief · S2 · C-high
- **Where:** `creative/__init__.py:62-64` (`urlretrieve`, no timeout) called from async `_make_shot` (`:110`, `:131`) and `_music` (`:144`); `_sha` and reuse copies (`:58`, `:178`); `core/pipeline.py:218` (`urlretrieve` in `_package`).
- **Expected:** no blocking call on the event loop; downloads bounded by the deadline.
- **Actual:** the loop froze for ≥ 0.25 s per 0.3 s download (repro). During a freeze, no timer fires in *any* brief in the process, so `wait_for` deadlines slip by the same amount.
- **Minimal fix:** `await gateway.download(url, dst, timeout=deadline.clip(60))` using `asyncio.to_thread` with a socket timeout, or an async HTTP client already present through `fal_client`'s `httpx`.
- **Regression:** `test_EXE_008_*` (10 ms heartbeat measures the largest loop stall).
- **Acceptance:** largest stall < 0.1 s.

### EXE-009 — Timed-out sync evaluators leave zombie threads that starve later work · S1 · C-high
- **Where:** `core/modules.py:35-38` (`asyncio.to_thread` for sync modules, on the shared default executor); `core/pipeline.py:67`, `:88`, `:110`; unbounded synchronous provider calls in `semantic/multimodal.py:129` and `textcheck/__init__.py:44`.
- **Expected:** a timed-out evaluator releases its capacity; later evaluators start on time.
- **Actual:** with 2 executor workers, two timed-out evaluators keep both threads busy, and a later evaluator that needs ~0 s also times out without ever running (repro). On a 4-core Pi 5 the default pool is 8 workers, shared by every brief in the process plus `textcheck.warmup`. The CLI already works around shutdown hangs with `os._exit` (`agent/cli.py:45-59`).
- **Root cause:** Python threads cannot be cancelled; wrapping them in `wait_for` hides the leak.
- **Minimal fix:** (a) every provider call goes through the async gateway, so it is cancellable remotely and locally; (b) CPU-bound evaluators run in a dedicated, bounded executor, or a killable subprocess for heavy OpenCV/ffmpeg work, with `deadline` passed in so they stop cooperatively; (c) leaked threads are counted in telemetry.
- **Regression:** `test_EXE_009_*`.
- **Acceptance:** the quick evaluator returns a report.

### EXE-010 — Run cost omits planner and evaluator spend; per-call costs are guesses · S2 · C-high
- **Where:** `core/pipeline.py:229` sums only `candidate.cost_usd`. `creative/__init__.py:120` hard-codes per-call prices. Failed or cancelled calls carry no cost (`:77-79`, and EXE-006).
- **Expected:** `total_cost_usd` = Σ every ToolCall of every step, split into `estimated` and `at_risk` (timed out or cancelled after submission).
- **Actual:** $0.07 reported where $0.13 was spent (repro: $0.05 planner + $0.01 vision ignored). Historically, every run reported "$0.07" with the planner, VLM and OCR calls uncounted.
- **Minimal fix:** compute cost from the trace's tool calls through a price table in one place; add `status`, `request_id` and `cost_estimate_usd` to `ToolCall`.
- **Regression:** `test_EXE_010_*`.
- **Acceptance:** `total_cost_usd == 0.13`.

### EXE-011 — No absolute global deadline and no machine-wide resource control · S1 · C-med (code inspection + historical)
- **Where:** `agent/cli.py:29,42`: `--budget-min` is relative to each process's own start. Nothing in core, creative or rendering limits concurrent processes, ffmpeg jobs or ffmpeg threads (grep shows no semaphore or lock outside `backend/service.py`).
- **Expected:** all processes share one wall-clock `--deadline` (UTC). A machine-wide slot pool caps concurrent renders and CPU-heavy evaluations.
- **Actual:** backups started later end later (LV-3 started at 15:36, the first runs at 15:30). Twelve processes ran unthrottled on one Pi 5. The renderer's own deadline (`rendering/trace.py:43-58`) then turned contention into `RenderTimeout` (historical).
- **Minimal fix:** `--deadline` as an ISO time, or the `SLON_DEADLINE_EPOCH` environment variable; derive `Deadline` from it with `min(deadline, start + budget)`. Add a file-lock slot pool (§7.4). Rendering (Agent 04) must accept a thread limit; this report does not define how.
- **Regression (proposed):** a two-process test with a shared temp `SLON_SLOT_DIR` and a fake render that holds a slot; assert concurrency ≤ N. Not written, because it needs the new interface.
- **Acceptance:** with 12 fake runs and `SLON_RENDER_SLOTS=2`, observed concurrent renders ≤ 2, and every run ends by the shared deadline + 15 s.

### EXE-012 — Execution provenance not recorded · S2 · C-med
- **Where:** `core/pipeline.py:107` (`tracer.note(modules, policy, budget_s)` only).
- **Actual:** the traces show `flux/schnell + ltx` models and 60 s measure caps, while the baseline defaults are `flux-pro ultra + hailuo` and 150 s; `stable-audio` ran 356 s although the baseline has a 60 s cap. The code version and environment overrides that produced the submission cannot be reconstructed.
- **Minimal fix:** record the git SHA plus dirty flag, the effective `SLON_*` configuration (names and values, never secrets), the host, the CPU count and the `fal_client` version in `traces.json`.
- **Acceptance:** `traces.json.run_env` is present; a unit test asserts its keys and that no `*_KEY` value is included.

### EXE-013 — Silent degradation is not a state · S2 · C-med (code) / historical High
- **Where:** `creative/__init__.py:123-130`: on any i2v failure, `_make_shot` returns the still with no flag. `params.failed` records only exceptions from whole shots. `Candidate.model` always names `VID_APP` (`:221`).
- **Actual:** every measured hidden-brief cut was made of stills, and nothing in the decision or trace says so.
- **Minimal fix:** per-shot `degraded: ["i2v_timeout" | "i2v_error" | "music_missing"]` in candidate params; core surfaces `state=DEGRADED_MEDIA` and may treat it as a revision target. Generation *semantics* (whether to fall back to stills at all) belong to Agent 01; this defect only requires that the outcome is reported.
- **Acceptance:** a fake provider that times out i2v produces a candidate with `params.degraded` listing every affected shot.

### EXE-014 — `traces.json` written non-atomically; packaging blocks the loop · S3 · C-med
- **Where:** `core/trace.py:72-75` (`write_text`); `core/pipeline.py:203-232` (synchronous copy/download on the loop each round). `final.mp4` is atomic, but its trace is not.
- **Minimal fix:** write `traces.json.part` then `os.replace`; run `_package` I/O in `to_thread` with a timeout.
- **Acceptance:** a test that kills the writer mid-write (monkeypatched `json.dumps` raising) leaves the previous trace intact.

---

## 6. Regression reproduction results

Command (from the repository root, bounded by `timeout 120`):

```
python -m pytest -p no:cacheprovider -q -rxX docs/recovery/critical/02_execution_evidence
```

Result at baseline, 5 consecutive runs on Windows 11 / CPython 3.12.2: `11 passed, 10 xfailed` each time (12.3–12.6 s). Full log: `02_execution_evidence/pytest_run.txt`.

| Defect | characterise (proves the defect) | acceptance (strict xfail) |
|---|---|---|
| EXE-001 | PASS: run ends ≥ 1,208 v-s on a 720 v-s budget | XFAIL |
| EXE-002 | PASS: `wait_for(render, None)`; ends ≥ 2,000 v-s | XFAIL |
| EXE-003 | PASS: ends ≥ 430 v-s on a 300 v-s budget | XFAIL |
| EXE-004 | PASS: ends > 700 v-s on a 600 v-s budget (repair 240 + stale 560) | XFAIL |
| EXE-005 | PASS: no `traces.json` after a first-render failure | XFAIL |
| EXE-006 | PASS: remote job still `IN_PROGRESS`, 0 cancels, 0 ToolCalls | XFAIL |
| EXE-007 | PASS: 9 concurrent provider calls from one render | XFAIL |
| EXE-008 | PASS: event-loop stall ≥ 0.25 s per download | XFAIL |
| EXE-009 | PASS: a ~0 s evaluator times out behind 2 zombie threads | XFAIL |
| EXE-010 | PASS: cost $0.07 reported, $0.13 spent | XFAIL |
| guard | PASS: imports resolve to this checkout, not to an editable install elsewhere | — |

Method: `core.pipeline.time.monotonic` and `core.pipeline.asyncio.wait_for` are replaced by a time-dilated clock (1 virtual second = 1 real ms). Every ratio between budget, cap and latency is preserved; no `sleep`-based guessing at real scale. Fakes: `FakeFal` (a fake remote queue with request states and a cancel endpoint), a fake `rendering.render_storyboard`, and fake evaluators. Every test is capped at 10 s of real time.

---

## 7. Proposed execution architecture (modular monolith)

One supervisor process per machine runs all briefs on one event loop. There is no queue service, broker or database: state lives in per-run checkpoint files, and machine-wide limits are file locks. Ownership stays per module; core owns only *time, capacity, cancellation and accounting*.

```
SLON_DEADLINE_EPOCH ─► Deadline (absolute) ─► Budget tree per brief ─► stage budgets ─► operation budgets
                                         │
          ProviderGateway (async; per-endpoint semaphores + breaker + remote cancel + ToolCall for every outcome)
          ResourceSlots   (machine-wide file-lock pools: render, cpu_eval)
          CheckpointStore (atomic JSON per stage)  ─►  RunState (explicit terminal states)
```

### 7.1 Deadline and budgets

```python
class Deadline:                                    # one per machine-run; monotonic inside, wall clock at the edge
    @classmethod
    def from_env(cls, budget_s: float) -> "Deadline":     # min(SLON_DEADLINE_EPOCH, now + budget_s)
    def remaining(self) -> float
    def clip(self, cap_s: float, reserve_s: float = 0) -> float   # max(0, min(cap_s, remaining - reserve_s))
    def child(self, name: str, cap_s: float, reserve_s: float) -> "Deadline"   # never later than parent

class StageBudget(TypedDict):        # defaults for a 20-minute hidden-brief window; all overridable, all traced
    plan: 90            # then template plan
    plan_critic: 45     # skipped if it would cut into render_min
    render_min: 240     # do not start a render with less than this left
    render: 540         # cap on round-0 render
    measure: 90         # shared by all evaluators of a candidate
    repair: {"vision.apply": 60, "semantic.repair": 180, "creative.partial": 300}
    package_reserve: 45
    hard_stop_reserve: 30   # everything stops this long before the absolute deadline
```

Rules:
- Every `await` on external work takes `deadline.clip(stage_cap, reserve)`. The 30 s floor is removed.
- A stage starts only if `remaining ≥ stage_min + package_reserve`; otherwise the run moves to packaging with the matching state.
- Modules receive `deadline=` (a new keyword; the existing `**kw` contract makes this backward-compatible) and must not exceed `deadline.remaining()`.

### 7.2 Run loop (pseudocode)

```python
async def run_brief(brief, deadline, deps) -> RunResult:
    state = RunState(brief)                                   # checkpoint-backed
    try:
        plan = await stage("plan", deadline.clip(90, R_RENDER_MIN),
                           deps.plan(brief), on_timeout=lambda: template_plan(brief), state=state)
        cand = await stage("render", deadline.clip(540, R_MEASURE + R_PACKAGE), deps.render(plan, deadline=…),
                           on_timeout=None, state=state)       # None -> FAILED_NO_CANDIDATE (still traced)
        while True:
            reports = await measure_all(cand, deadline.clip(90, R_PACKAGE))   # missing -> not_measured
            d = decide(..., can_revise=deadline.remaining() >= estimate_round(state) + R_PACKAGE)
            state.checkpoint(cand, reports, d); package(state)                # atomic, every round
            if d.verdict != "revise": break
            op = d.next_action.route_to
            cand = await stage(op, deadline.clip(REPAIR[op], R_MEASURE + R_PACKAGE), deps.fix(op, …),
                               on_timeout=None, state=state) or break
    except BaseException as e:
        state.fail(e); raise
    finally:
        package(state)                                        # always: final.mp4 if any + traces.json + state
```

`estimate_round` uses the p90 of the rounds completed so far, falling back to the per-operation cap.

### 7.3 ProviderGateway (shared by planner, creative, semantic, textcheck, vision)

```python
class ProviderGateway:
    async def call(self, endpoint: str, args: dict, *, op: str, timeout_s: float,
                   cost_estimate_usd: float | None, retries: RetryPolicy = NO_RETRY) -> ProviderResult
    async def download(self, url: str, dst: Path, *, timeout_s: float) -> Path

@dataclass
class ProviderResult:
    status: Literal["ok", "error", "timeout", "cancelled", "breaker_open", "skipped_no_time"]
    output: dict | None
    request_id: str | None
    attempts: int
    duration_ms: int
    cost_estimate_usd: float | None
    cost_at_risk_usd: float | None      # submitted then abandoned; billing unknown
```

Semantics:
- `submit()` → store `request_id` in the run checkpoint → `get()` under `timeout_s` → `finally` cancels the remote request if it is not done. This covers timeouts, `CancelledError` and process shutdown through a registry flushed by the supervisor.
- **Concurrency:** one `asyncio.Semaphore` per endpoint class (`llm`, `image`, `video`, `audio`, `vlm`, `ocr`), acquired *before* submit, so queueing is local, observable and cancellable. The machine-wide cap comes from §7.4.
- **Retry:** only on transport errors or 5xx, at most 1 retry, with full-jitter backoff `uniform(0, min(8, 2**attempt))`, and only if `remaining ≥ p50(endpoint) + backoff`. Never retry a timeout of a long job (resubmitting doubles queue load).
- **Circuit breaker** per endpoint: open after 3 consecutive timeouts or errors within 120 s; half-open after 60 s with one probe. While open, the call returns `breaker_open` immediately, so the caller's fallback (decided by Agent 01 for creative) runs without waiting.
- Every outcome produces exactly one `ToolCall` (§7.7).
- The gateway never chooses models or fallbacks. Agent 01 passes endpoints in and decides what a `timeout` means for generation.

### 7.4 Machine-wide resource controls

```python
class ResourceSlots:                     # file-lock pool, cross-process, no daemon
    def __init__(self, pool: str, size: int, dir=os.environ.get("SLON_SLOT_DIR", tmp/"slon-slots"))
    async def acquire(self, timeout_s: float) -> SlotLease      # polls fcntl/msvcrt locks on size files
```

Pools and defaults for a 4-core Pi 5: `render=1`, `cpu_eval=1`, `provider.video=2`, `provider.image=4`, `provider.llm=2`, overridable through `SLON_SLOTS_<POOL>`. Renders must also receive a thread limit (`threads = cpu_count // render_slots`). How ffmpeg applies it is Agent 04's decision. Memory: refuse to start a new render slot if `MemAvailable < SLON_MIN_FREE_MB` (Linux) and record `skipped_low_memory`. Run 1 attempt per brief plus at most 1 backup per machine, never 6 + 6.

### 7.5 Cancellation semantics
1. Cancelling a stage cancels its task group (`asyncio.TaskGroup`); child provider calls cancel remotely in `finally`.
2. Synchronous code is not run under `wait_for` + `to_thread` for anything that can block on the network. CPU work runs in a bounded dedicated executor, or a subprocess (`rendering/tools.py` already bounds and kills ffmpeg via `subprocess.run(timeout=…)`). It receives `deadline` and checks it between frames/shots.
3. The supervisor's shutdown flushes the remote-request registry (cancel everything still open), writes traces, and only then exits. `os._exit` stays only as a last resort after `hard_stop_reserve`.

### 7.6 Operation-specific repair budgets

| Operation | Cap | Precondition to start | On timeout |
|---|---:|---|---|
| `vision.apply` (regrade/reframe/stabilise) | 60 s | `remaining ≥ 60 + measure 90 + 45` | keep the parent, state `REPAIR_TIMEOUT` |
| `semantic.repair` | 180 s | `remaining ≥ 180 + 90 + 45` | keep the parent; **no** automatic full render unless `remaining ≥ p50(render) + 135` |
| `creative` partial re-render (k shots) | `min(300, k × p90(shot) / slots)` | same rule | keep the parent |
| full re-render | 540 s | `remaining ≥ p50(render) + 135` | keep the parent |

### 7.7 Telemetry and cost

Extend `ToolCall` (additive, all optional, so existing producers keep working): `status`, `request_id`, `endpoint_class`, `attempt`, `queued_ms`, `cost_estimate_usd`, `cost_at_risk_usd`. Add `traces.json` fields:
- `run_env` (EXE-012);
- `state` (terminal RunState);
- `deadline` (absolute, remaining at each step);
- `costs = {estimated, at_risk, by_step}`, computed from tool calls, not from candidates;
- `resources = {slot waits, leaked_threads, loop_max_stall_ms}`.

Write the trace atomically after every stage.

### 7.8 Explicit states

`PLANNED → RENDERED → MEASURED → (ACCEPTED | REVISING → …)`. Terminal states:
- `ACCEPTED`
- `REJECTED_BEST_AVAILABLE`
- `ROLLBACK_BEST_MEASURED`
- `DEGRADED_MEDIA` (stills/missing music)
- `DEGRADED_UNMEASURED` (an evaluator was skipped or timed out)
- `FAILED_PLAN` (template also failed)
- `FAILED_NO_CANDIDATE`
- `DEADLINE_EXCEEDED`

Degraded states can combine as flags.

### 7.9 Checkpoint recovery

`work/state.json` (atomic) holds the plan, completed assets with their SHA-256, open `request_id`s, candidates and decisions. On restart with `--resume`: re-attach to open fal requests with `get_handle(request_id)` if the deadline allows, otherwise cancel them; reuse finished assets; continue from the last completed stage. This also lets a backup run on the same machine *adopt* a stalled primary's assets instead of regenerating them.

---

## 8. Five highest-impact implementation tasks (priority order)

| # | Task | Fixes | Owner area | Size | Done when |
|---|---|---|---|---|---|
| 1 | **Deadline + stage budgets in `core.pipeline`**: absolute `SLON_DEADLINE_EPOCH`, `Deadline.clip` on plan, first render, measure, repair and fallback; template-plan fallback; remove the 30 s floor; `try/finally` packaging with an explicit `state` | EXE-001…005, 011 (deadline half) | core | M | `test_EXE_001-005_acceptance` XPASS (markers removed); full `pytest` green |
| 2 | **`ProviderGateway` with remote cancel + complete ToolCalls**: submit/get/cancel, every outcome recorded, `request_id` in checkpoints, async download with timeout | EXE-006, 008, 010 (recording half), 013 (reporting) | core (gateway), adoption in planner/semantic/textcheck; creative adoption by Agent 01 | M | `test_EXE_006/008_acceptance` XPASS; no `fal_client.subscribe` or `urlretrieve` left in async paths (`rg` check in CI) |
| 3 | **Concurrency and machine-wide slots**: per-endpoint semaphores in the gateway; `ResourceSlots` file-lock pools; CLI/supervisor limits primaries and backups; thread-limit hand-off to rendering | EXE-007, 011 (capacity half) | core + `agent/cli.py`; rendering thread cap by Agent 04 | M | `test_EXE_007_acceptance` XPASS; two-process slot test passes |
| 4 | **Cancellable evaluators**: remove sync provider calls from `semantic`/`textcheck` (use the gateway), dedicated bounded executor for CPU evaluators, `deadline` keyword passed into evaluators, shared measure budget | EXE-009, 003 (evaluator side) | core + semantic + textcheck (+ vision passes `deadline` through) | S–M | `test_EXE_009_acceptance` XPASS; no thread is still alive 1 s after a measure timeout |
| 5 | **Telemetry and provenance**: `run_env`, cost from tool calls (`estimated` / `at_risk`), atomic trace writes, `resources` section, degraded flags surfaced in decide reasons | EXE-010, 012, 013, 014 | core | S | `test_EXE_010_acceptance` XPASS; trace schema test; atomic-write test |

Tasks 1, 2 and 5 touch only `core/` and can start immediately once §9 is agreed. Task 3 depends on 2 (semaphores live in the gateway). Task 4 depends on 2.

---

## 9. Shared interfaces to agree before parallel implementation

1. **Module call contract:** add `deadline: Deadline` (keyword, optional) to `creative.render`, `vision.measure/apply`, `semantic.measure/repair` and `textcheck.measure`. Modules must return or raise by `deadline.remaining()` and must not start provider work that cannot finish within it. *Agree with Agent 01 (creative) and the vision/semantic owners.*
2. **`ProviderGateway.call` signature and `ProviderResult.status` vocabulary** (§7.3), including that `timeout`/`breaker_open` are *results*, not exceptions, so creative can choose its own fallback. *Agent 01 must accept that the gateway owns cancellation, concurrency and recording but never model choice.*
3. **`ToolCall` additive fields** (§7.7) and the rule that run cost is computed from tool calls. *Affects every producer; additive and backward-compatible.*
4. **Resource slot interface and render thread budget:** `render_storyboard(..., deadline=..., threads=...)` or an equivalent environment contract. *Agent 04 decides how rendering applies it; core only grants the slot and the thread count.*
5. **RunState vocabulary and `traces.json` additions** (`state`, `run_env`, `costs`, `resources`, `degraded`). *Shared with whoever consumes traces (backend, console, submission tooling).*
6. **Checkpoint file schema** (`work/state.json`) if the backend's job recovery (`backend/worker.py`) is to reuse it.

---

## 10. Dependencies, blockers and limits of this investigation

- **Not verifiable from the repository:**
  - whether fal bills cancelled or abandoned requests;
  - the account's concurrent-request limit;
  - the actual Pi 5 CPU, memory or thermal state during the runs (never recorded);
  - the exact code and environment that ran (EXE-012).

  Proposed values (slot sizes, caps) are design defaults to be tuned from the telemetry in task 5, not measurements.
- `fal_client` behaviour was read from the locally installed **1.0.3**. `pyproject.toml` allows `>=0.5`; the competition machine's version is unknown. The gateway should pin a minimum version that exposes `submit`/`cancel`.
- Three hidden-brief traces are reconstructions of renderer output, with no stage timings. The figures in §3 come from the three core-checkpoint traces only.
- The repros exercise `core.pipeline` and `creative` with fakes. They do not exercise real OpenCV/ffmpeg load or real provider queues. A load test of the proposed slots needs the task-3 interface and is listed as its acceptance criterion.
- No dependency was installed. Tests ran in the existing project virtualenv. No provider request was made.
