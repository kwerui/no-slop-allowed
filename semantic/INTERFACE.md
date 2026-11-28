# Semantic editing interface

`semantic` owns the editable-object contract. Other modules should treat its source media as immutable.

## Input

Call `FalSamVideoSegmenter.segment(source_video, prompt, tracking_id, height, width)`.

- `source_video` is a local original asset; it is uploaded to fal but never overwritten.
- `prompt` is a SAM-3 text prompt such as `"product bottle"`.
- `tracking_id` is caller-supplied and stable across the video; use it to associate physics, creative, and orchestration decisions with one object.

The adapter calls official fal endpoint `fal-ai/sam-3/video-rle` with `apply_mask: false`; the returned temporal RLE masks form a locked `SemanticLayer` by default.

## Output and composition

`SemanticLayer` contains `tracking_id`, `name`, `masks`, and `locked`. Send layers plus decoded/generated background frames to:

```python
replace_background_frames(original_frames, background_frames, layers)
```

It returns new frames. Pixels in locked masks are copied from the original video, so a background-generation module cannot alter protected product pixels.

## Dependencies

Install `pip install -r semantic/requirements.txt`; production needs `FAL_KEY`. Tests deliberately use fake fal responses and synthetic NumPy frames.

— Coder@Kristina
