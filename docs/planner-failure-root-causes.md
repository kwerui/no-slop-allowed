# Planner and concept-generation failures: root causes and fixes (2026-12-04)

Base: combined checkpoint = `1d6f432` (planner contract) merged with Codex `5384b72` (paid-response
persistence, restart, envelope checks). No paid inference was run for this work.

## Confirmed root causes (reproduced on the real answer, fal `01a23e16`, claude-sonnet-5.5)

1. **Technical fields were left to the model.** The validator binds `art_direction.identity`, every
   `shot.subject_identity`, `capability_id`, `permitted_fallback` and quantity sentences by exact value. The
   model wrote prose there. Both real concepts failed on exactly
   `ART_IDENTITY, SHOT_IDENTITY, CAPABILITY, FALLBACK, UNSUPPORTED_FACT, OVERLAY_FACT`.
   The offline rehearsal passed only because its substitute concept was hand-written with those exact values.
2. **All-or-nothing handling.** A rejected answer, or any exception while resolving, selecting or compiling,
   discarded every concept and produced the diagnostic fallback, which production refuses.
3. **Repair meant regeneration.** The only remedy, added in `1d6f432`, re-requested the whole answer:
   about 100 s and a full cost envelope, with no guarantee the creative content survived.
4. **Planning time was not budgeted.** Inside the 240 s planning cap, a 95-106 s answer could be followed by a
   critique able to run into the pipeline's `wait_for` cancellation, which would lose an already-valid concept.
   Selection and validation were also repeated: `plan()` selected the concept, then `plan_sync` re-parsed and
   re-selected it, and `to_plan` validated it again.

## Changes (`agent/planner.py` only, plus tests and this note)

- **`resolve_concept`**: deterministic, logged resolution of fields that have exactly one valid value. It
  covers:
  - the canonical identity keys, only when the concept advertises the brief's entity and the scene carries
    its own `brand_link` and supplied `fact_ids`;
  - `capability_id`, by fitting verified capabilities, plus exact vocabulary spelling;
  - `still` camera → `hold`, and consistency between fallback and motion;
  - the fact binding of literal copy, and replacing a partial quantity span with the unique whole source
    sentence;
  - dropping optional rendering controls the renderer cannot realise.

  Anything ambiguous is left to the **unchanged** validator. A concept advertising a different entity is
  never relabelled, and missing evidence is never invented. Every change is recorded as
  `{path, rule, before, after}`.
- **`resolve_safely`**: a malformed proposal is passed through to the validator, so it cannot abort its
  siblings.
- **One field-scoped repair** (`plan.repair`) of the single best concept. It returns `edits`, not a new answer.
  `repair_scope` allows only fields implicated by the validator issues; `apply_edits` refuses and records
  everything else. The repaired concept is re-resolved and re-validated, and the original stays authoritative
  if the repair fails.
- **`parse_planning`**: a truncated answer keeps its complete concepts (`salvaged`). An unusable answer
  (malformed JSON or an errored envelope) gets one `plan.retry`, the only remedy when nothing can be salvaged.
- **Time-justified requests**: every follow-up request is admitted only if the measured first-answer time
  fits the remaining allowance after a 10 s compile reserve:
  - repair: 0.6× the measured time;
  - retry: 1×;
  - critique: 1.2×.

  Each request runs on a child deadline that ends before that reserve.
- **Compilation fallback**: if the winner fails to compile, the next eligible concept is used. Selection
  happens once; `plan_sync` and `plan()` share `complete_plan`.
- **Optional critique**: any exception keeps the validated draft. A rewrite is accepted only if it resolves,
  validates, is a supported improvement and compiles.
- **Diagnostics**: `creative_planning.planner_resolution` holds requests and durations, transformations,
  repair edits and refusals, salvage, the critique state and compile failures. `planner_failure` keeps
  Codex's `rejections` and adds `resolution`. Raw bodies stay in Codex's `<journal>.responses/`.

## Evidence

- `tests/test_planner_live_contract.py`: 22 tests on the verbatim live answer.
  - The real answer is rejected by the unchanged validator.
  - Resolution leaves exactly one creative issue (`message` paraphrases the 1854 sentence), with every
    creative field byte-identical.
  - No evidence is invented: no `fact_ids`, an unknown action or a foreign entity all stay rejected.
  - Unrelated briefs: Drake, and No Slop Allowed with a `$4,000` prize sentence.
  - Truncation, malformed JSON and errored envelopes.
  - Out-of-scope edits are refused, and an unsuccessful repair stays bounded.
  - Repair is skipped when it cannot fit in the time left.
  - A broken sibling, and a hostile field type, cannot sink a valid concept.
  - Compilation failure is injected and falls through to the next concept.
  - Critique failures (exception, junk, broken rewrite) keep the draft, and critique is skipped without time.
  - The repaired real concept passes `ensure_generation_ready(executor='modality-aware-v2')`.
- Offline production CLI (`creative.experiments.lv_production_rehearsal`, recorded fal wire, $0), given the
  **verbatim live concepts** plus a one-field repair answer:
  - requests: `plan.concepts → plan.repair → plan.critique`;
  - 30 logged resolutions; the repair edited `message`;
  - "The Same Clasp" was selected and admitted;
  - production then ran 3 FLUX keyframes, 2 Veo motions, 20 VLM and 2 OCR checks.

## Remaining limitations and risks

- **Render-stage stop, not planning.** The offline run then stops on mandatory `text:unintended@a2`. Only a1
  and a3 have OCR records, so a2's check was probably not verified rather than reading any text. The cause is
  not established; this is in Codex's render/evaluation scope. An earlier note blamed the fixture OCR
  heuristic, but that heuristic does not fire on these images.
- **Live timing.** If a live answer takes more than about 140 s, no repair fits in the 240 s plan cap, and a
  valid-after-repair answer still falls back. Critique usually will not fit after a ~100 s answer; that is by
  design.
- **Creative constraint (investigated, not changed).** `subject_actions` must be verbatim members of the
  capability vocabulary. For this run that is the 15 operator-waiver actions in
  `creative/experiments/production_config.py`, an LV-specific list. Any other action stays `CAPABILITY`-rejected
  (code cannot map free prose onto evidence). This is the main limit on creative range. It needs a reviewed
  vocabulary per brief or route, not a validator change.
- **Quantity prose.** Prose that paraphrases a quantity (for example a `message` restating the founding year)
  still needs the model's repair. The validator's statement-equality rule is stricter than its stated intent
  (entity, relation and unit). It was left unchanged on purpose.
- "The Thread" (`01a23e7b`) has not been recovered, so its `ART_RENDERING` cause is inferred. Unsupported
  rendering controls are now dropped and logged.

## File ownership

- **This change:** `agent/planner.py` (planner request, resolution, repair and compile path),
  `tests/test_planner_live_contract.py`, `tests/fixtures/lv-live-planner-01a23e16.json` and this note.
- **Codex, not touched:** `core/pipeline.py`, `creative/planning.py` (validator, selection),
  `creative/art_direction.py` and `creative/experiments/lv_production_rehearsal.py`.
- **Codex-owned files changed by the BUG-01..08 pre-launch fixes (please review on integration):**
  - `creative/production.py`: BUG-02 (`repaired_cache_key`, plus the `reuse` lookup in `_generate_checked`);
  - `core/providers.py`: BUG-07 (`_recover_torn_tail`) and BUG-08 (`wait()` in `_idempotent`);
  - `agent/cli.py`: BUG-05 (route evidence on `route-<sha>` capabilities).

## Pre-launch fixes BUG-02..08 (summary)

- **BUG-02:** a locally repaired asset is cached under `repaired_cache_key(parent, repair)`, never under the
  parent identity. A restart that reaches the same repair reuses the child with `mode: patched` provenance.
- **BUG-03:** paid planning exposure is admitted for proposal + retry + repair (+ critique) before the first
  request.
- **BUG-04:** `repair_scope` opens issue-specific fields only (no `'*'`). A concept whose issues open no field is
  not repaired.
- **BUG-05:** an ambiguous capability resolves only when exactly one verified, route-compatible candidate
  remains (route clip covers the shot, within `max_duration_s`, qualified for the delivery aspect). Otherwise the
  validator and the scoped repair decide.
- **BUG-06:** admission uses the provider latency recorded on the attempt (`duration_ms`), not the ~0 s replay
  time. When that is unknown, the planning timeout is used.
- **BUG-07:** a torn journal tail is moved to `<journal>.torn-<n>` (evidence kept byte for byte) and cut before
  any append. A complete record whose newline was lost only gets its newline back. Corruption before the tail
  still refuses a paid restart.
- **BUG-08:** reconciliation makes no provider call with a zero allowance. The status and result waits are each
  recomputed from the deadline when they start.

## Pre-launch fixes BUG-09..28: Codex-owned files touched (please review on integration)

- `core/providers.py`:
  - BUG-09: single-flight per logical ID and per upload digest;
  - BUG-10/11: `replay_only`, `persisted_operations`;
  - BUG-12: `reconcile_unresolved`;
  - BUG-26: `upload(expected_sha256=)`, and an upload whose file changed in transfer is never bound to the digest.
- `core/pipeline.py`:
  - BUG-14: write-once `plan-checkpoint.json` and `_resume_plan`;
  - BUG-11: replay-only planner recovery;
  - BUG-17: `_verify_export` before atomic publication;
  - BUG-20: `_evaluate` validates the report.
- `core/evaluation.py`:
  - BUG-16: shot-scoped keyframe text;
  - BUG-20: `plan_hash` on stage reports, `advertisement_inventory`, `validate_advertisement_report`.
- `core/requirements.py`:
  - BUG-16: `shot_permitted_text`, `stray_text`;
  - BUG-19: `covered_by` on preservation NOT_APPLICABLE;
  - BUG-21: `_bound_evidence`.
- `core/schemas.py`: BUG-19, NOT_APPLICABLE satisfies inventory only through verified PASS coverage.
- `core/vlm_contract.py`: BUG-15 `ocr_output`, BUG-25 `llm_output`.
- `core/analyzers.py`, `textcheck/__init__.py`: BUG-15, strict OCR envelopes.
- `creative/production.py`:
  - BUG-10: cached-stage admission;
  - BUG-12: reconcile before admission;
  - BUG-18: keyframe Vision coverage;
  - BUG-23: version lifecycle on rejection;
  - BUG-26: hash of the exact encoded reference/anchor bytes;
  - BUG-27: `_hape_preflight`;
  - BUG-28: `interval_check` in clip acceptance.
- `creative/route_selection.py`: BUG-10, `cached_stages`.
- `creative/prompt_engine/*`:
  - BUG-22: `expansion_logical_id` revisions;
  - BUG-23: `history.set_version_state`;
  - BUG-24: polarity-checked containment, plus the backspace byte in `_asks_to_render`'s regex;
  - BUG-25: judge/expansion envelopes;
  - BUG-27: `preflight`, `preflight_request`.
- `creative/experiments/hape_offline*.py`, `creative/experiments/run_flower_pilot.py`: fixture evaluators emit the
  complete inventory and their own declared identity. They are labelled FIXTURE/MOCK and make no quality claim.
