# Pilot handoff, 2026-12-04

## Checkpoint

- Continuation branch: `codex/unflat-v2-production`.
- Claude checkpoint: `0385939c471086470caadf57a6a857ee60d4b4cf`. Fast-forwarded from `79adb8a6e7113eda4af784ab92c78ff26e0a037d`.
- Implementation tested: `5eaa871877f4ef40d8339a8d32cafbc29d9e3708`. The subsequent handoff commit documents these results.
- Prior Claude verification: 1,026 passed, 2 skipped and 12 baseline reproductions. Historical logs remain under `logs/bug44-59_*`.
- Current verification: `python -m pytest -q --basetemp ../strict-immutable-tests` on Windows / Python 3.11.15. **1,041 passed, 2 skipped, 0 failed** in 558.45 s. Log: `../strict-immutable-tests.log`. Pytest reported one async render cleanup warning. Targeted evidence and title-card tests: 27 passed.
- Inference and external transfers: none. Nothing merged into main.

## Pilot findings

| ID | Disposition and verification |
|---|---|
| BUG-36 | Fixed. Duplicate numbered answers remove that ID from usable evidence. A unique valid answer still passes. |
| BUG-37 | Fixed. Malformed evidence strings or confidence values cannot establish PASS. Supplied confidence is schema-checked and has no accuracy threshold. |
| BUG-38 | Fixed. Observations must refer to an actual local sampled frame for the exact candidate. Boolean coverage or indexes and fabricated indexes yield unavailable evidence. |
| BUG-39 | Fixed. Semantic extraction uses a verified immutable snapshot. Replacing the source during inference invalidates the response. |
| BUG-49 | Verified. The selected candidate's commercial status is in the final trace and CLI. Human commercial approval remains pending regardless of technical acceptance. |
| BUG-51 | Fixed for explicit, operator-approved essential visual requirements. Confirmed omission fails independently of aggregate Q. Missing or unbound evidence stays NOT_VERIFIED. General free-text extraction remains limited. Use an explicit `Required visual: …` line to identify mandatory visual evidence unambiguously. |
| BUG-52 | Manual review for subjective craft allegations with no independent corroboration. These findings cannot authorize regeneration. Separately evaluated mandatory keyframe art-direction defects still use the existing localized repair path. |
| BUG-54 | Fixed for applicable subject motion. The source check is mandatory and the delivered hard-cut shot's last frame gets its own required check, pinned to the evaluated export hash and actual interval. Missing evidence stays NOT_VERIFIED. Extra inspections are included in admission. |
| BUG-56 | Verified on the selected production path. Scoped repair calls `verify_preservation` before generation or rendering. The regression refuses modified action, ending, motion intent and identity locks. |
| BUG-59 | Fixed. Required keyframe art direction is included in the production check inventory and uses the same instruction selection as the evaluator. Missing evidence makes the keyframe ineligible for animation. |
| Intentional title card | Fixed after the production CLI reproduced rejection of a title card despite every observed mandatory check passing. The motion exemption now requires its own PASS for an explicitly compatible modality. 3 reproductions failed before the fix and passed afterward. |
| Soundtrack provenance | Fixed after the production CLI reproduced stale visual and HAPE evidence following automatic soundtrack selection. Visual evaluation and HAPE retain the admitted plan identity. The selected audio asset stays in render provenance. |

Reproduce related regressions with `python -m pytest -q tests/test_pilot_integrity.py tests/test_pilot_evidence.py tests/test_creative_production.py`. Local baseline logs: `../strict-integrity-reproduction.log` (7 failures), `../strict-omission-base.log` (2 omissions admitted), and `../strict-brief-evidence.json` (Q of 0.721343 with low coverage).

## Offline verification

- Existing HAPE rehearsal: `python -m creative.experiments.hape_offline_e2e --out ../strict-offline-pilot --with-soundtrack`. It locally rendered and compared two candidate pairs. The localized child improved scripted evidence, while the regressed child rolled back. The improved selection remained `REJECTED_BEST_AVAILABLE` at Q 0.6 because the scripted evaluator supplies no Vision or Semantic report. See `../strict-offline-pilot/comparison.json`.
- Production CLI: `python -m creative.experiments.lv_production_rehearsal --config ../strict-final-config/creative-production.json --references ../strict-final-config/references.json --out ../strict-cli-delivery --fault asset-text`. Exit 0, technical ACCEPTED, commercial `pending_human_approval`. HAPE rejected injected `text:unintended@s2` and repaired only the s2 keyframe. The trace records 119 fixture attempts, $0 billed. The local export is 30.000 s, 1920×1080, 30 fps, 900 H.264 frames and 30.000 s of stereo AAC at 48 kHz. Both streams decoded completely. The final SHA-256 `758b4a5db91ba464c232b28db715edc8a6b29b33f6499c55e5da9639b774ff29` matches the selected evaluation.
- Local evidence: `../strict-cli-delivery/louis-vuitton/final.mp4`, `verified-local-media.json` and `traces.json` alongside the MP4, and `../strict-cli-delivery/.provider-journal.jsonl`. The production command output is in `../strict-cli-delivery.log`.
- Production config and media references are local and private. To bind a fresh configuration to the current evaluator and the same approved local inputs, run `python -m creative.experiments.production_config --assets <approved-local-asset-directory> --out ../strict-final-config`.
- Scripted external inference responses are fixture evidence. FFmpeg rendering, decode, media measurements and byte digests are local execution. No independent evidence of cloud model quality or commercial quality was collected.

## Verdict and financial boundary

**Technical GO for a bounded, supervised pilot once approved. Live NO-GO until separate authorization, settlement of all prior obligations and route/pricing confirmation.** Commercial status is `pending_human_approval` for the offline cut. Commercial quality of live model output remains unverified.

The locked 30-second rehearsal shape uses three 8-second image-to-video shots and a deterministic 6-second signature. Conservative configured admission including planning (\$1.92 / 3 requests), one initial render including permitted stage-local repair (\$12.665 / 603 requests), and one localized final repair (\$3.355 / 379 requests) totals **\$17.94 / 985 requests**. Proposed hard limits are **\$18 and 985 requests** for this shape. These are upper estimates including transfers and evaluation traffic, never a billing statement. Any different plan requires new admission. Reconcile unresolved provider billing, confirm pricing and get explicit authorization before live inference or uploads. Retain the \$10 balance reserve.

- One process, one brief and one workspace. Use hard cuts and immutable, hash-verified square-pixel media. Lock an approved soundtrack long enough for delivery, starting at zero.
- Exclude mask editing, unverified timeline rendering, mandatory voiceover and unpriced routes. Permit at most one eligible stage retry and one explicitly scoped final repair in the above admission. Stop with unresolved provider outcomes or when any request, financial or deadline cap is reached.
- Require full human audiovisual review for brief fidelity and commercial quality before publication.

## Deferred backlog

BUG-29 dissolve source handles; 30 A/V timestamp alignment; 31 soundtrack padding; 32 non-square-pixel distortion; 33 delayed audio ducking; 34 saved timeline integrity; 35 voiceover truncation; 40 mask binding; 41 preservation memory; 42 overlapping transition attribution; 43 multi-process financial coordination; 45 mutable upload race; 47 double-counted reservations; 48 cumulative retry allowance; 50 expanded artistic sampling; 53 independent concept comparison; 55 alternative candidate search; 60 detailed temporal prompt control; 61 subject-specific motion localization; 62 higher-resolution continuity. These remain open.

## Historical fixes

- BUG-44, 46, 57 and 58 are preserved from Claude's checkpoint. See `logs/bug44-59_full_pytest.txt`.

## Completed: BUG-01..28 (all FIXED, with regressions)
- **01вЂ“08:** planner merge and contract, exposure admission, scoped repair, route compatibility, provider latency,
  torn journal tail, reconcile wait. See `docs/planner-failure-root-causes.md`.
- **09вЂ“14:** single-flight calls and uploads; resume quotes only the remaining work; replay-only planner recovery;
  reconcile before admission; critique isolation (real path: a malformed rewrite `assessment`); write-once plan
  checkpoint.
- **15вЂ“21:** strict OCR envelopes; shot-scoped unexpected text, numbers included; export hash verified before
  publish; Vision coverage cannot be replaced by OCR; NOT_APPLICABLE needs verified coverage; Core validates
  report bindings; clip evidence bound to plan, references and evaluator.
- **22вЂ“28:** distinct expansion revisions; prompt-version lifecycle; polarity and contradiction checks (also fixed
  a committed backspace byte that disabled the render-cue regex); strict LLM envelopes; transfer bytes
  hash-verified; HAPE deterministic preflight; usable-interval verdict in clip acceptance and bounded repair.
