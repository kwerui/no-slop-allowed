# HAPE shared contract: `unflat.prompt/1` (H1/H2, Agent A)

**Branch:** `damir/unflat-hape-intelligence`. It is isolated and not integrated into the recovery branches or main.
**Base:** `b712cff` (recovery integration; code `395e012`: 795 Python tests passed, Node 9/0).
**Status:** offline foundation only. HAPE is disabled by default (`ExecutionConfig.hape_enabled=False`). Nothing here is production-ready or live-ready.

Package: `creative/prompt_engine/`.
- **Agent A modules:** `schemas.py`, `intent.py`, `verify.py`, `patch.py`, `history.py`, `preferences.py`, `budget.py`.
- **Agent B modules** (`templates.py`, `expand.py`, `profiles.py`, `compiler.py`, `vendor/`) consume these interfaces and must not re-define them.

## Records (`schemas.py`)

Every record subclasses `PromptRecord`:
- `extra="forbid"`;
- finite numbers only, and a boolean is never accepted as a number;
- safe ids (`[A-Za-z0-9_.:@#/-]{1,128}`, no `..`);
- lowercase sha256 hex digests;
- deeply frozen containers (core `Frozen`);
- `schema_version == "unflat.prompt/1"`.

Content hashes use `core.lineage.canonical_hash`. `PromptVersion.content_hash()` excludes `created_at`.

| Record | Key rules |
|---|---|
| `SourceDocument` | Exact UTF-8 text, never normalized. `sha256` must match the text bytes. |
| `IntentAtom` | `kind`: entity, attribute, quantity, relation, action, event_order, location, duration, camera, style, text, prohibition, identity, delivery, delegation.<br>Span `[start_char,end_char)` must equal `source_text` exactly.<br>`origin`: user, approved_reference, approved_source, plan, inferred. An inferred atom and a delegation can never be mandatory.<br>Empty `shot_ids` means global scope. |
| `ReferenceBinding` | Built from an existing `ReferenceAsset` only when it is `approved` and has a sha256. `approved` is `Literal[True]`. |
| `IntentConflict` | Kinds: contradiction, ungrounded_fact, reference_unverified, reference_conflict, uncovered_source, unsupported_requirement. A conflict is unresolved until it has an authorized `resolution`. |
| `IntentManifest` | Binds the brief sha256, plan sha256, sources, atoms, references, conflicts, `coverage_state` and `uncovered` sentences.<br>An empty atom list is allowed only with `empty_reason` and complete coverage. |
| `PromptComponent` | Name: subject, environment, composition, lighting, camera, motion, materials, style, palette or continuity.<br>`origin`: user, approved_reference, planner, inferred_style or repair. Carries `atom_ids`. |
| `TemporalSegment` | Half-open `[start_s,end_s)`, finite and non-negative. Within a version, segments are ordered and may not overlap unless `overlap_reason` is set. |
| `SpatialConstraint` | Normalized box with `x0<x1` and `y0<y1`, all within `[0,1]`. `basis` is `measured` only when `source_sha256` is set; otherwise it is `inferred`. |
| `PromptVersion` | Holds the plan, shot, stage, intent hash, global and local components, temporal and spatial records, constraints, locked components, references, `temporal_mode`/`spatial_mode`, template version and parent hash.<br>A version can never claim `native` control; only a compiler profile may. |
| `IntentVerification` | Exactly one `AtomVerdict` (PRESERVED, MISSING, CONTRADICTED or UNKNOWN) per expected atom, plus `DeterministicCheck`s and a state of PASS, FAIL or UNKNOWN. |
| `CompiledPrompt` (for B) | Text, parameters, endpoint, profile and schema hashes, source prompt hash, verification hash, control modes, limitations and fingerprint. Parameters may not contain URLs, `data:` or `file:`. |
| `PromptPatch` | `replacements` is keyed by exact paths only: `components.<name>`, `global_components.<name>` (always rejected for shot repair) or `temporal.<segment>.event` / `temporal.<segment>.end_state`.<br>Also carries the defect ids, evidence report hash, parameter changes and rationale. |
| `PromptArtifactRef`, `PreferenceRecord` | See `history` and `preferences` below. A `PreferenceRecord` is `trainable` only when its decision is `chosen_child` or `chosen_parent`. |

## Functions

```python
from creative.prompt_engine import (extract_atoms, validate_intent_manifest, verify_deterministic,
    verify_semantic, JudgeRoute, apply_patch, PatchRejected, save, save_version, load_version,
    record_preference, export_pairs)
from creative.prompt_engine.budget import hape_exposure

extract_atoms(brief, plan, *, approved_sources=((source_id, text), ...), reference_bindings=None) -> IntentManifest
validate_intent_manifest(manifest, *, brief, plan) -> None                     # raises ValueError
verify_deterministic(version, manifest, *, plan, shot) -> IntentVerification    # pure
async verify_semantic(version, manifest, *, plan, shot, gateway, deadline, llm_route: JudgeRoute, run_scope)
apply_patch(parent, patch, *, intent, plan, repair_target, evidence_report, rejected_hashes=frozenset())
history.save(record, *, workdir, deadline=None) -> PromptArtifactRef ; history.load(kind, hash, *, workdir)
history.lineage(hash, *, workdir) -> [PromptVersion newest..root] ; history.index(workdir)
record_preference(parent, child, *, comparison, evidence=(parent_report, child_report), experiment_context)
export_pairs(records) -> chosen/rejected prompt-hash pairs (decided pairs only)
hape_exposure([(shot_id, stage)], *, config, expand_usd, judge_usd, max_attempts=1) -> core.admission exposure
```

### Semantics B must preserve

**Verification**
- Exact copy (quoted text, money, URLs, required facts) is PRESERVED only through a deterministic overlay. If it appears in a generation prompt, it is CONTRADICTED.
- Any money, URL or percentage token in the prompt that no atom grounds fails `check:no-invented-facts`.
- Unresolved conflicts that touch the shot fail the check.
- Partial coverage can never produce PASS.
- `verify_semantic` makes at most one Gateway call, and only for deterministic UNKNOWNs. It passes `operation="hape.verify"`, `endpoint_class="llm"`, the explicit `cost_estimate_usd` and a stable `logical_id` of `run_scope:shot:stage:hape.verify:<args-hash>`.
- An unpriced route makes no call. Malformed, missing or duplicate answers, or evidence that is not an exact prompt span, all stay UNKNOWN.
- The semantic judge never overrides a deterministic MISSING, CONTRADICTED or FAIL.

**Patches**
- The `RepairTarget` must name exactly this one shot, with the same stage as the patch and the parent version, and must not be `full_cut`.
- The defect ids must be a subset of the target's.
- `evidence_report_sha256 == canonical_hash(report)`, and the report must carry `subject_sha256`.
- Stage paths:
  - keyframe: subject, materials, composition, lighting, environment, style, palette;
  - motion: motion, camera, continuity, plus `temporal.*`;
  - overlay, grade, audio and edit change no prompt.
- Locked and global components cannot be changed. Model parameter changes are rejected (none are allowlisted yet).
- A patch may not add an ungrounded fact, be a no-op, or reproduce a rejected child hash.
- The child is re-verified. It must not FAIL and must not lose an atom the parent preserved.

**History**
- Records are written as `<folder>/<content_hash>.json` through an atomic temp file plus `os.replace`, and are never overwritten.
- Every read re-validates the schema and the hash; a corrupt record, a tampered record or a different schema version raises `HistoryError`.
- `prompt_manifest.json` is an append-only index.

**Preferences**
- A pair is decided only when both reports are bound to the recorded media bytes, use the same `plan_hash`, the same evaluator version and the same expected-check inventory, and Core marks them comparable. Otherwise the record is `incomparable`.
- No Core winner means `tie`.
- A Core winner that does not strictly dominate the loser on shared mandatory checks also gives `tie`, with the regressions named in the reason. A check counts as passed only when its state is PASS. This is adapted from VPO `compare_fn_strict`.
- `human_review="reviewed"` requires reviewer ids. A seed is recorded only when the endpoint supports seeds.

**Config** (`ExecutionConfig`, set by A only)

| Field | Default | Allowed range |
|---|---|---|
| `hape_enabled` | `False` | boolean |
| `hape_max_prompt_revisions` | 1 | 0–3 |
| `hape_max_prompt_repairs_per_shot` | 2 | 0–5 |
| `hape_max_output_tokens` | 1200 | 64–8192 |

These are limits, not authorization. `hape_exposure` returns zero when HAPE is disabled; an unknown price gives `usd_bound=None` and `live_admissible=False`.

## Deviations from the plan

- **Atom origin `plan`:** added for the selected concept's per-shot `action`, `end_state` and `camera`. These atoms are shot-scoped, mandatory and kept distinct from user atoms.
- **`verify_semantic` signature:** it also takes `plan`, `shot` and `run_scope`, which it needs for its deterministic base and the stable `logical_id`.
- **CR-014 is not duplicated:** required `BriefFact`s are only bound to exact source spans, or recorded as an `ungrounded_fact` conflict.

## H3 offline modules (integrated into production on `damir/unflat-hape-integration`; see H4–H6 below)

```python
structure_prompt(*, intent, plan, shot, stage, config, run_id, segments=()) -> PromptVersion   # no LLM
async expand_prompt(*, intent, plan, shot, stage, config, gateway, deadline, route: ExpandRoute, run_id,
                    run_scope, anchor_sha256=None) -> PromptVersion          # exactly one priced Gateway call
compile_prompt(*, version, verification, plan, shot, stage, profile: ModelProfile, anchor_sha256=None) -> CompiledPrompt
profiles.PROFILES / profile_for(endpoint, stage)                              # flux2-edit/1, kling25-i2v/1, h3max-i2v/1
creative.experiments.prompt_benchmark.plan_workload(...)                      # P0 dry run, no transport
```

**Expansion**
- It refuses to run when `hape_enabled` is false, for non-generative modalities, and for non-generation stages.
- The subject, camera and motion come from the canonical Shot and are locked. The LLM may fill only environment, composition, lighting, materials, style, palette and continuity.
- Output is strict JSON with a size bound. Malformed output, a reported conflict or a verification FAIL raises `ExpansionFailed`; there is no fallback.

**Compilation**
- It requires a PASS verification bound to the exact version.
- Motion order is action-first (I2V: motion, camera, continuity, subject, …); keyframes follow T2V order.
- An over-length prompt is blocked, never truncated. An unsupported duration is blocked and needs planning authorization.
- Seed, CFG and negative prompt are never emitted.
- Native expansion is switched off where the profile documents a switch.
- The final argument shape is validated against the pinned schema with a placeholder anchor; the real URL is added by production after transfer authorization.
- Temporal and spatial modes are `soft` (prose) at most.

## Upstream reuse (pinned; details in `UPSTREAM_LOCK.json` and `creative/prompt_engine/vendor/NOTICE.md`)

| Source | License (verified at pin) | Decision |
|---|---|---|
| Wan2.2 `wan/utils/system_prompt.py` | Apache-2.0 | **Reused.** The English T2V and I2V system prompts are vendored verbatim. `templates.py` parses the cinematic vocabulary from them and selects sentences by exact match, so the code fails loudly if the vendored text changes.<br>**Adapted:** rules 1–3 and 5, and the 100-word I2V bound (now enforced).<br>**Excluded:** the "Day time" default, rule 6 and rules 8–10, and "supplement from the image". |
| Wan2.2 `wan/utils/prompt_extend.py` | Apache-2.0 | **Not copied.** Only the T2V/I2V mode-selection idea is used (`instruction(mode)`). The DashScope, Qwen and torch runtime would be a new heavyweight, paid dependency. |
| LTX-Video `ltx_video/utils/prompt_enhance_utils.py` | Apache-2.0 | **Reused.** `T2V_CINEMATIC_PROMPT` and `I2V_CINEMATIC_PROMPT` are vendored verbatim; the structure lines are selected from them; the 150-word bound is enforced.<br>**Excluded:** "Image description should be in first priority!" and "Align to the image caption if it contradicts the user text input." In UNFLAT the image never overrides user intent.<br>**Not copied:** the model-loading code. |
| VPO `src/process_data.py` | Apache-2.0 | **Adapted.** `compare_fn_strict` becomes `preferences.dominance`.<br>**Not used:** the weights, the 0.5 margin and the data. |
| SCMAPR, Prompt-Relay, Prompt-A-Video | unconfirmed | **Retained** as independent implementations; no upstream text or code. |

**Retained without rework:** intent extraction, deterministic and semantic verification, patching, history, compiler and profiles. The upstream files contain nothing comparable, because they are prompt text and model I/O only.

## H4–H6 integration (`damir/unflat-hape-integration`)

### Production switch (`creative/production.py`)

```python
render(..., hape: HapeSession | None = None, evidence: EvaluationReport | None = None, **kw)
```

**`hape=None`** is the recovery path, byte-identical (HAPE-026): same prompt, arguments, cache key and media.

**With a session**
- **Before generation:**
  - `hape.admit(plan)` checks the plan hash.
  - Legacy feedback without `repair_targets` is blocked.
  - `evidence` must match `parent.sha256` and `plan_hash(plan)`, otherwise "stale or substituted evidence".
  - `_hape_admit` adds HAPE's LLM exposure to the admitted production exposure. On a paid gateway, an unknown price or a total above `max_total_usd` / `max_requests` raises `HapeBlocked` before any call.
- **Per generation stage:**
  - `_hape_prepare` → `session.prepare(...)` returns a PASS-verified, compiled `Prepared` (mode `structured | expanded | patched | reused`).
  - `merge_arguments` merges it into the route arguments; a conflicting key raises.
  - The stage cache identity gains `hape: prepared.cache_identity()` (prompt version, compiled fingerprint, profile).
- **After generation:** `_hape_bind` attaches `MediaAsset.prompt_provenance` (prompt, compiled, profile, schema, endpoint, mode, history refs, `media_sha256`, `report_sha256`, evaluator, intent; for repairs also parent prompt, patch, defect ids and selection). It writes nothing outside `workdir/hape-history`.
- `Candidate.params["hape"]` summarizes the stages and states "no quality claim".

**Core wiring (`core/pipeline.py`)**
- `render_kw["evidence"] = lineage[-1].evaluation` only when `modules.render` explicitly declares an `evidence` parameter.
- Renderers without that parameter are called exactly as before.

### Session (`creative/prompt_engine/session.py`)

- `HapeSession.open(*, config, brief, plan, run_id, run_scope=None, approved_sources=(), expand_route=None, judge_route=None, profiles=None)`
  - raises `HapeDisabled` unless `hape_enabled`;
  - extracts and validates intent once.
- `prepare(session, *, plan, shot, stage, route, anchor_sha256, gateway, deadline, workdir, parent_version=None, repair_target=None, evidence=None)` modes:
  - `patched`: Core target plus bound evidence;
  - `reused`: dependent stage, parent's exact version re-verified;
  - `expanded`: an `expand_route` is configured, with 1 + `hape_max_prompt_revisions` attempts;
  - `structured`: no LLM.
- Every version, verification, compiled request and patch is saved to content-addressed history. Non-PASS raises `HapeBlocked`; there is no fallback to the legacy prompt.
- Repairs per shot are bounded by `hape_max_prompt_repairs_per_shot`; a previously tried prompt hash is refused.
- The compiler receives the route's generation duration, which must be ≥ the shot duration; the trim stays in `select_interval`.

### Repair and selection (`creative/prompt_engine/repair.py`)

- **`bind_target(target, report, *, shot_id, stage)`:** defect ids are the report's FAIL mandatory checks for this shot whose family maps to this stage (`FAMILY_COMPONENT`), intersected with Core's `defect_ids` when given. If none are measured, it raises.
- **`propose_patch(...)`:** appends a fixed grounded clarification (`WORDING`) to the mapped component. It never edits locked components and never copies evaluator or OCR text.
- **`select_stage(parent, child, *, parent_sha256, child_sha256, targeted)`:** the child is kept only if all of the following hold:
  - both reports are bound to the exact media;
  - they are comparable (evaluator, plan hash, mandatory inventory);
  - the child is eligible;
  - the child has no mandatory regression;
  - the child improves a targeted defect wherever the parent's stage report measured it as non-PASS.
- Otherwise `hape-rejected-<asset>.json` is written, `HapeBlocked` is raised, and Core retains the parent (rollback).

### Preferences (`preferences.py`, `schemas.PreferenceRecord`)

**Axes**
- `correctness`: strict dominance;
- `artistic`: advisory, source and dimensions recorded, decided only between equally correct eligible candidates;
- `marketing`: `not_measured` unless audience evidence ids exist.
- `decision` = correctness, else artistic.

**Export:** `export_pairs(records, axis="correctness" | "artistic", artistic_sources=("human_review",))`.

### Offline harness (`creative/experiments/`)

- **`hape_offline.py`:** `FakeMediaTransport` (`paid=False`, real PNG/H.264 bytes), `FixtureEvaluator` (`FIXTURE_EVAL/1`), `cut_report`, `fixture()` (planner fallback concept, real routes).
- **`hape_offline_e2e.py`:** `core.pipeline.run_brief` end to end, scenarios `improved` / `regressed`.
- **`hape_fixture_benchmark.py`:** the P0 benchmark; see `BENCHMARK_PROTOCOL.md`.
