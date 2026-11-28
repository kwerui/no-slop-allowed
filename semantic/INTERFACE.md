# Semantic editing interface

`semantic` owns the editable-object contract. Other modules should treat its source media as immutable.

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

## Dependencies

Install `.venv/bin/pip install -r semantic/requirements.txt`; production needs `FAL_KEY`. Run the fully local demonstration with `.venv/bin/python -m semantic.demo`. It emits an original MP4, masks, edited MP4 and encode/decode preservation metrics in `outputs/semantic-demo/`. Tests deliberately use fake fal responses and synthetic NumPy frames.

For the one-call live SAM verification, create a gitignored `.env` containing `FAL_KEY=...`, then run `.venv/bin/python -m semantic.live`. It explicitly loads only `FAL_KEY`, never prints it, generates a short product-video input, verifies dimensions/frame alignment/source immutability, and writes timestamped observations to `outputs/semantic-live/`.

— Coder@Kristina
