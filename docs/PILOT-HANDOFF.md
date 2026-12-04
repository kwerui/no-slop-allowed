# Pilot handoff, 2026-12-04

**Verdict: NO-GO for the live pilot.** The priority findings below are not fixed yet.

## Checkpoint
- Branch: `refs/heads/damir/unflat-hape-integration`
- Verified code SHA: `ad9f183c8980a131d6df0703c3da80fc2588542f` (this document is the only change after it).
- Tests: full suite 1010 passed, 2 skipped, 0 failed (`logs/bug09-28_full_pytest.txt`).
- Base reproductions: `logs/bug15-21_base_9a00185_reproduction.txt`, `logs/bug22-28_base_9a00185_reproduction.txt`.
- Paid requests: none. Nothing merged into main.

## Completed: BUG-01..28 (all FIXED, with regressions)
- **01–08:** planner merge and contract, exposure admission, scoped repair, route compatibility, provider latency,
  torn journal tail, reconcile wait. See `docs/planner-failure-root-causes.md`.
- **09–14:** single-flight calls and uploads; resume quotes only the remaining work; replay-only planner recovery;
  reconcile before admission; critique isolation (real path: a malformed rewrite `assessment`); write-once plan
  checkpoint.
- **15–21:** strict OCR envelopes; shot-scoped unexpected text, numbers included; export hash verified before
  publish; Vision coverage cannot be replaced by OCR; NOT_APPLICABLE needs verified coverage; Core validates
  report bindings; clip evidence bound to plan, references and evaluator.
- **22–28:** distinct expansion revisions; prompt-version lifecycle; polarity and contradiction checks (also fixed
  a committed backspace byte that disabled the render-cue regex); strict LLM envelopes; transfer bytes
  hash-verified; HAPE deterministic preflight; usable-interval verdict in clip acceptance and bounded repair.

## Priority findings: NOT STARTED (blocking)
Their reproduction details are not in the repository or this session, so none could be reproduced. Each one
needs a concrete failing case first.

| Finding | Status | Pilot risk |
|---|---|---|
| BUG-49/51 technical vs commercial quality; essential brief requirements | NOT STARTED | A technically valid but off-brief cut can be selected |
| BUG-54 actual subject actions and end states | NOT STARTED | Action PASS is not proof of the required end state |
| BUG-56 repairs weakening mandatory intent | PARTIAL | HAPE patches only append wording and verify intent. Non-HAPE repair paths are not audited |
| BUG-57/58 stale frame evidence; missing motion vs stillness | PARTIAL | BUG-21 binds clip evidence; the frame-level age and stillness distinction is open |
| BUG-59 art-direction keyframe checks | NOT STARTED | Only `composition:subject_visible` and `artifact:severe` gate keyframes |
| BUG-52 artistic defects into local repair | NOT STARTED | Artistic scores rank cuts; they do not trigger repair |
| BUG-44/46 paid persistence, duplicates after ambiguous failure | PARTIAL | BUG-07/08/09/12 cover the torn tail, single-flight and reconciliation; the specific ambiguous paths are unknown |

BUG-29..62 not listed above stay in the backlog and are untouched.

## Pilot restrictions (apply when GO)
- One process, one run, `--authorize-paid` with finite `max_total_usd` and `max_requests`.
- Hard cuts only. Approved, hash-locked soundtrack only. Immutable, hash-verified references.
- Bounded retries: at most one local HAPE repair per stage (`retry_same_stage` only where the plan grants it).
- No resume across code changes. If any request is left unresolved after reconciliation, stop.
- Disable deferred or unsafe paths: no full-cut revision rounds beyond one, no custom paid evaluators, no
  unpriced routes.

## Next executable steps
1. For each priority finding, attach a failing input (brief, plan or report) and the expected verdict.
2. Reproduce each as a test against `ad9f183`, apply the minimal fix, then run targeted regressions.
3. Run one full suite, then one offline rehearsal:
   `python -m creative.experiments.hape_offline_e2e` (fake transport, $0).
4. Re-evaluate GO/NO-GO. A GO requires 49/51, 54 and 44/46 to be fixed.
