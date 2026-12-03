# Agent A handoff: integrated HAPE + recovery + VLM migration, pilot-ready offline

| | |
|---|---|
| Branch | `damir/unflat-hape-integration` (no main merge; source branches untouched) |
| Contents | B recovery `414c0e4` + HAPE `309202e` + ChatGPT `9f3b368` (merge `5de5f2c`; one conflict in `creative/production.py`, both sides kept) |
| Tested code SHA | `94a596e81859046166bb6a812599661c7a094d4c` |
| Full offline regression | Python 1017 passed, 5 skipped (environment only), 0 failed. Node 9 passed, 0 failed. |
| Logs | `logs/94a596e_pytest.txt` (per test), `logs/94a596e_node.txt` |

The published head adds only docs, logs and evidence on top of the tested SHA.

## What is verified offline

- **HAPE H1–H6.** See `ACCEPTANCE_LEDGER.md`: 28 VERIFIED (offline), 2 PARTIAL (017: no deliberate-replicate path in production; 027: no research/caption injection test). No offline criterion is externally BLOCKED.
  - **HAPE disabled:** byte-identical recovery path (arguments, media, cache key), per HAPE-026.
  - **Adaptive repair preserves unaffected assets:**
    - Overlay repair: zero calls, all hashes kept (021).
    - Motion repair: exact parent keyframe reused, other shots byte-identical (022).
    - Keyframe repair: only that shot's keyframe and dependent motion (023).
    - Through Core: only motion regenerated, regression rolled back (029).
- **Complete offline pipeline.** `core.pipeline.run_brief` runs plan → HAPE → production generation → evaluation → Core targeted repair → child → selection/rollback → ffmpeg render (`evidence/HAPE_E2E.json`, `HAPE_E2E_PARENT_CHILD_S1.png`).
- **OpenRouter VLM migration (`9f3b368`).**
  - Every call site uses `openrouter/router/vision` through the Gateway: Core analyzers, Artistic, Semantic and the Vision critic. No deprecated `fal-ai/any-llm` remains.
  - HAPE's LLM routes are always explicit; there is no default endpoint.
  - The handoff's fake-Gateway cases ran here for the first time and pass: `test_vlm_contract`, `test_artistic_and_analyzers`, `test_semantic_core_integration`, `test_vision`, `test_a1_admission`, `test_creative_pilot`.
  - I added `tests/test_vlm_migration_sites.py`: Artistic and the Vision critic send only documented fields, and unpriced production refuses before any transfer.
- **Pilot launcher (`creative/experiments/quality_pilot.py`, `tests/test_quality_pilot.py`).**
  - Stage 0 and Stage 1 request graphs are enumerated and bounded (71 and 256 requests).
  - Without verified prices and authorization it blocks before any provider object exists. Core `admit_live` gates the live run.
  - The offline rehearsal goes through production `_generate` and the Core evaluator. Its negative control is rejected, and failures are kept (`evidence/pilot-stage0-rehearsal.json`).

## How to launch the first real pilot

See `docs/recovery/PILOT_LAUNCH.md`: exact commands, price file, environment caps and stop rules. Stage 0 is one keyframe, one Kling clip and one negative control, bounded at 71 requests, and needs:
- the go-ahead;
- `docs/recovery/pilot-prices.json` with verified upper bounds;
- `SLON_PAID_AUTHORIZED=1`, `SLON_UPLOADS_AUTHORIZED=1`, `SLON_MAX_REQUESTS≥71`, `SLON_MAX_SPEND_USD≥` the manifest bound, and `FAL_KEY`.

## Genuine remaining blockers

1. **Authorization.** Paid inference and the CC0 reference transfer to fal are not authorized.
2. **Verified prices.** FLUX.2 edit, the OpenRouter vision request bound (token-billed), Florence OCR and upload. Public list prices are indicative only.
3. **Live Stage 1 gates owned by Agent B / Core** (fail-closed by design; `PILOT_LAUNCH.md` §4):
   - the unpriced evaluator topology in `validate_paid_routes`;
   - production analyzers without admitted VLM/OCR prices;
   - the reviewed route qualification in `SLON_CREATIVE_CONFIG`, which Stage 0 produces as a draft.
4. **Real-model qualification.** No real generation model, VLM, OCR or HAPE LLM has been exercised. Stage 0 is that qualification.
5. **Human review.** At least 3 reviewers for Stage 1/2 blind packets. There is no marketing or audience evidence, and none was produced.
6. **H7/H8.** Gated on qualification and separate authorization.

**No production, live or creative-quality readiness is claimed.**
