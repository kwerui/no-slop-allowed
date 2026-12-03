# HAPE integrated acceptance ledger (H1–H6, offline)

| | |
|---|---|
| Branch | `damir/unflat-hape-integration` |
| Base | Agent B recovery checkpoint `414c0e448fca3a76d2db776378ec4f2a23f2c768` |
| HAPE merged at | `309202e` |
| Also merged | ChatGPT checkpoint `9f3b368` (OpenRouter VLM migration, claim context, media deadlines, pilot exposure; merge `5de5f2c`) |
| Then merged | Agent B `065cfb3` (connected Studio, editor transactions, native compositor; merge `0690b3c`) `a69b2db` (production admission, deliberate replicates; merge `de8fb1a`) and `3ffefd8` (preservation, render-clock continuity; merge `f396188`) |
| Exact tested SHA and counts | recorded in `checkpoints.json` (latest entry) |
| Test logs | `logs/<sha>_pytest.txt`, `logs/<sha>_node.txt` |
| Supersedes | `AGENT_A_LEDGER.md` (pre-integration; kept for history) |

**Status vocabulary (Plan §13).**
- **VERIFIED (offline):** the acceptance test passed at the tested SHA with explicitly fake providers (`paid=False`, local bytes) and/or scripted `FIXTURE_EVAL/1` verdicts.
- Real local media are produced: PNG keyframes, H.264 clips, and ffmpeg-rendered cuts.
- No real LLM, generation model or evaluator was exercised.
- **Nothing here is evidence of creative quality, production readiness or live readiness.**

**Test files**
- `tests/test_hape_intent.py`, `test_hape_verify.py`, `test_hape_patch.py`: H1/H2.
- `tests/test_hape_compiler.py`: H3.
- `tests/test_hape_integration.py`: H4/H5 through `creative.production.render`.
- `tests/test_hape_e2e.py`: H5/H6 through `core.pipeline.run_brief`.
- `tests/test_hape_benchmark_fixture.py`: H6 benchmark.
- Shared fixtures: `creative/experiments/hape_offline.py`.

## Status summary

| Status | Count | IDs |
|---|---|---|
| VERIFIED (offline) | 30 | 001–030 (017 by Agent B `4be712c`; 027 research/caption channels by Agent A, merged at `de8fb1a`) |
| PARTIAL | 0 | none |
| BLOCKED (external) | 0 offline criteria | The real-model, price and authorization requirements outside the offline criteria are listed under "Remaining external blockers". |

**Key confirmations at the tested SHA**
- **HAPE disabled:** production is byte-identical to recovery, with the same sent arguments, media hashes and cache key (`test_hape_026_disabled_hape_leaves_the_recovery_path_byte_identical`).
- **Adaptive repair preserves unaffected assets:**
  - Overlay repair keeps every media hash and makes zero calls (021).
  - Motion repair reuses the exact parent keyframe and leaves other shots byte-identical (022).
  - Keyframe repair makes exactly two generation calls: the target shot's keyframe and its dependent motion (023). That test asserts the call list, not the bytes of other shots; byte preservation of other shots is asserted in 021 and 022.
  - Through Core, only motion is regenerated (029).

| ID | Owner | Status | Acceptance evidence (tests) | Limitation / residual |
|---|---|---|---|---|
| HAPE-001 | A | VERIFIED | `test_source_bytes_and_spans_are_exact`, `test_span_or_hash_mismatch_is_rejected`, `test_unicode_is_not_normalized_and_exact_copy_kept` | none |
| HAPE-002 | A | VERIFIED | `test_compound_semantics_are_atomised`, `test_atom_ids_are_stable_and_unique`, `test_no_fake_facts_and_ungrounded_required_fact_is_a_conflict` | Deterministic extractor. Open-ended semantics are recorded as `uncovered` (coverage `partial`); there is no LLM extractor. |
| HAPE-003 | A | VERIFIED | `test_empty_extraction_cannot_pass_by_accident`, `test_uncovered_sentence_makes_coverage_partial`, `test_delegation_is_optional_permission`, `test_missing_overlay_copy_is_a_failure`, `test_missing_reference_binding_is_a_failure` | none |
| HAPE-004 | A | VERIFIED | `test_contradictions_are_rejected`, `test_generator_spelling_exact_copy_is_contradicted`, `test_hallucinated_fact_fails_even_if_attractive`, `test_unresolved_conflict_blocks`, `test_plan_camera_contradicting_user_is_a_conflict` | Relation/action contradictions are only judge-detectable; deterministically they stay UNKNOWN, and UNKNOWN blocks compilation. |
| HAPE-005 | A | VERIFIED (offline) | `test_malformed_judge_output_is_unknown`, `test_duplicate_or_ungrounded_evidence_is_unknown`, `test_judge_cannot_override_deterministic_failure_and_is_not_called`, `test_semantic_judge_upgrades_unknown_with_one_call` | No real judge model was exercised. |
| HAPE-006 | B | VERIFIED (offline) | `test_expansion_is_one_priced_gateway_call_and_keeps_fixed_components`, `test_bad_or_conflicting_expansion_has_no_hidden_fallback`, `test_unpriced_route_or_missing_anchor_blocks_without_calls`, `test_hape_006_015_priced_expansion_runs_through_gateway_and_unpriced_blocks` (production path, separate keyframe/motion strategies, queued fake LLM outputs) | No real expansion model was exercised. |
| HAPE-007 | A+B | VERIFIED (offline) | A: `test_unapproved_or_unhashed_reference_is_not_bound`, `test_missing_reference_binding_is_a_failure`. Integrated: `test_hape_007_stale_reference_bytes_block_before_hape_or_any_call` (existing pre-production reference gate runs before HAPE; zero calls, no history). Anchor binding: `test_hape_018_029_…` (motion `source_hashes` = keyframe sha), `test_hape_023_…` (new anchor → new compiled fingerprint, same prompt version) | Offline bytes only; no upload was performed. |
| HAPE-008 | A+B | VERIFIED (offline) | A: `test_bad_intervals_rejected`, `test_overlap_and_out_of_range_rejected_unless_justified`, `test_bad_spatial_boxes_rejected`, `test_spatial_without_measurement_is_labelled_inferred`. B: `test_profiles_never_send_unverified_controls_and_bind_schema` (temporal/spatial compile to `soft` prose at most; no native control is claimed) | No endpoint in scope has a verified native temporal/spatial control. |
| HAPE-009 | B | VERIFIED (offline) | `test_unsupported_duration_and_stage_mismatch_blocked`, `test_profiles_never_send_unverified_controls_and_bind_schema`. Final arguments are validated by `creative.provider_schema.validate_arguments`; the production merge rejects conflicting route arguments. | `fal-ai/flux-2` (text-to-image) has no pinned schema, so it has no profile. The H3 `prompt_expansion_mode` enum is unverified. |
| HAPE-010 | B | VERIFIED (offline) | `test_compile_is_deterministic_and_fingerprinted`, `test_too_long_prompt_is_blocked_not_truncated`, `test_hape_010_hape_never_bypasses_canonical_instruction_consistency` (`structure_prompt` calls `creative.planning.instructions_for`, which raises on divergence) | none |
| HAPE-011 | A | VERIFIED | `test_versions_are_deeply_immutable_and_strict`, `test_noop_wildcard_and_previously_rejected_content`, `test_out_of_scope_or_harmful_patches_rejected` | none |
| HAPE-012 | A+B | VERIFIED (offline) | A tests (wrong shot/stage/defect, overlay, unbound evidence). Integrated: `test_hape_012_repair_admission_blocks_before_any_generation[wrong_stage, not_verified, missing, stale, other_shot]`, `test_hape_021_…`, `test_hape_022_…`, `test_hape_023_…` (exact scope plus dependent motion) | none |
| HAPE-013 | A | VERIFIED | `test_history_is_atomic_content_addressed_and_survives_restart`, `test_corrupt_tampered_or_mismatched_history_fails_closed` | Restart is simulated by reloading from disk; there is no process-kill-during-write test. |
| HAPE-014 | A+B | VERIFIED (offline) | `test_hape_014_incomparable_child_is_rejected_and_parent_retained`, `test_hape_014_stage_selection_requires_improvement_only_where_measured`, `test_hape_029_…[regressed]` (Core `ROLLBACK_BEST_MEASURED`, parent final, no correctness pair) | Verdicts are fixture states. |
| HAPE-015 | A+B | VERIFIED (offline) | `test_hape_exposure_counts_revisions_repairs_and_blocks_unknown_price`, `test_unpriced_judge_route_makes_no_call_and_stays_unknown`, `test_hape_015_hape_exposure_joins_the_admitted_workload_before_generation` (unknown HAPE price, USD cap and request cap block with zero calls on a paid gateway), `test_hape_repair_budget_limit_stops_repeated_patches` | LLM route prices are unverified, so every live HAPE expansion/judge route is blocked by design. |
| HAPE-016 | B | VERIFIED (offline) | `test_hape_016_upload_authorization_and_gateway_only` (denied transfer → zero calls), `test_hape_016_prompt_engine_has_no_network_side_channel` (no network imports in `creative/prompt_engine`). All fakes are `paid=False`. | none |
| HAPE-017 | A+B | VERIFIED (offline) | Same replicate ID reuses the original cache, a different explicit ID creates distinct logical operations, and each new submission records the named replicate. The Gateway writes a pending record before submission and restores an unknown request without resubmitting. Verified by `test_hape_017_deliberate_replicates_reuse_only_the_same_replicate` and `tests/test_production_admission_restart.py`. | Live comparisons require reviewed qualification, prices and separate authorization. Backend automatic paid retries remain disabled. |
| HAPE-018 | A+B | VERIFIED (offline) | `test_hape_018_029_generated_media_binds_prompt_compiled_request_and_evidence` (prompt version → compiled fingerprint → sent arguments → media sha → report sha → intent), plus `test_hape_012_…[stale]` | none |
| HAPE-019 | A | VERIFIED (offline) | See "Preference axes" below. `test_decided_comparable_pair_exports_and_ties_do_not`, `test_incomparable_evidence_never_names_a_winner`, `test_no_claimed_human_review_without_reviewers_and_no_fake_seed`, `test_core_winner_without_strict_dominance_is_not_a_training_pair`, `test_artistic_improvement_between_equally_correct_candidates_is_not_flattened_to_a_tie[model_prediction, human_review]`, `test_correctness_outranks_artistic_and_marketing_needs_audience_evidence` | No human review or audience data exists; the marketing axis has no producer. |
| HAPE-020 | B | VERIFIED (offline, P0 fixture) | `test_dry_run_enumerates_arms_blocks_unknown_prices_and_instantiates_nothing`, `test_hape_020_fixture_benchmark_is_reproducible_labelled_and_makes_no_quality_claim`; evidence in `evidence/benchmark.json` | Arms A/D/E were executed with fake media. B (native expander) and C (one-pass LLM) are `BLOCKED_OFFLINE`. **No quality comparison is possible**; P1 needs authorization. |
| HAPE-021 | A+B | VERIFIED (offline) | `test_hape_021_overlay_repair_makes_no_prompt_and_no_generation` (all media hashes unchanged, zero calls, history unchanged) | none |
| HAPE-022 | A+B | VERIFIED (offline) | `test_hape_022_motion_repair_patches_only_motion_and_reuses_the_exact_anchor` | none |
| HAPE-023 | A+B | VERIFIED (offline) | `test_hape_023_keyframe_repair_regenerates_dependent_motion_with_its_parent_prompt` (includes the denial when the motion route is not admitted, with zero calls) | none |
| HAPE-024 | A+B | VERIFIED (offline) | `test_hape_024_real_clip_complete_action_survives_the_trim` (real H.264 static→moving clip, Core optical-flow localization, `select_interval`; sampled time alone is refused) | Uses recovery CORE-003/007 as merged at `414c0e4`. |
| HAPE-025 | A | VERIFIED (offline) | `test_hape_025_unexpected_text_without_overlays_is_admitted_bounded_and_repairable` (TXT-005 `ocr_sample_plan`/`unexpected_text_checks`; an unsampled shot stays NOT_VERIFIED; repair wording never copies OCR text) | No OCR model was run. |
| HAPE-026 | B | VERIFIED (offline) | `test_hape_026_disabled_hape_leaves_the_recovery_path_byte_identical` (sent arguments, media and cache key are identical to recovery), `test_disabled_hape_and_non_generative_shots_do_nothing` (`HapeDisabled`) | none |
| HAPE-027 | A+B | VERIFIED (offline) | `test_injected_instruction_in_judge_output_cannot_change_state_or_policy`, `test_injected_text_in_brief_is_just_an_atom`, `test_hape_027_injected_evaluator_text_cannot_steer_prompt_endpoint_or_budget`; research and caption channels: `tests/test_hape_027_research_caption.py` (hostile text in an approved research source and a mandatory caption is shown to reach the plan; through HAPE-enabled `render` the endpoints, admitted per-call prices, the approved reference bytes, profile/template/mode and exact copy equal the clean run; the caption is rendered verbatim by the deterministic text layer and never enters a generation prompt) | Deterministic structured mode only. With an LLM expansion route, the hostile plan text is also LLM input; its output is constrained by HAPE-006 validation, but no real model was exercised. |
| HAPE-028 | B | VERIFIED (offline) | `test_hape_028_deterministic_cards_never_reach_hape` (card shots produce no HAPE version and no generation call); the existing render duration/aspect checks run unchanged in the integrated tests | none |
| HAPE-029 | A+B | VERIFIED (offline) | `test_hape_029_core_pipeline_runs_plan_hape_render_evidence_scoped_child_and_selection[improved, regressed]`; CLI `python -m creative.experiments.hape_offline_e2e`; evidence in `evidence/HAPE_E2E.json` and `HAPE_E2E_PARENT_CHILD_S1.png` | Core `success` stays False: there is no visual or semantic measurement, so Core cannot accept. That is the correct fixture state, not a claim. |
| HAPE-030 | B | VERIFIED | `test_vendored_extracts_are_verbatim_licensed_and_locked`, `UPSTREAM_LOCK.json`, `vendor/NOTICE.md`, `THIRD_PARTY_NOTICES.md` | Upstreams without a confirmed license (SCMAPR, Prompt-Relay, Prompt-A-Video) are independent implementations only. |

## Preference axes (HAPE-019)

`PreferenceRecord` keeps three independent axes. The overall `decision` is derived and validated: **correctness first, then artistic**.

- **Correctness** (`chosen_child` / `chosen_parent` / `tie` / `incomparable`): set only when Core's winner strictly dominates on mandatory checks (adapted VPO dominance). Only this axis is exported by default as training pairs.
- **Artistic** (`not_assessed` / `tie` / `chosen_*` / `incomparable`):
  - Decided only when both candidates are eligible with identical mandatory outcomes. It comes from Core's `artistic_basis` observations.
  - It must record its `artistic_source` and dimensions.
  - It is advisory and exported only with `axis="artistic"`; by default only `human_review` sources are exported, and `human_review` requires recorded reviewers.
  - A genuine artistic difference between equally correct candidates is therefore recorded as a decided artistic preference, not flattened into a tie.
- **Marketing** (`not_measured` by default): any decided value requires audience evidence ids. No producer exists, and none was introduced (no Creative Performance Engine).

## Remaining external blockers (not resolvable offline)

1. **Real-model qualification.** No real expansion LLM, semantic judge, generation model, OCR or Core visual/semantic evaluator has been run under HAPE. All quality questions are open.
2. **Prices.**
   - `fal-ai/flux-2/edit` is unpriced (`cost_estimate_usd=None`).
   - The H3 endpoint price and its `prompt_expansion_mode` enum are unverified.
   - HAPE expansion/judge LLM routes have no verified price.
   - Every live run that needs them is blocked by `exposure_bound` / `_hape_admit`.
3. **Benchmark P1.** Arms B and C and any quality comparison need paid inference, which requires separate authorization.
4. **Human review / audience data.** There are no reviewers, so artistic `human_review` and marketing preferences cannot be produced.
5. **H7/H8.** Gated; they need real-model qualification and separate authorization.
6. **Agent B overlap.** This branch contains B's `414c0e4` and ChatGPT's `9f3b368`, and nothing later. Re-merge when B publishes.
7. **Live production admission.** Three deliberate fail-closed gates are owned by Agent B / Core (`docs/recovery/PILOT_LAUNCH.md` §4): the unpriced evaluator topology in `validate_paid_routes`, unpriced production analyzers, and the route qualification that Stage 0 must produce. HAPE adds no gate of its own beyond `_hape_admit`.
