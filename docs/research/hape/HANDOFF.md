# Agent A handoff: integrated HAPE + recovery + Studio Backend, offline-verified

| | |
|---|---|
| Branch | `damir/unflat-hape-integration` (no main merge; source branches untouched) |
| Contents | B recovery `414c0e4` + HAPE `309202e` + ChatGPT `9f3b368`, then B `065cfb3`, `a69b2db` and `3ffefd8` (merges `0690b3c`, `de8fb1a`, `f396188`) |
| Final tested code SHA | `99fccd2` |
| Full offline regression | Python **1069 passed, 5 skipped, 0 failed** (911 s). Node **17 passed, 0 skipped, 0 failed**. |
| Logs | `logs/99fccd2_pytest.txt`, `logs/99fccd2_node.txt`; earlier runs `logs/f396188_*`, `logs/b0ce722_*` |

The published head adds only docs, logs and evidence on top of the tested SHA. **No production, live or creative-quality readiness is claimed.**

## Previous checkpoint `b0ce722` (published as `497976d`)

Python 1053 passed, 5 skipped, **1 failed**; Node 16 passed, 1 skipped (`PYTHON` unset), 0 failed.

The failure was `test_w1_contracts.py::test_restart_with_journal_never_duplicates_unknown_or_succeeded_paid_work`:
- B's `4be712c` writes a durable pending record (`fsync`, 125–160 ms on this host) before each paid submission.
- That used up the test's 50 ms allowance, so `submit()` never ran. The never-sent request was recorded as `unknown` with no request id.
- In production, such a record cannot be reconciled and blocks every later paid request of the run.
- It fails identically on B's `a69b2db` and `3ffefd8`, and passes on `e2140e8`.

Fixed in `fb379a6` (see CORE-025 below).

## Intermediate run `f396188` (merge of B `3ffefd8`)

Python 1068 passed, 5 skipped, **1 failed**; Node 17 passed, 0 skipped, 0 failed.

The failure was mine: `tests/test_w2b_inventory.py::test_fal_ocr_without_declared_price_is_unpriced`. My new pre-upload OCR price check read `client.gw`, which the test's stand-in client lacks. `99fccd2` uses `getattr(client, "gw", None)`; the helper already skips the check when no Gateway is bound. No assertion changed.

## This cycle

| ID | Status | Evidence | Remaining |
|---|---|---|---|
| BE-030 native compositor | VERIFIED (offline) | `rendering.editor_adapter:compose` is registered. It is ready only with a real server `.ttf/.otf/.ttc` font. A public HTTP export of a saved `unflat.editor/1` graph passes technical QC (`acceptance: pending_core`, base version unchanged): `backend/tests/test_native_export_registration.py` | none offline |
| FE-015 / FE-051 shared graph validation | VERIFIED (offline) | `backend/editor_schema.py` ports `validateProject` rule for rule. `PUT /editor` validates against kinds and durations the server measured itself. All 14 shared cases agree: `backend/tests/test_editor_conformance.py`, `frontend/tests/editor-state.test.mjs` (27/27) | Keep both validators in step (`SHARED_CONTRACTS` §14) |
| FE-033 scoped semantic repair | VERIFIED (offline, Backend) | Typed `semantic_repair` job. It reuses `semantic.repair` on the base version's own source-bound decomposition masks, with a registered background video. Protected pixels are kept, the background changes, the base stays immutable, and malformed requests are rejected: `backend/tests/test_semantic_repair_job.py` | The capability requires a configured `decomposition_callable`. The owner `decompose` package (not installed here) emits masks in a form the repair does not consume yet. The Studio buttons stay disabled (`editor.js` hard-codes `semantic: false`); wiring them is B's Frontend change. |
| HAPE-027 research/caption injection | VERIFIED (offline) | `tests/test_hape_027_research_caption.py` | Structured mode only; with an LLM expansion route the hostile plan text is also LLM input |
| HAPE-017 deliberate replicates | VERIFIED (offline), by B `4be712c` | Re-run on the merged code: `test_hape_017_deliberate_replicates_reuse_only_the_same_replicate`, `tests/test_production_admission_restart.py` | Live comparisons need prices and qualification |
| CR-003 | VERIFIED (offline) for production and renderer | Reference-edit audio synthesis now runs on `core.modules.call` (reproduced on the loop thread first). Abandoned workers count against the caps: `tests/test_recovery_media_deadlines.py` | Python threads cannot be killed (tracked by Core). The single-task offline `reference_edit` CLI still writes its outputs synchronously. |
| CR-008 | VERIFIED (offline) | The renderer runs FFmpeg via `procs.run_bounded` (`rendering/tools.py:81`). Every production cache and JSON read goes through `offload`. An AST scan of async functions in production, media and renderer finds no blocking file calls. | none in production paths |
| CR-014 | VERIFIED (offline), conservative scope | `creative/planning.py:263` → `claim_context`. Through `validate_concept`: another product's literal fails, an unknown relation fails closed, and the matching source passes (`tests/test_cr014_planner_quantity.py`, `tests/test_claim_context.py`) | Eight recognised relations; not general semantic entailment |
| CR-022 durable paid Backend journal | VERIFIED (offline) for continuity | Every attempt of a paid job uses ONE job-scoped journal (`backend/adapters.py:paid_journal_path`; reproduced: per-attempt path). A resumed attempt reconciles an unknown submission and never resubmits it: `backend/tests/test_paid_journal_continuity.py` | Automatic paid restart stays OFF (`generation_resume_safe=False`). Retrying paid work remains an operator decision after reconciliation. |
| CORE-025 pending-record regression | VERIFIED (offline) | `core/providers.py`: when no allowance remains after the durable pending record, the result is `skipped_no_time` ($0, definite). After a restart the request is simply sent: `tests/test_gateway_pending_record_allowance.py`. The W1 restart test's allowance now covers the durable write; all its assertions are kept. | none |
| CR-031 final-cut evaluator pricing | **BLOCKED** (Core) | Reconciled with `tests/test_final_cut_pricing_reconciliation.py`:<br>• Creative's admitted quote covers generation and asset-level evaluation only.<br>• The default final-cut analyzers are unpriced and transfer nothing in production.<br>• Final-cut OCR now refuses before uploading the frame (reproduced: uploaded first, then refused).<br>• A priced OCR call within the cap still runs.<br>• All final-cut spend is bounded by the same run Gateway cap. | A paid production run cannot be **accepted** until Core prices final-cut evaluation (VLM, OCR, critics, per round) from admitted, fingerprint-bound prices and adds it to the admitted quote. `SLON_OCR_COST_USD` is not fingerprint-bound. Account-verified prices are also absent. |

## Pilot

See `docs/recovery/PILOT_LAUNCH.md`. It covers:
- the offline rehearsal and the admission check;
- the price file;
- the environment caps;
- the Stage 0 command and its stop rules;
- B's production admission gates (§4);
- the local Studio Backend with the native compositor (§5).

Live Stage 0 needs your explicit go-ahead, a verified `pilot-prices.json`, `SLON_PAID_AUTHORIZED=1`, `SLON_UPLOADS_AUTHORIZED=1`, the request and spend caps, and `FAL_KEY`.

## Genuine remaining blockers

1. **Authorization.** Paid inference and the transfer of the CC0 reference to fal are not authorized.
2. **Verified prices.** FLUX.2 edit, the motion route, OpenRouter vision (token-billed), OCR and uploads. Each must be bound to the evaluator fingerprint.
3. **Final-cut evaluation pricing (Core).** See CR-031 above; without it no paid run can reach ACCEPTED.
4. **Route qualification.** A reviewer must approve the exact routes and actions (`SLON_CREATIVE_CONFIG`).
5. **Real-model qualification and human review.** No real model has been exercised. Stage 1/2 blind review needs at least 3 reviewers.
6. **H7/H8.** Gated on the above.
