# UNFLAT lead integration and quality recovery ledger

Branch `claude/unflat-lead-integration`, worktree `K:/no-slop-wt/lead`, based on Codex checkpoint
`3b1bef1407251a68800ab556e53d176923ac7753` (`codex/unflat-core-recovery`). `main` is untouched.
Python: Codex venv `K:/Codex/Data/.codex/visualizations/2026/12/01/01a23202-16e9-7610-bd17-b4c6e1efc9dd/unflat-w0/venv` (3.11.15).
All temp and cache directories point at K: (C: had 0.12 GB free on 5 Dec).

## P0 preservation

| Item | Evidence |
|---|---|
| 23 untracked Phase 2 files in `K:/no-slop-wt/phase2/rendering/rhythm/` | Zip `K:/unflat-research/backups/phase2-rhythm-untracked-20261205-010121.zip` (SHA-256 `cd07170e…9bd9cc`) and checkpoint commit `5fe8eea` on `claude/unflat-phase2-rhythm`. |
| Vendored upstream bytes | Copied byte-exact (not via a CRLF checkout) into this branch; `.gitattributes` marks `rendering/rhythm/vendor/**` `-text`; `rendering/rhythm/vendor/PROVENANCE.json` pins repository, 40-char commit and SHA-256 per file, verified against the upstream clones in `K:/unflat-research`. |

## P1 Codex finalization

| Question | Finding |
|---|---|
| Did `finalization/full.log` complete? | Yes. `1336 passed, 5 skipped, 1 warning in 1546.95s`, exit 0 (`full.exit`). |
| Does it correspond to `3b1bef1`? | Not exactly. Collection started 22:01:11 after `3233162` (22:00:58); `3b1bef1` was committed 22:05:38. During the run `core/final_cut.py` (22:04:41) and `rendering/tests/test_handoff.py` (22:03) were edited, after collection. |
| Delta `3233162..3b1bef1` | `core/final_cut.py` (`requires_allowance` also checks the execution context gateway), `tests/test_final_cut_admission.py`, `rendering/tests/test_handoff.py` (no machine-specific default handoff path), docs. |
| Re-verification of the delta | All tests referencing `final_cut`/`requires_allowance` plus `test_handoff.py` at `3b1bef1`: **182 passed, 8 skipped** (`logs/lead/p1_delta_3b1bef1_pytest.txt`). Skips are environment-gated (handoff dir, live OCR). |
| Confirmed remaining defects | None found. Preserved evidence: offline production, targeted repair (`text:unexpected@s2` FAIL→PASS, only `s2:motion` changed), native export, FFmpeg 320 MiB memory-limit reproduction (`finalization/memory-*`, `benchmark-memory-*`). |

## P2 Phase 2 recovery

| ID | Status | Evidence |
|---|---|---|
| P2-01 rhythm package port | Done | `rendering/rhythm/` from `5fe8eea`; `tests/test_rhythm_analysis.py` 4 passed (real Bun + FFmpeg: 120 BPM click track F≥0.9, octave ok; white noise reports no steady beat). |
| P2-HF HyperFrames Windows blocker | Resolved without upstream edits | Root cause: HyperFrames always launches Chrome with Puppeteer `pipe: true` (`packages/engine/src/services/browserManager.ts:79`); Bun 1.3.14 on Windows cannot drive Chrome over the pipe (Chrome network service/GPU process exit). Same Puppeteer pipe launch works under Node 24.18. HyperFrames' own source mode for Node is `node --import tsx` (see `packages/cli/src/utils/cancellableProcess.ts`); `NODE_OPTIONS=--conditions=bun` resolves workspace packages to source. Verified: `K:/unflat-research/hftest/t_node.mov` ProRes 4444 `yuva444p12le`, 60 frames, 2.0 s. |
| P2-02 edit planner | Done | `rendering/rhythm/edit.py` (`unflat.rhythm_edit/1`): per-shot feasible frame counts from the caller, DP over cut frames, total length preserved, beat grid only when HyperFrames steady beat and confidence >= 0.3, otherwise phrase mode (sections + strong onsets). Styles luxury / energetic / cinematic change pace, weights, transition and SFX vocabulary. `tests/test_rhythm_edit.py` 7 passed. |
| P2-03 upstream defect OK-D3 | Fixed in vendored copy, recorded | OpenKatana `music_plan.plan_cuts` loops forever (MemoryError) when `snap()` returns the last grid point at or before the previous cut. Guard added inside the loop; `vendor/PROVENANCE.json` lists upstream and patched SHA-256. |
| P2-04 advanced transitions | Done | `rendering/production_intent.py` `TRANSITIONS`: dissolve, dip_black, dip_white, wipe_left/right, slide_left/right, smooth_left, zoom_in; same handle-evidence rule as dissolve. `rendering/tests/test_transitions_advanced.py` 9 passed (exact 48 frames, real blend, pure A/B outside the window). Continuity treats every non-cut transition as an overlap. |
| P2-05 cut-on-action | Done (module) | `rendering/rhythm/visual.py` `motion_profile` (adjacent-frame luma difference, BSE-D2 measure) and `cut_on_action_start` (in-point with most motion inside the verified window). Used by production editing (P3-01). |
| P2-06 HyperFrames motion graphics | Done | `rendering/motion_graphics.py`: kinetic_title, lower_third, product_reveal, beat_pulse; params hash binds template version, canvas, fps, duration and HyperFrames commit; ProRes 4444 `yuva444p12le` output cached by hash. Storyboard `motion_graphics` → timeline items (`rendering/motion_layers.py`), refused when the render was made from other parameters. `rendering/tests/test_motion_graphics.py` 4 passed with real HyperFrames renders. |
| P2-07 editable transitions + motion layers | Done | Editor `transitionIn` (dip_black, dip_white, wipe_left, wipe_right) and `motion` layer type in `frontend/src/editor-state.js`, `backend/editor_schema.py`, `rendering/editor_layers.py`, importer and canvas preview. Native export matches canonical xfade: wipes <= 1.1/255 mean per frame, dips <= 16/255 (`rendering/tests/test_editor_transitions_motion.py` 6 passed). Slides, smooth and zoom move the outgoing picture; the importer refuses them rather than substituting a cut. 12 shared conformance cases added (frontend and backend agree). |

## P3 production integration

| ID | Status | Evidence |
|---|---|---|
| P3-01 production editing | Done (A/B pending) | `creative/rhythm_production.py`, called in `creative.production.render` after shots are produced and evaluated and before `continuity.assess`. Lengths move only where `select_interval(..., span=True)` still proves an action-complete in-point; in-point chosen by cut-on-action inside that window; retimed lengths written to the plan snapshot so targeted repairs inherit them; transitions re-verified against the outgoing verified handle; OpenKatana SFX as timed `audio.sfx`; end card title as a HyperFrames kinetic title (graphic card, exact copy in params). |
| P3-02 native export of motion layers | Done | `rendering/editor_adapter.compose` renders each visible motion layer from its saved params (never from uploaded pixels), cached by hash. Public API test `test_public_native_export_renders_motion_graphics_from_saved_parameters`: save → reopen (params intact) → export job → decoded frame matches a reference render of the *edited* params composited over the still (mean < 6/255). |
| P3-03 one timeline across rounds | Fixed | Defect D-07: a targeted repair of a rhythm-edited cut failed with "Repair changes unaffected shot/layers: s1" (repair compared the planned lengths against the edited snapshot), then "Typed storyboard diverged from validated planning metadata" (edited lengths are not the validated plan). Fix: production always receives the admitted plan and re-derives/inherits the edit; the candidate records `planned_plan_snapshot`; `verify_preservation` judges the planned plan; `core.pipeline.adopt_edited_timing` gives measurement, local repairs and policy the rendered timing (only `duration_s`/overlay timing may differ; ids, order, copy, other fields and total are checked). Audio-only children carry the parent's edit forward. Tests: `tests/test_rhythm_production.py` (5), creative production + core 130 passed. |
| P3-04 motion graphics renderer robustness | Fixed / upstream limit recorded | D-08: the font was not part of the layer identity (same params hash for different faces; stale cache reuse possible). Now `font_sha256` is bound into `params_sha256` and recorded with every layer. D-09: a stalled HyperFrames capture raised a raw `TimeoutExpired` (bypassing the export's CompileError path) and could leave headless Chrome running; now `_run_tree` stops the whole process tree and raises `MotionGraphicError`; capture no-progress budget `HF_DE_STALL_MS` 60 s (HyperFrames default 300 s). D-10: HyperFrames lint findings (letterSpacing tween; brand family without @font-face) fixed, template version 6. **Open upstream limit U-01:** HyperFrames b0e785d never captures a frame of the *energetic* kinetic title at canvases below 640 px wide (160x90 and 320x180 reproduce; luxury and cinematic render; the page itself seeks every frame in ~2 ms, so the hang is in HyperFrames' capture/sampling, not the composition). Production canvases are 1280+ px; small editor canvases with energetic titles fail explicitly instead of hanging. |
| P4-01 reframe / decompose port | Ported, gateway-routed | `decompose/` and `reframe/` taken from `damir/reframe` `baeda0a` (no Core file overwritten: none of these paths existed). Every paid call now goes through `core.providers.gateway_fal_client` (paid authorization, upload authorization, spending limit, deadline, attempt ledger); the direct `FAL_KEY` path was removed; downloads use `core.fetch` (allowlist, byte limit). `PaidApproval` is kept as an additional per-endpoint guard. Tests prove refusal without a gateway and that uploads/inference go only to the gateway client. |

## Environment blockers

| ID | Blocker | Effect |
|---|---|---|
| E-01 | C: has ~0.1 GB free and holds the page file; commit charge was ~39.3/41.8 GB used by other desktop apps (Figma, browsers, IDEs) during this session. | Large numpy tests (`decompose`, reframe expand) hit `MemoryError` when run concurrently with a rehearsal. They are run one at a time; no user process was stopped. |
