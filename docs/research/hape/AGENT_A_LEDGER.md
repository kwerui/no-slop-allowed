# HAPE acceptance ledger: Agent A (H1/H2)

**Status vocabulary:** as in Plan §13. **VERIFIED** means the acceptance test passed at the recorded immutable SHA.

- **Joint (A+B) IDs** stay **PARTIAL** until integrated evidence exists. B's compiler, expansion and production paths are not on this branch.
- **Tests:**
  - `tests/test_hape_intent.py`
  - `tests/test_hape_verify.py`
  - `tests/test_hape_patch.py`
- **Implementation SHA / tested SHA:** see `checkpoints.json`.

| ID | Owner | Status | Evidence | Limitation |
|---|---|---|---|---|
| HAPE-001 | A | VERIFIED | Tests: `test_source_bytes_and_spans_are_exact`, `test_span_or_hash_mismatch_is_rejected`, `test_unicode_is_not_normalized_and_exact_copy_kept` | none |
| HAPE-002 | A | VERIFIED | Tests: `test_compound_semantics_are_atomised` (count, relation, order, negation, money, URL), `test_atom_ids_are_stable_and_unique`, `test_no_fake_facts_and_ungrounded_required_fact_is_a_conflict` | The extractor is a deterministic baseline. Open-ended semantics (e.g. mood) are recorded as `uncovered`, which makes coverage `partial`; an LLM extractor is not implemented. |
| HAPE-003 | A | VERIFIED | Tests: `test_empty_extraction_cannot_pass_by_accident`, `test_uncovered_sentence_makes_coverage_partial`, `test_delegation_is_optional_permission`, `test_missing_overlay_copy_is_a_failure`, `test_missing_reference_binding_is_a_failure` | none |
| HAPE-004 | A | VERIFIED | Tests: `test_contradictions_are_rejected` (camera, quantity, colour), `test_generator_spelling_exact_copy_is_contradicted`, `test_hallucinated_fact_fails_even_if_attractive`, `test_unresolved_conflict_blocks`, `test_plan_camera_contradicting_user_is_a_conflict` | Contradictions in relations and actions are detected only by the semantic judge; deterministically they stay UNKNOWN. |
| HAPE-005 | A | VERIFIED | Tests: `test_malformed_judge_output_is_unknown`, `test_duplicate_or_ungrounded_evidence_is_unknown`, `test_judge_cannot_override_deterministic_failure_and_is_not_called`, `test_semantic_judge_upgrades_unknown_with_one_call` (fake transport) | No real judge model was exercised. |
| HAPE-007 | A+B | PARTIAL | A part: `test_unapproved_or_unhashed_reference_is_not_bound`, `test_missing_reference_binding_is_a_failure` | The B part is missing: actual anchor bytes in production and stale-ref checks at `_generate`. |
| HAPE-008 | A+B | PARTIAL | A part: `test_bad_intervals_rejected`, `test_overlap_and_out_of_range_rejected_unless_justified`, `test_bad_spatial_boxes_rejected`, `test_spatial_without_measurement_is_labelled_inferred` | The B part is missing: a compiler profile granting native/soft modes. |
| HAPE-011 | A | VERIFIED | Tests: `test_versions_are_deeply_immutable_and_strict`, `test_noop_wildcard_and_previously_rejected_content`, `test_out_of_scope_or_harmful_patches_rejected` (locked component) | none |
| HAPE-012 | A+B | PARTIAL | A part: `test_wrong_shot_stage_defect_evidence_or_parameters_rejected`, `test_overlay_stage_patch_never_generates_prompt`, `test_evidence_without_media_binding_rejected` | The B part is missing: production execution and dependency graph. |
| HAPE-013 | A | VERIFIED | Tests: `test_history_is_atomic_content_addressed_and_survives_restart`, `test_corrupt_tampered_or_mismatched_history_fails_closed` | The "restart" is simulated by reloading from disk; there is no process-kill test during a write. |
| HAPE-015 | A+B | PARTIAL | A part: `test_unpriced_judge_route_makes_no_call_and_stays_unknown`, `test_hape_disabled_by_default_and_limits_validated`, `test_hape_exposure_counts_revisions_repairs_and_blocks_unknown_price` | Not yet wired into the production reservation (B / integration). |
| HAPE-019 | A | VERIFIED | Tests: `test_decided_comparable_pair_exports_and_ties_do_not`, `test_incomparable_evidence_never_names_a_winner`, `test_no_claimed_human_review_without_reviewers_and_no_fake_seed`, `test_core_winner_without_strict_dominance_is_not_a_training_pair` (adapted VPO strict dominance) | none |
| HAPE-027 | A+B | PARTIAL | A part: `test_injected_instruction_in_judge_output_cannot_change_state_or_policy`, `test_injected_text_in_brief_is_just_an_atom` | The B part is missing: research and caption inputs to expansion. |

The other IDs (HAPE-006, 009, 010, 014, 016–018, 020–026, 028–030) are owned by B or depend on integration. Their status is **OPEN** on this branch unless H3–H6 work records them below.

## H3–H6 offline components (implemented by A on this isolated branch under the scope extension)

The B-owned modules are `profiles.py`, `compiler.py`, `templates.py`, `expand.py` and `creative/experiments/prompt_benchmark.py`. Their tests are in `tests/test_hape_compiler.py`.

None of this is integrated into `creative/production.py`, which is still under B's recovery work. Every joint ID therefore stays PARTIAL.

| ID | Owner | Status | Evidence | Remaining dependency |
|---|---|---|---|---|
| HAPE-006 | B | VERIFIED (offline) | Tests: `test_expansion_is_one_priced_gateway_call_and_keeps_fixed_components`, `test_bad_or_conflicting_expansion_has_no_hidden_fallback`, `test_unpriced_route_or_missing_anchor_blocks_without_calls`, `test_adapted_templates_exclude_intent_overriding_upstream_rules`, `test_expansion_word_limits_from_upstream_are_enforced` | Instructions are derived from the vendored Wan/LTX text (template `hape-expand/2`). A real expansion model has not been exercised. |
| HAPE-009 | B | VERIFIED (offline) | Tests: `test_unsupported_duration_and_stage_mismatch_blocked`, `test_profiles_never_send_unverified_controls_and_bind_schema`; final argument shape is checked by `creative.provider_schema.validate_arguments` | `fal-ai/flux-2` (text-to-image) has no pinned schema, so it has no profile. The H3 `prompt_expansion_mode` enum is unverified. |
| HAPE-010 | B | PARTIAL | Tests: `test_compile_is_deterministic_and_fingerprinted`, `test_too_long_prompt_is_blocked_not_truncated`, `test_compile_refuses_unverified_or_unbound_versions` | The `instructions_for` consistency check needs B's planning integration. |
| HAPE-016 | B | PARTIAL | All calls go through `gateway.call` with an explicit price and `logical_id`; the fake gateways set `paid=False` | Bypass and upload enforcement need production integration. |
| HAPE-020 | B | VERIFIED (P0 dry run) | Test: `test_dry_run_enumerates_arms_blocks_unknown_prices_and_instantiates_nothing` | No benchmark has been executed; quality evidence is NONE. |
| HAPE-026 | B | PARTIAL | Test: `test_disabled_hape_and_non_generative_shots_do_nothing` (raises `HapeDisabled`) | The "existing path unchanged" check needs the production switch. |
| HAPE-028 | B | PARTIAL | `structure_prompt` refuses non-generative modalities | Production render checks have not been run. |
| HAPE-029 | A+B | PARTIAL | Test: `test_offline_chain_from_plan_to_patched_compiled_child` (plan → verify → compile → history → scoped patch → recompile) | Still needs render, Core evaluation and child lineage in production. |
| HAPE-030 | B | VERIFIED | Test: `test_vendored_extracts_are_verbatim_licensed_and_locked`; `UPSTREAM_LOCK.json`; `vendor/NOTICE.md`; `THIRD_PARTY_NOTICES.md` | Wan2.2, LTX-Video and VPO files were fetched at pinned SHAs and their Apache-2.0 licenses verified. The Wan and LTX prompt constants are vendored verbatim; VPO strict dominance is adapted. SCMAPR, Prompt-Relay and Prompt-A-Video have no confirmed license, so their ideas stay independently implemented. |
| HAPE-014, 017, 018, 021–025 | A+B | OPEN | | Need B's production integration (`_generate`, stage cache, provenance) and recovery CORE-003/007 (HAPE-024) and TXT-005 (HAPE-025). |
