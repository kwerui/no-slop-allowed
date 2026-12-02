# UNFLAT 2.0 — Shared Production Contracts (contract version 2.1)

Owner: Agent A (execution, Core contracts, evaluation, integration), branch `codex/unflat-v2-intelligence`.
Consumer: Agent B (planning, generation, rendering, editing), branch `codex/unflat-v2-production`.
Baseline: `8af2b9faed9efc7d3626ee6f505db953b5022a79`. Evidence: `docs/recovery/critical/0{1..5}_*.md` at the
commits named in the Round 1 brief (EXE-*, GEN-*, VID-*, REN-*, QUA-* defect IDs below refer to them).

**Compatibility rule.** Every 2.0 field is optional, additive and has a default. Payloads written by
baseline producers validate unchanged (`Frozen` keeps `extra="allow"`). A default never means
"verified": unknown intent, unknown model or unknown outcome stays unknown. Incompatible changes after
publication need explicit coordination between Agent A and Agent B.

Source of truth: `core/schemas.py` (data), `core/deadline.py` (time), `core/providers.py` (provider
lifecycle), `core/execution.py` (run context). Contract tests: `tests/test_contracts.py`.
Checkpoint A1.1 (`72f719387a1c11500ad3f309f20ae7c2a76c2232`) published the schemas, `Deadline`/
`StageBudgets` and this specification. The gateway and run context landed next, with the §3 signatures
unchanged. The only later addition is `StageBudgets.scaled(budget_s)`, which is additive.

## 1. Ownership

| Path / object | Owner | Notes |
|---|---|---|
| `core/` (schemas, deadline, providers, execution, pipeline, policy, trace), `agent/cli.py` | A | Contract changes coordinated with B |
| `Plan`, `Shot`, `BriefFact`, `ReferenceAsset`, `OverlaySpec` *content* | B (planner) | A owns the schema |
| `Candidate`, `MediaAsset` *content* | B (creative/rendering) | A owns the schema |
| Model choice, prompts, creative fallback policy | B | Gateway never chooses models |
| Admission, timeouts, concurrency, retries, cancellation, attempt records, cost accounting | A | `ProviderGateway` |
| `Requirement`, `DefectEvidence`, `RepairTarget`, `CheckState` | A (reserved) | Carried, not enforced in Round 1 |

## 2. Execution: deadline, allowances, reserves (`core/deadline.py`)

```python
class Deadline:
    @classmethod
    def after(cls, budget_s: float, *, clock=time.monotonic, name="run") -> Deadline
    @classmethod
    def from_env(cls, budget_s: float, *, clock=time.monotonic, wall=time.time, env=None) -> Deadline
        # end = min(now + budget_s, SLON_DEADLINE_EPOCH)   (unix seconds; earlier end wins)
    def child(self, cap_s: float, *, reserve_s: float = 0.0, name="child") -> Deadline   # never later than parent
    def remaining(self) -> float          # may be negative once expired
    def expired(self) -> bool
    def clip(self, cap_s: float | None = None, reserve_s: float = 0.0) -> float
        # allowance = max(0, min(cap_s, remaining - reserve_s)); no floor, ever
    def admit(self, operation: str, *, min_s: float, cap_s=None, reserve_s=0.0) -> float
        # allowance, or raise DeadlineExceeded(operation, needed_s, remaining_s): do NOT start
    def snapshot(self) -> dict            # {"name", "budget_s", "remaining_s"} for traces

@dataclass(frozen=True)
class StageBudgets:                       # defaults; all traced under traces.json "budgets"
    plan_cap=240; plan_fallback_cap=15
    render_cap=None (deadline decides); render_min=60
    measure_cap=150 (shared by all evaluators of one candidate); measure_min=10
    measure_reserve=60   # held back from production so the candidate can still be measured
    package_reserve=30   # held back for export + trace
    repair_caps={"vision.apply":120, "semantic.repair":240, "creative.render":inf}
    repair_min ={"vision.apply":20,  "semantic.repair":30,  "creative.render":60}
    round_margin=1.2
```

`StageBudgets.scaled(budget_s)` shrinks reserves and minimums, but not caps, in proportion for
budgets under 900 s. The package reserve never goes below 2 s.

Rules (Core enforces them in `core/pipeline.py`):

1. One deadline per run, created at the start of `run_brief` (or passed in by a supervisor).
2. Each controlled operation computes its allowance **immediately before** it starts. Earlier
   allowances are never reused (EXE-004).
3. An operation whose admissible allowance is below its minimum is **not started**; the run records why
   and moves on to measuring/packaging what it has (EXE-001/002/003/011).
4. Production stages reserve `measure_reserve + package_reserve`; measurement reserves `package_reserve`.

### Module call contract (additive keyword)

Core now passes `deadline: Deadline` to every module call that previously received `**kw`:

```python
creative.render(*, plan, brief, feedback=None, parent=None, workdir, deadline, **kw) -> Candidate
vision.measure / vision.apply / semantic.measure / semantic.repair / textcheck.measure (..., deadline, **kw)
planner plan_fn(*, brief, seed, tracer_step, deadline, **kw) -> Plan
```

Modules must not start provider work that cannot finish inside `deadline.remaining()`. Modules that
ignore it still work (they accept `**kw`), but Core then cannot stop their underlying work — see §7.

### Cancellation and interruption semantics

* Core bounds each stage with `asyncio.wait_for(allowance)`. For **async** modules this cancels the
  coroutine; a module that uses `ProviderGateway` then cancels its remote requests (§3).
* For **sync** modules Core runs the function on its own daemon thread (`core.modules.call`), so an
  abandoned call can never occupy a shared executor slot (EXE-009). Python cannot kill a thread:
  Core records it under `traces.json → resources.unterminated_operations` and does **not** claim it
  stopped. Remote work started from such a thread is not cancelled unless it went through the gateway.
* Process interruption (Ctrl-C / task cancellation) makes `run_brief` write the trace with state
  `INTERRUPTED`, cancel open gateway requests for the run, and re-raise.

## 3. Provider attempts (`core/providers.py`, `core/schemas.py: ProviderAttempt`)

```python
class ProviderTransport(Protocol):           # one per provider; FalTransport provided
    supports_cancel: bool
    async def submit(self, endpoint: str, arguments: dict) -> str                 # provider request id
    async def result(self, endpoint: str, request_id: str) -> TransportResult | dict
    async def cancel(self, endpoint: str, request_id: str) -> bool                # True = confirmed

@dataclass
class TransportResult: output: dict; actual_model: str | None = None; cost_usd: float | None = None

class TransientProviderError(Exception)      # retryable: transport error, 429, 5xx (raise from transport)

@dataclass(frozen=True)
class RetryPolicy: max_attempts: int = 1; base_backoff_s: float = 1.0; max_backoff_s: float = 8.0

class ProviderGateway:
    def __init__(self, transport, *, limits: dict[str, int] | None = None, default_limit: int = 4,
                 cancel_timeout_s: float = 10.0, clock=time.monotonic, sleep=asyncio.sleep, rng=random.random)
    async def call(self, endpoint: str, arguments: dict, *, operation: str,
                   deadline: Deadline | None = None,          # default: current run's deadline (core.execution)
                   timeout_s: float | None = None, reserve_s: float = 0.0,
                   endpoint_class: str = "default", requested_model: str | None = None,
                   cost_estimate_usd: float | None = None, retry: RetryPolicy = RetryPolicy(),
                   logical_id: str | None = None) -> ProviderResult
    async def cancel_open(self, run_id: str | None = None) -> list[ProviderAttempt]
    def attempts_for(self, run_id: str | None) -> list[ProviderAttempt]

@dataclass
class ProviderResult:
    status: Literal["succeeded", "failed", "timeout", "cancelled", "unknown", "skipped_no_time"]
    output: dict | None; actual_model: str | None; request_id: str | None; error: str | None
    attempts: list[ProviderAttempt]
    ok: bool  (property)
```

Semantics:

* Outcomes are **results, not exceptions** (B chooses the creative fallback). Only the caller's own
  cancellation propagates (`CancelledError`), after the attempt is recorded and remote cancel tried.
* Admission: allowance = `deadline.clip(timeout_s, reserve_s)`; ≤ 0 → `skipped_no_time`, nothing submitted.
* Concurrency: one semaphore per `endpoint_class` (`limits`, else `default_limit`), acquired before
  submit; local queue time counts against the allowance and is recorded as `queued_ms`.
* Timeout / cancellation: the gateway calls `transport.cancel` (bounded by `cancel_timeout_s`).
  Confirmed → state `timeout` (or `cancelled`), `cancel_confirmed=True`. Unsupported, refused or
  errored → state `unknown`, `cancel_confirmed=False`, `cost_at_risk_usd=cost_estimate_usd`; the
  request stays in `open_requests` (it may still be running and billing).
* Retries: only `TransientProviderError`, at most `max_attempts`, full-jitter backoff, and only if the
  remaining allowance still covers the backoff. Timeouts are never retried. Each try is a separate
  `ProviderAttempt` sharing `logical_id`.
* Every attempt — including skipped, failed, timed-out and cancelled — is recorded once, tagged with
  the current `run_id`, and appears in `traces.json → attempts` and as a legacy `ToolCall`.
* Errors are redacted (`redact()`): API keys, bearer tokens, `key=`/`token=`/`signature=` values and
  URL query strings are removed.
* Cost: `cost_estimate_usd` is the caller's estimate; `cost_confirmed_usd` only from the transport.
* `actual_model` only from the transport's response; absent → `None` (never copied from config).

`ProviderAttempt` fields: `attempt_id, logical_id, attempt, run_id, operation, endpoint, endpoint_class,
requested_model, actual_model, provider_request_id, state, retryable, error, output_refs,
cost_estimate_usd, cost_confirmed_usd, cost_at_risk_usd, cancel_requested, cancel_confirmed, queued_ms,
duration_ms, started_at, ended_at`. `ToolCall` gains optional `status, request_id, attempt_id`.

### Run context (`core/execution.py`)

```python
def current() -> RunContext | None            # inside run_brief: run_id, deadline, gateway, tracer
def current_deadline() -> Deadline | None
def current_gateway() -> ProviderGateway | None
```

Context variables propagate into tasks and into Core's sync-call threads, so a module can call
`core.execution.current_gateway().call(...)` without new parameters.

## 4. Creative plan (`Plan`, `Shot`, `BriefFact`, `ReferenceAsset`, `OverlaySpec`)

```python
class BriefFact: fact_id: str; value: str; source_id: str; inferred: bool = False; required: bool = True
class ReferenceAsset: reference_id; uri; sha256=None; kind="other"; provenance=""; approved=False
class OverlaySpec: overlay_id; text (exact, incl. currency); fact_ids=[]; start_s=None; end_s=None; position=""

class Plan (+2.0): objective=""; objective_inferred=True; audience_inferred=True;
                   facts: list[BriefFact]=[]; references: list[ReferenceAsset]=[]; planner=""
                   is_legacy (property): no facts and no shot with declared intent
class Shot (+2.0): purpose=""; modality="unspecified"; motion_requirement="unspecified"; action="";
                   end_state=""; reference_ids=[]; identity_ids=[]; overlays: list[OverlaySpec]=[];
                   allowed_fallbacks: list[Modality]=[]
                   intent_declared (property): modality and motion_requirement both declared

Modality          = unspecified | generated_video | generated_still | source_photo | source_video | motion_graphic | title_card
MotionRequirement = unspecified | none | subject | camera | subject_and_camera | graphic
```

Expectations: supplied facts are copied verbatim with a `source_id` (VID-005: `$4,000` must not become
`£4,000`); planner inferences set `inferred=True`. Exact copy goes into `OverlaySpec.text` and is
rendered deterministically (GEN-003, VID-002). `allowed_fallbacks=[]` means a failed required action
may not be silently replaced (GEN-006). Legacy plans (`is_legacy`) remain readable; Core and evaluators
must treat their intent as **unknown**, not satisfied.

Example:

```json
{"brief_id": "no-slop-allowed", "concept": "...", "format": "15s 16:9", "duration_s": 15, "shots": [
  {"shot_id": "s5", "duration_s": 2.5, "description": "Prize card", "purpose": "payoff",
   "modality": "motion_graphic", "motion_requirement": "graphic", "action": "amount counts up",
   "end_state": "'$4,000 IN PRIZES' fully legible",
   "overlays": [{"overlay_id": "o-prize", "text": "$4,000 IN PRIZES", "fact_ids": ["fact:prize"]}],
   "allowed_fallbacks": ["title_card"]}],
 "facts": [{"fact_id": "fact:prize", "value": "$4,000 in prizes", "source_id": "brief:no-slop-allowed"}],
 "objective": "Get builders to sign up", "objective_inferred": true, "planner": "llm:<endpoint>"}
```

## 5. Media assets (`MediaAsset`, `Candidate` +2.0)

```python
class MediaAsset: asset_id; shot_id=None; stage: Stage; uri; sha256=None;
                  intended_media_type="unspecified"; actual_media_type (required);
                  intended_modality="unspecified"; requested_model=None; actual_model=None;
                  attempt_ids=[]; source_hashes=[]; reference_hashes=[]; parent_asset_id=None;
                  validation: CheckState | "not_validated" = "not_validated"; fallback_reason=None
                  degraded (property): intended type differs from actual, or a fallback_reason is set
class Candidate (+2.0): assets: list[MediaAsset]=[]; degraded: list[str]=[]; attempt_ids=[]; sha256=None
                  degradations(): declared + asset-derived degradations
Stage = plan | keyframe | motion | overlay | audio | grade | edit | full_cut
```

Expectations: `actual_*` describe what was produced (GEN-007); a still delivered for an intended video
sets `fallback_reason` (GEN-006). Core copies `Candidate.degradations()` into the trace and the run's
`degraded` flags, so an exported MP4 with stills-for-video can never be reported as a clean success.

## 6. Requirements, evidence and repair targets

```python
CheckState = PASS | FAIL | NOT_VERIFIED | NOT_APPLICABLE
class Requirement: requirement_id; kind (fact|identity|overlay|motion|technical|audio|other);
                   source_ids=[]; shot_ids=[]; required=True
class DefectEvidence: defect_id; requirement_ids=[]; state="NOT_VERIFIED"; candidate_id; candidate_sha256;
                      shot_ids=[]; stage; time_s; region; expected={}; observed={}; evidence_refs=[];
                      confidence; method
class RepairTarget: shot_ids=[]; stage; defect_ids=[]; instructions=""; full_cut=False
                    # validation error unless shot_ids or full_cut=True (GEN-009, QUA-007)
NextAction (+2.0): repair_targets: list[RepairTarget] = []
```

Lineage: `Candidate.parent_id` (candidate) and `MediaAsset.parent_asset_id` + `sha256` (asset).

## 7. Run states and trace additions (`traces.json`)

`state ∈ RUNNING | ACCEPTED | REJECTED_BEST_AVAILABLE | ROLLBACK_BEST_MEASURED | FAILED_PLAN |
FAILED_NO_CANDIDATE | DEADLINE_EXCEEDED | INTERRUPTED`. Only `ACCEPTED` is success, so
`success`/`final.success` stays false otherwise even when `final.mp4` exists.

| State | Meaning |
|---|---|
| `DEADLINE_EXCEEDED` | No plan or no first candidate because the deadline did not admit the work, or the work timed out |
| `FAILED_PLAN` / `FAILED_NO_CANDIDATE` | The planner or first render raised. A crashing first render is still re-raised, as before |
| `REJECTED_BEST_AVAILABLE` / `ROLLBACK_BEST_MEASURED` | A video was exported but not accepted |
| `INTERRUPTED` | The run task was cancelled. Open gateway requests are cancelled, and the trace is written before re-raising |

When the deadline cuts later work, the run keeps its best candidate and adds `degraded` flags such as
`creative.render:timeout:r1`, `unmeasured:semantic:r0` and `measure:skipped_no_time:r1`.

Added keys (existing keys are unchanged):
`contract_version, state, success, degraded[], deadline{budget_s, remaining_s, exceeded}, budgets{},
run_env{git_sha, git_dirty, python, platform, packages, modules, ...}, attempts[],
costs{estimated_usd, confirmed_usd, at_risk_usd}, resources{unterminated_operations[], open_provider_requests[]},
failure{stage, error}, plan_intent`. A step that failed in a handled way gets `status`
(`failed | timeout | skipped_no_time | interrupted`) plus `error`. `final.total_cost_usd` now counts every
step (planner and evaluators too), not only candidates.

The trace is created at run start and rewritten atomically (temp file, then `os.replace`) after every stage.

## 8. Migration status (honest; Round 1 state — see section 10 for 2.1)

Round 1 ships the gateway, but the existing adapters still call providers directly:

- `agent/planner.py` uses a sync `fal_client.subscribe`.
- `creative/__init__.py` uses `subscribe_async` and `urlretrieve`.
- `semantic/*` and `textcheck/*` also call providers directly.

Core now bounds the time it **waits** for these adapters. It cannot cancel their remote work until they
migrate to `ProviderGateway`. Agent B migrates the planner and creative adapters in Round 2; Agent A
migrates semantic, textcheck and vision.

Until then, the audit's EXE-006, EXE-007 and EXE-008 reproductions against `creative/__init__.py` still
reproduce. A timed-out sync planner is listed under `resources.unterminated_operations`.

`agent/cli.py` already creates one `FalTransport` gateway per process, with per-class limits
`video=2, image=4, audio=2, llm=2, vlm=2, ocr=2`. `SLON_PROVIDER_LIMITS="video=1,image=2"` overrides them.
The CLI also creates one shared deadline (`SLON_DEADLINE_EPOCH` can only make it earlier) and passes
`template_plan` as the deterministic plan fallback.

### What Agent B needs to do (Round 2)

1. Call providers through `core.execution.current_gateway().call(...)`, with `endpoint_class`,
   `requested_model` and `cost_estimate_usd`. Treat `ProviderResult.status` values other than
   `succeeded` as inputs to your creative fallback.
2. Set `MediaAsset.actual_model` only from `ProviderResult.actual_model` or a deterministic renderer, and
   list each asset's attempts in `attempt_ids`.
3. Fill `Candidate.assets` with an intended and an actual media type per shot and stage. A still that
   replaces a video must set `fallback_reason`; Core then reports it as degraded.
4. Respect the `deadline` keyword: never start a stage that cannot finish within `deadline.remaining()`.
5. Emit 2.0 plan intent (`facts`, `modality`, `motion_requirement`, `action`, `end_state`, `overlays`,
   `allowed_fallbacks`) and keep overlay text exact.
6. Replace the blocking `urlretrieve` in async code with a bounded async download (EXE-008).

## 9. Evaluation (contract 2.1, `core/evaluation.py`; checkpoint A2.1)

Four callables. Each returns an `EvaluationReport` (or `ComparisonResult`). None of them calls a provider:
perception comes from injected `Analyzers`, and remote analyzers go through `ProviderGateway`.

```python
evaluate_keyframe(*, image_uri, shot, plan, workdir=None, deadline=None, analyzers=None, candidate_id=None)
evaluate_clip(*, video_uri, shot, plan, workdir=None, keyframe_uri=None, deadline=None, analyzers=None,
              candidate_id=None)
evaluate_advertisement(*, candidate, plan, brief=None, workdir=None, visual=None, semantic=None,
                       text_reads=None, text_error=None, deadline=None, analyzers=None, shot_reports=())
compare_candidates(reports) -> ComparisonResult
```

`EvaluationReport` holds `kind`, `subject_uri`, `subject_sha256` (the exact bytes evaluated),
`candidate_id`, `plan_id`, `shot_ids` and `reference_hashes` (the reference id mapped to the sha256
actually compared). It also holds `checks[]`, `usable_intervals[]`, `artistic[]`, `evaluator_version`,
`deadline_limited`, `tool_calls[]` and a computed `verdict`.

`CheckResult` holds `check_id`, `family`, `mandatory`, `state`, `requirement_ids`, `shot_ids`, `time_s`,
`region{bbox}`, `expected`, `observed`, `defects`, `confidence`, `method`, `evidence`, `reason` and
`suggestion: CorrectionSuggestion`.

`CorrectionSuggestion` holds:
- `operation`: one of `none`, `remeasure`, `provide_reference`, `rerender_overlay`, `regenerate_keyframe`,
  `regenerate_motion`, `regenerate_shot`, `trim`, `grade`, `reframe`, `remix_audio` or `restore_identity`;
- `target: RepairTarget`;
- `instructions`;
- `must_remain_unchanged`.

**Verdict rule.** `verdict` is:
- `FAIL` if any mandatory check FAILs;
- otherwise `NOT_VERIFIED` if any mandatory check is NOT_VERIFIED, or no mandatory check PASSed;
- otherwise `PASS`.

Diagnostic checks (`mandatory=False`) and `ArtisticObservation`s never change the verdict.
NOT_VERIFIED and NOT_APPLICABLE require a `reason`. Only `verdict == "PASS"` (`report.eligible`) may be:
- animated (keyframe);
- edited into the cut as certified material (clip);
- certified as ACCEPTED (advertisement).

**Analyzers.** Each one is optional, and a missing analyzer makes its checks NOT_VERIFIED:
- `ocr(path, *, deadline) -> [TextRead(text, confidence, bbox, time_s)]`;
- `inspect_image(path, [Question], *, deadline) -> {question_id: Judgement}`;
- `inspect_frames([(time_s, path)], [Question], *, deadline) -> {question_id: Judgement}`;
- `identity(path, {ref_id: path}, *, deadline, time_s) -> Judgement`;
- `artistic(path, plan, *, deadline) -> [ArtisticObservation]`.

`Judgement(state, confidence, evidence, defects, observed, region, time_s, reason, method)`.
An analyzer exception, or less than `MIN_ANALYZER_S` (5 s) left on the deadline, gives NOT_VERIFIED with
the cause.

### What each evaluator checks

| Evaluator | Mandatory checks (`check_id`) |
|---|---|
| keyframe | `intent:declared@s` (modality and motion requirement declared); `technical:decode`, `delivery:aspect` (2 % tolerance), `technical:not_blank` (uniform image only); `provenance:reference:<id>@s` (declared, approved, local, sha256 equals the approved hash); `identity@s`; `text:unintended@s` (no model-drawn text; words from facts, `must_keep` or reference names are allowed); `composition:subject_visible@s`; `artifact:severe@s`; `action:start_compatible@s` (only when motion is required) |
| clip | intent, decode, aspect, `delivery:duration` (clip ≥ shot − 0.1 s), references; `temporal:frozen@s` (every frame identical, or a repeated non-adjacent run; NOT_APPLICABLE for declared stillness); `action:s` (FAIL when there is no residual subject motion, because camera movement alone never performs a subject action; otherwise needs `inspect_frames`); `camera:s` (parsed push/pull/pan/tilt/static versus a measured similarity transform; ambiguous magnitudes are NOT_VERIFIED); `deformation:s`; `identity@s` (sampled frames, localized `time_s`). Diagnostic only: `temporal:cuts@s`, `temporal:flicker@s` |
| advertisement | decode, aspect, duration (±max(0.1 s, 2 %)), `audio:present` when any shot has an audio cue; `technical:renderer_qc` (FAIL when the renderer QC is false, NOT_VERIFIED when it is bound to other bytes); `provenance:candidate` (declared sha256 equals the delivered bytes); `provenance:degradation@s` (FAIL unless the shot lists `allowed_fallbacks`); `visual:report` plus each `visual:<name>` with severity `fail`; `preservation:<item>` for every `plan.must_keep` item (missing gives NOT_VERIFIED; drifted or lost gives FAIL); `finding:<category>#n@s` (a model allegation of a product, brand or continuity defect is NOT_VERIFIED until corroborated; craft findings are diagnostic); `fact:spec:<overlay>@s` (overlay text against the supplied facts, matched exactly by `core/textmatch.py`); `text:rendered:<overlay>@s` (OCR inside the overlay interval matches exactly; OCR missing or failed gives NOT_VERIFIED); `motion:s` (taken from a clip report bound to the candidate's motion asset hash; NOT_APPLICABLE for declared `none`/`graphic`; NOT_VERIFIED for an undeclared legacy intent) |

**Exact text.** `core/textmatch.py` compares the currency symbol together with the amount, URL host and
path, every number, and every word. `$4,000` is not `£4,000`. `textcheck.norm()` stays only for fuzzy
diagnostics.

**Usable intervals.** `UsableInterval` holds `start_s`, `end_s`, `confidence`, `defects`,
`subject_motion`, `camera_motion`, `action_evidence`, `action_state` and `satisfies_shot_duration`.
- A clip is split at hard cuts and flicker spikes.
- When motion is required, it is also split at frozen runs of 0.5 s or more.
- Agent B may trim only inside an interval. It must use the interval's `action_state`, never assume PASS.

**Measurement method.** The video is decoded as a grey proxy at 12 fps, 256 px wide.
- Camera motion: Lucas-Kanade feature tracks, checked forward and backward, fitted with a RANSAC
  similarity transform. It is reported as the centre shift and log scale.
- Subject motion: the residual of the tracks after that fit.
- The bands in `core/clip_checks.Bands` are provisional and are recorded in every check's `method`.
  Values between bands are NOT_VERIFIED. They are not validated universal thresholds.

**Comparison.** Eligibility comes first. The mean artistic score only orders eligible candidates, so an
ineligible candidate never outranks an eligible one.
- `best_effort_id` is the ineligible candidate with the fewest blocking FAILs, then the fewest
  NOT_VERIFIED checks. It is never certified.
- `comparable=False` when evaluator versions or mandatory check inventories differ.

**Artistic observations.** `ArtisticObservation` holds `dimension`, `score` (1..5 or None), `rationale`,
`evidence`, `source`, `confidence` and `shot_ids`.
- `dimension` is one of `brand_specificity`, `originality`, `narrative_clarity`, `visual_composition`,
  `emotional_impact`, `editing_rhythm`, `typography` or `audiovisual_cohesion`.
- `source` is one of `deterministic_heuristic`, `model_prediction` or `human_review`.
- A model prediction is never a human response.

**Other contract changes.**
- `NextAction.route_to` gains `"remeasure"`: re-acquire the evidence for the same candidate, with no
  generation.
- `ProviderAttempt.state` and `ToolCall.status` gain `skipped_unauthorized` and `skipped_budget`.

### What Agent B needs to do (evaluation)

1. Before motion, call `evaluate_keyframe`. Animate only `eligible` keyframes. For a FAIL, act on
   `suggestion` only for the named shot.
2. After motion, call `evaluate_clip(keyframe_uri=...)`. Put the clip's sha256 in its `MediaAsset`
   (stage `motion`) so the advertisement evaluation can bind the clip report to the candidate.
3. Edit with `usable_intervals`, and do not cut inside a frozen or flicker span.
4. Render overlay text from `OverlaySpec.text` deterministically, and carry `fact_ids`.
5. Pass `render.sha256` together with `render.qc`, so renderer QC can be reused for the exact bytes.

## 10. Execution 2.1: authorization, spending and provider outcomes (`core/providers.py`)

**Authorization.**
- `SpendingPolicy(paid_authorized=False, uploads_authorized=False, max_total_usd=0.0, max_call_usd=None,
  unknown_cost_usd=1.0)` is the default: nothing paid, nothing uploaded.
- CLI flags: `--authorize-paid --max-spend-usd N [--max-call-usd M] [--authorize-uploads]`.
- Env: `SLON_PAID_AUTHORIZED`, `SLON_MAX_SPEND_USD`, `SLON_MAX_CALL_USD`, `SLON_UPLOADS_AUTHORIZED` and
  `SLON_UNKNOWN_COST_USD`.
- `--authorize-paid` without a limit is refused.
- Transports declare `paid` (default True); offline fakes set `paid = False`.
- An unauthorized call is recorded as `skipped_unauthorized`, and an over-limit call as `skipped_budget`.
  Neither is submitted.

**Spend accounting.**
- An admitted call reserves its estimate, or `unknown_cost_usd` when it has none, before submission, so
  concurrent calls cannot overspend.
- An attempt stays charged at its estimate until the provider confirms a cost.
- `unknown`, `submitted` and requested-but-unconfirmed cancellations stay charged.
- Nothing is charged for rejection before submit, a confirmed cancel, skipped attempts or uploads.
- `ProviderGateway.spent_usd()` returns the conservative total. The trace records the policy under
  `spending`.

**Outcomes.**

| Situation | State |
|---|---|
| Submit rejected (validation / 4xx), or a transient submit error where the request never started (`TransientProviderError`) | `failed` (only a transient error is retryable) |
| Submit timed out, or a transport error after sending (`ProviderOutcomeUnknown`) | `unknown`, cost at risk, never retried |
| The provider reports the job failed (`ProviderJobFailed`) | `failed` |
| Polling failed for any other reason | cancel requested; `unknown` unless the cancel is CONFIRMED |
| Local timeout or caller cancel | `timeout`/`cancelled` only with `CancelOutcome.CONFIRMED`; otherwise `unknown` with `cancel_confirmed=False` |

**Cancellation.** `FalTransport.cancel` returns `REQUESTED`, because fal's 2xx only accepts the request.
It never returns `CONFIRMED`, so fal cancels stay `unknown`, with the cost at risk.

**Idempotency.** Pass a stable `logical_id`. A repeat call never resubmits a logical request that
succeeded (it returns the cached output) or whose outcome is unknown. For an unknown request it reconciles
through `transport.status`: `completed` fetches the result, `failed` records a failure, and anything else
returns `unknown`.

**Uploads.** `gateway.upload(path, operation=...)` needs `uploads_authorized`.

**Sync bridge.** Evaluators run on worker threads, so they use one of:
- `SyncGateway.current()`;
- `gateway_fal_client(...)`, a fal-shaped `upload_file`/`subscribe` client;
- `require_gateway_fal_client(...)`.

`RunContext.loop` carries the run loop. Outside a run there is no client, so there is no remote
evaluation at all.

**Migrated callers (Agent A).** There is no direct `fal_client` call left in these modules:
- `textcheck`;
- `semantic/core_adapter`, `semantic/fal_sam`, `semantic/targeted`;
- `vision/fal_geometry`, `vision/vlm_critic`, `vision/engine` (remote critics only when
  `remote_evaluation_available()`).

`agent/planner.py` and `creative/` belong to Agent B.

**Deadlines and resources.**
- Every stage callable receives `deadline=parent.child(allowance)`: plan, render/repair, measure, evaluate.
- Packaging downloads are bounded by a total time from `deadline.clip`, not by per-socket timeouts. A
  download with no time left is not started (`PackageNotAdmitted`).
- `core.modules.call` refuses new sync work (`TooManyAbandonedCalls`) while
  `SLON_MAX_ABANDONED_THREADS` abandoned threads (default 8) are still alive.

**CLI exit status.** `0` means every brief is ACCEPTED. `2` means videos were delivered but at least one
is not certified. `1` means at least one brief has no video or crashed.

**Policy 2.1.**
- `decide(..., evaluation=EvaluationReport, can_remeasure=bool)` adds the gate
  `mandatory_checks = evaluation.verdict == PASS`. A missing evaluation counts as NOT_VERIFIED.
- Q and its 0.72 threshold are unchanged and cannot compensate for the gate.
- Routing:
  - a mandatory FAIL becomes exact `repair_targets`;
  - an ambiguous target, unknown shot, silent whole-cut video regeneration or unsupported correction gives
    `reject` and keeps the candidate;
  - missing evidence gives `remeasure`, which measures the same candidate again with no render, at most
    `Policy.max_remeasure` times;
  - a drifted protected object goes to Creative for regeneration from its reference, never to
    `semantic.repair` (QUA-006).
- The legacy creative route now declares `RepairTarget(full_cut=True)` explicitly.

### Integration note: B2 (`18608b0`) merged into A2 (open item for Agent B)
After the merge, the 16 failures in `tests/test_creative_production.py` share one cause. Its `FakeTransport`
does not declare `paid = False`, so the default-deny `SpendingPolicy` records every fake call as
`skipped_unauthorized`. This is the gateway working as designed.

The fix is one line in B's test fake: `paid = False` beside `supports_cancel = True`. With that line, a
temporary copy of the file plus `test_production_rendering.py` and `test_creative_planning.py` gives
91 passed. Agent A did not edit B's file.

## 11. W1 execution contracts (Master Recovery Plan, checkpoint A-W1)

These additions are additive. Each existing call keeps working, except where noted under **Breaking**.

### Configuration (`core/config.py`)
`ExecutionConfig.resolve(env=None, **flags)` builds one validated, frozen configuration before any work.
- **Validation:** non-finite or out-of-range values raise `ConfigError`, so nothing is scheduled.
- **Paid authorization** needs a positive `max_spend_usd` and an integer `max_requests`.
- **No secrets:** the configuration holds no credentials, and `manifest()` is written to `traces.json` under
  `config`.
- **Derived objects:** `cfg.spending()` and `cfg.deadline()`.
- **Same entry point for both callers:** the CLI uses it now, and the Backend (W6) will.

```python
cfg = ExecutionConfig.resolve(budget_s=900, paid_authorized=True, max_spend_usd=3.0, max_requests=12,
                              planning_model="<verified model id>")
gw = ProviderGateway(FalTransport(), spending=cfg.spending(), limits=cfg.provider_limits,
                     journal=out / ".provider-journal.jsonl")
```

New CLI flags: `--max-requests`, `--allow-unpriced`, `--planning-model`, `--max-concurrent-runs` and
`--allow-stubs`.

### Admission (`core/providers.py`, `SpendingPolicy`)
New fields:
- `max_requests` counts billable submissions and uploads. Request N+1 is `skipped_budget` (CORE-024).
- `allow_unpriced` defaults to False.

**Breaking (CORE-023 / AG-006 / CR-031):**
- A paid call without `cost_estimate_usd` is now refused before submission: `skipped_budget`, "no verified
  cost bound".
- Pass a verified worst-case estimate per call. **Superseded in W2 (§12):** unpriced admission at
  `unknown_cost_usd` exists only for runs explicitly marked `diagnostic` or `test`; production never admits
  an unpriced call.
- Offline transports (`paid = False`) are unaffected.

Validation (CORE-026):
- NaN, ±inf, negative or boolean estimates are `skipped_budget`.
- A policy with non-finite limits raises `ValueError`.

**Stable ids (CORE-025):**
- A paid call without `logical_id` gets `default_logical_id(run_id, operation, endpoint, arguments)`, so an
  identical repeat returns the first result instead of submitting again.
- Pass your own id when two identical requests are genuinely intended, for example a re-roll with the same
  seed. Use an id that includes the attempt intent.

**Journal:**
- Construct with `ProviderGateway(..., journal=path)` to append every attempt as JSONL.
- A restarted gateway reloads the journal, and never resubmits a logical request that is unknown, submitted
  or succeeded. It reconciles through `status`/`result` instead.

**Cost ledger:** `gw.spend_breakdown()` returns
`{confirmed_usd, estimated_usd, unknown_outcome_usd, reserved_usd, blocked_requests, admitted_requests,
total_conservative_usd}`. Blocked requests are $0 (CORE-035). The trace records it under `spend`.

### Deadlines (`core/deadline.py`, `core/execution.py`)
- `Deadline.after`, `from_env` and `child` refuse NaN, negative and non-numeric seconds.
- `SLON_DEADLINE_EPOCH` must be finite.
- `clip(nan)` returns 0.
- `execution.stage(deadline)` binds the stage's child deadline.
- `core.modules.call(fn, deadline=d, ...)` does the binding automatically, so `current_deadline()` inside a
  module (sync thread or async) is the stage scope, not the whole run (CORE-014). The gateway uses it.

### Processes, files and downloads
- **`core.procs.run_bounded(args, timeout_s=None, deadline=None, operation=..., check=False)`**
  - Drains output concurrently and enforces one absolute allowance.
  - Kills and reaps the whole process tree.
  - An unbounded call, or one with no time left, is refused.
  - Returns `ProcResult(ok, returncode, timed_out, reaped, stdout, stderr)` (CORE-016, VIS-009, SEM-011).
- **`core.fileops`:**
  - `sha256_file` streams.
  - `assert_not_alias(dst, *sources)` covers the same path, hard links and symlinks.
  - `temp_beside(dst)` + `publish(tmp, dst, sources=...)` publishes atomically and verifies the result is
    non-empty (SEM-009, VIS-021, BE-037).
- **`core.fetch.fetch(url, dst, deadline=, timeout_s=, max_bytes=, allowed_hosts=, expected_sha256=)`**
  - HTTPS only; redirects are re-checked against the allowlist.
  - Total-time and byte limits; streamed hash; atomic publish.
  - URLs are redacted in errors (SEM-007, VIS-008).

### Immutable child candidate (`core/lineage.py`)
`derive_child(parent, asset_uri=, operation=, producer=, scope=, replaced_assets=, removed_asset_ids=,
attempt_ids=, fal_request_ids=, cost_usd=, params=, geometric=None)` produces the child of every correction
(SEM-003, VIS-001, CORE-031).

What it preserves:
- unchanged assets, attempt and request ids, and degradations;
- cumulative cost;
- production params. Measurement params (`evaluation`, `qc`, `clip_reports`, ...) are dropped as stale.

What it records:
- It hashes the new bytes and refuses an output that aliases the parent.
- `params["derivation"]` holds the operation, scope, `parent_sha256`, changed and removed assets,
  `invalidated_evidence`, `spatial_evidence_stale` (true for reframe/crop/stabilize/regenerate) and `no_op`
  (the output bytes equal the parent's).
- `canonical_hash(model)` is a stable content hash.
- `spatial_evidence_valid(candidate, evidence_sha256)` checks that a mask or box was measured on these
  exact bytes.

### Output directories (CORE-018)
- One run owns `<out>/<brief>/` through `.run.lock`, which records its pid. A lock left by a dead process is
  taken over.
- A concurrent run of the same brief writes to `<out>/<brief>/runs/<run_id>/`.
- Work files are always under `work/<run_id>/`.

### Modules (CORE-015 / CORE-017)
- `load(stub=..., allow_fallback=False)` raises `ModuleUnavailable` instead of silently stubbing. The CLI
  uses this unless `--allow-stubs` is given.
- Live sync worker threads (active plus abandoned) are capped by `SLON_MAX_SYNC_THREADS`, default 32.

### Trace (CORE-036 / CORE-037)
- `finished_at` stays `null` while the run is running; each write sets `checkpointed_at`.
- Before writing, the whole document passes through `core.trace.scrub`: secret-named keys, secret
  environment values, bearer/key tokens and signed-URL queries are redacted.

### What Agent B needs to do
1. Pass a verified `cost_estimate_usd` on every paid `gateway.call` in `creative/production.py` and
   `agent/planner.py`. Without one, production live calls are refused (see §12).
2. Use an intent-specific `logical_id` for deliberate re-rolls, and the derived default otherwise.
3. Create repaired or regenerated candidates with `core.lineage.derive_child` (CR-001, CR-026).
4. Use `core.procs.run_bounded` and `core.fetch.fetch` for FFmpeg and downloads in `creative/` and
   `rendering/` (CR-007, CR-009, REN-NEW-011).


## 12. W2 evaluation contracts (checkpoint A-W2, `33aba18`)

All changes are in Agent A files. Items marked **B** need a change in Agent B's code.

### Complete mandatory inventory (CORE-030)
`core.requirements.expected_inventory(plan)` lists every mandatory check id an advertisement report must
contain. `evaluate_advertisement` stores it, together with technical/delivery/motion/audio ids, in
`EvaluationReport.expected_checks`. A missing id makes the verdict NOT_VERIFIED (FAIL if anything failed),
so `report.eligible` is False and `policy.decide` never accepts. The inventory contains:
- per overlay: `fact:spec:<overlay>@<shot>` and `text:rendered:<overlay>@<shot>`;
- per supplied required fact (`required and not inferred`): `fact:coverage:<fact_id>`. A required fact that
  no overlay carries is NOT_VERIFIED (**B**: the planner must place every required supplied fact in an
  `OverlaySpec` with `fact_ids`, or mark it `required=False` with the brief's justification);
- per `must_keep` item: `preservation:<item>`;
- per shot with `identity_ids`/`reference_ids`: `identity@<shot>` from hash-bound clip/keyframe evidence;
- per generative shot (`generated_video`, `generated_still`, `unspecified`): `text:unexpected@<shot>`.

Duplicate check ids are resolved to the worst state.

### Hash-bound evidence (CORE-001/027/028)
- Clip and keyframe reports go in `candidate.params["clip_reports"]` (legacy `shot_reports` is still read).
- A report counts only when `report.plan_id == plan.plan_id` and `report.subject_sha256` equals the sha256
  of the candidate asset for that shot: `MediaAsset(stage="motion")` for clips,
  `stage in ("keyframe","still","image")` for keyframes. **B:** set `MediaAsset.sha256` on every produced
  asset.
- Each report is consumed once (`report_id`).

### Initial compliance vs revision preservation (SEM-001/002)
- An initial candidate (`parent_id is None`) has no parent to preserve: its `must_keep` items are
  NOT_APPLICABLE when an identity/reference requirement covers them, NOT_VERIFIED otherwise.
- Revisions (created with `derive_child`) need parent preservation evidence as before.
- Text/fact `must_keep` items (`must_keep_kind(item, plan) == "text"`) are verified by OCR overlay checks,
  never by a segmentation mask.

### Exact text (CORE-029/032/033/034, TXT-001)
`core.textmatch.match(expected, observed)` keeps currency (symbol or unambiguous ISO code; `¥` only equals
itself), percent, (word, number) associations and Unicode words. A wrong amount in any sampled frame fails
the overlay; a fade frame that merely lacks words does not.

### Unexpected text and OCR admission (TXT-005)
- **B (planner):** new `Shot.permitted_text: list[str]` for lettering the generated picture may legitimately
  show (packaging, signage, brand marks). Anything else read inside a generative shot outside an overlay
  interval FAILs `text:unexpected@<shot>` with a `regenerate_motion`/`regenerate_keyframe` suggestion.
- `ocr_sample_plan(plan, max_frames)` returns `(admitted, refused)` frame times: overlay samples first, then
  one midpoint for each generative shot that no overlay frame covers. `SLON_MAX_OCR_FRAMES` (default 24;
  garbage = 0) caps distinct frames per evaluated cut. Refused frames leave their checks NOT_VERIFIED, and
  `read_text` reports `"OCR admission: N frame(s) not admitted"`.
- fal OCR price comes only from the operator-declared `SLON_OCR_COST_USD`. Without it the call carries no
  estimate and production refuses it. GX10 OCR needs `SLON_GX10_AUTHORIZED=1`.
- **Deferred:** live paid OCR/GX10 execution, until the pilot request caps are authorized.

### Unpriced admission: diagnostic/test only (CORE-023)
- `SpendingPolicy.purpose` and `ExecutionConfig.purpose`: `production` (default), `diagnostic` or `test`.
- `allow_unpriced=True` with purpose `production` raises (`ValueError` / `ConfigError`), so production fails
  closed when a verified cost bound is unavailable.
- CLI: `--allow-unpriced` requires `--diagnostic`. Env: `SLON_ALLOW_UNPRICED=1` requires
  `SLON_RUN_PURPOSE=diagnostic|test`. `config.manifest()["purpose"]` is recorded in the trace.
- Tests that exercise unpriced admission construct `SpendingPolicy(..., allow_unpriced=True, purpose="test")`.

### Other evaluation behaviour
- `compare_candidates` (CORE-013) picks no winner unless eligible reports share evaluator version, plan hash
  and mandatory inventory, and each has `subject_sha256`.
- `Shot.audio_intent` (CORE-012): `music|voice|sound|silence|unspecified`. Intentional silence is verified
  (no audio track, or peak <= -50 dBFS).
- Vision (VIS-003/004/005/014/015/018): a failed or partial VLM answer yields `None` fields and
  `state="NOT_VERIFIED"|"PARTIAL"`, never 0.8 defaults. Missing/invalid tracking confidence is rejected and
  0 stays 0. No inlier data gives `static_inlier_ratio=None` and `physical_status="abstain"`. Fewer than two
  FoV measurements gives `fov_delta_deg=None` with `fov_delta_reason`. `SubjectRegion` boxes must be ordered.

### What Agent B needs to do (W2)
1. Planner: declare `modality`, `motion_requirement`, `audio_intent` and `permitted_text` per shot. Carry
   every required supplied fact in an overlay with `fact_ids`.
2. Production: set `MediaAsset.sha256` on each asset, and store clip/keyframe reports with `plan_id` and
   `subject_sha256` in `params["clip_reports"]`.
3. Remove any reliance on `--allow-unpriced` in production paths. Give verified per-call estimates.
4. Tests: the `FakeTransport.paid = False` mocks are unaffected. Paid mocks that rely on unpriced admission
   need `purpose="test"`.

## 13. W4 repair-lifecycle contracts (checkpoint A-W4, `d092586`; implementation `a2f1642`)

Verified on a clean detached worktree of exactly `d092586`: 541 passed, 0 failed, 4 skipped; Node 2/2.

### Every repair produces an immutable child (VIS-001, SEM-003)
- `core.lineage.derive_child(parent, *, asset_uri, operation, scope, geometric, params=None)` is the only way a
  repair creates a candidate. The parent is never mutated. The child keeps `parent_id`, the asset list,
  `attempt_ids`, `fal_request_ids`, `cost_usd` and `degraded`. It drops stale measurements (`evaluation`,
  `clip_reports`). It records `params["derivation"] = {operation, parent_sha256, scope, spatial_evidence_stale,
  invalidated_params}`.
- `geometric=True` (crop, reframe, stabilize, rotate) drops spatial evidence such as `semantic_layers_uri` and
  lists it in `invalidated_params`. Colour/grade-only children keep it.

### Vision admits only the requested operations (VIS-002)
- `vision.admission.admitted_ops(action)` maps typed `RepairTarget.stage` (`grade` -> exposure/white_balance)
  and explicit op names (`reframe`, `regrade`, `stabilize_and_level`, `exposure`, ...) to operations.
  `restrict_plan(plan, ops, info)` neutralises every other transform.
- An action that admits nothing raises `UnsupportedVisionRepair`, nothing is written, and the caller keeps the
  parent. **B:** a vision `NextAction` must name its operation (typed target or op name). "Make it nicer"
  is refused.
- A correction is accepted only if a targeted issue resolved (or the target geometry was reached), no new
  error appeared and the score did not drop (VIS-007). Otherwise it is rolled back.

### Semantic masks are bound to exact bytes (SEM-004/005/013/015/016/020)
- `serialize_layers(layers, out_dir, source=<video>)` writes `binding = MaskBinding(source_sha256, width,
  height, fps, frame_count)` and `mask_sha256` per layer. `load_layers` and `semantic.repair` refuse masks
  that are unbound, bound to other bytes, or tampered with.
- **Edit targets vs protected objects:** `NextAction.targets` names what to edit (`background` today).
  `Plan.must_keep` (non-text) names what is protected. A target that would be locked, an unsupported target,
  or a `must_keep` object without a locked layer is an error, never a silent broad edit.
- `quad_masks_for_edit(layers, frame_count, shape, targets=None, *, whole_background=False)`: editable =
  target AND NOT protected. No targets and no `whole_background=True` raises.
- A missing mask frame raises `IndexError` (no repetition of the last mask). Stored masks are private and
  read-only. RLE runs must be non-negative integers.

### Media safety (SEM-009/011/012, VIS-008/009/020/021)
- Outputs are written to a temp file beside the target and published atomically. `assert_not_alias` refuses
  an output that is the source or a hard link to it.
- Encoders/muxers run bounded (`run_bounded`, or `render_plan(timeout_s=)` with an absolute deadline) and
  are killed and reaped on timeout. No `-shortest`: the video keeps every frame even when audio is shorter.
- Remote candidate assets are fetched only through `core.fetch` (allowlisted https hosts). Signed URL
  queries are never echoed.

### Fallbacks and degradation (CORE-021)
- `requirements.degradation_allowed(shot, actual_media, text)`: if the shot requires motion, a still or
  graphic substitute FAILs `provenance:degradation@<shot>`, even when declared. A fallback of an
  undeclared or different type also FAILs. **B:** set `MediaAsset.actual_media_type` and the typed
  degradation truthfully. A declared fallback is only valid for shots that do not require motion.

### Policy and the repair loop (CORE-019/020/022)
- `decide`: evaluation FAIL -> targeted `safe_route`. Missing or NOT_VERIFIED mandatory evaluation ->
  `remeasure` on the same candidate (no generation, no paid repair). When remeasure is exhausted -> reject
  (uncertified). Legacy routing applies only once the mandatory evaluation is complete.
- A failed semantic repair keeps the parent (`semantic.repair:failed_parent_retained:r<n>`). There is no
  broad fallback re-render.
- Round admission: `op_key(action, rnd)` classifies the operation (`creative.edit`, `creative.render`,
  `remeasure`, `vision.apply`, `semantic.repair`). `round_estimate(...)` uses the observed time of that
  class plus measurement time. A revise that does not fit the remaining time becomes reject.

### What Agent B needs to do (W4)
1. Creative repair paths: build repaired candidates with `derive_child`, never by mutating the parent or
   reusing its `params["evaluation"]`.
2. Planner/router actions: give vision actions an explicit operation; give semantic actions explicit
   `targets`; keep protected products in `must_keep`.
3. Anything that persists masks must call `serialize_layers(..., source=<exact video>)`.
4. Report degradations truthfully (`actual_media_type`). A still never satisfies a motion requirement.

## 14. W6 Backend contracts (checkpoint A-W6, `351f982`)

Verified on a clean detached worktree of exactly `351f982`: 579 passed, 0 failed, 5 skipped in 857.59s; node 2 passed, 0 failed.

### One Core entry (AG-002, BE-001/002/003/029)
- `core.entry.prepare(cfg, *, allow_stubs, journal, modules, transport, require_live_planner)` returns a
  `RunSetup`. `core.entry.execute(brief, setup, out_root)` runs it. The CLI and the Backend both use these.
- The Backend builds its `ExecutionConfig` only from server settings, never from the server's `SLON_*`
  environment, and always with purpose `production`.
- New server settings (all optional when unpaid): `planning_model`, `planning_endpoint`, `max_requests`
  (**required** when `allow_paid`), `max_call_usd`, `max_job_usd` (per-job cap), `uploads_authorized`.
- Paid generation without `planning_model` fails with `planner_unconfigured` (409) before any call.
- Core receives the job's remaining time minus a 10 s finalize reserve. Under 20 s gives
  `insufficient_time` (409).
- **Completion is not acceptance.** A generate job that produced a video is `completed`, and its result
  carries `core: {state, success, accepted, verdict, evaluation_verdict}`. The new version's manifest
  carries `quality` (the same fields plus `decision_verdict`, `score`, `rounds`, `degraded`,
  `estimated_cost_usd`). **B (client/frontend):** show "rejected best effort" when `accepted` is false.
  Never present a completed job as an approved ad.

### Paid exposure (BE-008)
- A paid job reserves `min(max_job_usd, approved budget - already charged)` when claimed. A job's charge is
  its settled spend, or its whole reservation while the spend is unknown. Nothing left gives `blocked` with
  `budget_exhausted`. `Store.spend_summary(approval_id)` reports `charged_usd` and `unsettled_jobs`.

### Jobs, recovery, workflow time (BE-005/006/007/027/028/032)
- `failed/worker_start_failed`: any launch step after the claim failed. `failed/supervisor_error`: the
  supervisor could not launch this job; other jobs continue.
- Retry is a conditional transition; a lost race gives `retry_conflict` (409).
- After a restart: queued jobs stay queued. Interrupted local jobs carry `service_restarted` (retryable).
  Possibly paid jobs carry `reconciliation_required`.
- The follow-up decomposition gets the workflow's remaining time. Under 5 s none is queued, and
  `result.decomposition_skipped = {code: "insufficient_time", remaining_s}`.
- Generate jobs use the references registered at enqueue (ids + hashes, `request.references`). References
  added later do not affect them; a changed file gives `asset_integrity`.

### Decomposition (BE-034/035)
- The decomposition source must be the base version's `source_asset_id`, otherwise
  `source_version_mismatch`. The child version's active layer assets are exactly the new ones
  (`semantic.layer_asset_ids`, `semantic.source_sha256`). Older versions are unchanged.

### Storage (BE-011/019/021/022/023/024/037)
- One project quota covers uploads and every worker registration. Concurrent uploads reserve first, so
  over-quota gives `project_quota` (413).
- Worker manifests are validated inside `finish` (`invalid_manifest`). Symbolic links are refused
  (`unsafe_asset`). Hashes are streamed and re-verified at use.

### Adapters, health, HTTP (BE-004/013/015/017/018)
- Adapter contract: generation must accept `context`; decomposition `source_sha256` and `workdir`;
  compositor `context`, `manifest` and `workdir`. Otherwise `adapter_contract_error` (409).
- `GET /api/health` is now `schema: unflat.backend/0.2`. `capabilities.{generation,decomposition,
  layer_compositing}` are **true only when ready**. `capabilities.details[name] = {state:
  ready|blocked|unavailable|unconfigured, reason?}`.
- Busy server: immediate `503 server_busy`. Upload over the whole-request deadline: `408 request_timeout`.
  Unexpected errors: `500 internal_error` with `request_id` (server log `diagnostics.jsonl`, scrubbed).
  `Host: [::1]:port` is accepted.

### Uploads, editor graph, manifests (BE-012/014/016/020/025/026/033/036)
- Uploads: the declared `Content-Type` must match the bytes (`invalid_media` 415). Accepted media types:
  png, jpeg, gif, webp, mp4, quicktime, webm, mpeg, wav, aac, pdf, json, octet-stream. Images are limited
  to 16384 px per side and 40 MP (`image_too_large` 413). Verified image dimensions are added to the
  asset metadata.
- `PUT /editor` mirrors `validateProject` from `frontend/src/editor-state.js`. It also requires each media
  layer's `assetId` to be a **registered asset of the project**, and each mask's `parentClipId` to name an
  existing clip. **B:** keep `editor-state.js` and `backend/editor_schema.py` in step, and send backend
  asset ids.
- Manifests: unique asset/layer ids. Entries carry the registered asset's exact `sha256`.
- `GET /api/projects?limit=&offset=` is paginated (default 100, max 500).
- `provenance.storyboard_source` = `creative` | `flattened_generated_cut` | `ingested_media`. Label
  flattened cuts in the UI.
- External compositor artifacts must carry renderer QC measured on the delivered file, otherwise
  `stale_qc`.
- Paid mode refuses to start without `UNFLAT_BACKEND_TOKEN` (>= 24 chars).

### BE-030 proposal: native editor export (decision needed from Agent B)
The canonical renderer of `unflat.editor/1` is B's browser compositor. Proposed binding, with no second
renderer:
1. `POST /api/projects/{id}/exports {version_id}` opens an export bound to a **saved** backend version.
   The editor project is read from that version, never from the client.
2. The editor uploads frames for that export id, using the frame protocol of `editor_server.py`
   (`frames/<n>`, then `finish`). The backend muxes the frames with the version's audio through
   `rendering`, runs renderer QC, and registers the artifact with `provenance.export_version_id`.
3. `verify_external_qc` (above) binds the QC to the delivered file.

Alternative: B publishes a side-effect-free server-side compositor `compose(project, assets) ->
RenderArtifact`, and the backend calls it like the existing compositor adapter. Until B chooses,
BE-030 stays BLOCKED, and `export` of a native graph keeps returning `frontend_export_unavailable`.

### What Agent B needs to do (W6)
1. `backend/client.js` and the frontend: read `result.core.accepted` / `manifest.quality` and label
   non-accepted output. Handle the new codes `planner_unconfigured`, `insufficient_time`,
   `budget_exhausted`, `retry_conflict`, `source_version_mismatch`, `adapter_contract_error`,
   `server_busy`, `request_timeout`, `invalid_manifest`, `unsafe_asset`, `invalid_media`,
   `image_too_large`, `editor_schema`, `stale_qc`, `auth_required`. Show `request_id` on 500s.
2. Use `capabilities.details` rather than assuming a configured adapter is usable.
3. Decide the BE-030 export binding (above).
4. Creative/rendering are unchanged by W6. B's `tests/test_creative_*` and `test_production_rendering`
   pass in the verified run.

## 15. W8 Core/semantic/vision contracts (checkpoints A-W8a `beba64d`, A-W8b `91f54db`, A-W8c `e52d5dc`)

New fields are additive and optional. No existing field changed meaning, except where a check now
refuses to certify something it could not see. Those cases are marked **behaviour**.

### Action and camera intervals (CORE-003/007/009) - consumed by B's `creative.production.select_interval`
- A PASS of a motion-required check (`action`, `camera_move`) carries `observed.action_range_s = [start_s, end_s]`:
  the localized complete action, excluding held frames. **Behaviour:** an action PASS that cannot be localized is
  downgraded (NOT_VERIFIED). A PASS alone never certifies a trim.
- `clip_checks.usable_intervals(..., action=check)` returns only intervals that contain the whole range.
- `temporal_checks` reports `motion_state` / `motion_range`, combining camera and subject motion. Frozen pairs
  no longer depress the residual median.
- Verified against B's own `select_interval` @`0d4f428`: only `action_state == "PASS"` intervals that contain
  the range are eligible.

### Comparison and review (CORE-004/005/006)
- `ComparisonResult.artistic_basis = {source, dimensions, compared, reason}`. Artistic order is used only when
  every eligible candidate was scored by one source on shared dimensions (human review first). Otherwise the
  input order is kept, with the reason.
- `audiovisual_cohesion` is never requested from, or accepted from, a stills model. `audio_observation`
  records measured soundtrack facts with `score: None`.
- Blind review keeps one rating per (candidate, reviewer, dimension). Evidence records
  `duplicate_ratings_replaced=N` and `unattributed_rows_ignored=N`.

### Identity coverage (CORE-008)
- Identity is checked on a <= 1.0 s grid plus appearance-change spikes. **Behaviour:** a PASS needs complete
  coverage; otherwise NOT_VERIFIED, with "no checked frame" in the reason.

### Immutability (CORE-031)
- Every `Frozen` model holds `FrozenList`/`FrozenDict` all the way down. Mutating one raises `TypeError`
  mentioning CORE-031. Use `core.schemas.thaw(x)` for a mutable copy. `model_copy(update=...)` freezes the
  updated values.

### Billable work and admission (CORE-002/011, AG-003)
- `ProviderGateway` keeps a content-addressed upload cache for its own lifetime. A reused upload returns
  `ProviderResult(status="succeeded", output={"url", "reused": True, "sha256"}, attempts=[])` and costs
  nothing. Changed bytes are a new upload.
- `core.pipeline.admit_round(action, left_s, op_time, measure_s, b) -> (admitted, need_s)`: operation-specific
  admission with the export/verification reserve.
- `agent.cli.run_briefs(briefs, setup, out, *, deadline)`: at most `max_concurrent_runs` briefs at once, with
  one setup, gateway and ledger.

### Bounded streaming (SEM-010/011, `core/procs.py`)
- `BoundedWriter(args, *, timeout_s, deadline, operation)`: `write(bytes)`, `close(check=True)`, `abort()`,
  and context-manager support. The process tree is killed and reaped on expiry.
- `semantic.apply` streams frame by frame. `params.media_verification.streamed = True`.

### Rendered shot boundaries (SEM-019, VIS-017, `core/rendered.py`)
- `rendered_spans(candidate=None, *, timeline=None)` reads `params.render.reports.timeline`
  (`video_track[*].{shot_id, timeline_in, duration_ticks}`, `fps`) and returns
  `[{shot_id, start_s, end_s, start_frame, end_frame, fps, source: "rendered_timeline"}]`, or None.
- `approximate_spans(plan, media_duration_s)` is the fallback: `source: "plan_scaled_approximation"`.
- **B:** keep writing the timeline into `params.render.reports.timeline`. Evaluators localize against it.

### Semantic evidence (SEM-017/018/021/022/023/026)
- Multimodal analysis adds `sampling_coverage = {max_gap_s, unsampled_intervals_s, complete}`, plus
  `detail_frames` and `evaluated_resolution`. Sample phases include `suspicious`, `suspicious-before` and
  `suspicious-after`.
- `TrackingObservation.tracking_confidence` may be **None** (no model score). New fields:
  `geometric_consistency` and `appearance_consistency`. State `identity-risk` now also covers an appearance
  swap and an unconfirmed reappearance. `vision_subject_regions` skips identity-risk frames and adds
  `identity_confidence`.
- `Preservation.scope` is `exact_pixels` or `codec_tolerance`, and `Preservation.exact_pixels_kept` is a bool
  (None on legacy reports).
- The synthetic demo report has `evidence_class: "synthetic_unit"` and `real_world_quality_evidence: false`.

### Vision report (VIS-010/011/012/013/016/019)
- `VisualReport.intent_by_shot = [{shot_id, camera_motion_intent, start_s, end_s, localization}]`.
  **Behaviour:** `vision.apply` never stabilizes a clip in which any shot is handheld or dynamic.
- `CinematographyIntent.framing_intent` is `any`, `symmetric` or `off_center`. Composition evidence is
  labelled advisory.
- A new constraint type, `parallax_or_independent_rigid_motion`, with status `ambiguous_or_stylised`. It is
  excluded from defect verdicts. `physical_status` may now be `ambiguous_or_stylised` when this is the only
  evidence.
- `HierarchicalConfidence.calibration = "heuristic_uncalibrated"`, and `VisualCheck.confidence_basis =
  "heuristic_uncalibrated"`. **No vision confidence is a calibrated probability.**
- `MediaInfo.sampling` and `VisualReport.sampling_coverage` hold
  `{suspicious_frames, adaptive, max_gap_s, unsampled_intervals_s, complete}`.
- `python -m vision analyze <clip> --gate` exits 0 (pass), 3 (mandatory failure) or 4 (not verified).
  Without `--gate` it keeps exiting 0.

## 16. Production admission (A1: CR-019, AG-006, CR-006, CR-031)

Module `core/admission.py` (contract `unflat-admission/1`). It is additive, and no existing schema changes.

**Evaluator fingerprint (CR-019 / G3).**
- `evaluator_fingerprint()` returns `{fingerprint, configuration}`.
- `configuration` is read from the enforcing code, not copied. It covers:
  - the schema, contract, evaluator and policy versions;
  - the `Policy` values;
  - the VLM endpoint and model, plus the sha256 of the system prompt;
  - the OCR endpoint;
  - the core evaluation thresholds;
  - `confidence_calibration="heuristic_uncalibrated"`;
  - the sha256 of each checker module (core evaluation/requirements/analyzers/policy/clip_checks, vision engine/physics, semantic protection, textcheck).

**Mandatory inventory.** `mandatory_inventory(plan, brief=None)` binds the plan's mandatory evidence inventory to the fingerprint and returns `inventory_fingerprint`. B may reuse a cached asset evaluation only when its `inventory_fingerprint` is identical.

**Config admission (AG-006 / CR-006 / CR-031).** `admit_creative_config(path)` admits the file passed through the existing `SLON_CREATIVE_CONFIG` channel.
- It enforces UTF-8 JSON, a JSON object, and at most 512 KiB, and records the sha256 of the bytes.
- Price entries go under `pricing` (an object or a list). Each needs `usd` (or `usd_per_unit`), `endpoint`, `unit` and `source`.
- An incomplete entry is listed in `unverified_prices`. It is never given a default price, and `live_pricing_complete` is then false.
- The Backend service admits the file at start-up and rejects a malformed one with `invalid_settings`.
- Each worker receives `creative_config_sha256`. `backend.worker.check_admitted_config` blocks the job with `config_not_admitted` when the file is unadmitted or its bytes have changed.

**Exposure (live admission).** `exposure_bound(items, max_attempts=1, prices=None)` computes a conservative upper bound.
- Each item is `{kind: generation|upload|evaluation|planning|research|other, route, count, [usd_each], [max_attempts], [subrequests]}`.
- `requests_bound = Σ count × attempts × subrequests`. Retries, uploads and evaluation sub-requests all count.
- If any item lacks a verified price, `usd_bound` is `None` and the item is listed in `unknown_price_routes`.
- `admit_live(exposure, ExecutionConfig)` blocks when paid execution is not authorized, the exposure is unknown, `usd_bound > max_spend_usd`, `max_requests` is missing, or `requests_bound > max_requests`.
- `ProviderGateway` still enforces the same caps at call time; this is a pre-run admission check, not a replacement.

## 17. Backend server contracts for B (A2: BE-042, BE-043, BE-030)

**BE-042: project creation identity.**
- `POST /api/projects` accepts `Idempotency-Key: [A-Za-z0-9_.-]{8,128}`.
  - The first commit returns 201.
  - The same key with the same brief returns 200, the same project, and `replayed: true`.
  - The same key with a different brief returns 409 `idempotency_conflict`.
  - A malformed key returns 400 `invalid_idempotency_key`.
- The creation row, the project and its first version commit in one `BEGIN IMMEDIATE` transaction, so concurrent requests with one key create exactly one project.
- After a lost response, call `GET /api/project-creations/<key>`. It returns `{key, project_id, created}`, or 404 `creation_not_found` when nothing was committed; only then may the client safely resubmit with the same key.

**BE-043: scoped media authorization.**
- `POST /api/projects/<p>/assets/<a>/media-token` takes body `{ttl_s?: 1..900}` (default 300) and requires the bearer token.
- It returns `{url, expires_at, sha256, scope: "asset_media_read"}`. The `url` is the existing `/media` route with `?media_token=<expires>.<hmac>`.
- The token authorizes only GET/HEAD of that one asset's media route, Range included. It is bound to the project, the asset and the asset's sha256.
- The HMAC secret is per server process and is never persisted, so tokens die at expiry or on restart.
- Clients must not store the URL in editor versions.

**BE-030: native export lifecycle.**
- The worker export job already runs the configured `compositor_callable(*, context, manifest, workdir, progress, cancelled)`. `manifest` comes from the job's immutable `base_version`, and sources resolve through `context.verified_path`.
- The returned artifact's sha256 and renderer QC are verified.
- New capability `native_export`: it is `unavailable` with reason `compositor_unconfigured` or `compositor_not_verified` until the adapter's exact reference is added to `backend.service.VERIFIED_NATIVE_COMPOSITORS`, which happens only after the integrated adapter is verified.
- Submitting an export of a version whose `editor.project` is set fails early with 409 `native_export_unavailable` while that capability is not `ready`.
