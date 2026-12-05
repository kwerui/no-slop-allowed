# Louis Vuitton production recovery

Baseline `df491aa74119919931aaca9d68683e1afaf065c9`. Branch `codex/unflat-lv-recovery`.
Decision **NOT_READY** for a controlled live run. The combined offline cut was accepted. Live admission and several runbook work packages remain open.

## Archived evidence

- The recorded P0 run ended `FAILED_NO_CANDIDATE`. Its provider trace recorded two completed keyframe and three motion requests for `a_shot_1`. The three-panel keyframe (`5df9e7929cb3c9bd940762ae62b6607ff7ae98bfc0cd87d690b5d0bc99b9fec8`) shows a hand macro, a wide atelier shot, and an outdoor bag/trunk shot as distinct images. Independently inspected frames show `31fbc14d…` starts with the same three views and ends at the quay alone.
- **Shot 2 is independently deficient.** In inspected frames from `2a7c4b70…` at 0.25 and 3.75 seconds, the camera remains on the same leather seam. At 3.75 seconds the thread is loose in the foreground and the pre-existing stitch line is still visible. The measured subject action passed for 0.333–3.0 seconds, but the newly formed stitch line in the required end state was absent. The other two receipts also reject the end state. All three bind to anchor `b603a2a7…`. This evidence does not establish whether changing the staging would make a live model complete the stitch.
- `archived-prompt-comparison.json` records legacy and locally recompiled instruction hashes. The original exterior wording appears in the old keyframe and motion instructions for shots 1–3 and disappears from all six recompiled instructions. This comparison is against the archived selected concept, with no claim that the recompiled payload was sent live.

## Implementation and acceptance status

| Package / IDs | Status | Evidence and remaining work |
|---|---|---|
| W1 / contamination, B18 | OPEN_BLOCKER | Shared immutable shot-direction projection now drives both prompt paths and keyframe art-direction questions. Film-wide editorial prose and future boundary text no longer reach these paths. Macro recovery preserves the crop. Archived comparison and the actual injected wire exercise the changes. Exhaustive optional expansion and rejection of contradictory free-form local prose were not established. |
| W2 / collage, B12 | OPEN_BLOCKER | Keyframe integrity is mandatory in the existing vision request. The gate also checks an independent evidence inventory, duplicate IDs, evaluator and plan identity, references, and actual motion anchor SHA-256. The combined run rejected the first collage before Veo and passed the clean remeasurement. Full legacy/cached conformance is not established. |
| W3 / B03, B04, shot 2 | OPEN_BLOCKER | Generated clips require single-take evidence from the existing bounded frame assessment. The combined run rejected and repaired a real injected intra-shot scene replacement. The local motion prompt asks the shot to reach and hold its ending within the delivery window. Shot 2 diagnosis is documented above. Separate calibrated dissolve-versus-fast-movement coverage and alternative staging for that shot remain open. |
| W4 / B01, B02, upstream recovery | OPEN_BLOCKER | Existing patch/fresh-sample cap remains two extra generations per admitted stage. A supported measured patch can run despite other blockers; all mandatory checks still have to pass. An explicitly rejected upstream anchor blocks its dependent request. The complete and terminal cases exercised local recovery, but cross-stage anchor refresh, alternate staging and interrupted replay under the same shared topology remain open. |
| W5 / B09, B23 | FIXED_AND_TESTED for the demonstrated cases | Initial and edit intervals use the same incoming dissolve clearance and outgoing handles. Renderer prereqs use the real compiler on a geometry-only skeleton with no accepted source invented. Regression covers the previously accepted impossible incoming interval and an invalid first-shot dissolve. Actual financial authorization remains absent. |
| W6 / B15 | FIXED_AND_TESTED | End-state sampling uses the last isolated frame of each shot rather than a global hard-cut predicate. The fixture verifies two exact frame indices across an overlap. |
| W6 / B22 | OPEN_BLOCKER | Core now rejects duplicate, partial, stale, inconclusive and misbound clip reports, and its exposure predicate shares the same decision. Additional remeasurement and regression evidence is pending. |
| W6 / B13 | FIXED_AND_TESTED for a transient local sharing/availability failure | Reproduced a terminal EAGAIN after media acceptance. One local retry now uses the same manifest and original deadline. The transient case reached PASS without duplicate generation. The persistent case retained two failed-attempt records and produced no candidate or export. |
| W6 / B11, B17, B19, B20 | OPEN_BLOCKER | The combined fixture does not establish bounded later-round recovery, fresh boundary remeasurement, compatible combined repair, or routing of a localized final visual failure. |
| W7 | OPEN_BLOCKER | Accepted 18-second offline fixture, honest exhausted case, and real native export verified. Full regression and live admission are required for GO. |

| Remaining ID | Status in the exercised configuration |
|---|---|
| B05 | DEFERRED_NOT_APPLICABLE. The fixture uses an approved score and no native foreground cue. |
| B06 | OPEN_BLOCKER. Camera-only terminal appearance is not independently established. |
| B07 | DEFERRED_NOT_APPLICABLE. No generic mandatory-failure optimizer was added. |
| B08 | NOT_REPRODUCED in the hard-cut fixture. The source-bound continuity clocks on a real dissolve remain outside that fixture. |
| B10 | DEFERRED_NOT_APPLICABLE. The LV fixture has no environmental surface lettering. The separate NORTH PIER fixture refused absent SAM qualification. |
| B14 | OPEN_BLOCKER. The fresh run starts with an empty journal. Interrupted cross-stage recovery has not been demonstrated. |
| B16 | DEFERRED_NOT_APPLICABLE. No approved-reference still or source photograph in this fixture. |
| B21 | DEFERRED_NOT_APPLICABLE. No required native foreground cue in this fixture. |
| B24 | OPEN_BLOCKER. The fixture used supported push-ins. An archived explicit static camera passed, but static versus hold compatibility was not independently exercised by this run. |
| B25 | DEFERRED_NOT_APPLICABLE. There is no authorized cross-shot anchor input or independently verified exact recurring identity in the empty-reference pilot. |
| B26 | DEFERRED_NOT_APPLICABLE. The score covers the complete fixture without an explicit silence interval. |
| B27 | OPEN_BLOCKER. Structured prompt verification ran. Paid optional expansion and repair of its rejected output were not exercised. |

## Actual offline execution

`python -m creative.experiments.lv_production_rehearsal --config <local offline-immutable-config.json> --references <original empty references.json> --out <fresh local directory> --duration 18 --max-rounds 2 --budget-min 90 --fault lv-recover`

The orchestration uses the original immutable LV brief and empty reference manifest. External fal submissions, uploads, answers, and media downloads are intercepted locally. Frame-based fixture judgments inspect decoded fixture images for visible injected markers. These fixtures do not verify actual model behavior, commercial quality, or independent brand identity. Keyframe/clip acceptance, HAPE, bounded repair, FFmpeg, audio mix, final evaluation binding, and packaging execute through the application.

- `lv-recover` exited 0. `ACCEPTED`, mandatory report `PASS` on `unflat-eval/2.4.0`. One malformed keyframe measurement triggered fresh evaluation. Shot 1's collage and shot 2's internal scene replacement each failed a mandatory check and each recovered with one patch. Shot 3 used one keyframe and one motion request. The final MP4 decoded completely with 540 frames, 1920×1080, 30/1 fps, 18.000 s video and AAC audio. SHA-256 `c403e34bdae811899089914f75a880eae850207be1606b040b368cdafe551fba`. Commercial approval is pending.
- `lv-exhaust` exited 1. No candidate or final MP4. No motion request for the shot whose keyframe repeatedly failed. The original archive and all synthetic failure receipts were retained.
- The production timeline imported through the existing editor importer, saved/reopened, and exported through the native compositor. The 540-frame export passed technical QC. SHA-256 `669afb1c7ff332b387644b48730e48b328a8a44ddee7372d107d13e47a2dec59`.
- The initial runtime quote on the successful case is **369 requests, $8.96 simulated maximum, $0.80 per-call maximum**. Actual simulated exposure **70 requests, $4.96 estimated, $0 confirmed or unresolved**. The 70 requests comprise 4 FLUX keyframes, 4 Veo clips, 2 planner calls, 13 vision calls, 9 OCR calls, and 38 simulated uploads. These amounts are fixture accounting and convey no spending authorization. No real paid requests or transfers occurred.
- New compiler identity `hape-compile/3`. Evaluator fingerprint `800588d962f8eaf89ed831c7470812bbee3d6a5a19b13e83862fae25b181dc47` for the accepted fixture. Old evidence and pricing remain distinct. The separate live no-call check with the archived live configuration rejected current-fingerprint OCR, VLM, and upload pricing as unknown. No live launch is authorized.

Artifacts are retained locally under the worktree's sibling `lv-recovery-evidence/`. The positive and negative cases use `lv-recover-immutable/` and `lv-exhaust-immutable/`; in the positive case the MP4, evaluation, and execution receipts are under `louis-vuitton/`. The editable project and the native export are under `lv-native-editor/`. The private archive, media and journals are outside the publication.

## Regression evidence

The first complete Python run used `python -m pytest -q --tb=short tests rendering/tests` and ended with **1,321 passed, 42 failed, 24 errors, 10 skipped**. It preceded the final fixture migrations. Failures included scripted asset evaluators missing the new inventory and older expected prompt fields. No clean full result is claimed. The subsequent targeted LV, recovery, pilot-integrity, prelaunch, and realization group passed **77** tests. Frontend JavaScript passed **64** and Backend JavaScript passed **16** with **one** loopback API test skipped. The native export registration suite passed **two** tests.


### Confirmed render interruption and recovery

On the clean `b99ec012bac88cc80d082404f64457bc1742c92c` checkpoint, `lv-recover-published` exited 0 and `lv-exhaust-published` exited 1. The trace records that commit and a clean worktree.

The B13 reproduction on that checkpoint injected one EAGAIN before the first render and exited 1 after successful asset generation. With the bounded retry, append `--render-lock transient` or `--render-lock persistent` to the offline `lv-recover` command. Use a fresh output directory and an offline configuration bound to the current evaluator. The transient case exited 0 and the persistent case exited 1. `render-retry-preservation.json` independently compares accepted source hashes, shot source clocks, generation counts, and final MP4 SHA-256 with the clean non-faulted run. All match. The persistent case's `render-recovery.json` records two failures and no final MP4 exists.

The updated evaluator fingerprint is `cea142ff0dd65b751edd784096ce5392f76a8e4883f05058b5cd550811608c0c`. The rerun of no-call admission against the archived production prices still rejects unknown current-fingerprint evaluation and transfer exposure. `latest-live-admission-denied.json` records the exact decision. The offline case root locations are `b13-transient/` and `b13-persistent/`.
