# Louis Vuitton V2 recovery checkpoint

Baseline `d527dcc31f7b3aa38ef2cca3382d682a32722444`. Decision **NOT_READY** for controlled live production. The 18-second production and native editor exports completed offline. The rehearsal uses simulated inference, simulated uploads and measured fixture pixels. It establishes production-path behavior and technical delivery. Live quality remains unverified.

## Implemented against the V2 runbook

- **D1/D2/D3 and C2.** `core.evaluation.resolve_motion_anchor` resolves the same-shot approved opening and checks the on-disk bytes, recorded conditioning and approved keyframe evidence. `clip_report_plan` shares that eligibility decision with the no-call final-cut quote. `core.analyzers.default_evaluate` passes the resulting URI to the existing evaluator. Partial binding and missing checks are tracked independently. Confirmed failures survive fresh measurements on unchanged media. `creative.production.evaluate` reacquires missing or malformed evidence once with exact media/intent binding. Opening compatibility routes to keyframe composition through `creative.prompt_engine.repair.component_for_check`.
- **C1/B1/B3/B4.** `creative.shot_direction` validates a typed shared look and shot-scoped materials. `creative.planning` and HAPE use the same selected concept and track one optional same-intent staging candidate. Free-form alternative staging requires the admitted HAPE judge and a separate shot-scope verdict in its existing request. Legacy prompt compilation projects the same declared alternative, while runtime escalation requires HAPE semantic evidence. The frame-clock inventory is shared by motion cues and trim bounds. For generated subject-action shots on the production analyzer path, `creative.production.verify_interval_ending` samples the exact selected source frame, binds it to source and frame hashes and reuses the measured trim when it remains eligible. The final independent delivered-pixel check remains in force. The current LV fixture has camera-only motion and deliberate hard cuts.
- **A1–A4, F1, E1.** `creative.production.ShotRecoveryState` queues one shot-local escalation after the existing local ladder. A renewed or nested anchor rejection can replace the independently rejected keyframe and rebuild its dependent motion. Historical assets remain in the verified cache and the selected timeline uses active assets only. A checkpoint preserves a renewed anchor rejection for exact recovery after interruption. `shot_recovery_scopes` shares eligible scopes with route quoting and the read-only config checker. Later repair honors invalidated stages and preserves an approved anchor when the child only authorizes motion. Admission prices a conservative cold subgraph when a stage label cannot prove exact replay. This can refuse a restart that would fit on exact remaining cost.
- **E2/E3.** `core.policy.compatible_repair_batch` selects one creative, grade or whole-cut soundtrack transaction. Other mandatory failures remain pending. `core.requirements.visual_checks` only suggests motion correction for supported high-confidence temporal failures with evidence in one unblended generated shot. A defect within a dissolve or with ambiguous location remains blocking. A complete later-cut repair across all three operation classes is unverified.

## Recovery bounds

| Transition | Generation allowance | Evidence and request safeguards |
|---|---:|---|
| Initial stage | 1 per stage | Qualified route and exact approved reference/anchor. |
| Existing local ladder | Up to 2 extra per eligible stage | At most one validated prompt patch and one same-stage resample. A rejected dependency exits this ladder immediately. |
| Anchor refresh **or** alternate staging | At most 1 further submission per affected stage | One shared escalation per shot transaction. A refreshed anchor invalidates dependent motion. A declared alternate that preserves the opening can spend only the motion slot. New requests bind route, arguments, recovery source hash and active anchor. Journal replay retains existing Gateway safeguards and consumes no new submission. |
| Reacquisition | At most 1 additional attempt per asset evaluation | Preserve failures and use exact bytes and current request admission. |
| Selected ending | One sample per tried trim, with one possible final trim change | Per-sample evaluation and upload are quoted. The sample uses the renderer’s frame-clock filters. |
| Local transient render failure | One retry on the same render inputs | Same candidate deadline and no new media generation. |

In the accepted rehearsal, the creative admission report bound **507 requests**, **$11.96** total and **$0.80** per request under synthetic fixture rates. The wire recorded 32 simulated inference/evaluation operations and 38 simulated uploads. Those figures do not establish a live quote.

## Evidence inventory

Artifact locations are relative to the worktree sibling `lv-recovery-evidence/`. Media, saved responses, provider journal and private configuration are kept local.

| V2 case | Result |
|---|---|
| A | `v2-cli-final/` recovered an actual decoded collage marker before motion, then recovered a separate injected intra-clip scene change. |
| B | Production executor regression replaced the renewed rejected opening, bound motion to the replacement SHA, preserved sibling bytes, and repeated the run with no extra generation. The renewal was injected through the test evaluator. |
| C | Nested patch and fresh-motion paths propagate a rejected dependency to the same controller. A combined CLI fault at each nested boundary remains open. |
| D | Staging schema, canonical invariant projection, judge gate and bounded transition are implemented. The archived missing completed stitch is still a negative case. The actual stitch-bearing alternate is not demonstrated end to end. |
| E | Regression verified that a bound FAIL remains blocking and incomplete coverage creates a fresh eligible task. |
| F | Regression verified exact opening bytes are required for remeasurement and quotation. Wrong shots and changed bytes create no clip remeasurement task. Full synthetic evaluator replay of a stale report remains open. |
| G | Deferred. The fixture's adjoining shots declare intentional discontinuity, so mandatory boundary reacquisition was outside the active path. |
| H | Actual visual-report conversion and policy batching regression verified that isolated motion repairs exclude grade and soundtrack targets. |
| I | Real FFmpeg fixture checked the frame before and after a late ending marker. The 3-second trim without the ending was rejected and a later legal trim retained it. The test does not model a stitch. |
| J | `v2-cli-resume/` stopped with exit 130 after three captured motion responses, then resumed to acceptance with zero planner, image-generation or motion-generation submissions. Fresh evaluation and simulated uploads were performed. |
| K | `v2-cli-exhaust/` returned 1 when the collage remained defective, with no certified MP4. Prior persistent render-lock evidence is preserved in `b13-persistent/`. |
| L | `v2-cli-final/` recovered from collage, malformed evidence, internal scene replacement and a transient render lock. The exact combined A+B+D fault topology is still outstanding. |

Final fixture SHA-256 `c403e34bdae811899089914f75a880eae850207be1606b040b368cdafe551fba`. FFmpeg fully decoded 540 H.264 frames at 1920×1080, 30 FPS. Video and AAC both start at zero and are 18.000 seconds. The mandatory report and exact title OCR passed. `v2-editor/editor-project.json` reopened and validated through the existing editor importer, then the native compositor exported 540 frames with technical QC PASS and SHA-256 `669afb1c7ff332b387644b48730e48b328a8a44ddee7372d107d13e47a2dec59`. Local reproduction scripts are `v2-import-editor.mjs` and `v2-native-export.py`.

## Finding disposition

| ID | Disposition and source |
|---|---|
| B01, B02 | Partial. `ShotRecoveryState` closes the renewed-anchor dead end on the tested path. Complete semantic restaging and failure-exhaustion matrix remain open. |
| B03, B04 | Partial. Production wire detects the injected internal scene change. The exact trimmed ending checker has decoded-frame coverage. Calibrated rapid movement versus internal dissolve coverage remains open. |
| B05, B21 | Deferred. The exercised cut uses an approved soundtrack with no mandatory native foreground cue. |
| B06 | Open. `subject_ending` still scopes mandatory physical ending checks to subject action. Camera-only framing in this fixture has no independently verified terminal-appearance gate. |
| B07 | Deferred. Arbitrary evaluation failures without a supported scoped operation remain blocking. |
| B08 | Not reproduced. Renderer extends outgoing duration by the overlap and the active fixture has no mandatory continuity dissolve. |
| B09, B23 | Preserved. Renderer preflight and shared frame-clock tests cover incoming clear time and outgoing handles. |
| B10 | Deferred. The fixture contains no required environmental surface text. |
| B11 | Partial. The executor admits local recovery for invalidated stages on scoped children. Full later-round exhaust/rollback evidence is outstanding. |
| B12 | Verified for the exercised collage. Missing and malformed evidence still block. |
| B13 | Verified transient render-lock retry on this checkpoint. Persistent-lock evidence is preserved from the baseline. |
| B14 | Partial. Actual CLI interruption and replay plus scoped controller restart passed. Exact quote credits for all reachable transition branches and a process interruption immediately after an upstream replacement remain unverified. |
| B15 | Preserved. Last pure delivered frame across a dissolve remains independently checked by Core. |
| B16 | Deferred. No reference-bound still or source photo in the active plan. |
| B17 | Deferred for this cut. The required continuity boundary count is zero. Targeted same-cut reacquisition remains unsupported for an active mandatory boundary. |
| B18 | Partial. Both prompt paths project shot-local styling. Optional expansion's free-form locale boundaries lack end-to-end evidence. |
| B19, B20 | Implemented and focused-tested. Policy partitions batches. Visual targeting is restricted to reliable delivered intervals and supported operations. |
| B22, B28, B31 | Implemented and focused-tested. Shared exact-anchor eligibility, separate completeness, and no erasure of bound failure. Full stale-report measurement via CLI remains open. |
| B24 | Deferred. The fixture uses qualified push-ins. Static-versus-hold vocabulary was outside the exercised path. |
| B25 | Deferred. Empty approved references and no cross-shot identity dependency in the fixture. |
| B26 | Deferred. No explicit silence interval in the approved score. |
| B27 | Deferred. Structured HAPE is used. Optional creative expansion recovery was not demonstrated. |
| B29 | Verified routing of action-start compatibility to opening composition while retaining locked components. |
| B30 | Verified typed shared look and isolation of local environments and materials in compiler regressions. |
| B32 | Reproduced on the baseline. Matching incomplete evidence now gets one bound retry in the regression. |

## No-call admission

Evaluator fingerprint `7411295d96e87139bc8fd7db6734a3cca7b87bc20e9523bcc8ab242694970674`. `v2-live-no-call.json` denies the archived live configuration at the 1,200-second deadline because no route is admitted for `s1:keyframe`. A separate diagnostic with a relaxed deadline reaches the next gate and still rejects current-fingerprint upload, VLM and OCR pricing. This diagnostic does not change the production deadline. A verified live total and current balance were unavailable. Next steps are to obtain exact route latency evidence that fits the approved deadline and current evaluator price evidence, then resolve V2-C/D/F/L on the same offline CLI. There was zero inference spend and zero external media transfer.

## Reproduction

```powershell
python -m pytest -q --tb=short tests rendering/tests
python -m creative.experiments.lv_production_rehearsal --config ../lv-recovery-evidence/offline-v2-final-config.json --references K:/unflat-production/louis-vuitton-p0/references.json --out ../lv-recovery-evidence/v2-fresh --duration 18 --max-rounds 2 --budget-min 90 --fault lv-recover --render-lock transient
python -m creative.experiments.production_config --plan ../lv-recovery-evidence/b13-transient/louis-vuitton/plan-checkpoint.json --out ../lv-recovery-evidence/v2-live-no-call.json --max-rounds 2
```

For interruption use `--fault lv-resume` on a fresh output directory. After exit 130 repeat the identical command and output directory with `--resume`. The no-call command reads the originally approved production configuration via `SLON_CREATIVE_CONFIG`. It does not run inference.

## Takeover completion (regression, admission, final verification)

The work continued on top of Codex's uncommitted V2 implementation. Nothing was reset or reverted, and the implementation was not redesigned. `v2-python-full.log` had finished with 18 failed and 1378 passed. Each traceback was classified:

| Failure | Class | Resolution |
|---|---|---|
| `test_evaluation_contract::test_advertisement_passes_with_complete_evidence` | Outdated fixture | `_ad()` measures the clip against its real keyframe (`still.png`). It carries the anchor `MediaAsset` (URI, SHA-256, validation PASS, plan-bound keyframe report) and binds the motion asset through `keyframe_asset_id`, `keyframe_uri`, `source_hashes` and `conditioning`. New negative test: the same clip without its anchor is `NOT_VERIFIED` (`asset_coverage@s1` missing `provenance:keyframe@s1`). |
| `test_w2_evaluation` (8), `test_quality_gates`, `test_prelaunch_quality_gates` | Outdated fixture | Clip fixtures carry the complete generated-motion inventory. `default_evaluate` tests use real local motion bytes plus an approved anchor (`tests/eval_fixtures.approved_anchor`). They assert that remeasurement passes `keyframe_uri` equal to the anchor. Negative assertions were added for unanchored reports. |
| `test_creative_pilot`, `test_surface_production`, `test_visual_progression` | Outdated fixture evaluators | The pilot mock and the source-fixture evaluator bind `plan_hash` and their own evaluator identity. They also emit the full required inventory. The source fixture uses core's real `_video_technical`/`_references` measurements instead of scripted PASS. |
| `test_temporal_delivery` | Fixture defect | `hape_offline.FixtureEvaluator` derived the invalid family `event` for `event:*` checks; it now uses `action`, as `core.temporal_events` does. The decoded event measurement replaces the scripted stage entries instead of duplicating them. |
| `test_creative_production::test_cr_020_*` | **Genuine defect** (ordering race) | `render` raised the first shot error in shot order. When a later shot failed first, the root cause was masked by a sibling's drain-cancellation `TimeoutError`. The drain expiry is now `_DrainExpired`, and `render` raises the causal failure first. |
| `test_hape_integration::test_hape_026_*` | Outdated expectation | B4 requires the delivery-window cue on the legacy path too. The test derives the expected cue from `delivery_windows`/`motion_delivery_cue`. |
| `test_upstream_direction::test_scripted_brief_reaches_real_planner_and_hape` | Outdated expectation | Committed b99ec01 removed cross-shot continuity prose from generator prompts, and the V2 C1 contract keeps future-shot detail out. The match expectation names the next shot's subject, so the test now asserts it is absent from both shots' prompts and retained in the storyboard. |

### Live admission blocker

`production_config --plan` hard-coded `budget_s=1200`. Route admission requires `max_latency_s <= remaining/2`, so the keyframe route was refused at 20 minutes. The approved launch uses `--budget-min 90`, so the no-call quote now takes `--budget-min`; the default is unchanged at 20. No limit was relaxed. The config was rebuilt with the existing builder for the final fingerprint into `K:/unflat-production/louis-vuitton-v2/config`. The archived plan `plan_b7c37058225b` was used read-only, and its SHA-256 was unchanged before and after.

| Budget | Result |
|---|---|
| 20 min | Refused: `no admitted route for a1:keyframe` (reproduces the blocker) |
| 90 min, `max_rounds=2` | **Admitted**: 2,186 requests, $52.175 bound, $0.80 max per call; envelope $79.96 / 6,000 / $3.20 |

Evaluator `unflat-eval/2.4.0`, fingerprint `d1445b4a45ca3628ddf789f71dd117a26453480e304a745e6f2c60c1862a9c95`. `creative/production.py` is fingerprinted. The VLM/OCR/upload prices are the builder's recorded conservative constants and sources, stamped to the current fingerprint by the builder. They were not re-checked against live provider pages in this task.

### Final-implementation verification (offline, zero inference, zero external transfer)

The offline fixture config was re-stamped to the final fingerprint (`offline-v3-config.json`, labelled offline; production refuses it).

| Case | Command result | Evidence |
|---|---|---|
| A/L subset (collage, malformed evidence, internal cut, transient render lock) | `v3-cli-recover` exit 0 | MP4 `c403e34b…` (identical to v2): 540 frames, 1920×1080, 30/1, 18.000 s, AAC |
| K exhaust | `v3-cli-exhaust` exit 1 | `composition:single_frame@s1` exhausted; no final MP4 |
| J interruption | exit 130, then `--resume` exit 0 | Same MP4 SHA; resume made 0 planner, image or motion submissions (7 VLM and 4 OCR evaluations; 36 uploads replayed) |
| Native export | import, save, reopen, export | `v3-editor`: 540 frames, QC PASS, SHA `669afb1c…` (identical to v2) |
| B/C cross-stage | Focused regressions on final code | `test_v2_renewed_anchor_rejection_refreshes_only_one_shot` and nested-propagation tests pass; no CLI fault exists for B/C |

Full regression on the final tree: `python -m pytest -q --tb=short tests rendering/tests` gave **1397 passed, 10 skipped, 0 failed**, exit 0 (`v3-python-full.log`). JS suites were not re-run because the editor import/export contract is unchanged; the native export is byte-identical.

### Decision: NOT_READY_FOR_CONTROLLED_LIVE_TEST. Exact remaining blockers

1. **V2-D, alternative staging end to end.** The schema, validation, projection and judge gate exist. No CLI scenario drives the shot-2 "stitch missing" failure through the declared same-intent alternate to a decoded, newly completed stitch and full mandatory PASS. The smallest task is a `--fault lv-stitch` rehearsal scenario on the existing wire, plus an LV fixture plan carrying one `execution_alternatives` entry.
2. **V2-B/C/L at CLI level.** Renewed-anchor refresh and nested propagation are verified only by focused executor regressions. The smallest task is one `--fault` that rejects the accepted anchor on its pre-motion re-check, in the combined A+B+D run.
3. **V2-F via CLI** (stale final clip report remeasured through `default_evaluate` in a full run). Covered by unit regressions only.
4. **Evaluation pricing provenance.** VLM/OCR/upload prices in the rebuilt config are the builder's constants. The operator must confirm they are current before any launch.
5. Unchanged deferrals: B05/B06/B07/B10/B16/B17/B21/B24–B27, as listed above.

No paid inference, uploads or launch were performed. A fresh planner plan must be re-admitted before media generation.

## Controlled live preparation (staging judge, stitching recovery, re-admission)

Offline only: no paid inference, uploads or launch.

### Staging-only semantic judge

- `HapeSession.staging_judge_route` is used only by `prepare(..., alternative=...)`. Ordinary structured preparation
  keeps `judge_route=None` and stays deterministic, with no provider call (`test_ordinary_structured_prepare_stays_deterministic_with_a_staging_judge`).
- `agent/cli.configure_structured_hape` opens the session with `route_selection.staging_judge_route(planning_model)`.
  The route is admitted only from the `hape_staging_judge` pricing entry: the planning model, endpoint `openrouter/router`,
  a conservative request upper bound, `max_output_tokens <= 4096` and `max_input_bytes <= 128 KiB`. Without the entry,
  staging stays unauthorized and the recovery ladder ends as before.
- The call goes through the shared Gateway (`operation=hape.verify`, priced `cost_estimate_usd`). A request larger than the
  admitted input envelope is never sent (`JudgeRoute.max_input_bytes`), and the judge answer leaves the atoms UNKNOWN.
- Admission: `HapeSession.exposure(..., staging)` adds `evaluation/hape.staging_verify` per declared staging stage
  (`production.staging_judge_stages`). The whole-run quote reserves 2 calls (opening and motion) per refreshable
  generated shot per round.

### Defect found by the end-to-end scenario

`_generate` called the keyword-only `verify_interval_ending` positionally. Any generated shot with a subject ending
crashed with `TypeError` after a passing evaluation. The live LV run would have failed on its first such shot. The
call is now keyword-based, with a regression in `test_v2_selected_ending_uses_the_actual_frame_and_refuses_late_completion`.

### End-to-end stitching recovery (`--fault lv-stitch`, actual production CLI)

`python -m creative.experiments.lv_production_rehearsal --config offline-v5-config.json --references
K:/unflat-production/louis-vuitton-p0/references.json --out v4-cli-stitch --duration 18 --max-rounds 2 --budget-min 90
--budget-usd 79.96 --fault lv-stitch` ended with exit 0.

- Fixture planner (labelled) shot s1: the original action "a needle draws waxed thread through the leather". The
  ending "A newly completed ivory stitch sits taut beside the brass rivet." One `same_intent_staging` alternative,
  with the same opening and no anchor refresh.
- The fixture Veo completes the stitch only when the prompt carries the declared staging cue. The real optical-flow
  evaluator and the fixture VLM (answering from decoded pixels) reject the first sample, then the HAPE path, then the
  fresh sample (`action:s1` FAIL, `end_state:s1` FAIL). The restage escalation made exactly one staging-judge call
  (atoms plus `shot-scope`). The staged motion was accepted with `action:s1`, `end_state:s1` and `delivered_end_state:s1` PASS.
- s1 used 4 motion requests (cap 1 + 2 + 1). Prompt mode `structured_staging`. The staged prompt keeps the original
  action, ending, camera, framing and delivery window, and adds only the declared cue.
- Final cut: `final.mp4` SHA `d1caec7f…`, 1920×1080, 30/1, 540 frames, 18.000 s; accepted and certified in round 1.
- Earlier attempts are kept (`v4-cli-stitch-attempt1..4`). In attempts 1–3 the fixture clip did not yet carry
  measurable subject motion and localized action answers. The validators rejected it correctly and were not changed.
  Attempt 4 exposed the `TypeError` above.

### Pricing (verified 2026-12-05) and rebuilt configuration

| Route | Provider rate | Config bound |
|---|---|---|
| flux-3.1 edit / t2i | $0.06 per image (2K) | $0.06 |
| Veo 3.1 1080p 4/6/8 s | $0.20/s silent, $0.40/s with audio | $0.80/1.20/1.60; audio $1.60/2.40/3.20 |
| Sonnet 5.5 planning | $2/$10 per M ($2.20/$11 on some providers) | $0.70 (was $0.64) |
| Sonnet 5.5 staging judge | same | $0.13 (32 KiB in, 1,200 out, ×1.5) |
| Haiku 5.5 VLM | $0.10/$0.50 per M ($0.11/$0.55) | $0.017 (was $0.015) |
| Florence-2 OCR | $0 per compute second | $0.005 |
| sam-3 video-rle / sam-audio / listen | $0.005 per 16 frames / $0.05 per 30 s / Gemini 3.8 flash | $0.075 / $0.08 / $0.03 |

Config `K:/unflat-production/louis-vuitton-v3/config/creative-production.json` (SHA `f1020eed…`), fingerprint
`142c0aa57ac1dd80c9cbee68fb7ee492f5f49080fc55cd7091976788e8618e0d`. No-call quote of the archived plan (read-only,
`62a63babeed0fac5` unchanged), 90 min, `max_rounds=2`, envelope $79.96 / 6,000 / $3.20: **admitted**, $56.471,
2,210 requests, $0.80 maximum per call, 24 staging-judge calls reserved ($3.12). A fresh planner plan is re-admitted
by the CLI before any media spend.

Of the earlier blockers, 1 (V2-D at CLI level) and 4 (pricing provenance) are resolved here. Items 2, 3 and 5 are unchanged: they are verified only by focused regressions or are deferred.

## Planner–Renderer graphics contract (live run `run_f58383ff0e73`)

The live launch from `3bb3700` failed in `creative.render` before any media request (3 planner requests only):
`ValueError: Deterministic motion requires explicit bounded fade_in graphics`.

- **Offending shot:** `b5` of the selected concept "Platform to Quay": `modality: deterministic_graphics`,
  `subject_actions: ["fade_in"]`, `camera_movement: hold`, `capability_id: graphics-fade-in`, no `rendering`.
  The rejected sibling concept had the same shape (`a5`). The bounded repair targeted only MANDATORY_COPY (it added
  b5 overlays), so the concept validated, `to_plan` compiled b5 to a `motion_graphic`, and
  `_preflight_storyboard` rejected it.
- **Cause:** `validate_concept` checked shot rendering key names only. Graphics executability was checked only by
  the renderer.

Fix (shared contract, planning side only; the renderer's validation is unchanged):
- `creative.planning.graphics_feasibility(shot, canvas, start_s)`: a moving `deterministic_graphics` shot needs
  `subject_actions ["fade_in"]`, `camera_movement hold` and a nonempty `rendering.graphics`. The primitives are
  validated by the renderer's own `rendering.production_intent.graphics`, on the delivery frame clock and the
  standalone graphic clock.
- `creative.planning.render_canvas(aspect)` is the single canvas source. It is the approved `production_output`,
  else the default. `agent.planner._render_canvas` (the canvas shown to the model) now delegates to it.
- `validate_concept` emits `RENDERING_INTENT` (FAIL) for the affected shot. The existing bounded repair opens only
  that shot's `rendering` field. Edits that would drop the animation or touch another shot are refused.
- `agent/planner.py` SYSTEM states the exact requirements.

Offline replay of the exact live planner answers through the production CLI (`v5-live-planner/`, offline config
`offline-v5-config.json`):

| Case | Planner answers | Result |
|---|---|---|
| `replay-exact` | live `plan.concepts` + live `plan.repair`, verbatim | Both concepts fail (`RENDERING_INTENT` a5/b5 + MANDATORY_COPY). The repair request now lists b5 RENDERING_INTENT and opens `b5.rendering`. The live edits leave it unresolved, so `rejected_by_validation`, then `FAILED_PLAN`. 2 planner requests, 0 media requests, 0 uploads. |
| `replay-repaired` (`--stop-after-preflight`) | live concepts + live repair edits + one **labelled fixture** edit adding a `rectangle_fade_in` to `b5.rendering` | Repaired "Platform to Quay" selected. Real `_preflight_storyboard` PASS. b5 rendered through the production graphic path, QC technical pass, SHA `88fa2a49…`. 0 media requests. |

The fixture edit stands in for the model's answer to the now-explicit repair request. Production code never
synthesizes graphics. Tests: `tests/test_graphics_contract.py` (14).

The evaluator fingerprint is unchanged (`142c0aa5…`: planning and planner modules are not evaluator-bound). The
rebuilt live configuration `K:/unflat-production/louis-vuitton-v3/config` therefore stays valid. A relaunch needs
a fresh output directory, since `louis-vuitton-v3/run` holds the failed run.

## OCR timeout and unknown-outcome settling (live run `louis-vuitton-v3/run2`)

The second launch planned, generated 3 keyframes and stopped during their evaluation:
`ValueError: Reconcile unresolved provider attempts before another paid production request`.

- Florence OCR (`fal-ai/florence-2-large/ocr`) used the VLM's 60 s timeout (`GatewayVLM.timeout_s`). On fal one
  OCR completed in 59.8 s. Two more timed out at 60.4 s and 60.2 s (one after 50 s in the local queue). Their
  remote cancels returned HTTP 400 (not confirmed), so their paid outcome was recorded as **unknown**. The evaluator
  guard then refused every further paid request. That refusal is correct safety behaviour; the cause was the timeout.
- Fix 1: `core.analyzers.OCR_TIMEOUT_S = 180` is a separate OCR bound (`textcheck` documents ~100 s cold loads).
  The VLM and upload bounds are unchanged, and the caller's deadline still caps every wait.
- Fix 2: before the guard refuses, it asks the Gateway to settle **unknown** attempts with its existing BUG-12
  reconciliation (`reconcile_unresolved(states=("unknown",))`: saved response, else provider status/result). It never
  resubmits and never waits on another task's in-flight request. An attempt that cannot be settled still stops the run.
- The evaluator fingerprint changed to `d1f4211c…`. The config was rebuilt into `K:/unflat-production/louis-vuitton-v3/config`.
  The no-call quote (archived plan, 90 min, `max_rounds=2`) is admitted: $56.471, 2,210 requests, $0.80 max per call.
- Run2 cost: 3 planner requests, 3 flux keyframes ($0.18 bound), 4 uploads, 1 VLM and 3 OCR (2 unknown).
- Verified properties (`tests/test_ocr_outcome_settling.py`, 8 tests; existing reconcile and restart suites pass):
  settling never submits, never cancels, never touches a `submitted` (in-flight) Veo job, makes no provider
  call once the deadline is spent, and a slow provider cannot hold it past the deadline.
- **Resume of run2 is blocked by design.** Its resume binding pins the creative config bytes (`f1020eed…`,
  fingerprint `142c0aa5`). The fixed evaluator has fingerprint `d1f4211c`, so the old config fails closed and any
  new config fails the binding. Resuming run2 needs an explicitly approved binding migration; it was not implemented.

## Run3: string `transition_in` (fix)

Live run3 (`run_c580bd36f8cb`) planned cleanly (concepts, one MANDATORY_COPY repair, critique), then `creative.render` failed in 0.6 s with `AttributeError: 'str' object has no attribute 'get'` before any media request. The planner wrote `rendering.transition_in: "cut"` on title card s3. That is the default documented in the planner's SYSTEM prompt, and the renderer, continuity check and `outgoing_dissolves` all accept it. `shot_direction.delivery_windows` was the only reader that assumed a dict. It now treats any non-dissolve value as a cut, which is the same rule the other readers use. Offline replay of run3's saved planner answers (`lv-recovery-evidence/v6-run3-replay`) reproduced the error before the fix; after it, the replay's render preflight PASSes. `shot_direction.py` is fingerprinted, so the config was rebuilt (evaluator fingerprint `9666c7d7…`). Run3 cannot be resumed; it spent only the three planner requests.

## Run4: provider-refused result left "unknown" (fix)

In live run4 (`run_5386dcc290e7`), one `eval.vlm` frame inspection timed out at 60 s, and its cancel was not confirmed. Before the next paid request, settling asked fal for the request's status, which was COMPLETED, and then its result. The result fetch answered HTTP 499, meaning the cancel had taken effect. The transport classifies this as `ProviderJobFailed`, a definite provider failure. Reconciliation in `ProviderGateway._idempotent`, however, swallowed every exception, so the attempt stayed `unknown`. The paid-work guard then stopped the run.

Reconciliation now records a `ProviderJobFailed` from the result fetch exactly as the live result path does. It saves the error response and marks the attempt `failed`. The estimated cost stays counted at risk, and nothing is submitted or cancelled. An ambiguous failure (transport error, 5xx, timeout) still leaves the attempt `unknown`, and the guard stays closed. `core/providers.py` is not evaluator-fingerprinted, so the config (sha `a41e2c75…`) and run4's resume binding are unchanged. Run4 can be resumed with `--resume`, which keeps its keyframe and the two Veo clips.

## Run4 resume: a_s0 camera never moved (prompt fix)

The resumed run4 stopped with `AssetRejected` on a_s0 ("slow push in" macro of a needle stitching leather). The ladder spent all three generations (initial, prompt patch, fresh sample). Every sample measured `camera:a_s0` FAIL with a static camera (log-scale 0.0005–0.0019 against the 0.004 floor). `action:a_s0` FAILed because the median residual was below the floor: the needle snaps through in a few frames and the rest is still. `end_state:a_s0` FAILed per the VLM: the thread was slack and the needle had left the frame. Frame inspection agrees with all three, so the evaluator was correct and is unchanged.

Two prompt-side defects caused the waste:

1. The I2V compiler joined components with ". " and gave none of them a label. The locked camera component therefore reached Veo as a stray fragment: "…completing a stitch in the leather panel. One continuous shot. slow push in. Macro view of…". Motion-stage prompts now render it as `Camera movement: <the same locked words>`. Camera text that already starts with "camera" is left as is. The compiler version is now `hape-compile/4`.
2. The camera component is locked, so `propose_patch` skipped every camera defect without a word. The "prompt patch" generation therefore changed only the action wording. A measured camera defect on a locked camera now patches the motion text by restating the planned camera verbatim ("Camera for the whole shot, exactly as planned: …"). The locked component and its behaviour stay unchanged, and intent verification still applies: the static-camera case passes `apply_patch`.

Neither module is evaluator-fingerprinted. The config (`a41e2c75…`) and run4's resume binding are unchanged. Whether Veo now performs the push-in cannot be verified without a paid generation.

## Local shot amendment after recovery exhaustion (`creative/shot_amendment.py`)

This is a reusable operator step for use before `--resume`, once a generated shot's motion recovery receipt says `exhausted`. It amends only that shot in `plan-checkpoint.json`, and only through existing fields:
- **Execution alternative:** one `same_intent_staging` entry. `execution_alternative` validates it against the clear delivery window, and production restages after the ladder, as for a planned alternative.
- **Camera:** may change only to a static camera, and only if every exhausted step failed the camera check.

The amended concept is recompiled with `to_plan`. Every other shot must come out byte-identical, and `ensure_generation_ready` must pass. Narrative purpose, action, end state, duration, opening, references, overlays and modality are protected, and mandatory checks are unchanged. Each shot may be amended once. The original checkpoint is archived as `plan-checkpoint.before-amendment-N.json`, and `creative_planning.shot_amendments` records the before and after values, the justification, the exhausted defects and evidence hashes. The plan ID and resume binding are kept, so unchanged requests replay their saved provider answers. Evidence bound to the plan hash is re-measured on resume. No evaluator-fingerprinted module changed, so the config remains `a41e2c75…`.

Run4 amendments (`lv-recovery-evidence/v7-run4-amendment/amendments.json`):
- a_s0: camera changed to static, plus the alternative "slow-steady-stitch".
- a_s1: the alternative "full-upright-swing".

Both are applied to run4's checkpoint, and the original is archived. The no-call quote is admitted.
