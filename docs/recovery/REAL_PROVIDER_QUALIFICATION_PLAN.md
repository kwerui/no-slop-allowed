# Real-provider qualification plan (Phase 2 editing, motion graphics, reframe, decompose)

**Nothing in this plan has been run against a paid provider. Every stage needs your explicit go-ahead.** That
means a filled price file, the run caps below, and `FAL_KEY` set only in the launching shell. All offline evidence in
this branch is synthetic: zoompan footage plus a real approved music file (see `AB_RESULTS.md`).

The plan extends `QUALITY_FIRST_EXPERIMENTS.md` (Stage 0, 1 and 2) and `PILOT_LAUNCH.md`. It uses no new admission
machinery. Each stage goes through Core `admit_live`, the Gateway caps (`SLON_MAX_REQUESTS`, `SLON_MAX_SPEND_USD`,
`SLON_PAID_AUTHORIZED`, `SLON_UPLOADS_AUTHORIZED`) and the price file, `docs/recovery/pilot-prices.json`, which is
copied from the template. A route missing from the price file blocks the stage. No price is assumed here: the public
list prices in the template are hints only.

## What only real footage can qualify

| Capability | Why the offline A/B cannot settle it | Stage |
|---|---|---|
| Cut-on-action and rhythm retiming | Synthetic zoompans have uniform motion. The in-point choice and the "action-complete" interval come from the evaluator's real usable intervals, which only exist for generated clips with actual action. | E1 |
| Continuity after boundary changes | Retimed boundaries must still pass `continuity.assess` on real shots: subject position, screen direction, lighting. | E1 |
| Motion-graphic legibility over real images | Kinetic titles were judged on flat cards and zoompans. Product-reveal brackets need a real product box from the evaluator. | E1 |
| SFX taste and mix | SFX levels are LIBRARY level + style offset; they need human judgement on real picture and music. | E1 review |
| AI Expand (outpaint) | Fixture provider only (ground-truth render, labelled FIXTURE). The real LTX/Luma output quality, placement error and seam behaviour are unknown. | R1 |
| Semantic decomposition (VLM + SAM-3) | Local motion/saliency discovery only. The paid discoverer has never run. | D1 |

## Stage E1: editing on real generated footage (after Stage 0 passes)

* **Input:** the Stage 1 matched Flower shots (or Stage 2 film shots), already generated and evaluated. **E1 makes no
  new generation calls.** Production editing runs on clips that are already paid for. Only the evaluation of the
  edited cut is new.
* **Arms (same clips, music, seed and renderer):**
  * A: `editing` absent.
  * B-luxury, B-energetic, B-cinematic: `editing.rhythm`, `sfx` and `motion_graphics` on.
* **Calls per arm:** one final-cut evaluation. It needs the final-cut allowance: OCR and critics, as priced in the
  price file. One targeted-repair round is allowed only when the policy asks for it. That repair re-uses the inherited
  edit, which is tested offline: `test_pipeline_adopts_only_the_rendered_edit_timing` and the B rehearsal.
* **Stop rules:**
  * Stop on the first mandatory FAIL that is not repairable inside the round cap.
  * Never retry a provider call.
  * Keep every rejected cut.
* **Measured, not judged by the model:** `python -m creative.experiments.ab_compare` on every arm covers:
  * cut/beat alignment
  * motion after cuts
  * loudness
  * SFX events
  * end-card ink and contrast
  * evaluator states
* **Human review:** randomised blind packets (`core.artistic.blind_packet`) with at least three reviewers. Rate
  rhythm, cut-to-action, typography, SFX and product clarity on a 1–5 scale. Record ties.
* **Pass criteria (proposed):**
  * B is not worse than A on any mandatory evaluator check.
  * At least 80% of B's cuts fall within 80 ms of a beat or strong onset when the music has a steady beat.
  * Measured cuts equal the timeline cuts (median 0 ms).
  * Blind preference for B on rhythm, with no loss on product identity.

## Stage R1: AI Expand (reframe), one clip

* **Input:** one evaluated 16:9 Stage 1 clip of 5 s or less. Request: 9:16 expansion with
  `fal-ai/ltx-2.3-quality/outpaint`. Alternative: `luma/agent/ray/v3.2/reframe`.
* **Request bound:** 1 upload and 1 inference. It needs a price-file entry for each endpoint. `--approve-paid <endpoint>`
  names the endpoint, and the call goes only through the Core Gateway (`reframe/providers.py`). Without the Gateway it
  is refused.
* **Command (offline plan first, no call):**
  ```powershell
  python -m reframe plan <clip.mp4> --aspect 9:16 --provider ltx
  ```
  The live call runs inside an authorized Core run, never standalone.
* **Measured:**
  * source region preservation (reframe metrics: PSNR inside the source rectangle)
  * placement error recovered by `reframe.align`
  * seam visibility
  * temporal flicker in the generated margins
  * provider latency and receipt
* **Pass:** the source region is bit-identical after compositing, the margins show no visible seams on blind review,
  and flicker stays below the fixture threshold.

## Stage D1: semantic decomposition, one clip

* **Input:** the same clip. `FalDiscoverer(budget_usd=<cap>)` makes one VLM call plus one SAM-3 video call per object,
  with at most 3 objects. The estimate is checked before any call, and the Gateway enforces the cap.
* **Measured:**
  * object list against the brief's product
  * mask IoU against a hand-checked mask on 6 frames
  * delete/move edits: ghosting on the reconstructed background, from `decompose` metrics
* **Pass:** the product is found as the first object, IoU is at least 0.8, and no ghost is visible after delete on
  blind review.

## Order, caps and what is reported

1. Stage 0, which is already prepared: `PILOT_LAUNCH.md`.
2. E1, no generation.
3. R1.
4. D1.

Each stage writes:
* its manifest
* the admission result
* `attempts.jsonl` (the Gateway journal)
* media hashes
* the measured tables above
* spend per route

A stage that is BLOCKED writes its blockers and spends nothing.

Remaining environment risk: C: has about 0.1 GB free and holds the page file. Run stages with no other heavy jobs
(ledger E-01).
