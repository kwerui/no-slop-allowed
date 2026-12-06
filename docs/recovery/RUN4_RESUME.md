# UNFLAT run4 recovery

Started from `9cd72b5a192bee0250b485316f4bdbdf8bc60b7d`. Existing run `run_5386dcc290e7`, plan `plan_3c77f1c04f90`. **Offline recovery verified. Final delivery is blocked on acceptable media for a_s0 and a_s1 and approval for live work.**

## Reproduced and fixed

The actual accepted `a_s2` cache report contains `end_state:usable_interval@a_s2` before `action:usable_interval@a_s2` after recalculation. Both passed. The former contains the exact ending-frame binding, while the latter contains `source_in_s`. The old suffix lookup reproduced the `KeyError` on the saved report. Both cache and generation now select the exact source-selection check and reject a missing or invalid source start.

The existing run stays on its original journal, plan ID and spending policy. The optional resume migration verifies the original checkpoint and journal prefix under the paid workspace locks. It reconstructs the old evaluator fingerprint against the reviewed commit and permits only the evaluator-fingerprint changes on existing rate records. Approved assets, endpoint terms, qualification hashes, price sources, output format, brief, reference manifest and limits remain bound. It reads each retained success from its stored provider record and verifies media and historical evaluator binding. Shot-dependent evidence becomes stale when the approved shot instructions change. On unchanged retained shots, the source selection is recalculated and an ending sample can be reused only if its exact source hash, tick and frame rate still match. Final-cut evaluation remains mandatory.

The approved `a_s0` amendment was written only to the existing run checkpoint. The preceding version is `plan-checkpoint.before-amendment-2.json`. The static macro now shows an artisan's hand smoothing the already finished stitched seam. Its ending requires the hand to have made one smooth pass and the intact seam and flat leather to stay visible. It uses the existing capability vocabulary and preserves the shot purpose, timing, modality, references, score intent, and copy. Earlier assets and the obsolete needle-through-leather staging remain in the historical records.

## a_s1 evidence and proposed staging

Five rejected clips were decoded at 0.15, 1.25, 2.55, and 3.70 seconds. Several clips show the trunk and tissue clearly, but the tight frontal frame crops the lid as it swings upright. The saved measurements also report late or unverified completion and a doubled lid/hinge in the latest staging attempt. Some single-take FAIL receipts describe uncertainty about a cut. Treat those as evidence that continuity was not established, rather than proof of an editorial cut.

Keep the trunk, atelier, static camera, four-second duration and fully open tissue-lined ending. Use a wider, slightly elevated three-quarter opening with clearance above the lid. Show the hinge from the side and begin on the closed but unlatched lid with a hand poised at its edge. Stage one hinge rotation, with the lid upright and settled by about 2.7 seconds and both hinge and tissue visible for the remaining delivery. This requires approval of the opening/framing refinement and new evaluation of the replacement anchor. The current checkpoint retains the accepted a_s1 opening and records this staging as a proposal.

## Evidence and launch

- **26 targeted tests passed.** Command `python -m pytest -q --tb=short tests/test_resume_migration.py tests/test_resume_recovery.py tests/test_shot_amendment.py tests/test_lv_recovery.py`.
- The actual retained a_s2 motion decoded without errors. The recalculated source offset is 0.0 s and the original last-frame evidence still binds to delivery frame 179. Retained a_s1 and a_s2 keyframes and a_s2 motion match the original media hashes.
- The no-call audit verified 186 attempts and 186 local response receipts. Journal SHA-256 `8b1f8824a91fc1917164eb24795ed32c56f05ec6d02f3bbc3c9b5b4f997c519c`. The journal has $19.826 estimated, $0 in confirmed entries, and $0 unresolved. No current external billing reconciliation was performed. The remaining creative admission component is bounded at 440 requests and $7.639 under the preserved price records. The production Gateway independently enforces the original cumulative caps and admits later work.
- Evidence, report, frame sheet, and exact command are local under the sibling `lv-recovery-evidence/run4-recovery/` directory. The exact command wrapper is `resume-run4-after-approval.ps1`. This wrapper opens the same run with `--resume` and the verified migration receipt. It can submit paid requests if run with the authorized credential. A newly approved staging amendment changes the checkpoint SHA and requires a new migration receipt before launching.
- No paid requests, external media transfers, fresh production run or final MP4 were made.

## Follow-up after the hand-smoothing resume

The saved a_s0 clip `e314e866…` passed the required hand motion and failed the ending. The other two clips pulled the hand partly or completely out of frame. The decoded samples show that the finished seam and leather remain visible, while the hand does not reliably finish and hold beside the seam.

The new same-intent amendment stages one forward stroke entirely inside the existing fixed macro. The hand should stop beside the seam and hold from 2.55 seconds through the cut. The canonical action, ending, delivery, and other shots are unchanged. The recorded alternative is now the first and only generation path for this restage, with one keyframe and one motion generation after their existing HAPE and asset gates. Previously exhausted samples do not run through the same local retry ladder again. Original checkpoint archived as `plan-checkpoint.before-amendment-3.json`.

The successor migration verifies the last trace's original migration hash and preserved journal prefix. Retained evidence comes from the earlier audit's original snapshots, because production refreshed the mutable cache after the first migration. The offline check established 218 valid journal rows and local provider receipts, $22.441 estimated and $0 unresolved. Deterministic HAPE preflight passed. The admitted staging judge component allows two requests and $0.26, separate from the conservative creative quote of $7.639. No new provider calls or audio/video uploads were made.

Local post-approval entry point `lv-recovery-evidence/run4-recovery/resume-run4-restage-after-approval.ps1`. The a_s1 proposal above remains unapplied. A successful final cut and live staging results remain unverified.

## Follow-up after the direct a_s0 restage

The latest motion asset `f9ed1d47654f…` passed the motion/action check. Its single-take check was `NOT_VERIFIED`, and the ending check failed. Nineteen sampled frames show the same bench, rivets, and leather through the disputed transition. The local motion proxy found zero hard cuts and no flicker. The hand moves left along the seam, then reverses around 2.1 seconds and returns toward the edge. The cut detector cannot establish mandatory semantic continuity by itself, and the return movement explains why the planned ending remains unverified in the actual delivery.

Reused the original bytes to make a separate four-second diagnostic that retains the forward stroke and stops before the reversal. The preferred preview is `a_s0-recovered-smooth-diagnostic.mp4` with SHA-256 `e8214dc0d64e50af377ae0bb1d5994fc13b92cdbb9d0232fe1cab330913441e0`. It uses motion interpolation. `a_s0-recovered-forward-diagnostic.mp4` preserves the source frames without interpolation for comparison. Both fully decoded at 1920×1080, 30 fps and 120 frames. The exact output passed the local evaluator's technical, camera, and frozen-segment checks. Single take, action, ending and deformation remain `NOT_VERIFIED` without visual inference. The preview remains outside the run's selected assets.

Leave the prior resume wrapper on hold. It still points at the failed direct staging request. The latest journal retains 232 attempts, with $23.600 estimated and $0 unresolved. This follow-up submitted no provider requests and made no changes to the active checkpoint, journal or accepted assets.
