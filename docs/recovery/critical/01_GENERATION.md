# UNFLAT Recovery 01 — Creative Intelligence and Media Generation

Status: PASS — investigation and offline reproductions complete; implementation and paid experiments not started.

Baseline: `8af2b9faed9efc7d3626ee6f505db953b5022a79`. Assigned branch: `codex/recovery-critical-01-generation`.
Investigation date: 1 December 2026. Scope: creative quality, generation semantics, references and targeted repairs.
Agent 02 owns scheduling, queue/provider lifecycle, cancellation, deadlines, resource management and financial enforcement.
No production source changed. No provider jobs, paid calls, dependency installations or full-video renders were run.

## Findings that matter most

The available evidence supports three immediate quality problems: concepts ask generators to execute fragile multi-event scenes and readable interfaces; generated shots have no shared visual reference or pre-animation quality gate; and intended motion can become an unmarked still fallback. The planner critic can identify clichés, but novelty scoring is not a feasibility or brand-fidelity check.

The final files alone cannot identify why the historical video-generation records are missing. They establish that the delivered sequences were effectively static at the sampled times, not whether a particular provider failed. Cancellation-related instrumentation loss is reproducible in the baseline adapter; its occurrence in a particular hackathon run remains unverified. Do not diagnose this as “LTX failed every shot.”

The smallest recovery is to improve the existing Plan, prompt adapter, asset manifest and evaluator feedback. Reuse the separate Creative branch's reference mapping, media metadata checks and exact-target/hash reuse where verified. A new planner framework, orchestration system or second generation pipeline is unnecessary.

## Evidence boundary and inventory

All main-branch source references below are pinned to the baseline. Trace references use exact JSON paths (array elements selected by `name`/`shot_id`), not approximate line numbers in large JSON files.

| Evidence | What was inspected | Limits |
|---|---|---|
| [Planner](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/agent/planner.py), [adapter](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/creative/__init__.py), [contracts](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/core/schemas.py), [routing](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/core/policy.py) | Full planner/adapter and relevant Plan/Shot/Candidate/repair interfaces | Baseline code is not necessarily the deployed revision of each run |
| [Competition brief](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/docs/CHALLENGE.md), `briefs/*.md`, `briefs/hidden/*.md` | All seven supplied product/event descriptions | URLs are inputs, not evidence that their websites/assets were retrieved |
| `outputs/{drake-1,louis-vuitton-1,louis-vuitton-2,louis-vuitton-3,no-slop-allowed-1,no-slop-allowed-2}/{traces.json,final.mp4}` | All six submission traces, generation records, available plans and 84 sampled video frames | Original creative work directories, keyframe files, request IDs and queue histories are not committed |
| [Submission notes](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/SUBMISSION.md) | Team's account of runs and congestion | Narrative evidence; cannot independently establish a specific request's lifecycle |
| Historical adapter commits `04db563`, `53c2c50`, `a67245c`, `3a5fae6`, `02d148e`, `ba5743d`, planner `db262a5`, `d415f4b` | Evolution from Kling/Schnell through LTX to Ultra/Hailuo/fast-model routing | Commit comments about live A/B results are hypotheses until original requests/assets are recovered |
| [Separate Creative snapshot](https://github.com/kwerui/no-slop-allowed/tree/116f031e3712626609ee32181a29ffc15334bc0f/creative) | `INTEGRATION.md`, `HANDOFF.md`, `pipeline.py`, `plan_adapter.py`, relevant `integration.py`, `media.py`, provider interfaces | Not an ancestor of baseline; offline/fixture claims do not prove live creative quality |

Available local source media also includes frontend editing fixtures and `outputs/semantic-demo/`; these are editing/preservation fixtures, not authenticated product references for the seven briefs. `docs/img/` contains screenshots, not the original starter-run traces. No remote assets were downloaded in this investigation.

### Submission trace reconciliation

Counts below include top-level creative/render call records once, excluding duplicate copies in lineage.

| Run | Recorded image calls (all Flux Schnell) | Recorded successful I2V calls | Saved disposition |
|---|---:|---:|---|
| drake-1 | 8 | 0 | Renderer output; no Core verdict |
| louis-vuitton-1 | 7 | 0 | Core reject, Q 0.6500 |
| louis-vuitton-2 | 8 | 0 | Renderer output; no Core verdict |
| louis-vuitton-3 | 4 | 0 | Template planner; Core reject, Q 0.6608 |
| no-slop-allowed-1 | 8 | 0 | Renderer output; no Core verdict |
| no-slop-allowed-2 | 7 | 0 | Core reject, Q 0.6984 |

Total: 42 recorded image generations, six music generations, zero recorded I2V successes or I2V error records in those steps. Candidate/creative model strings nevertheless name LTX. Three final traces are Core checkpoints and three are renderer-only exports. `SUBMISSION.md`'s narrative saying two full-loop cuts/four others predates or conflicts with its updated table and `no-slop-allowed-2` trace; use the artefacts, not that count.

Motion sampling: at 30% and 70% of every planned shot interval, decode and resize to 160×90; mean absolute RGB/BGR pixel difference on a 0–255 scale ranged from 0.0005 to 0.0118 across 42 pairs. This is near-static evidence at sampled instants, not a dense optical-flow proof. Three saved visual reports independently give `frozen_ratio=1.00`. Thumbnail inspection shows generated pseudo-text in Drake/terminal sequences and changes in bag shape/color between LV airport shots. These are visual observations, not identity-model scores. Intentional photography, held shots and deterministic motion graphics remain valid formats.

### Why are video records missing?

| Explanation | Verified evidence | Conclusion |
|---|---|---|
| Successfully generated video | No successful I2V records; sampled files near-static | Not established by declared model strings |
| Provider request failed | Baseline catches ordinary provider exceptions and records an error in `_fal` | No such historical I2V records available; not verified |
| Local timeout/cancellation | `_fal` logs only after return or `except Exception`; `asyncio.CancelledError` bypasses it. `_make_shot` can catch the resulting timeout and return an image after fallback failure | Instrumentation blind spot reproduced. Historical cause remains unverified |
| Execution skipped or a different deployed adapter/configuration | Trace calls use Schnell while baseline defaults use Ultra/Hailuo; committed run output lacks an execution revision/environment manifest | Plausible; no proof of the exact historical route |
| Trace reconstruction omitted information | Three traces explicitly label reconstructed renderer-only output and use condensed `{asset: ...}` results | Incomplete instrumentation is established there; cannot recover omitted lifecycle events |
| Post-render cancellation/timeout | Renderer-only trace `note` and submission account describe this | Explains missing evaluation, not by itself missing upstream I2V records |

Recovery requires original generation journals, effective non-secret configuration, run commit, request IDs, source asset manifests and provider terminal outcomes. Agent 02 should reconcile those if available. Do not resubmit or cancel historical jobs as part of this report.

## Critical defect register

Severity: P1 = can defeat the core creative/output requirement; P2 = material quality/reproducibility defect. Confidence describes the observed defect, not an unsupported claim about every historical run. Acceptance thresholds below are proposed engineering gates, not achieved results.

### GEN-001 — Brief facts do not constrain creative direction

- **Severity/confidence:** P1 / high for missing constraints; medium for contribution to judged quality.
- **Reference:** `agent/planner.py:62` `read_brief`, `:86` `_to_plan`, `:97` `template_plan`; `briefs/hidden/no-slop-allowed.md`; `outputs/no-slop-allowed-2/traces.json` → `steps[name=plan].outputs.plan.shots[s7]`; `outputs/louis-vuitton-3/traces.json` → plan.
- **Expected/actual:** Supplied facts and brand intent persist into a coherent selling idea. Actual template uses generic “what it does”/“Made for you”; event plan invents late-night timestamps and changes the supplied $4,000 to £4,000. URL is passed as text, not reference retrieval. Drake's render prompts center Genius annotations rather than a clearly stated Drake promotional objective.
- **Root cause:** No normalized fact ledger or checked brand-specific objective; `must_keep` is freely authored by the same LLM. Audience and unsupported creative choices are not separated from supplied facts.
- **Minimal fix:** Add a small brief direction object: supplied facts with source pointers, explicit inferred objective/audience, visual identifiers, permitted creative liberties, required overlay facts. Missing references remain unknown; do not invent product specifications. Make template fallback brand-specific or explicitly limited, never claim a fully directed plan.
- **Regression:** Event fixture retains exact currency/location; EP-133 retains sampler/pads/display facts; Granola retains “no meeting bot”; invented facts in critic rewrites are rejected.
- **Acceptance:** 100% of required supplied facts preserved or explicitly flagged; zero conflicting factual overlays on all seven briefs; three blind reviewers rate brand specificity median ≥4/5 on the pilot.

### GEN-002 — Anti-Slop Critic selects novelty without feasibility enforcement

- **Severity/confidence:** P1 / high.
- **Reference:** `agent/planner.py:46` `SLOP`, `:123–138` rewrite selection; LV-1 trace → plan concept “Trunk Archaeology in a Flooded Atelier”, shots s2–s6; event-2 trace → plan and `slop_critique`; history `d415f4b`.
- **Expected/actual:** Rewrite improves originality while preserving requirements and executable shots. LV rewrite requires synchronized underwater assembly/penetration/multiple moving parts in short shots; event rewrite requires exact UI messages and typing. Critic JSON with any nonempty shots is accepted; scores have no enforced minimum, feasibility check or post-rewrite fact check. Baseline prompts now repeat anti-text rules, but the historic event system prompt did not contain `NO READABLE TEXT`; do not attribute that earlier omission to the current prompt version.
- **Root cause:** Cliché scoring substitutes for multidimensional creative review. Prompt rules are not executable constraints; rewrite can introduce new failure modes.
- **Minimal fix:** Extend the existing critic response with brand fit, story payoff and feasibility risks; reject only concrete violations. Keep one visual beat and at most one subject action/camera move per shot. Route exact interfaces, logos and kinetic typography to existing deterministic rendering. Revalidate the rewrite, not just its input.
- **Regression:** Reuse saved LV/event plans as adversarial fixtures; a high novelty score cannot admit unreadable-UI-dependent storytelling or contradictory facts. If critique fails, record it and validate the chosen original instead of labelling it successfully critiqued.
- **Acceptance:** Every approved shot has an executable modality and visible success criterion; zero unresolved hard-rule violations; blind originality ≥3.5/5 without reducing brand fit/feasibility below 4/5.

### GEN-003 — Universal photographic guard contradicts selected styles and branding

- **Severity/confidence:** P1 / high, reproduced.
- **Reference:** `creative/__init__.py:53–94` `STYLE_GUARD`, `_shot_prompt`; planner `ANTI_SLOP`; offline evidence `contradictory_image_prompt`.
- **Expected/actual:** Graphic concepts, hard studio lighting and approved product identifiers survive compilation. Actual adapter appends 35mm photography, natural skin/hands, soft natural light, “no logos” and unlabeled packaging to every shot, including a flat-vector/hard-spotlight fixture. Historic logo/end-card instructions are similarly paired with “no logos.”
- **Root cause:** One global aesthetic/negative-prompt string overrides modality and subject requirements.
- **Minimal fix:** Split existing prompt construction into subject/reference, composition, selected style, and exclusions. Select style constraints by modality; reserve readable text/logos for supplied graphic overlays when generation cannot preserve them. No universal requirement for grain, hands or natural light.
- **Regression:** Snapshot photographic, vector, product-label and terminal-overlay prompts; conflicting style or preserve/exclude tokens fail compilation.
- **Acceptance:** Zero contradictions in seven brief fixtures and pilot compiled prompts; exact on-screen typography remains exclusively renderer-owned.

### GEN-004 — No shared reference conditioning for recurring identity

- **Severity/confidence:** P1 / high for missing capability; medium for extent of visual drift.
- **Reference:** `creative/__init__.py:96–127` `_make_shot`; `core/schemas.py` Shot/Plan; `outputs/louis-vuitton-2/traces.json` → `steps[name=creative].tool_calls` image prompts; committed final.mp4 sampled frames.
- **Expected/actual:** Recurring product/person is conditioned on the same approved reference. Images are generated independently from text and different shot seeds. I2V receives only its own generated keyframe; that is within-shot conditioning, not cross-scene identity. Baseline does not consume supplied reference inputs even if allowed as schema extras. LV airport samples vary silhouette/color substantially.
- **Root cause:** No reference manifest, identity descriptor binding or cross-shot approval; repeated wording is the planner's only consistency instruction.
- **Minimal fix:** Use verified supplied product images or an explicitly approved generated anchor, stable identity IDs, reference hashes, and endpoint-supported reference conditioning. Reuse separate branch `plan_adapter.adapt_plan` input propagation / `integration.shot_assets` mapping. Confirm each selected endpoint supports the input; otherwise route to source photography/compositing or disclose unsupported consistency. A seed is not an identity guarantee.
- **Regression:** Same identity/reference hashes reach every relevant request; unsupported conditioning fails before a request; replacement references invalidate only dependent assets.
- **Acceptance:** 100% identity-bound shots have reference provenance; product reviewers find zero critical shape/logo/color changes in pilot; character consistency assessed separately, never inferred from product results.

### GEN-005 — Keyframes are animated before validity or creative approval

- **Severity/confidence:** P1 / high, reproduced.
- **Reference:** `creative/__init__.py:105–115`; separate branch `creative/media.py:metadata`; offline evidence `invalid_image_bytes_accepted_before_i2v`.
- **Expected/actual:** A decodable, correctly framed, recognisable keyframe passes before expensive animation. `_get` downloads then hashes arbitrary bytes; I2V begins without decode, dimensions, product/reference fidelity, generated-text or composition checks. Mock invalid bytes reached both video attempts. Renderer validation later cannot prevent spending on a bad keyframe.
- **Root cause:** Hash integrity is treated as sufficient asset suitability; evaluators operate on the finished cut.
- **Minimal fix:** Reuse media probing plus existing semantic/vision entry points for a bounded keyframe check. Require decode/size and explicit shot criteria; conditional OCR for unwanted generated text. Keep a failed keyframe and evidence, regenerate that image only, and do not request I2V until approved. Human review only for the controlled experiment, not a mandatory autonomous-run dependency.
- **Regression:** Corrupt bytes/wrong aspect/critical identity mismatch produce zero I2V submissions; an acceptable still passes without being forced into motion.
- **Acceptance:** 100% animation inputs have a passed keyframe record; zero invalid-byte I2V requests; pilot critical keyframe defects caught before animation ≥90% against reviewer labels.

### GEN-006 — Unmarked motion failure becomes a still asset

- **Severity/confidence:** P1 / high, reproduced; historical trigger unverified.
- **Reference:** `creative/__init__.py:113–134`; `rendering/timeline.py` `_pick_visual`/video preference at lines 125–130 and image handling in `rendering/render.py:82`; offline evidence `video_failure_returns_image_without_status`; six-run motion evidence above.
- **Expected/actual:** A shot explicitly requiring action is delivered as validated action or a reported creative failure. Both video exceptions cause `return assets` with only an image, no modality/fallback reason. Render proceeds because a keyframe exists. No distinction between intentional photograph, graphic motion, subject motion and camera motion; every shot is attempted as I2V with “smooth natural motion.”
- **Root cause:** Availability fallback changes creative semantics without a contract or gate.
- **Minimal fix:** Add shot `modality`, `motion_requirement` (subject/camera/none), action/end-state criterion and allowed fallback. Photography may intentionally hold; graphic motion is deterministic; failed required action must be failed/degraded until an explicitly permitted alternative is re-evaluated. Keep fallback policy outside queue mechanics.
- **Regression:** Required pour/rotation fixture cannot pass as a still; intentional held product photograph passes; graphically animated title needs no I2V call.
- **Acceptance:** 100% delivered shots report intended/actual modality and fallback reason; zero undeclared still substitutions; every required-motion pilot shot passes its action criterion or is explicitly failed.

### GEN-007 — Declared models and call logs cannot establish actual generation

- **Severity/confidence:** P1 / high, reproduced.
- **Reference:** `creative/__init__.py:67–80`, `:105–111`, `:182`, `:221`; all six creative/render trace steps; offline evidence `image_fallback_recorded_as_primary`, `cancelled_fal_call_records`.
- **Expected/actual:** Asset metadata names the endpoint that produced that asset; requested/actual/outcome are distinct. Image fallback to Flux Dev is stored as `model=IMG_APP` (default Ultra). Candidate string always names configured primary video even if fast model/still was used. `_fal` omits conditioning `image_url`, has no request ID checkpoint and emits zero records when cancelled. Later primary defaults disagree with recorded Schnell/LTX histories; this is version/config drift, not proof of a false provider response.
- **Root cause:** Summary strings are composed from configuration rather than produced assets; logging is completion-only. High-quality-first-N routing is positional and changes with the subset enumerated during revision, rather than stable shot identity or creative need.
- **Minimal fix:** Derive actual model lineage from validated assets, preserve requested versus actual route, reference hash and outcome. Use Agent 02's durable attempt/result record rather than building a second provider journal. Select route by explicit shot requirement/capability; fallback must not imply quality equivalence. Do not claim improved Hailuo quality from commit comments alone.
- **Regression:** Forced primary-image failure records Dev; fast video and still outcomes do not name a successful primary; cancellation leaves an interrupted/unknown outcome through Agent 02's interface. Same shot keeps its declared routing requirement on subset revision.
- **Acceptance:** Every delivered asset maps to one actual producing endpoint or deterministic renderer, source/reference hash and request/result record; missing terminal outcomes explicitly unknown, never counted as success. Queue reconciliation itself is Agent 02 work.

### GEN-008 — Motion repair feedback never reaches the motion model

- **Severity/confidence:** P1 / high, reproduced.
- **Reference:** `creative/__init__.py:83–94` versus `:115–127`; offline evidence `motion_feedback_absent_from_all_i2v_prompts`.
- **Expected/actual:** A motion repair modifies the I2V request while retaining an approved image where appropriate. Feedback is appended to image prompt only; both I2V prompts rebuild from original description/camera and omit the fix. Repairs recreate a keyframe even if the defect was motion only. Prefix matching supports only certain shot-specific notes; otherwise the first 200 characters of global feedback are appended.
- **Root cause:** Separate uncoordinated prompt assembly and no defect-to-asset-stage mapping.
- **Minimal fix:** One shot instruction compiler with distinct image/motion/overlay outputs; pass only relevant fixes to each stage. Motion-only repair reuses approved keyframe; caption-only repair rerenders text without generative requests.
- **Regression:** A marked motion correction appears in primary and permitted fallback video prompts, not unrelated shots; caption typo triggers zero image/video jobs.
- **Acceptance:** 100% target-stage feedback applied; unchanged input stages remain hash-identical; repaired action passes its explicit criterion.

### GEN-009 — Ambiguous feedback silently rerolls the whole cut

- **Severity/confidence:** P2 / high, reproduced.
- **Reference:** `creative/__init__.py:150–160`, `:169–182`; `core/policy.py:85,103`; separate branch `plan_adapter.py:revision_targets` and `integration.py` fingerprint/reuse checks.
- **Expected/actual:** Feedback identifies scene/stage, preserving successful assets. Core often supplies check/product names, while `_regen_set` recognizes only shot IDs and certain prefixes. Unknown `geometry` regenerated both fixture shots. Exact `text:s2` correctly targets s2 (existing functionality to retain). Per-round/re-enumerated seeds and positional premium routing make regenerated results harder to compare; music is regenerated each round even for a visual repair.
- **Root cause:** Producer/consumer target contracts differ and “no recognized target” means all shots.
- **Minimal fix:** Reuse strict `revision_targets`, manifest/hash verification and stable per-shot request fingerprints from the existing Creative branch. Map evaluator time regions to shot IDs before calling Creative. Require explicit full-cut target for a full reroll; preserve untouched music and assets.
- **Regression:** Unknown target yields actionable error/clarification to Core, no jobs; target s2 leaves s1/music byte-identical; changed references invalidate only dependent shots.
- **Acceptance:** 100% requests belong to declared target/stage; all untargeted media hashes unchanged; full reroll always explicit.

### GEN-010 — Reusable Creative functionality is disconnected at baseline

- **Severity/confidence:** P2 / high for source disconnection; unverified as a historical failure cause.
- **Reference:** [Creative integration snapshot](https://github.com/kwerui/no-slop-allowed/blob/116f031e3712626609ee32181a29ffc15334bc0f/creative/INTEGRATION.md); `creative/{plan_adapter,integration,media,provider}.py` at that SHA; baseline single-file adapter. `git merge-base --is-ancestor 116f031 HEAD` exits 1.
- **Expected/actual:** Validated upstream-plan adaptation, reference inputs, media metadata, exact repair targeting and hashed reuse reach the entry point. Main exports the thin adapter instead. Separate branch exports `integration.render` and includes these functions; documentation's replacement intent was not realized in this baseline tree.
- **Root cause:** Verified integration gap, not a verified intentional replacement of a deployed successful implementation. Branch chronology/author intent cannot establish which implementation actually ran at the hackathon.
- **Minimal fix:** Port only needed pure adaptation/validation/reuse functions behind the existing `creative.render` contract. Inspect their tests and imports before adopting; do not blindly merge a branch or introduce a second planner. Its live mode has unresolved accounting/authorization constraints documented in its handoff.
- **Regression:** Run selected existing Creative branch contract tests against the chosen adapter with all paid calls intercepted; baseline Plan/Candidate fixtures remain compatible.
- **Acceptance:** One Creative entry point, explicit adapter version in trace, reference and targeted-reuse tests passing; no claim of live quality from mock tests.

## Smallest effective design

Keep `creative.render(*, plan, brief, feedback=None, parent=None, workdir, **kw) -> Candidate`. Extend the existing immutable schemas compatibly (defaults for older payloads); do not add a new orchestration service.

- **Brand direction:** factual brief ledger plus one selected selling idea and story progression (hook → evidence/transformation → payoff). For EP-133 show actual pad/chassis identifiers, not a generic synth; for Granola demonstrate notes becoming structured with rendered UI, not imagined screen lettering; for LV use a supplied product identity/heritage fact without inventing specifications; Drake needs a chosen promotion objective supported by supplied material, not a presumed artist endorsement.
- **Feasible scenes:** select photography, source footage, generative motion or deterministic graphics intentionally. Keep short shots simple, with one observable action and compatible camera instructions. Use exact overlay text/graphics rather than requesting typography from image/video models.
- **References:** immutable source/anchor manifest, recurring identity IDs and supported conditioning; prepare and validate keyframes before motion. Existing semantic protection/compositor tools can preserve supplied objects but do not themselves prove identity through unrelated generated shots.
- **Prompt construction:** preserve one agreed style; remove contradictory global exclusions. Image prompt describes a viable frame; motion prompt describes change from that frame to a clear end state. No blanket “smooth natural motion” for freeze, stop-motion or vector concepts.
- **Validation/repair:** technical decode and creative checks are separate. Keep approved stage outputs and regenerate the smallest failed stage; rerender text/audio/graphics deterministically where possible. Track actual modality/model rather than accepting on filenames or configured model names.

### Shared interfaces required

| Interface / owner | Minimal fields and invariant |
|---|---|
| BriefDirection / Agent 01 + planner owner | `facts[{id,value,source}]`, objective/audience with inferred marker, `required_fact_ids`, brand identifiers, allowed liberties; never silently change factual copy |
| Shot extras / Agent 01 + Core schema owner | `modality`, `motion_requirement`, `action`, `end_state`, `identity_ids`, `reference_ids`, `overlay_ids`, `allowed_fallbacks`; old plans get explicit legacy-unknown semantics, not inferred success |
| Reference/asset manifest / Agent 01 | immutable ID, hash, provenance/permission status, identity binding, technical metadata, `requested_model`, `actual_model`, intended/actual modality, validation and fallback reason |
| GenerationAttemptResult / Agent 02 | logical attempt ID, shot/stage, requested/actual endpoint, reference hashes, provider request ID if obtained, terminal state or unknown, output IDs, error; creative layer consumes outcomes without taking queue ownership |
| Validation report / Vision + Semantic owners | shot/stage/reference IDs, evidence, confidence, critical violations, suitability for intended modality; Core keeps final acceptance authority |
| Repair target / Core + Agent 01 | exact shot IDs, stage `image|motion|overlay|audio`, defect-specific instructions; explicit full-cut intent only; migrate existing `text:sN` support |
| Overlay spec / Rendering owner | exact supplied text/approved SVG or image, font, position, timing, safe area and source fact IDs; use existing renderer rather than a new graphics engine |

## Five implementation tasks in dependency order

| Priority | Task and dependency | Proposed file ownership | Done when |
|---|---|---|---|
| 1 | Ground brief direction and validate critic rewrites; no generation changes required | Agent 01: `agent/planner.py`, focused creative/planner tests; coordinate optional fields in `core/schemas.py` with Core owner | GEN-001/002 fixtures pass; one feasible selling idea, preserved facts and modality per shot |
| 2 | Compile noncontradictory image/motion/overlay instructions and bind approved references; depends on 1 | Agent 01: `creative/__init__.py`, reuse selected `creative/plan_adapter.py` functions from `116f031`; Rendering owner for overlay schema | GEN-003/004/008 contract tests pass; input/reference hashes and exact overlays recorded |
| 3 | Gate animation on keyframe validation and truthful model/modality results; depends on 2 and Agent 02 result interface | Agent 01: existing Creative adapter/manifest checks; reuse `creative/media.py`; Vision/Semantic own measurement extensions; Agent 02 owns attempts | GEN-005/006/007 pass; invalid keyframes submit zero motion jobs, fallback never silently satisfies required action |
| 4 | Restore exact scene/stage regeneration and verified reuse; depends on 1–3 | Agent 01: selected `plan_adapter.revision_targets`, `integration` fingerprint/reuse helpers; Core owner updates `core/policy.py` target mapping | GEN-009/010 pass; unchanged assets/audio hash-identical; motion-only/text-only repairs avoid unrelated jobs |
| 5 | Run the controlled comparison after explicit experiment authorization; depends on 1–4 and approved endpoint profiles | Agent 01: experiment fixtures/report under `docs/recovery/`; Agent 02 executes only approved schedule/budget; reviewers score anonymised outputs | Measured selection with complete provenance, declared failures and no extrapolation beyond pilot; no execution authorized by this investigation |

Creative improvements are tasks 1, 2 and the intended-action/reference checks in 3–4. Infrastructure dependencies are durable attempts, request reconciliation, queue capacity, hard deadlines and resource admission; those belong to Agent 02. Porting safe validation/reuse is support for quality, not evidence that quality improved.

## Controlled model-comparison experiment — prepared, NOT executed

**Question:** Which existing candidate routes preserve an approved frame and accomplish a short action without sacrificing brand identity? Separate the image and motion stages to avoid confounding model choice with changed prompts/keyframes.

Pilot fixture set: EP-133 (branded hardware identity), Granola (software proposition rendered with deterministic UI), Louis Vuitton (recurring product). Two shots each: a hero/reference shot and one simple transformation/action. One locked seed per scene for this pilot (not a diversity benchmark). Publish the exact brief, factual direction, scene descriptions, approved references/hashes, aspect, duration, positive/exclusion prompts and required overlays before execution. Seed equality across model families does not imply equal latent noise; document unsupported seed controls.

1. **Image comparison:** Flux Schnell versus baseline Flux Pro Ultra raw, six identical scene specifications/references where supported: at most 12 image requests. These are historical candidate endpoint IDs, not a current availability/quality claim. Unsupported reference conditioning is a capability failure, not permission to remove the reference for one arm. A model lacking it may be evaluated separately as a text-only ablation with no identity claim. Blind reviewers score all candidates before selecting and locking six anchor images. Include supplied source photography as a no-generation control when available.
2. **Motion comparison:** LTX distilled, Hailuo-02 standard and the existing separate branch Wan profile, each using the SAME six locked keyframes, semantic motion instructions and target display duration: at most 18 video requests, no automatic fallback/retry for this comparison. Verify exact provider schemas/capabilities immediately before authorization; mark unavailable routes unsupported. If native minimum durations differ, record full generated duration and compare a predefined display window without speed changes; score onset latency too. Keep seed/control limitations visible.
3. **Static/graphics controls:** six approved photographic or deterministic graphic treatments using the same timing/overlays/audio. Do not score a planned still as failed motion. For motion-required shots the control tests the value of an intentional creative redesign, not equivalence to the action request.

Evaluation: three independent blind reviewers, randomized model labels/order, identical final resolution/encoding/overlays/audio. Per scene score brand specificity (25%), identity/reference fidelity (25%), intended action/temporal coherence (25%), composition (15%), originality/usefulness (10%), each 1–5. Hard failures: wrong required facts/text, critical identity change, invalid/degraded media, unfulfilled mandatory action. Report all outputs, failure denominator, disagreement, median scores and per-brief results; don't hide failed requests or present model self-scores as human preference.

Go/no-go: zero hard failures for the selected route in this pilot, reference fidelity median ≥4/5, intended action ≥4/5 where required, and ≥0.5/5 paired improvement in overall creative score over the currently recorded baseline/control treatment. These are selection thresholds, not statistically significant claims. If no route passes, simplify the scene or use an intentional photographic/graphic treatment and re-evaluate; do not default to the most expensive model. A second seed/expanded sample is a separately approved follow-up only.

Record endpoint/profile version, effective arguments, source hashes, request/result IDs and actual outcomes. Agent 02 supplies estimates/authorization/admission before any execution; this report grants no spending approval. Provider latency/cost are secondary observations, not the creative ranking. No model API was contacted to prepare this design.

## Offline reproduction results

Commands (from repository root):

```text
python docs/recovery/critical/evidence/01_generation_offline.py --save
python docs/recovery/critical/evidence/01_media_samples.py
```

Executed with already installed Python 3.10.6/Pydantic 2.13.4 and OpenCV. Repository declares Python ≥3.11; these narrow adapter checks passed on the available interpreter, not a supported full-suite certification. On Windows the sandbox hung creating asyncio's internal loopback socket; the stalled check was stopped, then the same network-blocked reproduction ran outside the sandbox successfully. Fake provider responses and blocked urllib calls prevented paid/provider/media downloads. No full pytest, browser suite or original live generation was run.

Saved evidence: [adapter/trace audit script](evidence/01_generation_offline.py), [results](evidence/01_generation_offline.json), [media sampling script](evidence/01_media_samples.py), [sampling results](evidence/01_media_samples.json). The fake “media” deliberately contains invalid bytes; it proves missing pre-I2V validation, not a valid generated asset.

| Check | Observed result |
|---|---|
| Both video attempts fail | Image-only asset list returned, no fallback status |
| Invalid image bytes | Accepted and passed into both mocked I2V attempts |
| Motion-specific feedback | Absent from both I2V prompts |
| Image primary fails / Dev succeeds | Asset incorrectly names configured primary |
| Unknown `geometry` target | All two fixture shots regenerated |
| Exact `text:s2` target | Only s2 targeted (working behavior preserved) |
| Cancelled `_fal` | Zero call records emitted |
| Graphic/hard-light input | Contradictory photographic/soft-light/no-logo guard appended |
| Six trace audits | 42 image calls, six music calls, zero I2V success/error records |
| 42 frame pairs / 84 decoded samples | Near-static at sampled times; range 0.0005–0.0118 mean absolute pixel difference |

## Unverified hypotheses and blockers

- Queued/abandoned Kling jobs, LTX congestion, claimed model-specific deformation and Hailuo superiority are documented in comments, not independently recovered request/asset evidence here. No causal conclusion or routing winner is justified yet.
- Exact historical runtime SHA/config, primary/fallback request outcomes and original reference/keyframe assets are missing from the committed submission. The report cannot distinguish skip from cancelled/failed/incompletely logged I2V for each historical shot.
- Cross-shot reference conditioning and keyframe gating are absent from the baseline, but their actual quality gain remains a controlled-experiment hypothesis until measured.
- No brand-approved product/reference library was provided. The proposed pilot is specified but blocked from live execution by missing approved references, verified contemporary endpoint profiles and spending authorization. None blocks this source investigation.
- Historical branch features need compatibility tests before adoption; its mocked tests/live-preflight documentation do not establish successful paid generation. Shared Core/Rendering/Agent 02 interfaces require coordination during implementation.
- The critical report is complete. Stop here: no implementation, main merge, provider jobs or other agents' changes are part of this branch.
