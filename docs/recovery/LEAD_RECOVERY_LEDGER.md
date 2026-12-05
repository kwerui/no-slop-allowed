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
