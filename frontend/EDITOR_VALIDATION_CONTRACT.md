# Existing editor validation contract — Agent A handoff

Implementation commits: `b8f6294fd7c12175c723620a6db0843092d5229c` and
`44256b0dc87343de7e760ce20c7e0c92462cd28e`.
The canonical graph remains `unflat.editor/1`. No new Core or Backend schema is introduced.
Conformance data: `tests/fixtures/editor-validation-cases.json`; its base graph and
changes are test fixtures, not a second scene graph. Agent A owns the server mirror.

The frontend checks:

- Project/layer/source IDs match `[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`; layer IDs are unique.
- Layer start/in/duration are nonnegative safe integer ticks (duration positive).
  Visible/locked are boolean; an optional loop flag is boolean.
- Non-audio transforms contain exactly finite x/y/width/height/rotation. Width/height
  are positive; dimensions and absolute x/y are at most 16 times the maximum canvas
  dimension. Absolute rotation is at most 360 degrees.
- Referenced assets are own entries of the asset map and their `id` equals the key.
  Video/semantic/mask layers use video sources; images use images. Audio uses audio
  or video with actual `hasAudio === true` metadata. Filenames do not establish kind.
- Non-image/non-mask source intervals require finite positive source duration.
  In ticks must lie inside the source. Without looping, duration minus an explicit
  integral freezeTail must fit. freezeTail is nonnegative and shorter than the layer.
- An attached mask names an existing video parent, uses its source asset ID and has
  a valid mask ID. Actual source-mask hashes/coverage are a separate pending check.
- Existing canvas, delivery, volume, typography, fades and ducking checks remain.

`commitValidated(history, next, assets)` validates before changing any history state.
Rejected edits preserve present/past/future; the UI displays the error. Identifiers
are also escaped in generated HTML attributes, including unreferenced library assets.

Agent A must mirror these constraints in `backend/editor_schema.py` and bind kind,
duration and audio presence to registered measured asset metadata. B did not edit
that implementation. Server parity, complete stale-mask/source hash validation,
Backend-connected generation and native server export are not certified by these
frontend tests. The native editor compositor remains a subsequent bounded package.
