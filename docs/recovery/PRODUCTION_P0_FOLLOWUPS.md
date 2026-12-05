# Production P0 follow-ups (baseline `efd25db`)

Offline only: no live inference, uploads or paid requests. The original Louis Vuitton workspace is read-only
(hashed before and after the replay). Spending limits and mandatory quality gates are unchanged.

## Confirmed follow-up fixes

| # | Defect | Fix | Tests |
|---|---|---|---|
| 1 | `corroborate_cut_text` cleared a shot from the first suspicious frame only | every distinct suspicious frame is extracted, hashed and inspected in ONE multi-image request per shot (`inspect_frames`); one confirmed frame FAILs, clearance needs every frame cleared, otherwise NOT_VERIFIED; `observed.corroboration_frames` binds each verdict to its frame SHA-256. Admission (`core.final_cut.items`) quotes one VLM request per shot and one upload per distinct OCR-sampled frame (`requirements.cut_text_corroboration_frames`, cap 5) | `test_ocr_corroboration.py::test_final_cut_corroborates_every_suspicious_frame`, `test_identical_frames_are_inspected_once`, `test_several_frames_without_multi_image_inspection_stay_not_verified`, `test_admission_counts_one_request_and_every_frame_per_shot` |
| 2 | corroboration statement treated permitted copy and deterministic overlays as stray writing | the statement names the shot's permitted text and the overlays on screen at that frame, authorized only exactly as quoted (altered/misspelt/re-numbered = unauthorized); `text:rendered` still verifies exact copy independently | `test_corroboration_question_separates_authorized_copy_from_unauthorized_lettering`, `test_cut_corroboration_names_the_overlay_on_screen`, `test_keyframe_question_names_shot_permitted_text` |
| 3 | `usable_intervals` used the 12 fps proxy clock: a 97-frame clip reported an interval ending at 4.083 s on a 4.042 s clip | interval and action boundaries are mapped to the source frame clock (nearest frame, monotone so containment is preserved) and never exceed the verified duration (`clip_checks.source_time`) | `test_interval_source_clock.py` (incl. a real 97-frame ffmpeg clip) |

`EVALUATOR_VERSION` 2.2.0 -> 2.3.0 (statement wording changed); evaluator fingerprint is now `39ac01430b78…`.

## Remaining P0 (UNFLAT_AGENT_TASKS.md)

| PC area | Status | Change | Tests |
|---|---|---|---|
| A1 OCR | fixed | BUG-01 + follow-ups 1–2; legacy `textcheck.measure` now grades with `core.textmatch` (exact = info, contradicting critical value = fail, missing words = warn) so it cannot contradict `text:rendered` | `test_textcheck.py::test_legacy_measure_agrees_with_the_canonical_exact_copy_rule` |
| A2 stale evidence | fixed | one predicate `evaluation.bound_clip_report`/`clip_report_plan` (schema, shot, media SHA, plan hash, evaluator version, reference bytes) decides what `default_evaluate` re-measures and what `final_cut._clip_items` quotes; changed source bytes are an integrity fault, never re-measured | `test_w2_evaluation.py::test_stale_clip_report_is_refreshed_and_quoted_by_the_same_rule[*]`, `test_changed_source_bytes_are_an_integrity_fault_not_remeasured` |
| A3 fresh vs replay | fixed | a final-cut remeasure round runs inside `providers.fresh_measurement(candidate:n)`: evaluator calls get a deterministic distinct logical id (restart replays it), OCR cache keyed on it; uploads keep content dedup | `test_fresh_measurement.py::test_remeasure_identity_*`, `test_ocr_cache_is_bypassed_only_inside_a_fresh_measurement` |
| A4 motion | fixed | unreliable tracks (`unmeasured`) no longer FAIL a planned camera move as static: NOT_VERIFIED + remeasure; thresholds unchanged for measured footage | `test_interval_source_clock.py::test_camera_move_is_not_failed_on_unreliable_tracks[*]` |
| B1/B2 cached assets | fixed | a cache hit rejected by the current evaluator enters the same bounded ladder (no initial generation spent); cache hits now get the same usable-interval (trim/handle) acceptance as fresh clips; on resume a rejected cached stage requires re-admission | `test_asset_recovery_contract.py::test_cached_asset_rejected_by_current_evaluation_enters_recovery` |
| B3–B5 | covered by BUG-02..04 (`efd25db`) | — | `test_asset_recovery_contract.py` |
| C1 grouped targets | fixed | compatible targets for one shot/stage are merged (`production.group_targets`) instead of `HapeBlocked`; different stages are never grouped | `test_hape_integration.py::test_c1_*` |
| C2 patience | fixed | a round whose blockers are a strict subset of the previous round's counts as progress at equal Q (`pipeline.blockers_resolved`); round/time/cost/request bounds unchanged | `test_fresh_measurement.py::test_blocker_resolution_is_progress_even_at_equal_score` |
| C4 feasibility | fixed (OCR) | `route_selection.require_deliverable_ocr` refuses a plan before media spend when its mandatory OCR samples exceed `SLON_MAX_OCR_FRAMES` | `test_fresh_measurement.py::test_plan_whose_mandatory_ocr_exceeds_the_cap_is_refused_before_spend` |
| C3 planner, C5 obstruction/trim layout | deferred | not reproduced on the supported path | — |
| B1 wrong-stage anchor, B2 corrupt-media re-fetch | deferred | not reproduced (corrupt cache is conditional PC-09/13) | — |

## Admission

NORTH PIER requote with the new fingerprint (scratch only; launch inputs untouched): `max_rounds=3` $80.48 /
6,605 requests, refused (> $79.96 / 6,000); `max_rounds=2` $61.16 / 4,955, admitted. Limits were not changed.

## Offline Louis Vuitton replay (evaluator 2.3.0)

`python -m creative.experiments.lv_recovery_replay` ->
`K:/unflat-production/louis-vuitton-recovery-replay/20261205T194918/replay-result.json`: candidate produced,
final cut `b129a2f85309974390ae18d9eeb1f65920957bda03c387a1d935aebe14809237` (identical to the 2.2.0 replay),
12 controlled provider requests within the quote; restart: 4 journal replays, 0 new requests, identical asset hashes
and final cut; original workspace hashed unchanged. Controlled inputs are labelled as in
`PRODUCTION_RELIABILITY_BUG01-04.md`; the replay proves mechanics, not creative quality or real VLM answers.
