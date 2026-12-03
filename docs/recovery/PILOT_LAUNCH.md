# First real-generation pilot: launch procedure

This follows `QUALITY_FIRST_EXPERIMENTS.md`. Branch: `damir/unflat-hape-integration`; exact SHA in `docs/research/hape/checkpoints.json`.

**Nothing here is authorized to run live.** It is prepared and tested offline. Running Stage 0 live spends money and transfers the Flower CC0 reference to fal. It needs your explicit go-ahead, a verified price file, and the caps below.

Tool: `creative/experiments/quality_pilot.py`, tested in `tests/test_quality_pilot.py`.

## 0. Rehearse offline (no network, no spend)

```powershell
python -m creative.experiments.quality_pilot stage0 --offline --out outputs/pilot-stage0-rehearsal
```

This runs production `_generate`, the Core asset evaluator, the negative control and report writing against a `paid=False` fake. The rehearsal's fake clip is refused by Core's camera check. That shows the refusal path, which keeps the clip and its evidence.

## 1. Check admission (no provider object is created)

```powershell
python -m creative.experiments.quality_pilot manifest --prices docs/recovery/pilot-prices.json
```

The command exits with 2 while Stage 0 is BLOCKED and prints every blocker. Conservative request bounds:
- **Stage 0: 71 requests.** 1 FLUX edit, 1 Kling 5 s, 46 uploads, 21 VLM, 2 OCR. Evaluation is counted with no upload reuse and the maximum 16 identity samples per clip.
- **Stage 1 smoke: 256 requests.** Arms A and B × shots s2 and s3, Kling only.
- Excluded: final-cut OCR and critics (no cut is made). Retries are always 1.

## 2. Configuration required for live Stage 0

1. **Price file.** Copy `docs/recovery/pilot-prices.TEMPLATE.json` to `docs/recovery/pilot-prices.json`. Fill every `usd` with an account-verified conservative per-request upper bound, plus `evidence` and `checked_on`. Null or missing values block.
2. **Environment (current shell only; never commit a key):**

   ```powershell
   $env:FAL_KEY = '<your key>'
   ```

   ```powershell
   $env:SLON_PAID_AUTHORIZED = '1'; $env:SLON_UPLOADS_AUTHORIZED = '1'; $env:SLON_MAX_REQUESTS = '80'; $env:SLON_MAX_SPEND_USD = '<cap >= manifest stage0 usd_bound>'
   ```

   Core `admit_live` refuses a cap below the USD or request bound. The Gateway enforces the same caps per call. `SLON_RUN_PURPOSE` stays `production`, so unpriced calls are never allowed.

## 3. Launch Stage 0 (one keyframe + one clip + negative control)

```powershell
python -m creative.experiments.quality_pilot stage0 --prices docs/recovery/pilot-prices.json --out outputs/pilot-stage0-live
```

**Stop rules (enforced):**
- No retry and no regeneration.
- A keyframe that is not PASS stops before motion.
- An unknown submission stays unknown; the Gateway never resubmits.
- Every evaluated asset is kept, including failures.

**Outputs** in `outputs/pilot-stage0-live/`:
- `stage0-report.json`: manifest, admission, config, keyframe/clip hashes, actual models and check states, negative-control result, spend breakdown;
- `attempts.jsonl` (Gateway journal);
- media files;
- `qualification_draft` (state `CANDIDATE_REQUIRES_HUMAN_REVIEW`).

**Stage 0 passes only if all of the following hold:**
- the keyframe and clip are decoded and bound by hash;
- the negative control is rejected (`identity@s2` FAIL);
- a person reviewing the media agrees with Core's identity, action and camera verdicts.

A successful API response is not quality certification.

## 4. After Stage 0: what must change before Stage 1 (arms A/B) can run live

These are deliberate fail-closed gates, not bugs. Each needs its owner's change and is not done here:

| Gate | Where | Owner |
|---|---|---|
| Reviewed route qualification (draft → VERIFIED) with approval and provenance, admitted in a `SLON_CREATIVE_CONFIG` with a `conservative_request_upper_bound` price whose `arguments_sha256` matches the route | `creative/route_selection.py` `catalog` / `qualified` | Operator + Agent B |
| Production adds the unpriced item `asset-evaluator:unbounded-topology` to every paid render. It must use the published evaluator topology (`creative/experiments/pilot_exposure.asset_items`) with admitted VLM/OCR/upload prices. | `creative/route_selection.py` `validate_paid_routes` | Agent B |
| Production analyzers are created without a price (`core.analyzers.default()` → `GatewayVLM(cost=None)`), so paid evaluation refuses before transfer. They must receive the admitted VLM/OCR prices. | `core/analyzers.py`, `creative/production.py` | Core / Agent B |

Once these land, Stage 1 runs through the existing production `render`. Arm A is `hape=None`, with the spec's expert-designed raw prompts. Arm B passes `hape=HapeSession.open(config=ExecutionConfig(hape_enabled=True), …)` in structured mode, which adds no LLM requests. Both arms use the same references, routes, duration and caps. Arm C (HAPE plus Core evidence-bound repair, `core.pipeline.run_brief`) is admitted separately, and its extra work is reported separately. Review uses `core.artistic.blind_packet` / `ingest_blind_review` with at least 3 human reviewers. The offline rehearsal of arms A/B/E is `python -m creative.experiments.hape_fixture_benchmark --out outputs/hape-benchmark`.
