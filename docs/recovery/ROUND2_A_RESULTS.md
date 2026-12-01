# Round 2 / Agent A: test and replay results

Results are from an isolated `.venv` (Python 3.11). There were no network or provider calls, and nothing was spent.

| Item | SHA |
|---|---|
| Evaluation contract 2.1 | `c2f8adabb6a6499b58f89d352c801291c32384a3` |
| A2 implementation | `af978ff7321383c7c8dbdc56dfaa970cb1cb485a` |
| Merge with B2 (`18608b0`) | `89646e5c651fdf3a5f3f456148afff575a5c61ea` |

## Suites
```
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests backend/tests
```
- **A2 alone:** 222 passed, 4 skipped.
- **A2 + B2:** 304 passed, 4 skipped, 16 failed. All 16 failures are in `tests/test_creative_production.py`.
  - **Cause:** B's `FakeTransport` lacks `paid = False`, so the default-deny spending policy skips its calls.
  - **Check:** a temporary copy of that file with the one line added, plus B's other two test files, gave 91
    passed.
  - **Status:** open for Agent B (see SHARED_CONTRACTS, "Integration note").

## Audit reproductions replayed on the merged tree
The scripts came from the earlier audit branches. Each was copied to a temporary folder, run, then removed.

| Audit | Result |
|---|---|
| 02 execution (`test_exe_regressions.py`) | **Fixed.** EXE-001, 002, 003, 004, 005, 009 and 010: the acceptance tests now pass (strict XPASS), and the characterisation tests no longer reproduce the bug. |
| 02 execution | **Not replayable.** EXE-006, 007 and 008 target `creative._fal`, `_make_shot` and `_render`, which B2 removed. |
| 04 rendering (`test_ren_regressions.py`) | **Fixed:** REN-010. **Not replayable:** REN-004, for the same reason as above. **Still open:** REN-001, 002, 003, 005, 006, 007, 008 and 009 (rendering is B-owned). |
| 05 quality (`05_reproduce.py`) | **Fixed.** The original script stops at its first "bug still present" assertion. Replayed cases (`missing_both`, `missing_semantics`, `missing_vision`, `empty_vision`, `preservation_missing`, `required_logo_unreported`, `brief_coverage_0_3`) are all `revise` with `mandatory_checks=False`. None is accepted. Before the fix, five of them were accepted. |
| 01 generation (`01_generation_offline.py`) | **Not replayable:** it patches `creative._fal`, which was removed by B2. |
| 03 video audit (`03_audit.py`) | **Ran to completion.** It is a baseline measurement of the existing videos, not a regression check. |

The quality fixes for QUA-001 to 005 and QUA-012 are covered by `tests/test_quality_gates.py`.
