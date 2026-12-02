# Section 7 audit (Agent A): 16 top-level test files and 14 technical files

Master Recovery Plan, Section 7. **Read-only audit.** Historical records were validated, not rewritten.
Every finding is either fixed with a reproduction and a test, or recorded as a limitation with an owner.
The data validation is the read-only script whose output is quoted below. It checks each file against
the current schemas (`core.schemas`, `SCHEMA_VERSION = "0.1"`, `CONTRACT_VERSION = "2.1"`) and against
git history.

## A. The 16 top-level test files

| File | Required focus | Evidence (tests; ledger IDs) | Result |
|---|---|---|---|
| `tests/conftest.py` | environment, imports, fake-provider defaults; no paid calls | Pops `FAL_KEY`; points `GX10_URL` at a closed port; live OCR needs `SLON_LIVE_FAL=1` plus a key. **Gap found:** a developer shell's `SLON_*` settings (deadline epoch, paid/upload authorization, caps) leaked into tests. With 4 such variables set, 12 tests in `tests/` and the backend core-adapter tests failed. | **Fixed (A-NEW-010)**: `tests/conftest.py` and `backend/tests/conftest.py` clear every `SLON_*` variable except the `SLON_LIVE_FAL` opt-in. Under the same polluted shell: `tests/` 109/109, backend 59 passed + 3 skipped, `rendering/tests` (B, unchanged) 73/73. |
| `tests/test_artistic_and_analyzers.py` | missing/nonfinite scores, exact evidence, audio limitation, actual request counts | `heuristic_observations_measure_but_never_score`, `model_artistic_predictions_cannot_rescue_failed_candidates`, `unauthorized_analyzers_make_checks_not_verified`, `no_analyzers_outside_a_run_and_no_direct_fal`, `repeated_blind_submissions_do_not_inflate_reviewers` (CORE-006), `audio_cohesion_is_measured_never_scored_from_stills` (CORE-005), `artistic_order_needs_same_source_and_dimensions` (CORE-004). Nonfinite scores are covered in `test_w2_evaluation.py` (CORE-027..029). | Covered |
| `tests/test_contracts.py` | strict required fields, version compatibility, deep immutability, identity hashes | Legacy plans and candidates from the committed traces validate and are marked legacy. Closed state vocabularies; `repair_target_requires_explicit_scope`. Deep immutability: `test_w1_contracts.py::test_frozen_models_are_immutable_all_the_way_down` (CORE-031). Identity hashes: `test_w2_evaluation.py` (CORE-013), `test_evaluation_contract.py::keyframe_identity_uses_approved_reference_hash`. | Covered for backward compatibility. **Limitation (A-NEW-011):** a payload declaring a *newer* incompatible `schema_version`/`contract_version` is not detected. Per SHARED_CONTRACTS ("extra fields allowed, additive changes only, incompatible changes need A/B coordination"), adding a rejection rule is itself a contract change, so it is not done unilaterally. |
| `tests/test_core.py` | acceptance, parentless initial compliance, remeasurement, rollback, diagnostic output | `accept_when_everything_good`, `high_q_without_mandatory_evaluation_is_not_accepted` (CORE-022), `rollback_to_best_when_revisions_get_worse`, `crashed_evaluator_never_wins_rollback`, `checkpoint_written_after_each_round`. Remeasurement: `test_quality_gates.py::failed_evaluator_triggers_one_remeasure_without_rendering`, `missing_evidence_routes_to_remeasure_not_generation`. | Covered |
| `tests/test_creative_planning.py` | concept diversity, facts/provenance, plan readiness, actual route compatibility | 37 tests (B-owned code): duplicates/generic concepts rejected, exact fact spans, reference hash/permission, `published_contracts_are_populated`, the legacy-brief compatibility test. | Covered (owner B) |
| `tests/test_creative_production.py` | `FakeTransport paid=False` for offline mocks only; reproduce the 16 failures; full production path | Every `paid = False` in the test tree belongs to a transport that never reaches a provider: `test_creative_production.py:23`, `test_execution.py:433`, `test_vision.py:377`, `test_w1_contracts.py:423`, `test_w8_semantic.py:44`. Paid paths use `paid=True` with an explicit `SpendingPolicy`. The 16 historical failures were reproduced at `3552ecf` and are NOT_REPRODUCED at `ac69a8f` (W0). | Covered (owner B) |
| `tests/test_evaluation_contract.py` | completeness, wrong hash, wrong plan, applicability, temporal evidence, comparator | 28 tests: `unverified_needs_reason`, `hash_mismatched...`, `undeclared_intent_blocks_certification`, `intentional_photography_is_not_a_failed_animation`, action ranges (CORE-003/007/009), identity coverage (CORE-008). Comparator: `test_artistic_and_analyzers.py` (CORE-004). | Covered |
| `tests/test_execution.py` | admission, timeout, cancellation, retries, uncertain remote status, trace | 28 tests (EXE-001..013, CORE-019). **Gap found:** the virtual clock read `time.monotonic()`, which on CPython 3.11 / Windows is `GetTickCount64` with 15.625 ms resolution. That is ±15.6 virtual s per reading at ×1000, which produced identical 328.0 failures on `91f54db` and `e52d5dc`. | **Fixed (A-NEW-009)**: the clock reads `perf_counter`; no bound changed. Residual **limitation**: with an exact clock, 8–70 ms of real scheduling jitter (fsync ruled out by measurement) can still exceed the 25 ms real slack on a loaded host. |
| `tests/test_execution_r2.py` | financial caps, authorization, stage budgets, stale/unknown request reconciliation | `unknown_logical_request_is_never_resubmitted`, `unknown_request_is_reconciled_when_status_reports_completion`, `concurrent_admission_cannot_overspend`, `paid_calls_need_explicit_authorization`, `uploads_need_authorization`, `cli_refuses_unbounded_paid_spending`, `modules_receive_a_child_deadline`. | Covered |
| `tests/test_production_rendering.py` | exact aspect/duration, intentional still vs missing motion, audio/technical QC | 4 tests here (B-owned code), plus 73 in `rendering/tests`. Intentional still: `test_evaluation_contract.py::intentional_photography_is_not_a_failed_animation`. Audio: `test_w2_evaluation.py` (CORE-012 silence rule). | Covered (owner B) |
| `tests/test_quality_gates.py` | no false acceptance from missing/fabricated evidence; critical text/identity/action | `audit_cases_never_certify`, `artistic_or_q_score_cannot_compensate_a_factual_failure`, `stub_run_is_evaluated_and_never_certified`, `identity_failure_is_localised_to_its_shot`. | Covered |
| `tests/test_semantic_core_integration.py` | initial vs revision, text vs mask routing, child metadata | 11 tests: `measure_refuses_prompt_overlap...`, `measure_distinguishes_missing_mask_from_verified_loss`, `apply_returns_new_candidate_without_changing_source`, `apply_preserves_audio_duration_frame_count_and_protected_product`. | Covered |
| `tests/test_semantic_editing.py` | source-bound masks, edit/protect regions, preservation and audio/frames | 16 tests, plus `test_w8_semantic.py` (SEM-010/014/017–026, including audio remux SEM-025 and the unopened encoder SEM-024). | Covered |
| `tests/test_semantic_repair.py` | exact scope, no broad fallback, immutable lineage and rollback | 5 tests: `repair_rejects_a_protected_object_without_a_matching_locked_layer`, `repair_rejects_empty_serialized_masks_without_creating_a_child`. Scope and no broad fallback: `test_execution.py::failed_repair_is_bounded_and_retains_parent_without_broad_rerender` (CORE-019), `test_core.py::drifted_element_is_regenerated_not_locked_by_semantic_repair`. | Covered |
| `tests/test_textcheck.py` | ordered facts, Unicode currencies/percent, batching, partial failure, unknown | Only 3 tests here. The focus is covered by TXT-001..006 in `test_w2_evaluation.py::test_critical_text_matching`, which covers word order, $/£/₹/₽, ambiguous ¥ never assumed, % in Latin and Cyrillic, and accent folding. Also `ocr_frames_are_shared_and_partial_on_failure`, `partial_ocr_uses_successful_reads_and_marks_the_rest_unverified`, and `test_w2b_inventory.py` (TXT-005). | Covered (in other files) |
| `tests/test_vision.py` | missing confidence, temporal sampling, scoped transforms, no-op repair, output safety | 14 tests here. Plus `test_w4_vision.py` (scope VIS-002, lineage VIS-001/006, output safety VIS-021, duration VIS-020), `test_w2_evaluation.py` (missing confidence VIS-003/004), `test_w8_vision.py` (adaptive sampling VIS-016, per-shot intent VIS-010). No-op: `test_w1_contracts.py::derive_child_flags_no_op_and_refuses_aliasing`. | Covered |

## B. The 14 technical files

Every file is byte-identical to its first commit unless noted. None was modified by this audit.

| File | Validation against current schemas | Provenance | Result |
|---|---|---|---|
| `fixtures/candidate.json` | `Candidate`: valid. `schema_version 0.1`. | `ee8d7a3` (2026-11-28), unchanged | OK |
| `fixtures/decision.json` | `Decision`: valid. `0.1`. | `ee8d7a3`, unchanged | OK |
| `fixtures/plan.json` | `Plan`: valid, `is_legacy = True` (no declared intent, so never "verified") | `ee8d7a3`, unchanged | OK |
| `fixtures/semantic_report.json` | `SemanticReport`: valid. `0.1`. | `ee8d7a3`, unchanged | OK |
| `fixtures/visual_report.json` | `VisualReport`: valid. `0.1`. | `ee8d7a3`, unchanged | OK |
| `traces.example.json` | Shape reference: top keys `brief, output_video, started_at, finished_at, steps`; step keys `id, name, model, inputs, prompt, tool_calls, outputs, duration_ms` | `b1a9d31` (initial commit), unchanged | OK |
| `outputs/drake-1/traces.json` | All example keys present. 1 step (`creative`). No plan/candidate to validate. | `7c54bed`, unchanged. `source_kind`: renderer output, run aborted after render. `final.verdict = null`. | Historical. **Not core evidence**: "run aborted before measurement" |
| `outputs/louis-vuitton-1/traces.json` | Plan 1/1 valid (legacy), candidate 1/1 valid. 38 tool calls, 36 priced, $0.071. | `7c54bed`, unchanged. Core checkpoint, `final.verdict = reject` ("best available (not accepted)"), Q 0.650. | Historical. The cost is a **lower bound** (2 unpriced calls). |
| `outputs/louis-vuitton-2/traces.json` | As drake-1 | `7c54bed`, unchanged. Renderer-only abort. | Historical, not core evidence |
| `outputs/louis-vuitton-3/traces.json` | Plan 1/1, candidate 1/1 valid. 31/31 priced, $0.062. | `7c54bed`, unchanged. `reject`, Q 0.661. | Historical |
| `outputs/no-slop-allowed-1/traces.json` | As drake-1 | `7c54bed`, unchanged. Renderer-only abort. | Historical, not core evidence |
| `outputs/no-slop-allowed-2/traces.json` | Plan 1/1, candidate 1/1 valid. 45 tool calls, 40 priced, $0.071. | Replaced once on 2026-11-28 (`2a8a6e2`, before the audit baseline: the full-loop cut replaced the renderer-only backup). `reject`, Q 0.698. | Historical. Cost is a lower bound (5 unpriced). Preserved as is. |
| `outputs/semantic-demo/metrics.json` | `mode: deterministic-local`. Referenced media and masks exist. Protected pixels 6720, changed 0, before and after encoding. | `b476ed2`, unchanged | **Synthetic unit evidence only** (SEM-026). The historical file does not carry `evidence_class`. The demo now writes it for new runs; this file is not rewritten. |
| `pyproject.toml` | Dependencies `pydantic>=2.6, fal-client>=1.0, numpy>=2, opencv-python>=4.10, imageio-ffmpeg>=0.6, scipy>=1.11, pillow>=10`. All resolve in `backend/requirements-lock.txt` (2.14.4, 1.0.3, 2.4.6, 5.1.0.95, 0.8.2, 1.17.1, 13.0.0). | last change `89646e5` (merge of B2) | OK. `backend/requirements-test.txt` aligned with it (A-NEW-008, BE-045). |

All six historical traces predate `contract_version`, so they are **legacy 1.x traces**. None is an
accepted run, and none may be cited as acceptance evidence. `SUBMISSION.md` (historical submission
narrative) cites Q 0.65/0.66/0.70, below its own 0.72 threshold, consistent with the traces. Its
"Q >= 0.72: accepted" rule has since been superseded by mandatory evaluation (CORE-022). The document is
kept as written history.

## C. Packaging and dependency reproducibility (BE-045)

- `backend/requirements-lock.txt` is the exact verification environment: CPython 3.11.15, FFmpeg 9.1,
  Node 24.18.0.
- **Clean install, no network:** a new venv was created with `uv venv --offline --python 3.11` and
  `uv pip install --offline -r backend/requirements-lock.txt`, from the local uv cache only (nothing
  downloaded).
- The full suite at `e52d5dc` was then run with that interpreter in a clean detached worktree:
  **621 passed, 1 failed, 5 skipped**. The single failure was the A-NEW-009 clock quantization, since
  fixed. Node `client.test.mjs`: 2/2.
- `requirements-test.txt` previously said `opencv-python-headless<5`, which contradicts every verified
  run. It now admits `opencv-python>=4.10,<6` (A-NEW-008 resolved).
