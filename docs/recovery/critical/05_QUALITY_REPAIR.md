# UNFLAT Recovery 05 — Quality Intelligence and Autonomous Self-Correction

**Status: PASS — bounded source investigation and offline reproductions complete.** This is a design/report change only. No production implementation, paid inference, external generation, model download, main merge or other recovery branch modification occurred.

Baseline: `8af2b9faed9efc7d3626ee6f505db953b5022a79`. Branch: `codex/recovery-critical-05-quality-repair`. Date: 1 December 2026. Agent 02 owns global execution budgets/provider lifecycle; Agent 03 owns independent observable video defects. No waiting for those agents was needed to complete this investigation.

## Main conclusion

UNFLAT's policy conflates “no failure was returned” with “the required property was checked and passed.” Optional evaluator outputs feed an aggregate that can compensate for missing or weak correctness evidence. The system also has useful localized findings and repair primitives that are not fully connected to acceptance or executable repair scope.

**Incorrect gates and incorrect acceptance must be distinguished.** In the six committed competition traces, three outputs are renderer-only and three are evaluated once and rejected. All three evaluated candidates have all gates true, despite unavailable preservation/OCR and, for two, semantic evaluation. None of those six artefacts proves an incorrectly accepted final video. Separately, deterministic mocked cases demonstrate that the baseline can actually accept with missing vision, unreported required objects, ignored critical semantic findings and invalid child lineage. These are verified policy/contract defects, not claims about unseen hackathon runs.

The smallest recovery is an explicit check-state contract, a required-check registry, typed repair scopes, and candidate eligibility/verification around the existing loop. Reuse vision corrections, semantic compositing, current traces and generation reuse. A new evaluator-agent hierarchy or scientifically unsubstantiated score formula is unnecessary. **Do not lower the 0.72 threshold to manufacture passes.**

## Sources and method

Exact source references throughout use this baseline; function names and one-based lines identify relevant paths:

- [Policy](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/core/policy.py), [pipeline](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/core/pipeline.py), [contracts](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/core/schemas.py), `core/modules.py`, `core/trace.py`.
- [Vision adapter](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/vision/engine.py), `vision/{physics,cinematography,correct,schemas}.py`, `vision/semantic_bridge.py` integration references.
- [Semantic evaluator](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/semantic/core_adapter.py), [repair](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/semantic/repair.py), `semantic/{apply,compositor,protection,models,tracking,targeted,multimodal}.py`.
- [OCR](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/textcheck/__init__.py), [generation repair targeting](https://github.com/kwerui/no-slop-allowed/blob/8af2b9faed9efc7d3626ee6f505db953b5022a79/creative/__init__.py), `rendering/qc.py` and existing rendering/text handoff boundaries.
- All six `outputs/*/traces.json`, supplied hidden briefs and `SUBMISSION.md`; existing `tests/test_core.py`, semantic integration/repair tests and fixtures. This report does not repeat Agent 03's video-forensics measurements.

Executed [05_reproduce.py](evidence/05_reproduce.py), with [saved results](evidence/05_reproduce.json): 24 named evidence cases, assertions, a six-trace reconciliation, mocked providers and tiny in-memory masks. Network calls are blocked and FAL/GX10 are disabled in the subprocess. Mock pipeline outputs are marker bytes, **not real or validated generated videos**. One existing small local editor fixture is used for semantic metadata/hash binding with injected analysis, not a real VLM judgment.

Local environment: Python 3.10.6, Pydantic 2.13.4, installed NumPy/OpenCV. The repository declares Python ≥3.11. SciPy is absent, so full `vision.engine` import/numerical execution could not run; no dependency was installed. Vision `apply` was extracted unchanged using Python AST and executed with mocked schema/probe/render I/O; frozen severity was replayed from the saved LV-1 visual report. Those narrow results are not a full numerical vision integration test. Windows asyncio requires an internal loopback socket; the network-blocked harness ran outside the sandbox for that reason.

Also ran nine existing pure policy tests: `python -m pytest tests/test_core.py -q -k 'accept_when_everything_good or geometric_score or hard_gates or reject_when_no_revision or report_for_other or small_visual_issue or coverage_gate'` → **9 passed, 8 deselected**. One installed-plugin deprecation warning; no failure. The test asserting coverage is off by default passes because it documents current behavior; passing tests do not establish that behavior is suitable for production.

## Verified mathematics and missing-evidence behavior

Current `Q = gate_indicator × exp(Σ normalized_weight × log(max(0.05, dimension)))`. Visual weight 0.35, brief 0.25, preservation 0.25, engagement 0.15. Visual is an arithmetic mean of every returned check, including OCR/slop checks. Gates consider only visual `severity=fail`, preservation `status=lost`, and a brief threshold disabled by default. Confidence, expected check inventory, `unavailable_preservation`, `creative_findings` and technical QC do not determine eligibility.

The geometric mean penalizes weak dimensions more than a simple average, but is not a correctness proof. The 0.05 floor means zero advisory dimensions do not mathematically force Q to zero. Adding/removing checks changes the visual mean and makes scores across differing evaluator inventories incomparable. These weights and 0.72 are engineering starting values, explicitly uncalibrated in source, not scientifically validated creative measures.

| Deterministic case | Current gates | Q / outcome | Interpretation |
|---|---|---|---|
| Both reports absent | All true | 0.6000, revise if permitted | False successful gates; **not acceptance** |
| Semantics absent; visual 1.0 | All true | 0.717461, revise | Below default 0.72; do not claim this case accepts |
| Vision absent/empty; all semantic dimensions 1.0 | All true | 0.836282, accept | Actual reproduced false acceptance condition, including mocked end-to-end pipeline |
| No preservation entries, but two required elements | All true | 0.880112 with other dimensions 1.0, accept | Empty evidence is not “nothing lost” |
| Required logo unreported; shoe kept, other dimensions 1.0 | All true | 1.0000, accept | No completeness test against `plan.must_keep` |
| Brief coverage 0.3, other dimensions 1.0 | All true | 0.740083, accept | Optional numeric coverage can compensate for incomplete brief satisfaction |
| Semantic `creative_findings` contains critical identity fail | All true | 1.0000 under otherwise perfect reports, accept | Findings are retained by evaluator but ignored by policy |
| Required motion score 0.5/warn plus six perfect checks | All true | 0.974396 with perfect semantics, accept | Aggregate hides a non-executed required action |
| Saved LV-1 visual report plus mocked perfect semantics | All true | 0.906026, accept | Replay demonstrates insufficiency of the motion warning; not the historical verdict |
| OCR exception → info score 0.5/confidence 0; one perfect visual check | All true | 0.904214 with perfect semantics, accept | Evaluation failure becomes advisory evidence |

## Why no completed competition correction cycle is present

JSON pointers below identify `steps[name=decide].inputs/outputs.decision`; lineage counts come from the committed trace, not inferred from output filenames.

| Output | Available evaluation / revision evidence | Recorded remaining / slowest round | Verified conclusion |
|---|---|---|---|
| LV #1 | One lineage candidate; semantic and OCR timeout; Q 0.650038 reject; all gates true | -528 s / 788 s | No revision action, no correction step |
| LV #2 | Renderer-only creative trace, no Core decision | Not recorded | Cannot establish completed evaluation or repair |
| LV #3 | One candidate; semantic and OCR timeout; Q 0.660791 reject; all gates true | 116 s / 484 s | `116 < 1.2×484+30 = 610.8`; revision guard prevents next round |
| Event #1 | Renderer-only creative trace, no Core decision | Not recorded | Cannot establish completed evaluation or repair |
| Event #2 | One candidate; OCR timeout; Q 0.698450 reject; all gates true | -997 s / 509 s | No time for a new round under current guard |
| Drake #1 | Renderer-only creative trace, no Core decision | Not recorded | Cannot establish completed evaluation or repair |

No `apply_visual` or `repair_semantic` steps are present. The three Core decisions have `next_action=null`. For the two negative-time runs, no revision fits even before considering the conservative guard. The renderer-only traces and submission narrative say runs aborted after rendering; that explains the documented absence of evaluation, but original run logs are needed to establish exact lifecycle/CPU/provider causes. Scheduling comments, claimed queue congestion and post-render timeout explanations are evidence to reconcile with Agent 02, not independently verified causes here. There is no evidence that a semantic/vision repair was attempted and then failed during these six submissions. The inability to repair follows lack of time/evidence in these records, while repair contract defects below would also matter once a round is actually attempted.

## Critical quality/repair defect register

P1: can defeat required correctness or meaningful repair. P2: materially harms comparison, localization or repair efficiency. Confidence is confidence in the stated code/reproduction, not in an unseen historical cause. Each proposed regression is a future expected-behavior test; the saved harness deliberately reproduces current defects.

### QUA-001 — Missing reports create successful gates and can produce acceptance

- **Severity/confidence:** P1 / high.
- **Source:** `core/policy.py:38–64,110–130` (`dimensions`, `gates`, `decide`); `core/pipeline.py:62–80,161–183` (`_measure`, error handling).
- **Expected → actual:** Required measurements must be verified. Absent/empty vision or semantics yields true absence-based gates and neutral scores; missing vision plus strong semantics accepts at Q 0.836282. Missing semantics alone does not accept at the default threshold.
- **Verified root:** Boolean absence tests have no NOT_VERIFIED state or required-check inventory. Evaluator timeout/wrong candidate is converted to `None`, then reused as neutral evidence. Missing evidence can route to fresh creative generation instead of reacquiring evidence.
- **Minimal fix:** Typed check states and required checks; missing required checks block certification, preserve candidate, and trigger bounded measurement/reconciliation rather than regeneration. Optional ratings stay absent.
- **Regression:** `missing_both`, `missing_semantics`, `missing_vision`, `empty_vision`, `missing_vision_pipeline_accepted` in evidence. Future missing-report cases return NOT_VERIFIED with no certified acceptance.
- **Acceptance:** Zero accepted candidates with an applicable required check absent, timed out, wrong-source or malformed; preserve explicit distinction between unknown and failed.

### QUA-002 — Required brief/preservation coverage is incomplete and compensable

- **Severity/confidence:** P1 / high.
- **Source:** `core/policy.py:32,42–64`; `semantic/core_adapter.py:80–114,183–251`; `core/schemas.py` Plan/SemanticReport.
- **Expected → actual:** Every required fact/object gets evidence. `gates` does not use `plan.must_keep`; omitted objects are not checked. `preservation=[]` scores 0.6, while a single kept shoe makes the preservation dimension 1.0 even if a required logo is missing. Coverage 0.3 can accept at 0.740083. Initial semantics correctly reports no local reference, but Core treats that as success.
- **Verified root:** No item-level completeness gate; brief coverage gate disabled. Mask pixel sameness against a parent is not brand identity against an approved reference. Measurement only consumes in-memory `SemanticLayer` objects, while repair can return `semantic_layers_uri`; manifest loading is not wired into measurement.
- **Minimal fix:** Required fact/identity registry from supplied brief + approved visual references, per-item states, explicit NA for genuinely absent requirements. Reuse checked layer loader and bind masks/source/reference hashes; do not invent an initial reference or infer preserved identity from captions. Keep numeric brief coverage advisory.
- **Regression:** `preservation_missing`, `required_logo_unreported`, `brief_coverage_0_3`, `semantic_unavailable_preservation`. Add a valid serialized-mask remeasurement integration test before implementation acceptance (not claimed executed here).
- **Acceptance:** Every required fact/object accounted for; any missing evidence → NOT_VERIFIED, observed contradiction/loss → FAIL. No unrelated visual/engagement score compensates.

### QUA-003 — Motion warnings and weak aggregate scores do not enforce intended action

- **Severity/confidence:** P1 / high for mapping; artistic intent is a requirement input, not inferred solely from pixels.
- **Source:** `vision/engine.py:300–340,617–655,797–805,917–927,1003–1016`; `vision/cinematography.py:338–345`; `core/policy.py:40,53–56`.
- **Expected → actual:** A rotating hero must rotate; a deliberately held photograph need not. Static ratio 1.0 produces motion 0.5/warn; high other checks can accept. The penalty is applied to videos regardless of intended stillness, while `_intent_from_plan` merges all camera strings into one global camera intent and does not model required subject action.
- **Verified root:** Intent lacks shot-level subject/camera/graphic modality; severity is score-based and capped, so geometry/composition can mask a missing required action. The frozen detector is useful evidence, not a universal creative verdict.
- **Minimal fix:** Agent 01 supplies explicit shot modality/action/end-state; compare actual motion to that contract. Mandatory motion criterion only where required; deliberate still/graphic treatments allowed. Do not make all frozen videos fail or force meaningless camera movement.
- **Regression:** `required_motion_warning`, `saved_static_vision`, `saved_static_policy_with_mock_semantics`; future paired held-photo and required-rotation fixtures differ in applicability/outcome despite identical frozen metric.
- **Acceptance:** Required action cannot pass through unrelated scores; intentional stillness has a recorded PASS/NA decision appropriate to the action requirement. Agent 03 validates observable motion labels and detector sensitivity.

### QUA-004 — OCR drops symbols and converts unavailability into harmless ratings

- **Severity/confidence:** P1 / high.
- **Source:** `textcheck/__init__.py:104–121,143–173`; `core/pipeline.py:83–97,168–170`.
- **Expected → actual:** Critical copy matches the supplied facts, not just a generated plan. `$4,000` and `£4,000` have similarity **1.0** after normalization removes symbols. OCR exception returns score 0.5, `info`, confidence 0; no backend/remote asset may return no checks; pipeline timeout returns `[]`. Only the middle frame of planned captions is checked; in-scene text and brief-versus-plan correctness are different obligations.
- **Verified root:** ASCII word normalization destroys factual distinctions; generic similarity thresholds and unavailable/error paths lack explicit states. Policy ignores zero confidence and no required text inventory exists.
- **Minimal fix:** Exact normalized comparison for critical symbols, currency, amounts, URLs, names and approved wording; tolerant matching only for noncritical prose. Distinguish overlay spec validation against brief, rendered copy presence/legibility over its interval, and generated-scene lettering. Unknown OCR is NOT_VERIFIED; reuse deterministic overlay text/rendering rather than regenerating images for typos.
- **Regression:** `currency_ocr_similarity`, `ocr_error_check`, `ocr_error_policy`. Add beginning/middle/end overlay fixtures with a one-frame typo or clipped glyph; no paid OCR required for string/renderer-contract tests.
- **Acceptance:** Zero missed currency/required-name contradictions in fixtures; absent/unavailable OCR never marks required text PASS. Text correction submits zero image/video generation jobs unless the source scene itself is the target.

### QUA-005 — Structured critical semantic findings are ignored; uncertain artistic/physics evidence lacks eligibility meaning

- **Severity/confidence:** P1 / high for ignored findings; uncalibrated VLM truth remains uncertain.
- **Source:** `semantic/core_adapter.py:130–181,217–251`; `semantic/multimodal.py:101–157`; `core/policy.py:50–130`; `vision/engine.py:917–927,1079`.
- **Expected → actual:** A localized critical brand/identity finding changes verification/repair state. Semantic evaluator validates shot/time/evidence and returns `creative_findings`, but policy neither gates nor routes them. An injected retained critical finding with otherwise perfect dimensions accepts at Q 1.0. Vision exports physical status/confidence but Core primarily consumes check severity; severe physics failure requires VLM-confirmed severe slop plus low score.
- **Verified root:** Rich evaluator extra fields are disconnected from the decision contract. Scalars cannot express missing temporal/identity evidence. A still contact sheet alone cannot establish temporal physics or engagement; source correctly labels creative calibration unverified, so blind trust in those labels would also be wrong.
- **Minimal fix:** Adapt existing findings into typed checks. High-confidence deterministic factual violations FAIL; unconfirmed model allegations request corroboration/NOT_VERIFIED if mandatory. Keep originality/story/appeal as artistic observations; no blanket hard gate on subjective “slop.” Localize relevant identity/physics evidence with method limits.
- **Regression:** `semantic_critical_finding_ignored` and `semantic_unavailable_preservation.findings_retained`. Future critical identity evidence cannot coexist with certified acceptance until resolved; low-confidence aesthetic dislike alone cannot veto a deliberate style.
- **Acceptance:** No validated critical finding silently discarded; every ignored/NA finding has a reason and evidence policy. Missing physics support is never fabricated as a successful physical validation.

### QUA-006 — “Repair drifted object” routes to an operation that locks that object unchanged

- **Severity/confidence:** P1 / high, synthetic pixel reproduction.
- **Source:** `core/policy.py:93–98`; `semantic/repair.py:118–161,172`; `semantic/apply.py:60–100`; `semantic/compositor.py:24–45`.
- **Expected → actual:** Wrong hero is corrected toward an approved identity. Router names the drifted hero as target, while semantic repair resolves it as a locked mask and replaces only background pixels. Synthetic green/wrong hero remains green, despite zero local protected-pixel delta; reference hero was red. A preservation check passes because it compares to the wrong current hero.
- **Verified root:** Target-of-change and target-of-protection are conflated. The existing operation is valid for background repair around an already correct protected object, not for repairing that protected object's identity.
- **Minimal fix:** Separate `edit_mask` from `protect_masks`, require an approved identity reference and operation-specific preconditions. For identity drift, restore/recompose approved hero or regenerate its shot/keyframe with reference conditioning; do not promise that locking drifted pixels repairs them. Reuse existing compositor for correctly scoped background edits.
- **Regression:** `drifted_object_locked_repair`: unchanged wrong target and zero changed protected pixels. Future identity repair must improve against approved reference while non-target masks remain invariant.
- **Acceptance:** A background-only operation cannot be selected to repair pixels it must preserve. Local preservation success is never mistaken for identity restoration.

### QUA-007 — Non-executable or ambiguous repairs broaden scope silently

- **Severity/confidence:** P1 / high for control path; historical use unverified.
- **Source:** `core/policy.py:76–107`; `core/pipeline.py:125–149`; `creative/__init__.py:150–160`; `semantic/repair.py:118–160`.
- **Expected → actual:** Required resources/capabilities are checked before choosing a minimal operation. Semantic repair requires aligned masks/background; failures fall back to fresh Creative rendering. Product/check names are not exact scene IDs; `_regen_set` then defaults to every shot. The harness reproduces `render → semantic failure → render` and ambiguous `geometry` targeting both fixture shots.
- **Verified root:** `NextAction` contains free-text route/targets, no edit stage, resource preconditions, capability response or explicit scope expansion. Missing evaluator evidence is not distinguished from a source-media defect.
- **Minimal fix:** Operation capability/precondition query before execution; exact shot/stage targets and explicit protect set. Unsupported operation returns NOT_EXECUTABLE with evidence and proposed alternatives; no automatic broad paid fallback. Agent 02 admits any separately selected alternative under existing authorization/budget.
- **Regression:** `semantic_failure_fresh_render_fallback`, `ambiguous_repair_targets`. Future missing-mask operation produces no generator submission; unknown scope requires explicit full-cut intent or returns an actionable error.
- **Acceptance:** Every executed operation belongs to declared targets and authorized capability; no failed minimal repair silently mutates unrelated shots/layers/audio.

### QUA-008 — Vision corrections discard handles required for later preservation/reuse

- **Severity/confidence:** P1 / high for function behavior, reproduced with isolated baseline function and mocked I/O.
- **Source:** `vision/engine.py:1086–1167` `apply`, particularly `params={...}` at 1153; `creative/__init__.py:150–175`; semantic measurement/repair parameter resolution above.
- **Expected → actual:** A corrected child retains immutable source/asset graph provenance, with explicit transform invalidations. `vision.apply` builds a new params dictionary that omits parent's `creative_dir`, `semantic_layers_uri`, source binding and rendering metadata. Later targeted generation can reroll all shots, and masks may become unavailable.
- **Verified root:** Correction metadata replaces lineage/provenance rather than extending a checked asset graph. Blindly copying old masks would also be wrong after a crop/warp.
- **Minimal fix:** Preserve immutable graph/source handles, add transform provenance and explicitly remap/invalidate masks and overlay coordinates. Retain unaffected asset hashes; require rebind after spatial edits. Do not keep stale serialized coordinates as though valid.
- **Regression:** `vision_apply_drops_provenance` reproduces missing handles using mocked render/probe. Future no-spatial grade retains graph IDs; crop remaps/invalidates masks and retests protected regions.
- **Acceptance:** Every child has resolvable source/asset lineage; stale spatial bindings are NOT_VERIFIED, unaffected non-spatial assets remain hash-identical. Full numerical vision integration remains to run in supported environment with SciPy.

### QUA-009 — Pipeline accepts malformed child lineage and does not verify targeted improvement

- **Severity/confidence:** P1 / high.
- **Source:** `core/pipeline.py:151–183,191–199`; `core/policy.py:110–124`; `core/schemas.py` Candidate/Decision; `vision/engine.py:568–589` standalone correction verification.
- **Expected → actual:** Fresh child ID, exact parent/plan/brief, source hashes and target resolution are prerequisites. Mock repair child reuses parent ID and supplies wrong parent/plan/brief; pipeline accepts it with matching scalar reports. Policy does reject wrong report candidate IDs (useful existing behavior), but that does not validate candidate lineage. Core remeasures children, yet does not require that the original defect was removed or non-target content preserved. Standalone vision correction verification uses its own aggregate/new error codes, not independent creative evidence.
- **Verified root:** Candidate validation is schema-shaped, not relationship/operation-shaped. “New aggregate passed” substitutes for operation-specific postconditions.
- **Minimal fix:** Enforce lineage/source/operation invariants before measurement; compare exact targeted checks and regression checks on preserved content. Keep all reports tied to output hashes/config versions, not ID alone.
- **Regression:** `invalid_child_accepted`. Add same-hash/no-op repair and target-still-failed-but-global-score-up fixtures; rejected child never replaces certified incumbent.
- **Acceptance:** Zero malformed or stale children promoted; target defect is resolved or measurably improved under declared tolerance, no new critical defect, preservation verified. No internal score increase alone proves repair success.

### QUA-010 — Rollback ordering conflates measurement count with eligibility/comparability

- **Severity/confidence:** P2 / high for rank result; fallback desirability is a product policy choice, not an observed false acceptance.
- **Source:** `core/pipeline.py:41–49` `Entry.rank`, `176`, `203–236` `_package`.
- **Expected → actual:** A certified incumbent and an explicitly failed/unverified fallback have separate states. Current rank first maximizes number of reports, then Q/gates/newness. A fully measured known-lost candidate outranks a partially measured candidate with Q 0.836282. Neither should be certified under the proposed policy; this test does not establish that the partial candidate is better or safer. Newer candidate wins score ties without no-op/uncertainty checks.
- **Verified root:** No comparable check profile, eligibility tier or independent improvement relation. `_package` labels rejected exports “best available (not accepted),” which is honest and must be retained; file existence is not acceptance.
- **Minimal fix:** Separate certified incumbent from best-effort artefact. Compare only candidates with compatible evidence/config and required-check eligibility; keep failed/unverified outcomes explicitly labelled. If none qualify, return no certified result while optionally exporting a clearly failed/unverified best effort.
- **Regression:** `rollback_prefers_complete_failed_candidate`; existing rollback test passes and remains useful. Add fully eligible-vs-ineligible, incomparable checks and score-tie/no-op cases.
- **Acceptance:** Failed/unverified candidate cannot overwrite a certified incumbent; fallback state cannot be mistaken for acceptance. Product defines fallback preference without inventing quality certainty.

### QUA-011 — Repair stopping is not operation-specific and patience is evaluated one iteration late

- **Severity/confidence:** P2 / high for local logic; global scheduling diagnosis delegated to Agent 02.
- **Source:** `core/pipeline.py:130,176–190`; `core/policy.py:29–31`.
- **Expected → actual:** Estimate selected minimal repair plus verification; stop promptly when it cannot improve. `can_revise` uses slowest whole round rather than the selected repair, so a cheap text/grade operation may be excluded by generation time. `no_gain` is checked before incorporating current outcome; `patience=1` with identical scores executes three total candidates (two no-gain revisions), rather than stopping after the first failed improvement. No-op hashes/target-resolution progress are absent.
- **Verified root:** Scalar progress and generic round timing govern all operations; update order lags. The slowest-round guard was intentional deadline conservatism, not proof of a defective global scheduler.
- **Minimal fix:** Compute current target-specific improvement first, then stopping decision. Ask Agent 02 for admission of operation estimate + verification reserve; use explicit attempt caps/no-op fingerprint. Do not implement a second global budget manager here.
- **Regression:** `patience_one_rounds=3`; future `patience=1` stops after one unsuccessful repair attempt. Cheap-repair admission tests use mocked Agent 02 estimate/decision, not real provider calls.
- **Acceptance:** No extra attempt after patience/no-op stop; every admitted repair reserves its verification and rollback allowance; no new generation is launched just because evidence is missing.

### QUA-012 — Technical correctness is not a mandatory acceptance gate

- **Severity/confidence:** P1 / high for contract behavior; historical false acceptance not established.
- **Source:** `core/policy.py:50–130`; `core/pipeline.py:159–191`; Candidate rendering metadata in `creative/__init__.py:224–226`; `rendering/qc.py` technical checks.
- **Expected → actual:** Known technical QC failure cannot be certified by high creative ratings. Mocked pipeline candidate carries `params.render.qc.technical_pass=false`, but perfect measurement reports yield acceptance. Marker bytes are intentional mocks; this is not a claim that real decoding of invalid bytes passed. Saved LV-1 has technical_pass false but was rejected, so it is not evidence of an accepted technical failure.
- **Verified root:** Technical status is metadata, not an independently required check in Core. A renderer's previous boolean also needs source binding; it should not be blindly trusted.
- **Minimal fix:** Adapt existing renderer QC and final-byte decode/stream checks into mandatory typed states tied to output hash. Fail/unknown blocks certification; artistic score remains separate.
- **Regression:** `technical_qc_false_accepted`; future false/absent/stale-hash QC cannot pass, while valid same-hash output may reuse its verification.
- **Acceptance:** Every certified output has applicable technical PASS checks on exact final bytes and no critical mismatch. Do not re-encode solely to satisfy a score.

## Minimal evaluation design

Retain current evaluators; normalize their evidence rather than replacing them. A small `CheckResult`/required-check reducer can be implemented in Core schemas/policy. Technical and semantic correctness determine eligibility; artistic ratings help choose among eligible candidates and diagnose creative weaknesses.

### Explicit states

| State | Meaning | Effect on applicable mandatory check |
|---|---|---|
| PASS | Defined requirement verified on exact candidate/reference with sufficient evidence | Satisfies that check only |
| FAIL | Observable contradiction/defect exceeds declared tolerance | Blocks certification; create localized defect |
| NOT_VERIFIED | Missing, timeout, unsupported, stale, ambiguous, insufficient confidence or invalid evidence | Blocks certification; acquire evidence/resolve dependency, do not presume failure or success |
| NOT_APPLICABLE | Check genuinely outside agreed brief/modality, with applicability reason | Permitted only when the required-check registry allows it; evaluator cannot waive a mandatory requirement |

Required-check inventory is determined before evaluation from supplied facts, modality, critical overlays and approved references. An evaluator cannot improve Q by omitting a difficult check. Low confidence is not an invented 0.6; absence does not become an artistic rating. A tentative VLM assertion is not automatically a factual FAIL; corroborate or mark mandatory property NOT_VERIFIED. A deliberate artistic choice can be applicable-but-passing without high numeric appeal.

### Proposed mandatory checks

| Check family | Deterministic/grounded evidence | Applicability / failure rule |
|---|---|---|
| Media integrity and delivery | Decode, duration/streams/format, actual final hash, existing renderer QC | Every output; known corrupt/invalid delivery FAIL, missing proof NOT_VERIFIED |
| Critical brief facts | Source fact IDs → overlay/scene claims, exact currency/names/amounts | Required supplied facts; wrong claim FAIL. Numeric VLM coverage alone cannot satisfy |
| Critical text/marks | Approved text/graphic spec, render binding, interval visibility/legibility, OCR corroboration | Where required; currency/URL identity exact, uncertain reading NOT_VERIFIED; scene gibberish assessed separately |
| Hero identity/brand | Approved reference IDs/hashes and localized comparison, not caption evidence | Every declared recurring/required hero. Missing reference NOT_VERIFIED; real change FAIL; different intended objects explicitly allowed |
| Intended motion / temporal consistency | Shot action and end-state, frame/burst evidence, continuity/tracking | Required subject/camera/graphic action must occur; held-photo modality has no required generative action. Frozen ratio is a diagnostic only |
| Critical geometry/physical defects | Multiple temporal witnesses where needed, model applicability/confidence | Visible severe artifact harming brief FAIL; intentional surrealism allowed; insufficient temporal evidence NOT_VERIFIED if required, not “physically correct” |
| Protected assets/layers/audio | Input/unchanged output hashes, mask/timing alignment, pre/post pixel evidence, encoding tolerances | Every repair; exact source assets immutable, permitted transforms explicit. Pixel sameness is not brand authenticity |
| Candidate lineage and evidence binding | Unique child/parent IDs, plan/brief IDs, output/reference hashes, evaluator/version IDs | Every child; stale/duplicate/wrong relationships block evaluation/promotion |
| Required audio delivery | Stream/signal evidence and any explicitly required audible content | Silence can be intentional; do not infer music quality, voice correctness or synchronization from loudness alone |

Artistic observations remain separate: originality, brand-specific idea, hook/story/payoff, composition, rhythm, engagement and emotional impact. Preserve model confidence and evidence but do not label model engagement a measured viewer response. Keep legacy Q/0.72 for diagnostics/backward comparison during recovery; **no threshold reduction** and no new scientifically claimed weighting scheme. Calibrate artistic preferences against independent reviewers before changing policy.

### Minimal defect/check contract

Extend current VisualCheck/SemanticReport localization rather than introduce a new service. Suggested serialized shape:

```json
{
  "check_id": "critical-copy:s2:prize", "state": "FAIL", "required": true,
  "candidate_id": "child-id", "candidate_sha256": "sha256-of-exact-output",
  "reference_ids": ["brief:prize"], "reference_hashes": ["approved-reference-hash"],
  "scope": {"shot_ids": ["s2"], "time_s": [3.2, 5.4], "layer_ids": ["prize-overlay"], "region": null},
  "expected": {"text": "$4,000"}, "observed": {"text": "GBP 4,000"},
  "method": "fact-ledger-plus-rendered-copy", "confidence": 0.99,
  "evidence_refs": ["frame-evidence-id"], "evaluator_version": "version-id",
  "defect": {"id": "defect-id", "severity": "critical", "category": "factual_text",
             "diagnosis": {"status": "hypothesis", "cause": "wrong overlay spec", "evidence_refs": []}}
}
```

Illustrative IDs/text only, not a new measured event. Keep observer evidence distinct from causal diagnosis. Claim verified cause only when render spec/source mapping or a controlled replay distinguishes alternatives. Missing text could be wrong spec, clipping, wrong timing or OCR failure; “regenerate scene” is not a diagnosis. `required` is derived/validated by Core's registry, not trusted from evaluator input. Evidence IDs resolve to local bounded artefacts; redact credentials/signed URLs. NOT_VERIFIED requires a reason/retryability; NA requires an applicability reason. Existing extra fields offer a migration path, followed by typed validation.

## Practical repair loop and reusable operations

**Detect → diagnose → choose smallest executable operation → estimate risk/budget → execute immutable child → reverify target and preserved content → accept child or roll back.** If defect is unverified because measurement failed, the minimal operation is remeasurement or evidence acquisition, not a new video.

| Existing operation | Reuse boundary and preconditions | What it cannot promise |
|---|---|---|
| Renderer captions/graphics/timeline | Correct exact overlay text/timing and recompose approved assets; requires retained project/timeline | Native generated lettering cannot be surgically changed by editing a caption track that does not exist |
| `vision.correct.transform_frame_bgr`, `render_plan`; Core `vision.apply` | Deterministic exposure/WB, level/stabilize, crop/reframe/deletterbox; reuse per-frame plan with constrained shot/time scope | Cannot fix product identity, missing subject action or originality; full-cut transforms need explicit broader permission and remapped masks |
| `semantic.compositor.replace_background_frames`, `semantic.apply` | Matching source/background/frame timing and validated locked masks; source immutable, protected-region verification; existing audio remux checks | Cannot restore a hero that is itself locked and wrong; synthesized background does not recover hidden original pixels |
| `semantic.repair` layer serialization/validation | Safe local JSON/NPY loading, aligned masks and identity-risk rejection; require source binding; reuse instead of another mask format | Current API alone does not establish semantic identity correctness; some paths require assets absent by default |
| `creative.render` and exact shot reuse | Regenerate referenced keyframe/motion stage or targeted scene; preserve approved unrelated assets/audio, stable fingerprints | Current ambiguous targets/full reroll and motion-feedback omission require Agent 01 fixes before safe automatic use |
| `semantic.targeted` inpainting wrapper | Potential capability only after model/profile validation, proper edit/protect masks, explicit authorization and Agent 02 admission | A configured wrapper is not live-validated quality; no paid execution or automatic fallback authorized here |
| Existing Core remeasurement/traces | Remeasures child vision/semantics/OCR and records lineage/checkpoints | Does not currently prove target resolution, unchanged layers or independent creative improvement |

### Repair-operation contract

Keep existing callable slots behind a small typed operation envelope. Required fields:

- `operation_id`, executor/capability version, defect/check IDs, source candidate ID/hash, exact brief/plan/version.
- `operation`: `rerender_overlay`, `grade`, `reframe`, `stabilize`, `compose_background`, `restore_hero`, `regenerate_keyframe`, `regenerate_motion`, `regenerate_shot`, or `remeasure`; executor rejects unsupported operations.
- Exact shot/time/layer IDs; separate `edit_mask_ids` and `protect_mask_ids`; approved reference/source/mask hashes and timing transforms; `allowed_change_set` and `must_remain_unchanged`.
- Preconditions (inputs present, masks/source/reference aligned, source identity good where locked, capability available); diagnosis with verified/hypothesis state. Operation-specific postconditions and verification profile declared **before** execution.
- Estimate of affected asset count, cost range/unknown, expected duration, compute class, verification reserve, preservation risk and fallback alternatives. Agent 02's admission/remaining-budget token is authoritative; this layer does not create a second budget manager.
- Result `SUCCEEDED | FAILED | NOT_EXECUTABLE | INTERRUPTED`, actual attempt/outcome refs, new child ID/hash, changed/unchanged asset manifests, transforms, warnings and verification evidence. A completed job is not an accepted correction.

Do not execute without preconditions/admission. An unsupported repair produces an explicit result, preserving incumbent. Scope expansion (local edit → full scene/cut regeneration) is a new operation requiring its own checks/admission within existing user authorization; no silent fall-through.

### Preserving unaffected scenes and semantic layers

1. Retain immutable source/timeline/asset graph IDs, independent of final MP4 and `creative_dir` convenience paths. Hash assets before the edit; never overwrite originals.
2. Unaffected scene/audio/graphic assets remain byte-identical. Re-encoded final MP4 bytes need not match, so distinguish source-asset equality from final decoded pixel preservation.
3. For compositing, apply operation only within approved edit masks/time intervals. Compare protected pixels before encoding; after encoding use documented codec-aware tolerance plus identity checks. Existing zero-delta precheck and max-channel-delta-12 postcheck are implementation tolerances, not scientifically validated perception guarantees.
4. Crop/warp/retime requires explicit transforms for masks, tracking, overlay coordinates and synchronization; invalidate uncertain bindings. Do not copy stale masks unchanged merely to keep a field present.
5. Hero identity validation refers to an approved anchor, while invariance validation refers to the parent. A bad parent's perfect preservation is not correction. Recheck the edited target and critical boundary frames, plus regression checks on all untouched requirements.

## Candidate selection, verification and stopping

- Validate unique child ID, exact parent/brief/plan, source/reference manifests and expected transforms. Refuse stale/duplicated output evidence. Keep candidate creation, verification and certification separate.
- Maintain a **certified incumbent** and a **best-effort diagnostic artefact** separately. Unknown/failed candidate may be exported with that status; it cannot replace a certified incumbent or be described as accepted because `final.mp4` exists.
- Require all applicable mandatory checks PASS, permitted NA reasons valid, no critical unresolved finding. Compare scores only under the same check inventory/evaluator version/reference/intent, or remeasure both sides. Do not reward extra easy checks or missing hard checks.
- A repaired child must resolve the target FAIL, or meet a predeclared measurable intermediate improvement while remaining uncertified; no new critical regression and unchanged assets verified. Low-risk no-op/image-identical output cannot be progress solely because an evaluator score changed.
- Preserve incumbent on failed/unknown verification, execution failure, invalid lineage or no-op. If neither candidate is eligible, report that explicitly instead of inventing a winner with a neutral score.
- Stop on no executable repair, unresolved required evidence, repeated same defect/no-op, exhausted operation attempts/patience, achieved target, or Agent 02 budget denial. Update current progress before deciding to attempt again. Reserve measurement/packaging/rollback allowance with Agent 02; do not consume all available time generating another candidate.

## Independent before/after verification protocol

Use the same pinned briefs/references and archived baseline films. Agent 03 supplies observable defect IDs/time windows and intended-motion labels; Agent 01 supplies accurate source/shot/reference lineage. Do not rerun forensics or assume internal Q is ground truth here.

1. Establish an offline challenge set: currency mismatch, missing/incorrect logo, deliberate held photograph, required-action still, corrupted media, absent evaluator, unbound masks, bad lineage, protected-region mutation and a corrected overlay. Use existing synthetic semantic fixtures and mocked providers. Each case has known expected check states and repair scope. Keep a held-out subset for evaluation logic changes.
2. A change passes deterministic correctness only when all required classifications and target/preservation postconditions are correct; expected unknown remains NOT_VERIFIED. Zero false certified passes on this critical-defect set, zero paid calls and zero mutations to protected fixture assets. Cases are engineering regressions, not population-level statistical guarantees.
3. For real repaired output, run the same independent Agent 03 protocol on original and child, with frozen tool versions/thresholds, full factual checks and actual audiovisual inspection. If the repair changes timing/scale, remap defect windows explicitly; do not hide a problem by moving it outside sampled time.
4. Three blind reviewers use randomized before/after ordering, identical playback conditions and no Q labels. Judge target resolution, brand specificity, narrative clarity, temporal consistency, typography, sound and overall effectiveness with N/A/unassessed allowed. Mandatory facts/identity remain hard gates. Report individual votes, disagreement and sample size; no fabricated human results.
5. Proposed pilot acceptance: target critical defect resolved, no new critical defects, unchanged asset/layer checks pass; median overall rating improves by at least one point on a declared 1–5 rubric without a critical dimension regression. These are proposed operational thresholds, **not validated metric weights or proof of commercial effectiveness**. A purely deterministic typo fix may be accepted on exact-copy/preservation evidence without needing a new general creative score. Never accept because Q alone increased or the threshold was lowered.

No before/after generated-media preference experiment was executed. The synthetic repair test demonstrates a semantic contract failure and mask invariance; it does not demonstrate an improvement in a real commercial.

## Five highest-impact implementation tasks in dependency order

| Order | Task / defects addressed | Proposed ownership and files | Completion gate |
|---|---|---|---|
| 1 | Introduce required-check inventory and PASS/FAIL/NOT_VERIFIED/NA eligibility; keep artistic Q separate (QUA-001/002/012) | Core/evaluation owner: `core/schemas.py`, `core/policy.py`, report adapters; coordinate Agent 01 fact/modality fields | Missing/empty/stale reports, missing hero and technical failure can never certify; existing valid cases still pass without threshold reduction |
| 2 | Connect localized evidence, exact critical OCR and intent-aware motion/identity checks (QUA-003/004/005) | Quality owner: `textcheck/`, `semantic/core_adapter.py`, `vision/engine.py`; Agent 03 labels, Agent 01 reference/intent interfaces | Currency/brand/required-action fixtures detected; deliberate stillness/style not penalized as failed generation; creative findings not discarded |
| 3 | Define executable repair scopes/capability preconditions and edit-versus-protect masks; reuse existing operations (QUA-006/007) | Quality + Semantic/Rendering/Creative owners: `core/policy.py`, `core/pipeline.py`, semantic repair entry point, existing overlay renderer | Background repair cannot claim identity restoration; missing masks/ambiguous targets submit no generation; exact minimal operation selected |
| 4 | Preserve/remap provenance; enforce child lineage, target verification and incumbent selection (QUA-008/009/010) | Core + module owners: `core/pipeline.py`, `vision/engine.py:apply`, semantic manifest loader, generation asset graph | Untouched assets invariant; malformed/no-op/stale child rejected; certified incumbent survives failed/unknown child |
| 5 | Integrate operation estimates/stopping with Agent 02 and independent paired audit with Agent 03 (QUA-011 and all) | Core owns local progress/verification; Agent 02 owns global budget/admission; evidence/tests under recovery/owner suites | Patience fixed, verify reserve admitted, deterministic challenge set passes; real improvements independently confirmed, never solely by Q |

## Cross-agent interfaces and final reconciliation evidence

| Owner | Required interface/evidence; no waiting required during this investigation |
|---|---|
| Agent 01 — generation | Immutable brief fact ledger, shot modality/action/end-state, reference IDs/hashes, overlay specs, exact stage/shot repair targets, actual generated asset lineage and reuse hashes |
| Agent 02 — execution | Attempt/result journal with terminal/unknown states, lifecycle/cancellation outcomes, remaining global budget and operation admission including verification reserve; original run logs to reconcile negative time/renderer-only failures |
| Agent 03 — independent audit | Baseline final-video hashes, defect timestamps/severities, intended-versus-observed motion labels, typography/factual/identity evidence and independent before/after judgments; no model self-score as sole arbiter |
| Semantic/vision owners | Source/reference-bound localized evidence, confidence and applicability; supported operation capabilities and checked mask/timing transforms; numerical vision tests in a supported environment with SciPy |
| Rendering/backend/editor owners | Exact overlay/timeline assets, technical QC bound to final hash, immutable project/version manifest, committed source-versus-render distinctions and export mappings |

### Limits and blockers

No blocker to completing this report/logic investigation. Full numerical vision tests are limited by missing SciPy and the available Python 3.10 environment; AST/mocked I/O and saved-report replay are explicitly labelled. Existing live repair/inpainting quality, current provider schemas, original request journals and complete source assets remain unverified. No claim of a completed historical correction cycle, an accepted poor competition candidate, calibrated artistic weights or improved audience preference is made.

Implementation and real before/after evaluation require the shared interfaces and verified assets above. Existing independent forensics/generation reports should be reconciled by immutable evidence IDs at that stage; this branch does not modify or merge their files. Stop after investigation.
