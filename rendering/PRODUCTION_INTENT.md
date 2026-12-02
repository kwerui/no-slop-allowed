# Bounded production controls in the existing renderer

These are extensions of the existing storyboard/timeline compiler and FFmpeg
renderer, not a second engine or Core scene graph. The planner receives the
default production canvas and can describe the explicit controls below. Custom
delivery overrides must retain compatible coordinates and timing.

## Graphics and exact text

An optional shot `graphics` list contains at most eight entries:

```json
{"type":"rectangle_fade_in","box_xywh":[20,130,280,6],
 "color":"#204080","start_s":0,"end_s":1.5,"fade_s":0.5}
```

Coordinates are integer delivery pixels, dimensions positive/even, boxes inside
the canvas, colors exact hex. Time is relative to the nominal shot; compilation
uses the existing integer frame clock. Fades require at least two visible frames.
`graphic_card: true` allows an explicit background/graphic field without fake
photography. Exact `text_layers` can carry
`animation: {type: "fade_in", duration_s: 0.5}`. Glyph opacity reaches one on the
last fade frame; text still uses the safe UTF-8 file/drawtext path. Layout and
collision checks remain enforcing. A backing box is a separate fixed treatment.

Creative plans carry these controls in optional per-shot `rendering`, which is
checked against the selected proposal. Deterministic production assets are made
through this existing renderer, decoded, hashed and checked with technical QC.
They retain the existing scoped asset reuse path. Missing graphic instructions
block; the previous universal hardcoded green line is not substituted.

## Intentional transitions

Cuts remain default. An incoming shot may request
`transition_in: {type: "dissolve", duration_s: 0.5}`. Unsupported transitions,
first-shot transitions, zero/subframe durations, overlaps exceeding either shot
or one second are rejected.

The nominal shot starts, total frame count, text and audio clocks stay fixed.
The outgoing source gets an additional real handle, overlapping the incoming
interval. A still/photo/card may intentionally remain still through its handle.
A video must have sufficient real frames, no frozen tail, and
`transition_handle_evidence: {source_sha256, evidence_ref, usable_ranges_s}` covering
the entire selected interval plus handle. Production binds this to Core's clip
report and usable intervals. Physical duration or a global action PASS alone
does not establish that an extra handle is usable. Unknown evidence blocks.

Inputs are sampled at delivery fps; composited frames receive exact frame ticks
without another resampling pass that can discard the final frame. No cloned
padding hides insufficient frames. Final frame/decode/duration/audio QC still
runs independently.

## Source-bound subject and logo protection

`protected_regions_required: true` blocks when no region evidence is supplied.
Each `protected_regions` entry needs:

- Exact `source_sha256` and measured decoded `source_size: [width,height]`.
- Source-pixel `box_xywh`, `kind: product|logo|subject`, `method`, `evidence_ref`.
- `coverage: whole_interval`; video additionally needs `source_range_s` covering
  the selected interval and any dissolve handle.

The compiler maps boxes through contain/cover and rejects cropping a required
region. A conservative two-pixel guard covers scale rounding. Actual measured
text footprints and graphic rectangles are checked for spatial **and temporal**
intersection before encoding, including the outgoing dissolve interval. QC
also checks obstruction and requires measured layouts for all text items.
No intentional-obstruction override is implemented.

Binding bytes/coordinates does not prove that an arbitrary box identifies a real
product. Approved whole-interval localisation must come from supplied evidence
or A's perception integration. The authored fixture has known generated geometry;
it does not establish general computer-vision accuracy. Missing undeclared
protection is not certified as PASS. REN-NEW-009 therefore remains PARTIAL.

## Evidence and limitations

`docs/recovery/agent_b_evidence/B3_RENDERING_QUALITY.json` records exact test
sources/commands, decoded frame measurements, hashes and technical QC. Its
36-frame, three-second fixture demonstrates timing, a six-frame dissolve, a
graphic fade and exact closing text. The product and pixels are locally authored;
this is not an AI-generated advertisement or artistic benchmark. Extracted frames
are in `B3_RENDER_CONTACT.png`; no MP4 is committed.

The audio-copy visual fingerprint includes graphics and protection intent so an
audio-only repair cannot silently copy a visually incompatible parent. Scoped
changes to shot rendering controls still require an explicitly supported edit
operation; unsupported repair scope retains the parent.

Only these small primitives are supported. Automatic localisation, advanced
motion design and native editor composition remain separate work. Exact decoded
solid-card RGB fidelity is not qualified; B-NEW-006 records a measured color
deviation rather than attributing it to an unverified cause. Technical QC never
establishes advertising quality or final Core acceptance.
