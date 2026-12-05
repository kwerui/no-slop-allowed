# Temporal choreography handoff

Agent C's TempAct prompt guidance and VGIF dependency logic were recovered from 77538ae20128e7affe64e06187364bd7ab84cdc7 and reconciled with dc90160a4c31d76edd19e2bd23de02c7bfcd1513. The pinned source notices are in the existing HAPE upstream lock. The final cut still has one visual progression evaluator and one 1.5-second physical progression rule.

Declared action stages are mandatory. Presence, dependency and chronological checks use the existing bounded clip perception call. Positive source evidence has to identify an observed source interval. The final gates verify the report and timeline against the delivered asset, project evidence into surviving unblended output frames, and recompute ordering at delivery resolution. A trimmed-out event fails the cut gate. Missing, ambiguous or unrepresentable evidence stays NOT_VERIFIED.

A verified source failure can use the existing bounded HAPE same-stage repair when the concept authorizes it. The patch draws its clarification from canonical stage intent and retains the keyframe. When only the edit removes a verified event, the suggested operation is an exact shot edit. Re-evaluation still has to establish the complete action and dependency sequence. The existing preservation gates protect unaffected shots, typography and soundtrack.

~~~powershell
python -m pytest -q tests/test_temporal_dependency.py tests/test_temporal_delivery.py tests/test_hape_compiler.py rendering/tests/test_visual_progression.py
python -m creative.experiments.temporal_rehearsal --out .tmp/temporal-rehearsal
~~~

The rehearsal uses a local fake transport with an intentionally missing blue stage on the first clip. The repaired local clip is measured using fixture color markers and passed through actual HAPE, Creative production, FFmpeg, the canonical edit, visual progression and Core final-cut temporal gates. Unrelated judgments in the fixture asset evaluator are synthetic. The complete-cut report can still decline acceptance for missing authorized OCR or other quality evidence. No paid transport is exercised.

The event gate verifies observed onset order. Two stages first observed on the same sample cannot prove sequence. Final-cut evidence is inherited from the hash-bound source intervals; it does not re-identify an occluded object in the edited pixels. The evaluator fingerprint changed. Any future paid exercise requires current authorized price and qualification evidence for that fingerprint.
