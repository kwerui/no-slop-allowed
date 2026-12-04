# UNFLAT offline handoff for Claude

- Tested production checkpoint: `79adb8a6e7113eda4af784ab92c78ff26e0a037d` on `codex/unflat-v2-production`.
- Claude’s planner checkpoint: `1d6f432d1a614a7fbe489f504143c29b9dc42d2d`, integrated at `9aee367ac05fa30f1a12970974bc9a833203c784`.
- Production worktree was clean at handoff. This documentation branch adds only this note.
- Paid production is paused. Offline verification used captured or simulated inference responses, real pipeline stages, and FFmpeg. Actual spend was $0.

## Local evidence

The evidence directory is `../lv-verification-79adb8a/`, next to the production worktree. Keep the contents local.

| Item | Path inside that directory |
|---|---|
| Accepted 30-second MP4 and trace | `asset-repair/louis-vuitton/final.mp4`, `asset-repair/louis-vuitton/traces.json` |
| Provider journal and raw response archive | `asset-repair/.provider-journal.jsonl`, `asset-repair/.provider-journal.jsonl.responses/` |
| Interrupt and resume evidence | `resume-work/offline-boundary.json`, `resume-work/offline-boundary-resume.json`, `resume-work/.provider-journal.jsonl` |
| QC and full test log | `qc-evidence.json`, `qc.log`, `integration-tests.log` |
| Captured case | `original.log`, `captured-repair.log`, `captured-contract-repair-input.json` |

The offline integration suite passed 464 tests. Both accepted MP4s decoded fully, with 900 frames at 1920×1080 and 30 fps, plus 30 seconds of stereo audio. Their hashes match. The keyframe lettering repair touched one shot, and resume repeated zero planning, keyframe, or motion requests.

## Reproduce offline

Run from the tested production checkout. Set `$config` and `$refs` to the corresponding approved local configuration and reference manifest. Use the existing Python environment and FFmpeg. Choose fresh output directories.

```powershell
python -m creative.experiments.lv_production_rehearsal --config $config --references $refs --out ../replay-asset --fault asset-text
python -m creative.experiments.lv_production_rehearsal --config $config --references $refs --out ../replay-resume --fault shutdown-after-capture
python -m creative.experiments.lv_production_rehearsal --config $config --references $refs --out ../replay-resume --resume
python -m creative.experiments.lv_production_rehearsal --config $config --references $refs --out ../replay-captured --saved-planner-response tests/fixtures/lv-live-planner-01a23e16.json --saved-repair-response ../lv-verification-79adb8a/captured-contract-repair-input.json
```

Expected exits are 0, 130, 0, and 1. The captured contract correction reaches generation. The camera-only motion fixture fails the required needle-action check and the pipeline preserves that rejection. To reproduce the earlier planning rejection, omit `--saved-repair-response` and use another fresh output directory.

## Remaining blockers

The exact live response for “The Thread” is still unavailable. The latest provider bill remains unreconciled, and real model motion quality remains unverified. Keep paid production paused.
