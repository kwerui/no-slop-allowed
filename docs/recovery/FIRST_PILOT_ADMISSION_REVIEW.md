# First live pilot — admission review (2026-12-03)

Reviewed source: 2ab66867063b7714eecc2195f06fc56352f5be16 and helper 9dbe8123cbb7bfa2c294da1c6e7bae432c929dca. No paid or external transfer authorization. Public rates are indicative only.

## Request accounting
The existing Flower fixture's 30-request limit is offline only. Source: core/analyzers.py, core/clip_checks.py, core/evaluation.py, core/providers.py and creative/production.py. With one reference per shot and no cache savings:
- Keyframe evaluation: 4 uploads, 2 VLM, 1 OCR.
- Motion evaluation: 6 frame uploads and 1 batched VLM, plus at most 16 identity comparisons (2 uploads + 1 VLM each). Total 38 uploads + 17 VLM.
- 2 keyframes, 4 motion clips, one evaluation each: 160 uploads, 72 VLM, 2 OCR, 6 generation = 240 Gateway operations. Counts are conservative for this subgraph only. A five-second decoded clip has at most 8 identity samples under current code, but do not assume output duration or cache hits for admission.
- Repeated evaluator invocations, final cut OCR, semantic/vision critics, HAPE expansion/repair, retries, storage and transfers need separate enumeration. Full live request maximum remains unknown.

The new pure helper feeds Core exposure_bound; the dry-run preserves old offline limit fields for compatibility and exposes a separate blocked live subgraph. No paid execution path added.

## Public billing evidence
- FLUX.2 edit: $0.012 per megapixel of input/output. https://fal.ai/models/fal-ai/flux-2/edit
- Kling 2.5 Turbo Pro I2V: $0.35 for 5 seconds, $0.07 per extra second. https://fal.ai/models/fal-ai/kling-video/v2.5-turbo/pro/image-to-video
- H3 Max I2V: inconsistent published 768p rates ($0.08/sec official guide and $0.02/sec indexed endpoint variant). https://fal.ai/learn/tools/how-to-generate-ai-videos-with-an-api and https://fal.ai/models/minimax/h3-max/image-to-video?_bhlid=841f288c07f397c3c37cbbc46c65a63b81969f66 . Do not set a request upper bound from conflicting evidence.
- Nominal 4 videos at guide rate, exactly 5 seconds each: $1.50 before images/evaluation. This is NOT a verified maximum.
- Old fal-ai/any-llm/vision is explicitly deprecated/no longer supported per https://fal.ai/models/fal-ai/any-llm/vision . Its historic $0.01/request must not be transferred to replacement.
- Candidate replacement openrouter/router/vision: https://fal.ai/models/openrouter/router/vision/api . Public search confirms multi-image support; detailed schema fetch not accessible in this review. Verify exact model identifiers, input/output types, token caps, billing and supported media before migration. Do not change endpoint blindly.
- OCR/upload maximum costs unresolved. No inferred free routes.

## Next integration work
1. Audit all old VLM call sites (Core, Semantic, Vision and optional creative reviewers); use one configured Gateway-backed adapter with approved route/schema/model/price, strict parsing and failure as NOT_VERIFIED. Pin official schema and include config in evaluator fingerprint.
2. Calculate full request graph on exact combined HAPE/Recovery checkpoint including upload operations. Validate account-specific billing upper bounds and explicit paid/transfer permissions. Use existing admission/exposure policy. Unknown values block.
3. Separate tightly bounded qualification from production; no production quality or capability assertion from API docs. Start with one reference and one model route; stop on unknown submission or mandatory failure. No retries without new admission. Then matched two-route Flower pilot and HAPE on/off separately.
4. Run targeted and full regressions; all changes must preserve existing offline behavior and final evidence checks.

## Verification
9 isolated helper tests passed locally (pytest; helper imported directly). Published source blob 002d9d51f44a45454e5bc878b5181ae24415f090 matched tested bytes. Dry-run integration and full project tests not run (DNS prevents checkout). Run python -m pytest tests/test_pilot_exposure.py tests/test_creative_pilot.py tests/test_recovery_media_deadlines.py tests/test_claim_context.py tests/test_creative_io.py tests/test_creative_planning.py tests/test_creative_production.py -q on complete checkout. CR-003/008/014 remain PARTIAL; H7 not cleared. No paid inference, uploads, force-push or main merge.
