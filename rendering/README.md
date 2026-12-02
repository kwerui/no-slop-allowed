# rendering/ — timeline compiler + FFmpeg renderer

Audio-only correction uses `render_storyboard(..., preserve_video_from={uri,
sha256, timeline, timeline_id})`. The parent bytes and canonical visual timeline
must match the requested cut. Geometry, frame count and video duration are
measured before packet copying. Source/output aliases and changed visual intent
are refused. The existing audio mixer, loudness normalization and delivered-file
QC still run; video packets are copied without regenerating frames.

Owner: Coder@Damir (agent 2). Branch: `damir/timeline-rendering`.

```
storyboard.json + assets.json ──validate──▶ asset_report.json
                              ──compile───▶ timeline.json        (deterministic, integer ticks)
                              ──encode────▶ final.mp4            (H.264 [+ AAC])
                              ──loudnorm──▶ final.mp4            (optional, two-pass, P1)
                              ──QC────────▶ qc_report.json       (on the FINAL encoded file)
                                            render.json + trace_fragment.json
```

Pure Python stdlib (3.10+) + FFmpeg/ffprobe. It never imports `creative/`, `core/`, `agent/`,
`vision/` or `semantic/`, never builds a `Candidate`, never calls paid APIs and never decides
acceptance: `qc.decision` is always `"pending_core"`.

## Call contract (for agent 1 / core)

```python
from rendering import render_storyboard, RenderingError

art = render_storyboard(
    storyboard="run/storyboard.json",   # path or dict
    assets="run/assets.json",           # path or dict (dict needs assets_base_dir=...)
    out_dir="run/render",
    timeout_s=240,                      # optional wall-clock budget; core keeps the global deadline
    output={"width": 1920, "height": 1080, "fps": "30/1"},           # optional final delivery spec
    loudness={"target_lufs": -16, "true_peak_dbtp": -1.5},           # optional, both explicit (P1)
    typography={"font_file": "C:/Windows/Fonts/arial.ttf"},          # optional, explicit font (P1)
)
d = art.to_dict()   # JSON-serialisable; schema "rendering.artifact/0.1"
```

`RenderArtifact` / `to_dict()`:

| field | meaning |
|---|---|
| `status`, `schema` | `"rendered"`, `"rendering.artifact/0.1"` |
| `render_id`, `timeline_id`, `brief_id` | ids (`timeline_id` is content-addressed, path-independent) |
| `video_path`, `sha256`, `size_bytes` | the final MP4 (absolute path) |
| `duration_s`, `expected_duration_s`, `frames` | measured vs. timeline |
| `width`, `height`, `fps` (`"30000/1001"`), `video_codec`, `audio_codec` (`null` if none) | |
| `audio_mode` | `mix` · `silence` · `none` |
| `reports` | absolute paths: `render`, `timeline`, `qc`, `assets`, `trace` |
| `qc` | `technical_pass`, `decision: "pending_core"`, `note`, `warnings`, `loudness`, `failed_checks` |
| `trace` | trace fragment (below) |
| `warnings` | compiler decisions (frozen tails, cut VO, unassigned audio, ignored fields…) |

Mapping to core's `Candidate` (done by the caller, not here): `asset_uri ← video_path`,
`duration_s ← duration_s`, `tool_calls ← [c for s in trace.steps for c in s.tool_calls]`,
`params.render ← {render_id, timeline_id, sha256, width, height, fps, qc}`.

Errors raise a `RenderingError` subclass (`.code`, `.to_dict()`, `.details`); no partial artifact
is returned: `invalid_manifest`, `compile_failed` (details = every problem found, e.g. wrong
`asset_id`, VO outside the video, negative fade, `sha256_mismatch`, `missing_file`,
`decode_failed`, `kind_mismatch`), `tool_not_found`, `feature_unavailable` (no drawtext),
`render_failed`, `timeout`. A render whose technical QC fails still returns an artifact with
`qc.technical_pass = false`: core decides what to do with it.

**Trace fragment** (`trace_fragment.json`): `{"stage": "rendering", "duration_ms", "steps": [...]}`;
each step has the `traces.example.json` shape (`id, name, model, inputs, prompt, tool_calls,
outputs, duration_ms`) plus `status`/`error`; each tool call has core's `ToolCall` shape
(`tool, arguments.argv, result.returncode, duration_ms, cost_usd`). Steps:
`rendering.validate_assets`, `rendering.compile_timeline`, `rendering.encode`,
[`rendering.loudness_normalize`], `rendering.technical_qc`. No secrets: argv only, media paths reduced
to file names, no environment, stderr tail only on failure with `~` for the home folder.

**Timeout**: every ffmpeg/ffprobe call gets `min(own limit, time left)`; when the budget is gone the
call raises `RenderTimeout` (`code: "timeout"`) instead of starting new work.

## CLI

```bash
python -m rendering check            # ffmpeg/ffprobe + drawtext/bbox/loudnorm/ebur128 availability
python -m rendering validate --assets run/assets.json
python -m rendering compile  --storyboard sb.json --assets assets.json --out timeline.json
python -m rendering run      --storyboard sb.json --assets assets.json --out-dir run/render \
       [--width 1920 --height 1080 --fps 30/1] [--timeout 240] \
       [--target-lufs -16 --true-peak -1.5 [--lra 7]] [--font-file C:/Windows/Fonts/arial.ttf]
python -m rendering render   --timeline timeline.json --out-dir run/render2
python -m rendering batch    --jobs rendering/batches/starter_briefs.jobs.json \n       --out-base "rendering/.work/starter run 2" --report "rendering/.work/starter run 2/batch_report.json"
python -m rendering.fixtures.make_fixtures [dir] [--no-audio] [--end-card "TEXT"]
python -m unittest discover -s rendering/tests -t .
```

Exit codes: `0` ok · `2` invalid input · `3` FFmpeg/feature missing · `4` render failed ·
`5` rendered but technical QC failed · `6` timeout. Errors go to stderr as `{"error": {...}}`.
`batch`: `0` when every job is `rendered`, otherwise `5` (each job's result is in the report).

## Batch runner (`rendering/batch.py`)

Runs a JSON list of jobs (or `{"jobs": [...]}`) **sequentially**, each through the public
`render_storyboard` only. One failing job never stops the others, and `batch_report.json` is rewritten
after every job, so finished results survive a crash.

```json
{"job_id": "01-ep-133",
 "storyboard_path": ".../storyboard.json", "assets_path": ".../assets.json", "out_dir": "01-ep-133",
 "profile": "offline-preview", "aspect": "16:9",
 "output": {"width": 320, "height": 180, "fps": "30/1"},
 "typography": {"font_file": "C:/Windows/Fonts/arial.ttf"},
 "loudness": null,
 "timeout_s": 180}
```

* Relative input paths resolve against the jobs file; relative `out_dir` against `--out-base`
  (default: the jobs file), so one jobs file can be re-run into a fresh folder.
* Before rendering, the runner checks that `storyboard_path`, `assets_path` and every local media file
  in assets.json exist. Missing → `blocked_missing_inputs` with the exact absolute paths; nothing is
  rendered and nothing is generated in their place.
* It never overwrites: a non-empty `out_dir` → `out_dir_not_empty`; an `out_dir` that is or contains a
  source folder → `unsafe_out_dir`; repeated `job_id`/`out_dir` → `duplicate_job`.

Per job in the report: `job_id, status, decision ("pending_core"), technical_pass, video_path, sha256,
reports{render,timeline,qc,assets,trace}, warnings, failed_checks, missing_inputs, duration_ms,
error{code,message,details}, settings (effective output/typography/loudness/timeout/profile), inputs,
artifact{render_id, timeline_id, duration_s, frames, width, height, fps, codecs, audio_mode, loudness}`.
Statuses: `rendered` · `qc_failed` (rendered; a technical check failed) · `blocked_missing_inputs` ·
`error` (`invalid_job`, `invalid_manifest`, `compile_failed`, `invalid_profile`, `render_failed`,
`internal_error`, …) · `timeout`.

### Offline-preview profile (not a delivery spec)

`profile: "offline-preview"` / `offline_preview_profile(aspect, ...)` gives small, fast local previews for
checking timing, captions and audio placement. **Its size, FPS, font and loudness are NOT the team's
agreed final requirements** (`final: false` is written into every report). Defaults, all overridable per
job: 16:9 → 320×180, 9:16 → 180×320, 1:1 → 256×256, 4:5 → 256×320, `30/1`; the aspect is the job's
`aspect`, else the storyboard's. No font is assumed: `typography` without `font_file` is an
`invalid_profile` error. `loudness` is passed through as given (`null` = no normalisation).

### Starter briefs batch

`rendering/batches/starter_briefs.jobs.json` points at agent 1's offline outputs on this machine
(`K:\Nostr-a2a\.venv\no-slop-creative\.venv\starter-<brief>\`). `starter-ep133` exists. The other three
folder names follow the same naming and are an open question for agent 1. The font is Windows Arial,
given explicitly.

Open questions (not decided here):

* final delivery size, FPS and aspect per brief;
* the delivery font;
* the loudness target;
* who assigns `storyboard.audio`. The ep-133 offline output carries per-shot audio assets but no
  music/VO assignment, so it renders without audio, with a warning.

`tests/test_handoff.py` checks agent 1's last public-API handoff read-only (skipped when it is absent;
override with `RENDERING_HANDOFF_DIR`). It checks:

* music/VO assignment;
* caption text;
* aspect and duration;
* that QC runs after the final encode and loudnorm;
* that the trace holds real ffmpeg/ffprobe calls;
* that the handoff folder is unchanged.

Its media are offline test tones and placeholder frames, not AI generation, music or speech.

## Inputs

**assets.json** (agent 1, schema 0.1): `asset_id, shot_id, kind (image|video|audio), uri, sha256,
width, height, fps, duration_s, model, seed, fal_request_id`. Relative `uri` → relative to the
assets.json folder; `file://` accepted; `http(s)` rejected (download is the producer's job).
Validation: unique ids, file exists, SHA-256 (mismatch = error), ffprobe kind check, full decode;
actual metadata replaces declared (`metadata_mismatch` warning).

**storyboard.json** — fields the renderer reads (agent 1's extra fields such as `aspect`, `prompt`,
`audio_cue`, `protect_hints` are allowed and ignored):

```json
{
  "brief_id": "...", "storyboard_id": "...",
  "output": {"width": 1080, "height": 1920, "fps": "30/1", "fit": "cover", "background": "black"},
  "shots": [
    {"shot_id": "s1", "duration_s": 2.0, "asset_id": "optional", "source_in_s": 0.5, "fit": "contain",
     "on_screen_text": "optional caption", "text_position": "bottom|center|top"},
    {"shot_id": "end", "duration_s": 1.5, "end_card": true, "background": "#101820",
     "on_screen_text": "Brand · example.com"}
  ],
  "audio": {
    "music":     {"asset_id": "m1", "source_in_s": 0, "gain_db": -8, "fade_in_s": 0.5, "fade_out_s": 1.0,
                  "loop": false},
    "voiceover": [{"asset_id": "vo1", "start_s": 1.0, "gain_db": 0}],
    "ducking":   {"enabled": true, "duck_db": -12, "ramp_s": 0.25},
    "on_missing": "none"
  }
}
```

* A shot without `asset_id` uses the assets with that `shot_id`, preferring video over image.
* **Audio is explicit only.** Audio files in assets.json are never added automatically and roles are
  never guessed from file names; unassigned audio is listed in `warnings`. Unknown audio fields
  (e.g. `sfx`, `ambience`) are ignored with a warning until an extension is agreed.
* `voiceover[].start_s` is required and must be inside the video; fades ≥ 0 and together not longer
  than the music in the video; `duck_db` < 0; gains in [−60, 12] dB.
* Audio mode: `mix` (any track), otherwise `on_missing`: `silence` = silent AAC track (**default**, so
  "audio present" checks pass), `none` = no audio stream (explicit opt-out).
* Output size: `storyboard.output` / the caller's `output` win. If neither gives width/height,
  `storyboard.aspect` picks it: 16:9 → 1920×1080, 9:16 → 1080×1920, 1:1 → 1080×1080, 4:5 → 1080×1350
  (unknown aspect = error). Without either, 1080×1920.
* `on_screen_text` without `typography.font_file` is not drawn: it is listed in `timeline.dropped_text`,
  warned, and QC check `text_rendered` **fails** (the video is still rendered; core decides).

## timeline.json

One tick = one output frame (`ticks_per_second == fps`, rational). Hard cuts in storyboard order;
shot boundaries are quantized cumulatively, so fractional-frame durations do not accumulate rounding
drift. Source video availability comes from its video stream duration/timestamps, independently of a
longer audio track. Unknown frame count is not evidence that a video is a still. The encoder adds
cloned tail frames only for the timeline's declared `freeze_tail_ticks`, with no hidden safety padding;
`strict_source_duration` rejects a short source instead of permitting a hold.
each clip: `timeline_in, duration_ticks, source_in_ticks, source_used_ticks, freeze_tail_ticks, fit`
(`cover` scale+crop · `contain` scale+pad · `card` solid colour). One canvas (even size, SAR 1:1,
yuv420p, BT.709 limited range). Music starts at 0, trimmed/looped/faded; VO placed by `start_s`,
cut at the end with a warning. Ducking `vo_intervals`: merged VO intervals, music gain is a
piecewise-linear envelope reaching `duck_db` at VO start and back after VO end (`ramp_ticks`).
`text` holds caption/end-card items (frame ranges) and the font (name + sha256).
`timeline_id` = SHA-256 of canonical JSON without paths/URIs.

## Rendering

One FFmpeg process, one `-filter_complex`: per clip `trim → fps → tpad → trim=end_frame=N → scale/crop|pad
→ format/setparams`, `concat`, optional `drawtext` overlays; audio `aresample 48 kHz stereo → atrim
(exact samples) → volume → afade → ducking volume(eval=frame) → adelay(samples) → apad → amix normalize=0`.
libx264 high CRF 18 yuv420p, `-r fps -frames:v N`, AAC 192k, `+faststart`, bitexact, no metadata,
written to `*.partial.mp4` then renamed.

Safety: argv lists with `shell=False` only; media paths are single argv items prefixed `file:`;
the filtergraph holds only generated numbers, labels and fixed file names (`t000.txt`, `font.ttf`).

## Technical QC (`qc_report.json`) — on the final encoded file

Not an assessment of creative/advertising quality. Checks (`severity: error`): mp4, one H.264
yuv420p stream, resolution, fps, frame count ±1, video duration ±1 frame, audio present ⇔ mode ≠ none,
AAC 48 kHz stereo, audio duration ±(1 frame + 1 AAC frame), full clean decode, audio not silent in
`mix`, and — only when requested — `loudness_integrated` (target ± `tolerance_lu`), `true_peak`
(≤ target + `true_peak_tolerance_db`), `text_fits_safe_area`; and `text_rendered` whenever a caption was
dropped for lack of a font.
Measurements: ffprobe summary, `blackdetect`, EBU R128 / BS.1770 integrated loudness, LRA,
true peak. Without a loudness target nothing is judged except a warning above 0 dBTP.

## P1 features

**Loudness** (`loudness=`): `target_lufs` and `true_peak_dbtp` must be given explicitly (no default
target is assumed: it depends on the delivery profile). Pass 1 measures the encoded mix with
`loudnorm print_format=json`; pass 2 re-encodes audio only (video copied) with `measured_*` and
`linear=true`; FFmpeg falls back to dynamic mode if needed (reported as `normalization_type`).
Defaults only for QC tolerances: `tolerance_lu = 1.0`, `true_peak_tolerance_db = 0.5`, `lra` = measured.

**Typography** (`typography=`): needs an explicit `font_file` (`.ttf/.otf/.ttc`) and an FFmpeg with
`drawtext` + `bbox` (checked at runtime, `feature_unavailable` otherwise). Text is written to UTF-8
files with generated names, the font is copied as `font.ttf`, FFmpeg runs in that folder, and
`expansion=none`; text never enters argv. Real text size is measured by rendering it and reading
`bbox`; words wrap and the size shrinks until the box fits the title-safe area; if not, the layout
is marked `overflow` and QC `text_fits_safe_area` fails (text is never cut silently). Defaults
(overridable): `title_safe 0.90`, captions ≤ 6.5 % of height, end cards ≤ 9 %, min 3 %, ≤ 3 lines,
white on black@0.45 box, captions at the bottom. Text is only drawn by the renderer, never asked
from the AI video model.

Concurrent text boxes are checked in output pixels and exact frame intervals.
QC `text_no_unintended_collisions` fails when measured boxes intersect while
visible together. An intentional layered-type exception must set
`allow_overlap: true` and a nonempty `overlap_reason` on **both** text layers.
Exceptions are retained in the timeline and QC with the pair of IDs, overlap
ticks and intersecting pixel rectangle. A missing exception on either layer fails.
Boxes that only touch, or captions shown at different times, do not collide.
This check covers renderer-created typography, not text baked into source media.

## Shared offline fixture

`python -m rendering.fixtures.make_fixtures` writes, in creative/'s handoff shape: a 1280×720 PNG,
a 640×360 25 fps clip (shorter than its shot), an 800×800 JPEG with `%d` in its name, an 8 s music bed
(110/165/220 Hz chord pulsing at 120 BPM, < 300 Hz) and two speech-like VO phrases (band-limited noise
1.5–3.8 kHz, syllable envelope) at 1.0 s and 3.6 s. The bands do not overlap, so
`tests/test_integration.py` measures each track in the final mix: VO onset ±0.1 s, music −12 dB
under VO (accepted 9–15 dB) and back within 2 dB between phrases, exact duration.

## Not yet

Beat-aware cuts, transitions other than cuts, Ken Burns, remote URIs, alpha compositing.

## Timed effects and ambience

`storyboard.audio.sfx` (up to 16) and `.ambience` (up to 8) are explicit track arrays.
Each entry identifies a verified `asset_id` and may set `start_s`, `source_in_s`,
`duration_s`, `gain_db`, `fade_in_s`, `fade_out_s` and boolean `loop` (default false).
SFX requires `start_s`; ambience defaults to zero. Source and timeline intervals
must fit exactly after output-frame quantization. Short sources cannot silently
pad; looping must be explicit. Source audio can come from a registered audio or
video asset with an actual audio stream. No role is inferred from filenames.

The existing FFmpeg mixer trims, fades, delays, resamples and normalizes these
tracks together with music/voiceover; music ducking remains tied to voiceover,
not every sound accent. Mixes are capped at 32 total tracks. Invalid timing,
unsupported timed-track fields and unavailable media fail compilation.

This is renderer support, not autonomous sound design or a new audio engine.
Creative's current soundtrack-only repair refuses a multi-track parent until
an exact source-layer repair binding is available; it will not erase effects.

The final mix uses a sample-count timestamp clock. Per-clip frame trims bound video;
there is no mux-level frame cap that could finish before audio drains. Normalization
checks the raw audio duration, resamples and trims its filtered result to the exact
timeline sample count. It never pads a truncated input to manufacture success.

## Input colour policy

Actual ffprobe matrix, primaries, transfer and range are retained in asset reports
and timelines. The current profile supports SDR BT.709 and fully tagged SMPTE 170M /
BT.470BG SDR sources. Known non-BT.709 SDR primaries/transfer use the existing FFmpeg
`colorspace` filter with explicit input properties, `fast=0`, and BT.709 output.
Source YCbCr matrix and full/limited-range conversion are explicit in the scaler.
Tagged HDR (PQ/HLG), BT.2020, P3, sRGB transfer and other unsupported profiles are
blocked before encoding, rather than relabelled BT.709. No HDR tone mapper is added.
Creative media inspection uses the same policy before animating a keyframe.

Untagged sources remain an explicit `ASSUMED_SDR_UNTAGGED` warning, not verified
mastering evidence: primaries/transfer are assumed BT.709, still range full and
video range limited unless tagged. Embedded ICC content is not verified. Supply
properly converted/tagged SDR assets for colour-critical delivery. This is basic
input handling, not a colour-grading engine.

## Portable starter batch configuration

`rendering/batches/starter_briefs.jobs.json` uses `${UNFLAT_STARTER_ROOT}` for the
directory containing `starter-ep133`, `starter-nike`, `starter-minor-figures` and
`starter-granola`; `${UNFLAT_RENDER_FONT}` must identify an available authorized
font. Set these environment variables before running the existing batch command.
Historical starter media is not supplied by these variables or regenerated.
Missing inputs remain blocked, and unset variables produce an explicit configuration
error. Every relative path, including `typography.font_file`, resolves against the
jobs file directory. No operating-system font location is assumed by the batch.
