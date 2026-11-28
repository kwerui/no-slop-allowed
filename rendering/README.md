# rendering/ вЂ” timeline compiler + FFmpeg renderer (P0)

Owner: Coder@Damir. Branch: `damir/timeline-rendering`.

```
storyboard.json + assets.json в”Ђв”Ђvalidateв”Ђв”Ђв–¶ asset_report.json
                              в”Ђв”Ђcompileв”Ђв”Ђв”Ђв–¶ timeline.json   (deterministic, integer ticks)
                              в”Ђв”Ђrenderв”Ђв”Ђв”Ђв”Ђв–¶ final.mp4 (H.264 [+ AAC]) + render.json (tech QC)
```

The renderer reads only these JSON contracts. It does not import or depend on
`creative/`, `semantic/`, `vision/`, `core/agent/` or the fal wrapper, does not
generate media, and does not accept/reject results: `render.json.qc.decision` is
always `"pending_core"`, the acceptance call belongs to core (Nikolay).

Pure Python stdlib (3.10+) + FFmpeg/ffprobe binaries. No pip dependencies.

## Commands

From the repo root:

```bash
python -m rendering check                                   # ffmpeg/ffprobe found?
python -m rendering validate --assets path/assets.json [--out report.json]
python -m rendering compile  --storyboard sb.json --assets assets.json --out timeline.json
python -m rendering render   --timeline timeline.json --out-dir outputs/run1
python -m rendering run      --storyboard sb.json --assets assets.json --out-dir outputs/run1
#   optional on compile/run: --width 1080 --height 1920 --fps 30000/1001
python -m rendering.fixtures.make_fixtures          # local fixture in rendering/.work/, no APIs
python -m unittest discover -s rendering/tests -t .
```

Exit codes: `0` ok В· `2` invalid input (validation/compile) В· `3` FFmpeg missing В·
`4` FFmpeg render failed В· `5` rendered, but a technical QC check failed (render.json is written).
Errors are printed to stderr as `{"error": {"code", "message", "details"}}`.

FFmpeg is located via `$FFMPEG`/`$FFPROBE`, then `PATH`, then WinGet's install folders
(`winget install --id Gyan.FFmpeg -e --source winget`).

## Input: assets.json (preliminary contract from agent 1, schema 0.1)

```json
{"schema_version": "0.1", "brief_id": "...", "assets": [{
  "asset_id": "...", "shot_id": "...", "kind": "image|video|audio",
  "uri": "...", "sha256": "...", "width": null, "height": null, "fps": null,
  "duration_s": null, "model": null, "seed": null, "fal_request_id": null}]}
```

* Relative `uri` в†’ resolved against the directory of assets.json. `file://` URIs are accepted.
  `http(s)://` is rejected in P0 (download is the producer's job).
* Validation per asset: required fields, unique `asset_id`, file exists, SHA-256 (mismatch = error,
  missing = warning + computed), ffprobe kind check (image = still, video = moving, audio = audio stream),
  full decode (`ffmpeg -v error -f null`). Actual metadata **replaces** declared values;
  differences are reported as `metadata_mismatch` warnings.
* Audio assets may have `shot_id: null`.

## Input: storyboard.json (assumed by the renderer вЂ” creative/ owns the real schema)

There is no team storyboard schema in the repo yet, so the renderer reads only this subset:

```json
{
  "brief_id": "...", "storyboard_id": "...",
  "output": {"width": 1080, "height": 1920, "fps": "30/1", "fit": "cover", "background": "black"},
  "shots": [
    {"shot_id": "s1", "duration_s": 2.0},
    {"shot_id": "s2", "duration_s": 3.0, "asset_id": "optional explicit asset",
     "source_in_s": 0.5, "fit": "contain"}
  ],
  "audio": {
    "music":     {"asset_id": "m1", "gain_db": -8, "fade_in_s": 0.5, "fade_out_s": 1.0, "loop": false,
                  "source_in_s": 0},
    "voiceover": [{"asset_id": "vo1", "start_s": 1.0, "gain_db": 0}],
    "ducking":   {"enabled": true, "duck_db": -12, "ramp_s": 0.25},
    "on_missing": "none"
  }
}
```

Defaults: output 1080Г—1920 @ 30/1, `fit: cover`, music в€’8 dB, VO 0 dB, duck в€’12 dB with 0.25 s ramps.
Unknown fields are ignored. A shot without `asset_id` takes the asset(s) whose `shot_id`
matches, preferring video over image (manifest order breaks ties).

## timeline.json (renderer-owned, schema 0.1)

* **Time**: one tick = one output frame (`time_base.ticks_per_second == fps`), FPS is a
  rational string (`"30000/1001"`). Every in/out/duration is an integer tick; seconds are
  rounded half-up with exact `Fraction` arithmetic (`1.5 s @ 30 fps = 45`).
* **Video track**: hard cuts in storyboard order. Each clip: `timeline_in`, `duration_ticks`,
  `source_in_ticks`, `source_used_ticks`, `freeze_tail_ticks` (video shorter than shot в†’ last frame held,
  with a warning), `fit` (`cover` = scale+crop, `contain` = scale+pad), asset ref with sha256.
* **Canvas**: one size/fps/SAR 1:1/yuv420p for all clips; dimensions must be even.
* **Audio**: `mode` is explicit вЂ” `mix` (tracks present), `none` (no audio stream, default when the
  storyboard has no audio) or `silence` (`on_missing: "silence"` в†’ silent AAC track).
  Music starts at 0, is trimmed to the video, optionally looped, faded. VO is placed at `start_s`,
  cut at the end of the video if needed (warning).
* **Ducking** (`vo_intervals`): merged VO intervals; music gain is a piecewise-linear envelope
  reaching `duck_db` at VO start and back to 0 dB after VO end (ramps of `ramp_ticks`). It is
  deterministic and needs no signal analysis.
* `timeline_id` = `tl_` + SHA-256 of the canonical JSON **without** paths/URIs, so the same
  storyboard + same asset bytes give the same id on any machine.
* `warnings` lists everything the compiler had to decide (freeze, cut VO, unused assets, no audio).

## Rendering

One FFmpeg process, one `-filter_complex`:

* image: `image2 -pattern_type none -loop 1 -framerate <fps>` в†’ `fps`, `trim=end_frame=N`;
* video: `trim=start` в†’ `fps` в†’ `tpad=stop_mode=clone` в†’ `trim=end_frame=N`;
* each clip в†’ scale/crop or scale/pad в†’ `setsar=1,format=yuv420p` в†’ `concat`;
* audio: `aresample=48000` stereo, `volume`, `afade`, ducking `volume=вЂ¦:eval=frame`, `adelay=<samples>S`,
  `amix normalize=0`, padded/trimmed to the exact sample count;
* encode: libx264 high, CRF 18, yuv420p, `-r <fps> -frames:v <duration_ticks>`, AAC 192k 48 kHz stereo,
  `+faststart`, bitexact flags, no metadata. Written to `*.partial.mp4`, then atomically renamed.

Safety: `subprocess` with argv lists and `shell=False` only; every media path is its own argv item
prefixed `file:` (no option/protocol injection, spaces/`&`/`%` safe); the filtergraph contains only
numbers and generated labels, never brief text, shot ids or paths. Tested with a fixture directory
`fixture assets with spaces & 100%` and shot ids containing `; && $( ) "`.

## render.json

`render_id`, `timeline_id`, `brief_id`, `uri` (relative to render.json), `sha256`, `size_bytes`,
`duration_s`, `expected_duration_s`, `frames`, `resolution`, `fps`, `codec {container, video, audio}`,
`audio_mode`, `renderer {version, ffmpeg, argv (paths reduced to file names)}`, `created_at`, and
`qc`:

* `checks[]` (`name, passed, severity, expected, actual`): mp4 container, 1 video stream, h264, yuv420p,
  resolution, fps, frame count В±1, video duration В±1 frame, audio presence matches `audio.mode`,
  AAC/48 kHz/stereo, clean full decode;
* `measurements`: full ffprobe summary, near-black segments (`blackdetect`), EBU R128 integrated
  loudness, LRA and true peak (`ebur128=peak=true`);
* `warnings`: black video, true peak > в€’1 dBTP, loudness outside в€’24вЂ¦в€’9 LUFS;
* `technical_pass` + `decision: "pending_core"`.

## Not in P0 (on purpose)

Transitions other than cuts, Ken Burns/motion on stills, captions/text overlays, beat-aware cutting,
loudness normalisation (measured, not corrected), remote URIs, alpha compositing.
Beat-aware editing is the next step after the end-to-end render is accepted.
