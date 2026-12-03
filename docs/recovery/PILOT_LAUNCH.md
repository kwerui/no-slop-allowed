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

1. **Price file.** Copy `docs/recovery/pilot-prices.TEMPLATE.json` to `docs/recovery/pilot-prices.json`. Fill every `usd` with an account-verified conservative per-request upper bound, plus `evidence` and `checked_on`. A route missing from the file is reported as a blocker (exit 2). A present entry with a null, negative or undocumented price is rejected outright with an error naming the route (exit 1), so the unfilled template itself never admits anything.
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
- `qualification_drafts.keyframe` and `qualification_drafts.motion` appear only after a paid live run clears the machine gates and rejects the negative control. Each is bound to the measured media hash and marked `CANDIDATE_REQUIRES_HUMAN_REVIEW`. A failed or offline run does not emit a usable draft.

The CLI exits 2 for blocked admission or failed machine checks, including the expected clip refusal in the current offline rehearsal. The rehearsal still writes its report and retains media. Exit 0 with `REVIEW_REQUIRED` means a live result awaits human review.

**Stage 0 passes only if all of the following hold:**
- the keyframe and clip are decoded and bound by hash;
- the negative control is rejected (`identity@s2` FAIL);
- a person reviewing the media agrees with Core's identity, action and camera verdicts.

A successful API response is not quality certification.

## 4. After Stage 0: production admission

Agent B's production admission uses the published `asset_items` topology. It counts cold keyframe and clip checks, possible anchor and final-source checks, and a VLM request plus one upload for each declared mandatory boundary. The quote assumes no upload reuse and one attempt per request. The 71-request Stage 0 and the narrower Stage 1 smoke estimates above are separate from the production quote.

| Gate | Where | Owner |
|---|---|---|
| Reviewed route qualification (draft → VERIFIED) with approval and provenance, admitted in a `SLON_CREATIVE_CONFIG` with a `conservative_request_upper_bound` price whose `arguments_sha256` matches the route | `creative/route_selection.py` `catalog` / `qualified` | Operator + Agent B |
| Supply account-verified VLM, OCR and upload bounds in the admitted creative config. Use the endpoint as the price key and include `endpoint`, `unit: request_upper_bound`, `source`, `basis: conservative_request_upper_bound`, `usd` and the current `evaluator_fingerprint`. | `creative/route_selection.py` `validate_paid_routes` | Operator |
| Confirm that upload storage is free for the account. If storage is billed, add authoritative upload dollar accounting to the Gateway before admission. | `core/providers.py` | Agent A and operator |
| Provide a verified planning price for arbitrary briefs under the `planning` key. In addition to the request price fields, bind the model, `max_output_tokens`, and `max_input_bytes` covering the system and user prompt in UTF-8. | `agent/planner.py` | Operator |
| Qualify every exact action and stage used in Stage 1. One reviewed s2 motion result cannot certify s3 or an unreviewed keyframe configuration. Preserve the review references and hash each approved record. | `creative/route_selection.py` | Reviewer and operator |

At code SHAs `d7ea85d` and `a98937c` the fingerprint is `d3465c8699c3b24291dd9581c4533755c1d3f1e582bc8d3bef2ff4114abd0610`; recompute it on the SHA you launch. Print the evaluator fingerprint with `python -c "from core.admission import evaluator_fingerprint; print(evaluator_fingerprint()['fingerprint'])"`. The VLM bound must cover the model and input envelope as well as the maximum output tokens. A changed evaluator fingerprint invalidates its price entry.

Use the same durable Gateway journal when resuming. Paid submission and upload now persist an unknown outcome before entering the transport. A recorded unknown blocks further Creative requests until reconciled. Backend attempts use their own work directories. Keep paid Backend auto-resume disabled until Agent A can bind attempts to a reconciled durable journal. Global Core final-cut evaluation and critic pricing remain separate from Creative asset admission.

Stage 1 uses the existing production `render`. Arm A is `hape=None`, with the spec's expert-designed raw prompts. Arm B uses a structured `HapeSession`, which adds no LLM requests. Both arms use the same references, route controls, duration and caps. Supply a stable `replicate_id` to preserve a deliberate run's cache and journal identity. Reuse that ID for continuation. Supply a different ID for an independently admitted repetition. Arm C requires separate admission for Core repair. Review uses `core.artistic.blind_packet` and `ingest_blind_review` with at least three reviewers. The offline fixture benchmark is `python -m creative.experiments.hape_fixture_benchmark --out outputs/hape-benchmark`.

## 5. Local Studio Backend (offline, no paid work)

This runs the connected Studio's local Backend. It generates nothing and has no paid capability.

1. Copy `docs/recovery/backend-native.settings.example.json` to a local settings file. Set `font_file` to an existing server `.ttf`, `.otf` or `.ttc`. Without a valid font, native export reports `server_font_unconfigured`; an invalid path refuses to start.
2. Set a bearer token in the current shell (optional in unpaid mode, but recommended), then start the Backend:

   ```powershell
   $env:UNFLAT_BACKEND_TOKEN = '<32+ random characters>'
   ```

   ```powershell
   python -m backend --root backend/.state --settings backend-native.settings.json --port 8080
   ```

3. `GET /api/health` must report `native_export: true`. Native export uses the registered compositor `rendering.editor_adapter:compose`. Every `PUT /editor` is checked by the Backend port of the frontend validator, using durations and kinds the server measured itself.
4. **Scoped semantic repair** (`POST /api/projects/<id>/jobs`, `{"kind": "semantic_repair", "options": {"background_asset_id": …, "protected_layer_ids": […]}}`):
   - It is available only when a `decomposition_callable` is configured, and only on a version whose decomposition is ready.
   - The only shipped local binding, `backend.owner_adapters:decompose_local`, needs the owner `decompose` package. It is not installed on this host, and its masks are not yet in the `.npy` frame-mask form the repair consumes.
   - So today the repair path is verified only on the labelled fixture masks.

The Studio UI's semantic buttons stay disabled (`frontend/src/editor.js` hard-codes `semantic: false`). Wiring them to the new capability is Agent B's Frontend change.

