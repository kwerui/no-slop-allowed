# Semantic editing interface

`semantic` owns the editable-object contract. Other modules should treat its source media as immutable.

## Measurement evidence and schema limitation

`semantic.measure` no longer uses prompt/model text as a proxy for what a video contains. It needs a
frame-bound multimodal analysis for the exact candidate file. With `FAL_KEY`, it samples six frames
into one contact sheet and calls `fal-ai/any-llm/vision`; in offline/test mode callers can supply the
same shape as `multimodal_analysis`:

```python
{
  "source_sha256": sha256(Path(candidate.asset_uri).read_bytes()).hexdigest(),
  "coverage": 0.0,  # 0..1, produced by the multimodal evaluator
  "evidence": "frames 0, 24 and 48 show the requested product and logo",
  "frame_observations": [{"frame_index": 0, "labels": ["product", "logo"]}],
}
```

Without that evidence it raises `MeasurementUnavailable`; it never turns prompt-word overlap into a
score. The VLM invocation (model, sampled frame indexes, score/evidence result, latency, and provider
cost when returned) is recorded in `ToolCall`. For each `must_keep` item with an aligned locked mask and local parent video, it compares the
actual masked pixels frame-by-frame. The score is the fraction of protected pixels unchanged; a
changed mask is `drifted`/`lost`. Items with no matching/aligned mask are emitted in the report's
`unavailable_preservation` extra field, not marked kept or assigned a score.

The current core `Preservation` schema cannot express `score=None` or `status="unavailable"`, and
`SemanticReport.brief_coverage` is mandatory. Nikolay should add these states to the core schema and
policy before unavailable evidence is allowed to affect a gate. Until then, callers must treat
`MeasurementUnavailable` as genuinely unmeasured (not a failed semantic check) and read
`unavailable_preservation` explicitly.

## Core entry points

Nikolay's pipeline discovers the real measurement implementation automatically:

```python
semantic.measure(*, candidate, plan, brief, workdir, parent=None, **kw) -> core.schemas.SemanticReport
semantic.repair(*, candidate, report, action, plan, brief, workdir, parent=None, **kw) -> core.schemas.Candidate
```

It returns evidence and 0..1 scores only; it never accepts or rejects a candidate. If no trustworthy mask is supplied, each `plan.must_keep` item is deliberately reported as `drifted`, rather than inventing an object-presence claim. Its `ToolCall` records a real local-media probe for `traces.json`.

## Shot-aware creative-quality feedback

The same one-call semantic VLM evaluation now builds a compact early/mid/late contact sheet for every planned shot. Its optional `SemanticReport.creative_findings` extra field is evidence only and is deliberately not a score or acceptance gate until calibrated against real generated footage. Reports carry `creative_quality_calibration="unverified_until_calibrated_on_real_generated_footage"` whenever findings were supplied.

Each finding is validated before emission and has this shape:

```python
{
  "shot_id": "s2",                 # exactly one Plan.shots[].shot_id
  "timestamp_seconds": 4.1,         # exactly one sampled timestamp for that shot
  "category": "product_identity",  # see allowed set below
  "severity": "warn",              # info | warn | fail
  "confidence": 0.91,
  "evidence": "observable, frame-bound reason",
  "suggested_correction": "specific local correction",
  "must_remain_unchanged": ["product bottle", "amber palette"],
}
```

Allowed categories are `product_identity`, `brand_consistency`, `visual_continuity`, `narrative_coherence`, `originality`, `commercial_authenticity`, `commercial_appeal`, `creative_appeal`, `generic_ai_cliche`, `generic_stock_imagery`, `excessive_visual_effects`, `repetition`, `repetitive_composition`, `unnecessary_visual_complexity`, and `unnecessary_spectacle`. Intentional stylisation is not a defect by itself. Physics, geometry, lighting-physics, temporal physical failures, and text/spelling are rejected here because vision and textcheck own them. Captions are never proof of product identity.

Damir should use only the returned `shot_id`s to regenerate the minimal affected shots, retaining every item in `must_remain_unchanged` across the cut. He should use shared product references, lighting, palette, and art direction across independently generated shots; otherwise product and brand identity drift even when each shot looks plausible in isolation. Nikolay may map these IDs into `NextAction.targets`; semantic does not change core policy or trigger regeneration by itself.

`semantic.apply` can repair a localised defect only when it is genuinely a background replacement and has a locked, frame-aligned product mask plus an equal-timeline replacement background. It cannot correct identity, art-direction, narrative, or generic-shot defects safely; those require targeted creative regeneration.

## Autonomous repair hand-off for core

Core now discovers `semantic.repair` when `NextAction.route_to == "semantic"`. It forwards the failed
candidate, semantic report, next action, plan, brief, parent, and work directory. The repair entrypoint
loads its local inputs from `candidate.params["semantic_repair"]`:

```python
{
  "layers_uri": "/absolute/path/layers.json",             # semantic.layers/v1 manifest
  "background_asset_uri": "/absolute/path/background.mp4" # same FPS/frame count as source
}
```

`layers.json` references a non-pickle NumPy mask array per `SemanticLayer`; it stores each layer's
tracking ID, display name, lock flag, and metadata. Existing in-memory `layers` or an explicit
`layers_uri` remain accepted for direct callers. `semantic.repair` rejects a missing/non-local background,
missing or unlocked masks, all-empty tracks, action targets without a matching layer, identity-risk
tracks, mismatched dimensions, or an incompatible replacement timeline. Core then records the failure
and falls back to creative rendering rather than fabricating a repair.

On success it calls the existing deterministic `semantic.apply`, which creates a child Candidate,
preserves source audio, rechecks protected pixels after encode/decode, and verifies source immutability.
The child carries serializable frontend paths in `params["semantic_repair_artifacts"]`:
`layers_uri`, `mask_uris`, `tracking_manifest_uri`, and `background_asset_uri`. Its ToolCalls include
both `semantic.apply` and `semantic.repair` for `traces.json`.

Remote SAM acquisition is possible only when an already-authorised caller explicitly injects a segmenter
and sets `allow_remote_segmentation=True`; the repair entrypoint never creates a Fal client or spends
credits itself. It never silently generates an inpainting/background asset.

## Input

Call `FalSamVideoSegmenter.segment(source_video, prompt, tracking_id, height, width)`.

For independent multi-object masks, call `segment_many(source_video, [(tracking_id, prompt), ...], height=..., width=...)`. The source uploads once; each target receives an independent SAM request so model mask order cannot silently become object identity.

- `source_video` is a local original asset; it is uploaded to fal but never overwritten.
- `prompt` is a SAM-3 text prompt such as `"product bottle"`.
- `tracking_id` is caller-supplied correlation data, not proof of visual identity. Call `tracking_manifest(layer, fps, model_scores)` and reject `identity-risk` observations before any camera-dependent analysis.

The adapter calls official fal endpoint `fal-ai/sam-3/video-rle` with `apply_mask: false`; the returned temporal RLE masks form a locked `SemanticLayer` by default.

## Output and composition

`SemanticLayer` contains `tracking_id`, `name`, `masks`, and `locked`. Send layers plus decoded/generated background frames to:

```python
replace_background_frames(original_frames, background_frames, layers)
```

It returns new frames. Pixels in locked masks are copied from the original video, so a background-generation module cannot alter protected product pixels. Call `preservation_metrics(original, candidate, layers)` then `require_preservation(...)` before accepting an edit; do this again after encode/decode.

`feather_outside_protection(mask, pixels)` is optional for visual blending. It never lowers opacity inside the hard protected mask; use it only on the generated/background side.

## Targeted regeneration

For a free/local correction from Damir's generated background frames:

```python
edited = local_background_edit(original_frames, damir_background_frames, locked_layers)
```

For a remote temporal correction, serialize `quad_masks_for_edit(...)` as a grayscale mask video and call `FalVoidVideoInpainter.edit(source_mp4, mask_mp4, prompt)`. The mask uses VOID's required convention: `0` editable, `255` keep. Validate the returned candidate against the original locked pixels before accepting it.

Kirill receives `tracking_manifest(...)` observations: frame index, timestamp, `bbox_xywh`, model score, tracking confidence, and state. Nikolay can invoke only the paths above; no orchestration schema is owned or changed by this module.

For Kirill's current `vision.SubjectRegion` contract, call `vision_subject_regions(layer, fps, model_scores=None)`. It emits protected, normalized `x1/y1/x2/y2` regions with `subject_id`, frame index, and semantic tracking confidence; occluded frames are omitted rather than represented as fabricated boxes.

Damir should hand off a downloaded local MP4 at the target timeline FPS with the same number of frames as the source being repaired; remote URLs and timeline retiming are rejected by `apply` to prevent accidental desynchronisation. Kirill can consume the resulting tracking manifest directly for cinematography diagnostics.

## Dependencies

Install `.venv/bin/pip install -r semantic/requirements.txt`; production needs `FAL_KEY`. Run the fully local demonstration with `.venv/bin/python -m semantic.demo`. It emits an original MP4, masks, edited MP4 and encode/decode preservation metrics in `outputs/semantic-demo/`. Tests deliberately use fake fal responses and synthetic NumPy frames.

For the one-call live SAM verification, create a gitignored `.env` containing `FAL_KEY=...`, then run `.venv/bin/python -m semantic.live`. It explicitly loads only `FAL_KEY`, never prints it, generates a short product-video input, verifies dimensions/frame alignment/source immutability, and writes timestamped observations to `outputs/semantic-live/`.

— Coder@Kristina
