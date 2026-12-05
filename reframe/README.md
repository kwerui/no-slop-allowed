# reframe: AI Expand and Intelligent Stabilise (UNFLAT P0)

Owner: Rendering@Damir. Two features you can call separately or chain together. Neither one writes to the source file.

```python
from reframe import ai_expand, intelligent_stabilise, expand_stabilise, EditStack, PaidApproval

intelligent_stabilise("in.mp4", "out/stab")                              # deterministic, no zoom
ai_expand("in.mp4", "out/exp", aspect="9:16", provider="ltx", prompt="…",
          approval=PaidApproval(frozenset({"fal-ai/ltx-2.3-quality/outpaint"})))
expand_stabilise("in.mp4", "out/both", provider="ltx", prompt="…", approval=…)
```

There is a CLI too: `python -m reframe {stabilise|expand|expand-stabilise|plan} …`. `plan` prints the exact fal request without calling fal.

Editor controls are specified in `editor_controls.json`, which is the contract for the frontend agent. `EditStack` gives the editor a non-destructive op list (`edits.json`) with undo and redo.

## What is reused, not re-implemented

| Need | Reused from |
|---|---|
| Camera motion | `decompose.motion.estimate_camera`: grid LK + RANSAC similarity chain, with masked objects excluded |
| Trajectory smoothing | `vision.cinematography._smooth_series`, Kirill's derivative-penalised smoother, using vision's planning and measuring lambdas. If scipy is missing, the same system is solved with numpy; a test checks both give the same answer. |
| Decode, encode, probe | `decompose.media` and `rendering.probe` / `rendering.tools` (FFmpeg argv only) |
| fal calls | `vision.fal_geometry.call_fal_bounded`: hard timeout, cancels the request on timeout |
| Semantic layers | `(T,H,W)` bool masks, the same as `semantic.models.MaskSequence` frames |

## How it works

**Intelligent Stabilise.** The camera path is reduced to four values per frame: centre x, centre y, roll and log-scale. Smoothing that path per segment, never across a failed or cut frame, keeps pans and pushes and removes shake. The correction for each frame is `C_t = S_t⁻¹ A_t`, where `A_t` is the real camera and `S_t` the smoothed one. The required background (`required_margins`) is computed exactly from `C_t⁻¹` of the output frame. Corrections are capped by `max_correction`.

- `fill="none"`: no zoom. Uncovered pixels are reported and come with a coverage mask.
- `fill="crop"`: conventional zoom-crop, labelled as conventional. It is never presented as AI Expand.

**AI Expand.**
1. Build the canvas from aspect, expand amount and anchor, or from explicit margins. The source sits on it 1:1.
2. Call the fal provider: LTX 2.3 outpaint (primary), Luma Ray 3.2 reframe (alternative), or FLUX.2 outpaint on one camera-space background plate (static-background fallback).
3. Register the provider's rendition of the source against the real frames. This gives one global similarity per clip and a temporal lag found by source-region error.
4. Match colours per channel on a ring just inside the source border, smoothed over time.
5. Composite: generated pixels outside the source rectangle, original pixels inside it, byte-exact. `invert_expand` returns the original frames.
6. Shift layer masks into canvas coordinates, and report protected layers that touch the frame edge.

If no generative provider is available the call is refused. Nothing is substituted: no mirrored, stretched or zoomed fill.

**Expand + Stabilise.**
1. Plan the stabilisation.
2. Expand the original clip by exactly the margins that plan needs.
3. Warp each expanded frame with `C_t` back to the source size.

The output keeps the source size, field of view, subject scale, frame count, duration and audio (the stream is copied). It has no holes and no zoom.

## Paid inference and credentials

- `Provider.run` needs a `PaidApproval` that names the endpoint (CLI: `--approve-paid <endpoint>`) **and** an active Core provider gateway (`core.providers`). Every upload and inference call goes through that gateway, so the run's paid authorization, upload authorization, spending limit, deadline and attempt ledger apply.
- Without both, the call raises an error and nothing is spent. There is no direct-credential path.
- Results are downloaded with `core.fetch` (HTTPS provider allowlist, byte limit, deadline).
- reframe never reads a key, and never logs, writes or traces one.
- The request arguments follow fal's official OpenAPI schemas, stored in `schemas/` and checked offline by `validate_arguments`.

## Fixture tests vs real generation

`FixtureProvider` is **not generative**. It returns a ground-truth wide render of a synthetic handheld scene and adds provider-like distortions: its own resolution, a 3 px / 0.6 % placement error, colour drift, and a re-rendered (blurred) source region. It exists to test alignment, colour matching, compositing, preservation, stabilisation and the metrics offline. Every report and demo that uses it is labelled `FIXTURE`.

**Still pending: a live generative run on fal.** It needs an authorized Core run (paid authorization and a budget) and the owner's approval of the spend.

## Tests and demo

```
.venv/Scripts/python -m pytest tests/test_reframe.py      # 11 tests, offline
.venv/Scripts/python -m reframe.demo outputs/reframe-demo  # before/after MP4s + metrics.json
```
