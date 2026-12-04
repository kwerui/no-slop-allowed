# Quality/rendering recovery (Agent B), 2026-12-04

- **Branch and base:** branch `claude/unflat-quality-recovery`, based on `32190e1`. That base includes
  `0385939` (Agent B) and `aa466f3` (Codex).
- **Evidence:** `logs/quality_base_32190e1_reproduction.txt` (clean baseline worktree) and
  `logs/quality_recovery_full_pytest.txt` (patched).
- **Constraints met:** no paid inference, no uploads, no provider calls.

## Fixed in this branch
| ID | Sev | Status | Root cause, fix (file) | Evidence |
|---|---|---|---|---|
| BUG-32 non-square pixels | P1 | FIXED | Root cause: the fit used the stored size, so a SAR 2:1 source came out at 4:3 instead of 8:3. Fix: when the probe flags non-canonical geometry, the chain applies `scale=trunc(iw*sar/2)*2:ih,setsar=1` before the fit (`rendering/render.py`). | Decoded frame: base aspect 1.333, patched 2.667 (`rendering/tests/test_display_geometry.py`). |
| BUG-34 saved timeline integrity | P1 | FIXED | Root cause: `render_timeline_file` rendered any edited `timeline.json`. Fix: `verify_saved_timeline` recomputes `timeline_id` and the SHA-256 of every referenced asset file (`rendering/api.py`). | Base: a swapped asset path rendered silently. Patched: CompileError. The unchanged timeline still re-renders. |
| NEW-09 alpha lost in colour conversion | P1 | FIXED | Root cause: `colorspace=…format=yuv420p` drops alpha before `format=rgba`. Fix: the converted layer is split; colour is converted on one branch and `alphaextract`/`alphamerge` carry alpha around it (`rendering/editor_layers.py`). | ProRes 4444 smpte170m overlay through `append_graph`: base transparent corner black (0), patched white. |
| NEW-08 continuity budget starvation | P1 | FIXED | Root causes: one 20 s stage served all boundaries, and a timeout's empty message made the NOT_VERIFIED `CheckResult` invalid, so the whole assessment crashed. Fixes: a per-boundary `deadline.child(BOUNDARY_BUDGET_S)`, and the reason falls back to the exception type (`creative/continuity.py`). | Base: ValidationError crash. Patched: a slow first boundary is NOT_VERIFIED and the next one is still judged (PASS). |
| BUG-50 artistic sampling | P2 | FIXED | Root cause: the uniform grid gave 2.5…27.5 s on a 30 s cut, missing the hook and the brand reveal. Fix: `review_times` spends the same 6 frames on the opening, the closing frame and storyboard shot midpoints, then a uniform fill (`core/artistic.py`). Storyboard times are scaled to the delivered cut length and clamped inside it; a first version sampled at the exact file end when the plan was longer than the cut, so ffmpeg returned no frame and the review was refused (caught by `test_final_cut_admission`). | `tests/test_review_sampling.py` (including plan longer than the cut); the base lacks the function and the grid is documented. |
| BUG-33 ducking timing | P2 | FIXED (defensive) | Root cause: the duck envelope was evaluated before `adelay`. It is unreachable today (music always starts at 0); it now runs after placement (`rendering/render.py`). | Rendering suite. |

**Tests:**
- Patched `tests/`: 1 failed, 1062 passed, 2 skipped.
- Patched `rendering/tests`: 148 passed.
- The single failure (`test_hape_compiler::test_vendored_extracts_are_verbatim_licensed_and_locked`) also fails on the clean `32190e1` baseline (1 failed, 1057 passed, 2 skipped). It is pre-existing and outside this scope.

**Changed production code:** +68 / -9 lines in 5 files (`core/artistic.py`, `creative/continuity.py`, `rendering/api.py`, `rendering/editor_layers.py`, `rendering/render.py`). No changes to Codex-owned files.

**Cost and runtime impact:**
- NEW-08: worst-case continuity time grows from 20 s total to 20 s per boundary, still bounded by the parent
  deadline. No extra requests.
- BUG-50: same frame count, no extra cost.
- NEW-09: one extra filter branch per converted layer.
- BUG-34: one SHA-256 pass over the assets on re-render.

## Not reproduced / verified
- **BUG-30 A/V alignment: NOT REPRODUCED.**
  - A real fixture export has both streams at start 0 with durations 5.105100 and 5.105104 s, and AAC priming
    signalled as skip samples.
  - A source whose container timestamps start at 1.0 s trims correctly; the ffmpeg CLI normalises input start.
  - Source clips' embedded audio is never used.
  - Kept as a positive-control test.
- **BUG-51/52/54/56/59:** Codex's handoff states they are fixed; they are covered by the existing suite, which passes.
  - Gap BUG-54: verified on sampled stills, not playback.
  - Gap BUG-56: compares only against the parent snapshot (see BUG-41).
  - Gap BUG-52: subjective craft findings remain manual.

## Open (not done in this pass)
| ID | Sev | Status | Note / required change |
|---|---|---|---|
| BUG-41 preservation across sequential repairs | P1 | OPEN | `verify_preservation` compares only with the parent's snapshot, so repeated repairs can drift allowed fields (description, camera, background). Needs an `origin_plan_snapshot` carried in candidate params (in `creative/production.py`, shared with Codex). |
| BUG-53 concept self-ratings | P2 | OPEN | Not investigated in this pass. |
| BUG-55 alternative candidate search | P2 | OPEN | Intentional cost trade-off (`min_candidates=1`). |
| BUG-60 temporal prompt control | P2 | OPEN | HAPE compiles temporal segments as prose only (documented limitation). |
| BUG-61 subject-specific motion localization | P1 | OPEN | Residual flow measures any non-camera motion; background motion can satisfy "subject moves". Perception question (`action:`) still gates semantics. |
| BUG-62 continuity resolution | P2 | OPEN | Boundary contact sheet panels are 320×180; raising them changes VLM cost and existing pixel-coordinate tests. |
| BUG-29, 31, 35, 40, 42 | P2 | OPEN | Not investigated in this pass. |

## Verdict
**Supervised pilot: CONDITIONAL GO (technical), unchanged from the handoff.** That holds only with the pilot
restrictions in `docs/PILOT-HANDOFF.md`, human approval of brief fidelity and commercial quality, and no sequential
repairs of one shot (BUG-41). Commercial quality is not proven by offline fixtures.
**Unattended production: NO-GO** (BUG-41, 61 and 53/55 open).
