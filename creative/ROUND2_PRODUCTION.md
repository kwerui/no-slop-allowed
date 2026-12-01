# Agent B — Round 2 implementation and integration handoff

Status: **PARTIAL**. Production code, offline reference edit and controlled experiment are implemented.
No live generation, paid request, or external reference transfer was executed. A further integration pass consumes A's full Round 2 `af978ff7321383c7c8dbdc56dfaa970cb1cb485a`, merged checkpoint `3552ecf07482c005023dcf236c9ef03e1234c012`. Real generative quality,
account-specific pricing and unattended final acceptance remain unverified.

## Checkpoints and ownership

- Started from production `f9e30800960d0dbf2bd211e771298cbf937b4606` in its isolated worktree.
- Merged A's execution checkpoint `e575f6e23f01e2881445a56ec049e01d35242a25` cleanly.
- Retrieved and inspected A2.1 before integrating `c2f8adabb6a6499b58f89d352c801291c32384a3`.
  Production now consumes its `EvaluationReport`, `CheckResult`, `UsableInterval` and evaluation callables.
- Independent production checkpoints: `8be704204a0c769cf9a0da1d070425af6049c391`,
  `0e800ad` (staged preservation, reference edit and pilot), followed by A2 binding.
- Core/evaluation/provider files changed only through A's published merges. No direct edits to Core,
  vision, semantic, textcheck, A's tests or CLI. No main merge, force push, global install or paid job.

## Implemented behavior

| Files | Result |
|---|---|
| `agent/planner.py` | Actual async Core entry point; one shared-Gateway concept request, at most one critique; grounded factual fallback without credentials-triggered spending. Pure `plan_sync` remains for deterministic fixtures. |
| `creative/research.py` | At most three approved source snapshots, bounded size/time, explicit allowlisted origins and approved byte hash for remote snapshots. Missing evidence stays unavailable. No open-ended crawler or invented brand approval. |
| `creative/production.py`, `creative/__init__.py` | One executor replaces the old direct-fal adapter. Explicit generated still/video, approved photo/footage, title cards and a small deterministic `fade_in` graphic preset. Unsupported graphics fail explicitly. |
| `creative/media.py` | Streaming fingerprints, bounded transfer, full decode of bounded local assets, image/video type checks. HTTPS allowlist, no redirects, size and wall-time limits. Cancels subprocesses on cancellation. |
| `creative/evaluation_adapter.py` | Calls A2 `evaluate_keyframe` / `evaluate_clip` off the event loop. Only eligible reports bound to exact media, plan, shot and reference hashes can proceed. A owns perception analyzers and final acceptance. |
| `creative/routes.py` | Documented reference-conditioned FLUX.2 edit and two I2V comparison routes. No positional expensive-model preference. No assertion that an API's accepted inputs prove action or identity quality. |
| `creative/planning.py` | Preserved fact/reference locks; start-state/motion/duration/end-state instructions separated from deterministic copy. Typed intent must agree with validated planning metadata. Explicit overlay timing, placement and hierarchy. |
| `rendering/timeline.py`, `rendering/typography.py` | Existing renderer gains bounded text layers and explicit hierarchy; production opts into strict source duration, prohibiting frozen tails. Legacy hold behavior remains only for callers explicitly outside this production path. |
| `creative/reference_edit.py` | Reproducible 14s actual local film edit, purposeful shot ordering, exact copy, source trimming, simple composed score with reveal accents, normalization and final technical QC. |
| `creative/experiments/`, `creative/fixtures/flower*` | Non-executing pilot, actual CC0 reference JPEGs with hashes, exact brief and source provenance. No MP4 committed. |
| `tests/test_creative_production.py`, `tests/test_production_rendering.py` | Fake-provider production, actual A2 binding, media decode, exact text, targeting, preservation, cache, interval and Core integration tests. Existing planning regressions retained. |

Historical `116f031` was inspected, not merged. Reused its reference mapping, media-fingerprinting,
verified-copy/cache and exact-targeting principles from `pipeline.py`, `plan_adapter.py`,
`integration.py`, `media.py`; did not recover its separate provider lifecycle or parallel pipeline.

## Before / after and creative result

Before: a generative plan could create unvalidated image bytes, attempt a position-selected video route,
retry another model, and return the still on failure. Feedback could reroll broadly; music was replaced
on visual repairs. New structured plans were deliberately blocked in Round 1.

After: typed modalities execute through one production entry point. A motion shot uses a declared route,
approved reference bytes, a decoded and A2-eligible keyframe, separate motion instructions and an
A2-eligible clip. Failure produces an explicit failure, never an implicit slideshow. An overlay repair
preserves media; a motion repair preserves the anchor and audio; a keyframe repair invalidates its
dependent motion only. Missing parent assets cannot broaden repair scope. Changed unrelated layers fail.

The selected authored concept is **A story waiting to open**, promoting the real available MDN flower
film as a source asset. Alternatives are **The makers field notebook** (observation/annotation) and
**One colour travels** (abstract colour before its filmed origin). Selection favors a clear visual
metaphor, one consistent real subject and a feasible progression, rather than claiming measured novelty.

| Time | Picture / narrative | Exact copy |
|---|---|---|
| 0–3s | Intentional detail photograph: anticipation in the bud | Some stories |
| 3–7s | First half of real opening footage, explicitly slowed 2.5s → 4s | begin with |
| 7–11s | Consecutive second half: the red blossom opens | a little life. |
| 11–14s | Restrained green end card; source name above invitation | MDN Flower / Open footage. New stories. / Independent creative study |

The fixture README documents the footage as MDN CC0. This is an independently authored promotional
demonstration, not a real client commission or MDN endorsement. It is not a commercial product identity
reference. No suitable approved luxury-product reference was available. Local provenance/fixture
judgments in the offline edit are explicitly labelled; they are not independent AI identity evaluation.

Reproduce with `python -m creative.reference_edit --out <local-directory>`.
Local delivery: workspace `outputs/agent-b-round2/flower-reference-edit.mp4`, `contact.jpg`,
`verification.json`, `plan.json`, `concepts.json`. A contact sheet samples the actual rendered output.

Measured final output: 14.000s, 960×540, 24fps, H.264/AAC, 336 video frames. Video SHA256:
`80adeed59689cf7093aa70ac0f39835180df69b1740da8a1a1427f2c60b73d61`.
Technical QC passed with no warnings; −16.2 LUFS, −5.8 dBTP, LRA 4.4 LU, linear normalization.
Actual rendered frames were inspected. No claim of listening evaluation or AI generation quality.

## Shared interface for Agent A

Configure the existing async planner via `functools.partial(agent.planner.plan, provider_authorized=...,
planning_endpoint=..., planning_model=..., references=..., research_sources=..., capabilities=...)`.
Do not construct another Gateway: Core's current run context supplies it, its deadline and its SpendingPolicy. Omitted authorization flags inherit that shared policy; explicit caller flags cannot override its denial.
No configured/authorized route means a labelled factual fallback, with no interactive question.

Configure `creative.render` with `routes={"keyframe": ModelRoute(...), "motion": ModelRoute(...)}`
(optional exact `<shot_id>:<stage>` overrides), `provider_authorized`, `allow_reference_upload`,
explicit `download_hosts` and A2 `analyzers`. Alternatively inject an async `evaluate_asset` test double
returning the actual Core `EvaluationReport`; it is not a second evaluation schema.
`asset_evaluator(analyzers)` binds to A's published functions and passes `keyframe_uri` for clips.

Only `report.eligible` with matching `subject_sha256`, `plan_id`, shot IDs and reference hashes proceeds.
Production additionally requires technical, identity and action/camera checks applicable to the shot.
For a temporal crop, supply a localized complete-action range in existing `CheckResult.time_s` or
`observed.action_range_s`. A2 intervals alone currently carry global action state; production refuses to
infer that arbitrary cropping preserves the full action. Selection stays inside eligible continuous
intervals and aligns the source-in to output frames. No adequate interval means explicit failure.

Candidate content carries `assets`, per-stage attempts, actual model (unknown stays `None`), hashes,
lineage, `params.clip_reports` (serialized A2 clip reports), `params.plan_snapshot`, and `params.render`
(including the final SHA and QC). Agent A's integrated default evaluator passes these bound clip reports to
`evaluate_advertisement(..., shot_reports=...)` and owns final comparison/acceptance/rollback.
Gateway attempt accounting remains authoritative; reused asset lineage does not re-bill old tool calls.

The full A2 execution/acceptance implementation is now consumed. B's fake transport explicitly declares
`paid=False`, resolving the 16 integration failures noted in A's report. Runtime defaults consume
`gateway.spending`; caller flags cannot override its paid denial, financial cap or upload denial.
Inline data URIs also require that shared upload authorization. Stable logical request IDs prevent
resubmitting ambiguous work in the same Gateway. No B scheduler or spending counter was added.

Configure `SLON_PLANNING_MODEL` for the planner and `SLON_MOTION_ROUTE` (`kling-2.5-turbo` or `h3-max`)
for motion, alongside A's CLI paid/upload flags and finite spend limit. Without a model the planner
uses the factual fallback; without an explicit motion route a motion-required plan fails before spending.
Default keyframe routes preserve the plan aspect (landscape, portrait or square), and choose edit versus
text-to-image according to approved references. These are candidates, not a quality ranking.

B lazily binds A's default Gateway-backed analyzers in a worker context; missing analyzers still block
unverified generation. A's default complete-ad evaluator consumes `Candidate.params.clip_reports`.
Unchanged asset reports are reused only for matching evaluator version, media bytes, intent and references;
new evidence is requested when those bindings change. This avoids paying repeatedly to measure one anchor.

Remaining dependencies are empirical qualification/calibration, authorized prices and a genuinely localized
complete-action interval for trimming. A global action verdict or broad sampled evidence span does not
prove an arbitrary crop contains the complete action. Request-count ceilings remain part of the fixed pilot
specification; A's financial policy is not a separate provider request-count limit.

## Pilot and failure boundaries

`creative/experiments/round2-flower-pilot.json` is the exact specification, not an executable spend script.
Two approved local source frames lock the same flower: `66c45f3a…d4b7969` and `6efb3aed…506ad39`.
Full hashes, source file hash, source times and rights evidence are in the specification.

First phase: two shared reference-conditioned keyframes; then two motion-required shots on both routes,
using identical accepted keyframe bytes and prompts. Maximum 2 image + 4 video + 24 evaluation provider requests (six evaluation invocations);
no automatic retry and no additional whole-ad generation. Rejected keyframe stops this small pilot.
Unknown submission stops without resubmission. All costs, attempts and native resolutions must be recorded.

Proposed hard exposure cap: **$3 total, currently $0 authorized**. Public video estimate is $1.00 for
four 5s clips; two image edits roughly $0.04 before billing rounding. One evaluator invocation may make several provider requests; the experiment now counts them separately. Evaluation price and account-specific
total are explicitly unknown, so admission must fail until their maximum is priced inside the cap.
Pricing/capabilities were checked read-only on 2026-12-01 against the official
[fal pricing](https://fal.ai/pricing), [FLUX guide](https://fal.ai/learn/tools/flux-image-generation-api),
[FLUX edit schema](https://fal.ai/models/fal-ai/flux-2/edit/api),
[FLUX text-to-image schema](https://fal.ai/models/fal-ai/flux-2/api),
[planner router schema](https://fal.ai/models/openrouter/router/api),
[Kling schema](https://fal.ai/models/fal-ai/kling-video/v2.5-turbo/pro/image-to-video/api) and
[H3 schema](https://fal.ai/models/minimax/h3-max/image-to-video/api). These prove API input support,
not model superiority or flower-action fidelity. Pricing may vary by resolution/account.

The comparison uses blinded route labels and three independent reviewers, explicit timestamped mandatory
defects, and separate artistic observations. No comparative scores or human preferences were collected.
Both motion shots must pass mandatory checks, preserve the intended action after trimming and create a
coherent 14s edit before complete-ad review. No metric increase alone proves creative improvement.

## Verification and limits

Combined offline check after the full A/B integration (isolated environment):

```text
../round2-verify-env/Scripts/python.exe -m pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_production_rendering.py tests/test_contracts.py tests/test_evaluation_contract.py tests/test_execution.py tests/test_execution_r2.py tests/test_core.py tests/test_quality_gates.py tests/test_artistic_and_analyzers.py rendering/tests/test_timeline.py -q
276 passed, 1 warning, 89.24s
```

Two final preservation/format regressions were then added. The owned planning/production/rendering
suite was rerun: **102 passed**, 1 warning, 5.35s. These include all 50 production tests. The final explicit no-web-search guard was also verified by rerunning the production suite: 50 passed, 1 warning, 3.08s. The warning is
an installed AnyIO pytest-plugin deprecation. The initial broader run exposed missing SciPy in the host;
SciPy 1.15.3 was installed only into `work/round2-verify-env` (system packages reused, no global install).
TLS verification used the Windows trusted CA store; certificate verification was not disabled.

Host Python is 3.10.6; the repository declares 3.11+, so this is not certification of every deployment
runtime. A's separate Python 3.11 results are recorded in `docs/recovery/ROUND2_A_RESULTS.md`; they are
not reported here as tests executed by B. No live fal client was installed or invoked.

Resolved owned adapter behavior: GEN-004/005 (reference-conditioned routing and keyframe gate), GEN-006
(no static substitution), GEN-007 (actual model/attempt provenance), GEN-008/009 (exact stage feedback),
GEN-010 (verified reuse), EXE-006/007/008 (shared lifecycle and bounded transfers), REN-004 (source trim
and proper end card). GEN-001/002/003 protections remain covered. This does not claim all wider audit
findings fixed, empirical identity fidelity, validated model originality, or a complete post-production engine.

Remaining scope: real perception/calibration and paid comparison, stronger model-agnostic route profiles,
arbitrary motion graphics beyond the small preset, colour grading/transitions/comprehensive sound design.
Research is approved snapshots only; facts have deterministic grounding and lexical guards, not a proof
of arbitrary semantic entailment. Source/keyframe mapping cannot itself prove product identity.

Ready for combined offline integration and an authorization-gated two-shot comparison after pricing and action-localization prerequisites are satisfied. Not certified for
unattended paid production or final acceptance. Stop at Round 2; no live generation is started automatically.
