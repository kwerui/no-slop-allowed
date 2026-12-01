# Agent B — Round 2 implementation and integration handoff

Status: **PARTIAL**. Production code, offline reference edit and controlled experiment are implemented.
No live generation, paid request, or external reference transfer was executed. Real generative quality,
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
Do not construct another Gateway: Core's current run context supplies it and its deadline.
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
lineage, `params.shot_reports` (serialized A2 clip reports), `params.plan_snapshot`, and `params.render`
(including the final SHA and QC). Agent A must pass these bound clip reports to
`evaluate_advertisement(..., shot_reports=...)` and own final comparison/acceptance/rollback.
Gateway attempt accounting remains authoritative; reused asset lineage does not re-bill old tool calls.

Still needed from A: admitted real perception analyzers, authoritative request/financial cap enforcement
(A1 Gateway has deadline/admission/accounting but not these caps), and orchestration of complete-cut
evaluation. Do not interpret schema states `skipped_budget` / `skipped_unauthorized` as implemented
budget enforcement. No competing B scheduler or spending counter was added.

## Pilot and failure boundaries

`creative/experiments/round2-flower-pilot.json` is the exact specification, not an executable spend script.
Two approved local source frames lock the same flower: `66c45f3a…d4b7969` and `6efb3aed…506ad39`.
Full hashes, source file hash, source times and rights evidence are in the specification.

First phase: two shared reference-conditioned keyframes; then two motion-required shots on both routes,
using identical accepted keyframe bytes and prompts. Maximum 2 image + 4 video + 6 evaluation requests;
no automatic retry and no additional whole-ad generation. Rejected keyframe stops this small pilot.
Unknown submission stops without resubmission. All costs, attempts and native resolutions must be recorded.

Proposed hard exposure cap: **$3 total, currently $0 authorized**. Public video estimate is $1.00 for
four 5s clips; two image edits roughly $0.04 before billing rounding. Evaluation price and account-specific
total are explicitly unknown, so admission must fail until their maximum is priced inside the cap.
Pricing/capabilities were checked read-only on 2026-12-01 against the official
[fal pricing](https://fal.ai/pricing), [FLUX guide](https://fal.ai/learn/tools/flux-image-generation-api),
[FLUX edit schema](https://fal.ai/models/fal-ai/flux-2/edit/api),
[Kling schema](https://fal.ai/models/fal-ai/kling-video/v2.5-turbo/pro/image-to-video/api) and
[H3 schema](https://fal.ai/models/minimax/h3-max/image-to-video/api). These prove API input support,
not model superiority or flower-action fidelity. Pricing may vary by resolution/account.

The comparison uses blinded route labels and three independent reviewers, explicit timestamped mandatory
defects, and separate artistic observations. No comparative scores or human preferences were collected.
Both motion shots must pass mandatory checks, preserve the intended action after trimming and create a
coherent 14s edit before complete-ad review. No metric increase alone proves creative improvement.

## Verification and limits

Combined offline check (after A2 integration):

```text
python -m pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_production_rendering.py tests/test_contracts.py tests/test_evaluation_contract.py tests/test_execution.py tests/test_core.py rendering/tests/test_timeline.py -q
210 passed, 1 warning, 71.79s
```

A final route-prerequisite regression was added afterward; the focused production/planning/A2/timeline
suite was rerun: **166 passed**, 1 warning, 31.30s. A final production-only metadata check also verifies
direct conditioning inputs separately from ancestor reference hashes. See
`fixtures/round2-reference-edit-verification.json` and the final handoff.
The warning is an installed AnyIO pytest-plugin deprecation. Host Python is 3.10.6; the repository declares
3.11+, so these results are not certification of every supported deployment environment. No live fal client
was installed or invoked. Runtime installation of declared project dependencies remains a deployment step.

Resolved owned adapter behavior: GEN-004/005 (reference-conditioned routing and keyframe gate), GEN-006
(no static substitution), GEN-007 (actual model/attempt provenance), GEN-008/009 (exact stage feedback),
GEN-010 (verified reuse), EXE-006/007/008 (shared lifecycle and bounded transfers), REN-004 (source trim
and proper end card). GEN-001/002/003 protections remain covered. This does not claim all wider audit
findings fixed, empirical identity fidelity, validated model originality, or a complete post-production engine.

Remaining scope: real perception/calibration and paid comparison, stronger model-agnostic route profiles,
arbitrary motion graphics beyond the small preset, colour grading/transitions/comprehensive sound design.
Research is approved snapshots only; facts have deterministic grounding and lexical guards, not a proof
of arbitrary semantic entailment. Source/keyframe mapping cannot itself prove product identity.

Ready for combined offline integration and authorization-gated two-shot comparison. Not certified for
unattended paid production or final acceptance. Stop at Round 2; no live generation is started automatically.
