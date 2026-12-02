# Agent A: next-cycle handoff (A1, A2, A3)

## Final integration checkpoint

- **Commit:** `395e0122e9935e8ccddf5dee35fd5c0ccbea8ef0`, branch `codex/unflat-v2-integration`. Not merged into main.
- **Contents:**
  - A `327f439`: A1 `5595466`, then A2.
  - B `d289f40`: the exact checkpoint named for this cycle.
  - ChatGPT `1fd1e90` and `d64bb92`, cherry-picked earlier as `d80105a` and `7adf725`. Every file those two commits touch is byte-identical to `d64bb92` (empty `git diff`).

## Full offline suite

The suite ran on an immutable detached worktree at `395e012`.

| Suite | Passed | Failed | Skipped |
|---|---:|---:|---:|
| `pytest tests rendering/tests backend/tests` | 795 | 0 | 5 |
| `node --test backend/tests/client.test.mjs` | 9 | 0 | 0 |

The pytest run took 1294 s. The skips need resources this host lacks: GX10, opt-in live OCR, the owner decompose package (twice), and symlink privileges.

Logs: `docs/recovery/logs/395e012_pytest.txt` and `docs/recovery/logs/395e012_run.txt`.

## Issue IDs

**A1** (commit `5595466`, SHARED_CONTRACTS §16, `core/admission.py`):
- **CR-019 (A part):** evaluator fingerprint and mandatory inventory fingerprint.
- **AG-006 / CR-006 / CR-031 (A part):** config admission. The service admits the creative config and records its sha256; a worker blocks the job if the config was not admitted or its bytes changed.
- **Exposure accounting:** conservative request and USD bounds. Unknown prices block live admission.
- Tests: `tests/test_a1_admission.py` and `backend/tests/test_a1_config_admission.py`, 17 tests.

**A2** (commit `327f439`, SHARED_CONTRACTS §17):
- **BE-042:** Idempotency-Key on project creation, plus `GET /api/project-creations/<key>` for reconciliation.
- **BE-043:** HMAC media tokens scoped to one asset and its sha256, valid for at most 900 s. They work with Range requests.
- **BE-030:** the `native_export` capability stays `unavailable`, and native export returns 409 `native_export_unavailable` until a verified compositor is listed.
- Tests: `backend/tests/test_a2_backend.py`, 9 tests.

**ChatGPT IDs, reconciled against their acceptance criteria and the exact tested commits:**
- **CR-011 and CR-012:** verified (commit `1fd1e90`).
- **CR-002 and REN-NEW-001:** verified (commit `d64bb92`).
- Their targeted suite passed 176/0 at `7adf725`, and all four pass again in the full suite above.

## Changed files (A)

- New: `core/admission.py`, `tests/test_a1_admission.py`, `backend/tests/test_a1_config_admission.py`, `backend/tests/test_a2_backend.py`.
- Changed: `backend/service.py`, `backend/worker.py`, `backend/store.py`, `backend/http.py`, `docs/recovery/SHARED_CONTRACTS.md`.

## Remaining blockers and limitations

- **BE-030 native export:** B has not delivered or verified `rendering.editor_adapter:compose`. `VERIFIED_NATIVE_COMPOSITORS` stays empty.
- **FE-014/015/016/051:** B has not published editor validation conformance fixtures, so `backend/editor_schema.py` is unchanged. No competing graph was created.
- **CR-019, AG-006, CR-006, CR-031 (B part):** B must consume §16 in production: the inventory fingerprint for cache reuse, `pricing` entries with provenance, and `exposure_bound` before live work. `client.js` (B) needs §17 for BE-042/043.
- **SEM-026 and VIS-013:** still blocked on evidence. No authorized real fixtures and no labelled calibration data exist.
- **Newer B commits:** B has pushed `fae5e9a` past `d289f40`. It is not integrated and not verified.
- **Limitations:**
  - Media tokens are per process, so they are invalidated when the server restarts.
  - The worker admission check is covered by unit tests on `check_admitted_config`, not by an end-to-end swapped-file job.
- **Spend:** none. No paid inference, uploads or GX10 transfers. No force-push and no main merge.
