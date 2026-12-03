# Agent A handoff: integrated HAPE + recovery + Studio Backend, offline-verified

| | |
|---|---|
| Branch | `damir/unflat-hape-integration` (no main merge; source branches untouched) |
| Contents | B recovery `414c0e4` + HAPE `309202e` + ChatGPT `9f3b368`, then B `065cfb3`, `a69b2db`, `3ffefd8`, `bf701f0` and final `ae7e239` (merges `0690b3c`, `de8fb1a`, `f396188`, `4e31521`, `5cb72de`) |
| Final tested code SHA | `a98937c` |
| Regression | Full Python on `d7ea85d`: **1096 passed, 5 skipped, 0 failed** (970 s, `logs/d7ea85d_pytest.txt`). Then `a98937c` (canvas + route rank): the 19 suites that import the changed code plus deadlines, **373 passed, 1 skipped**; `tests/test_creative_production.py` 97 passed. |
| Node | `99fccd2`: 17/17. Backend JS unchanged since. |

The published head adds only docs, logs and evidence on top of the tested SHA. **No production, live or creative-quality readiness is claimed.**

## Previous checkpoint `b0ce722` (published as `497976d`)

Python 1053 passed, 5 skipped, **1 failed**; Node 16 passed, 1 skipped (`PYTHON` unset), 0 failed.

The failure was `test_w1_contracts.py::test_restart_with_journal_never_duplicates_unknown_or_succeeded_paid_work`:
- B's `4be712c` writes a durable pending record (`fsync`, 125–160 ms on this host) before each paid submission.
- That used up the test's 50 ms allowance, so `submit()` never ran. The never-sent request was recorded as `unknown` with no request id.
- In production, such a record cannot be reconciled and blocks every later paid request of the run.
- It fails identically on B's `a69b2db` and `3ffefd8`, and passes on `e2140e8`.

Fixed in `fb379a6` (see CORE-025 below).

## Intermediate run `f396188` (merge of B `3ffefd8`)

Python 1068 passed, 5 skipped, **1 failed**; Node 17 passed, 0 skipped, 0 failed.

The failure was mine: `tests/test_w2b_inventory.py::test_fal_ocr_without_declared_price_is_unpriced`. My new pre-upload OCR price check read `client.gw`, which the test's stand-in client lacks. `99fccd2` uses `getattr(client, "gw", None)`; the helper already skips the check when no Gateway is bound. No assertion changed.

## This cycle

| ID | Status | Evidence | Remaining |
|---|---|---|---|
| BE-030 native compositor | VERIFIED (offline) | `rendering.editor_adapter:compose` is registered. It is ready only with a real server `.ttf/.otf/.ttc` font. A public HTTP export of a saved `unflat.editor/1` graph passes technical QC (`acceptance: pending_core`, base version unchanged): `backend/tests/test_native_export_registration.py` | none offline |
| FE-015 / FE-051 shared graph validation | VERIFIED (offline) | `backend/editor_schema.py` ports `validateProject` rule for rule. `PUT /editor` validates against kinds and durations the server measured itself. All 14 shared cases agree: `backend/tests/test_editor_conformance.py`, `frontend/tests/editor-state.test.mjs` (27/27) | Keep both validators in step (`SHARED_CONTRACTS` §14) |
| FE-033 scoped semantic repair | VERIFIED (offline, Backend) | Typed `semantic_repair` job. It reuses `semantic.repair` on the base version's own source-bound decomposition masks, with a registered background video. Protected pixels are kept, the background changes, the base stays immutable, and malformed requests are rejected: `backend/tests/test_semantic_repair_job.py` | The capability requires a configured `decomposition_callable`. The owner `decompose` package (not installed here) emits masks in a form the repair does not consume yet. The Studio buttons stay disabled (`editor.js` hard-codes `semantic: false`); wiring them is B's Frontend change. |
| HAPE-027 research/caption injection | VERIFIED (offline) | `tests/test_hape_027_research_caption.py` | Structured mode only; with an LLM expansion route the hostile plan text is also LLM input |
| HAPE-017 deliberate replicates | VERIFIED (offline), by B `4be712c` | Re-run on the merged code: `test_hape_017_deliberate_replicates_reuse_only_the_same_replicate`, `tests/test_production_admission_restart.py` | Live comparisons need prices and qualification |
| CR-003 | VERIFIED (offline) for production and renderer | Reference-edit audio synthesis now runs on `core.modules.call` (reproduced on the loop thread first). Abandoned workers count against the caps: `tests/test_recovery_media_deadlines.py` | Python threads cannot be killed (tracked by Core). The single-task offline `reference_edit` CLI still writes its outputs synchronously. |
| CR-008 | VERIFIED (offline) | The renderer runs FFmpeg via `procs.run_bounded` (`rendering/tools.py:81`). Every production cache and JSON read goes through `offload`. An AST scan of async functions in production, media and renderer finds no blocking file calls. | none in production paths |
| CR-014 | VERIFIED (offline), conservative scope | `creative/planning.py:263` → `claim_context`. Through `validate_concept`: another product's literal fails, an unknown relation fails closed, and the matching source passes (`tests/test_cr014_planner_quantity.py`, `tests/test_claim_context.py`) | Eight recognised relations; not general semantic entailment |
| CR-022 durable paid Backend journal | VERIFIED (offline) for continuity | Every attempt of a paid job uses ONE job-scoped journal (`backend/adapters.py:paid_journal_path`; reproduced: per-attempt path). A resumed attempt reconciles an unknown submission and never resubmits it: `backend/tests/test_paid_journal_continuity.py` | Automatic paid restart stays OFF (`generation_resume_safe=False`). Retrying paid work remains an operator decision after reconciliation. |
| CORE-025 pending-record regression | VERIFIED (offline) | `core/providers.py`: when no allowance remains after the durable pending record, the result is `skipped_no_time` ($0, definite). After a restart the request is simply sent: `tests/test_gateway_pending_record_allowance.py`. The W1 restart test's allowance now covers the durable write; all its assertions are kept. | none |
| CR-031 final-cut evaluator pricing | VERIFIED (offline) | `core/final_cut.py`. Each round's Vision, Semantic, OCR and clip-check requests are priced from the admitted, fingerprint-bound VLM/OCR/upload entries. They are admitted against what is left of the run caps. While they run, the Gateway counts each one against its family's allowance; anything beyond it, or on a route not admitted, is refused before transfer at $0. Creative's quote reserves the first round. A refused admission degrades `final_cut:not_admitted` and the round stays NOT_VERIFIED. Optional MoGe is skipped before its upload (reproduced: it consumed the critic's uploads). Tests: `tests/test_final_cut_admission.py`, `tests/test_creative_production.py` | Account-verified prices. The artistic VLM rubric is not called by the pipeline (advisory only; deliberately not wired this cycle). |

## Live launch: quality-first film (code `a98937c`)

One shared Core run handles the whole film:
1. Live planner, then structured HAPE (`--hape`).
2. Creative generation with asset-level evaluation.
3. Core final-cut evaluation: Vision, Semantic and OCR are mandatory; the artistic VLM review is advisory.
4. Repairs: weak scenes (shot-slop score < 0.7) regenerate alone, and strong shots are kept. Mandatory failures get the smallest safe repair.
5. With `--candidates N`, an accepted cut is not final. The run makes fresh full cuts c2..cN (deliberate replicates) and chooses the strongest **eligible** one by the shared artistic rubric. Mandatory correctness comes first; an ineligible cut never wins.
6. Render with the approved soundtrack.

Every candidate MP4 is kept in the run's work directory and listed in `traces.json` (`lineage`, `notes.selection`).

The artistic review is on by default. It scores originality, visual composition (framing, staging, lighting, colour), visual storytelling, emotional impact, brand specificity and typography from 6 sampled stills. Audio and editing rhythm cannot be judged from stills, so they are not scored. Set `SLON_ARTISTIC_REVIEW=0` to turn it off.

Models: generation uses exactly the routes approved in `route_qualifications`. To get the strongest models, qualify the strongest keyframe and motion routes you are willing to pay for through Stage 0 (`quality_pilot stage0`); the code does not choose cheaper ones.

Configuration (`SLON_CREATIVE_CONFIG`, kept outside Git):
- `route_qualifications` and `approved_audio_sources`.
- `pricing` entries with `endpoint`, `unit: request_upper_bound`, `source`, `basis: conservative_request_upper_bound` and `usd`:
  - each approved keyframe and motion route;
  - `planning` (with `model`, `max_output_tokens`, `max_input_bytes`);
  - `openrouter/router/vision` and `fal-ai/florence-2-large/ocr`, each with `evaluator_fingerprint` = `d3465c8699c3b24291dd9581c4533755c1d3f1e582bc8d3bef2ff4114abd0610` at `d7ea85d` (recompute on the SHA you launch);
  - `upload` (must be 0).
- `references.json`.
- `FAL_KEY` and the OpenRouter credential, set locally.

Request bound per full cut, computed from the code for 15 s, 3 generated shots with 1 reference each, and 2 overlay shots:

| Part | Generation | VLM | OCR | Uploads |
|---|---|---|---|---|
| Asset-level, 3 shots | 6 | 114 | 6 | 252 |
| Continuity boundaries | | 2 | | 2 |
| Final cut, including artistic review | | 4 | 9 | 24 |
| **Per full cut** | **6** | **120** | **15** | **278** |

That is about 419 requests per full cut. A scene repair costs less, since only that shot is regenerated and re-checked.

With `--candidates 3 --max-rounds 5`, the worst case is 6 full cuts: about 2,520 requests. Set `--max-requests` to about 2,600.

USD bound ≈ 6 × (3 keyframes + 3 motion clips + 120 VLM + 15 OCR) + planning. Each render is admitted against what is left. If the next cut does not fit, the run stops there and keeps the best eligible cut so far (`candidates:skipped_no_time` / refusal in the trace).

**First production target: 30 s, 1920×1080, 30 fps, 6–8 shots, 3 candidates, up to 3 refinement rounds.**
- Configuration: start from `docs/recovery/production-30s.TEMPLATE.json`. Set `production_output` to 1920×1080 at `30/1`; the planner and renderer read it (`a98937c`). Use FLUX.2 edit keyframes at 1920×1080. Motion routes need reviewed `quality_rank` values; the strongest qualified route wins, not the cheapest.
- Rounds: `--max-rounds 5` gives 2 rounds for candidates c2 and c3 plus 3 refinement rounds.
- Request bound per full cut, computed from the code for 8 shots (3 with text) and 7 continuity boundaries: about 1,075 requests (16 generation, 315 VLM, 33 OCR, 711 uploads). The worst case of 6 full cuts is about 6,450; refinements regenerate only weak shots and cost less. Set `--max-requests` to about 6,500.
- USD bound ≈ 6 × (8 keyframes + 8 motion clips + 315 VLM + 33 OCR) + planning, at verified prices.

```powershell
$env:SLON_CREATIVE_CONFIG = (Resolve-Path .\private\creative-production.json).Path
python -m agent run .\brief.md --references .\private\references.json --hape --candidates 3 --out .\outputs\first-live-film --planning-model $env:SLON_PLANNING_MODEL --max-rounds 5 --budget-min 150 --authorize-paid --authorize-uploads --max-spend-usd $env:UNFLAT_APPROVED_USD --max-call-usd $env:UNFLAT_APPROVED_CALL_USD --max-requests $env:UNFLAT_APPROVED_REQUESTS
```

Output: `outputs/first-live-film/<brief-stem>/final.mp4` and `traces.json`. Exit 2 means a cut was delivered without certification.

## Pilot

See `docs/recovery/PILOT_LAUNCH.md`. It covers:
- the offline rehearsal and the admission check;
- the price file;
- the environment caps;
- the Stage 0 command and its stop rules;
- B's production admission gates (§4);
- the local Studio Backend with the native compositor (§5).

Live Stage 0 needs your explicit go-ahead, a verified `pilot-prices.json`, `SLON_PAID_AUTHORIZED=1`, `SLON_UPLOADS_AUTHORIZED=1`, the request and spend caps, and `FAL_KEY`.

## Genuine remaining blockers (all external)

1. **Credentials.** No `FAL_KEY` is set in this environment. Every route, including planning (`openrouter/router`) and evaluation (`openrouter/router/vision`, OCR), goes through fal.
2. **Spend authorization.** Explicit USD, per-call and request caps for this run. None have been given, and nothing has been sent.
3. **Account-verified prices** for FLUX.2 edit at 1920×1080, the motion route(s), planning, vision and OCR. Vision and OCR are bound to fingerprint `d3465c86…`. Uploads must be $0.
4. **Route qualification for this brief.** Admission accepts a shot only if a reviewed VERIFIED record covers its exact action, camera move, duration and 16:9 format. Today only the flower pilot's Stage 0 exists (Kling, one action). Each new action needs a qualified record. MiniMax H3-max (1080P) also needs its `prompt_expansion_mode` value confirmed.
5. **Inputs.** The brief (product, story, exact copy), approved reference images (FLUX.2 edit needs 1–4 per shot), and a licensed soundtrack of at least 30 s in `approved_audio_sources`. Soundtracks are local approved music only; there is no generated audio route.
6. **Quality is unknown** until a real model has been exercised and the film watched.
