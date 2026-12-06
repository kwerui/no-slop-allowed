"""timeline.json -> MP4 (H.264 + AAC) via a single FFmpeg filtergraph.

Exactness strategy: every clip is normalised to the canvas and the output fps, then
cut with trim=end_frame=N, so the concatenated video has exactly duration_ticks frames.
Audio is padded/trimmed to the exact sample count of the timeline.
"""

from __future__ import annotations

import json
import os
import tempfile
from fractions import Fraction
from pathlib import Path

from .errors import RenderFailed,CompileError
from .rational import fmt_decimal, parse_fps, ticks_to_samples, ticks_to_seconds
from .tools import media_arg, require_tool, run

# x264's automatic thread count scales with host CPUs and buffers extra frames per
# thread. Bound that memory on shared render hosts without changing quality settings.
VIDEO_ARGS = ["-c:v", "libx264", "-threads:v", "4", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
              "-profile:v", "high", "-tune", "film"]
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "192k"]


def _sec(ticks: int, fps: Fraction) -> str:
    return fmt_decimal(ticks_to_seconds(ticks, fps))


def video_source_filters(start_ticks: int, fps: Fraction) -> list[str]:
    """Normalize source time once, for both delivery and boundary evidence."""
    trim=[f'trim=start={_sec(start_ticks,fps)}'] if start_ticks else []
    return [*trim,'setpts=PTS-STARTPTS',f'fps={fps.numerator}/{fps.denominator}']


def _color(bg: str) -> str:
    return "0x" + bg[1:] if bg.startswith("#") else bg


SCALE_OPTS = "flags=lanczos:out_color_matrix=bt709:out_range=tv"


def _fit_filters(fit: str, w: int, h: int, bg: str, color: dict | None = None) -> list[str]:
    options=SCALE_OPTS
    if color:
        options+=f":in_color_matrix={color['input_matrix']}:in_range={color['input_range']}"
    if fit == "contain":
        return [f"scale={w}:{h}:force_original_aspect_ratio=decrease:{options}",
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={_color(bg)}"]
    return [f"scale={w}:{h}:force_original_aspect_ratio=increase:{options}", f"crop={w}:{h}"]


def _duck_expr(ducking: dict, fps: Fraction) -> str:
    """Piecewise-linear gain: 1 outside VO, 10^(duck_db/20) during VO, linear ramps."""
    floor = 10 ** (ducking["duck_db"] / 20)
    r = ticks_to_seconds(ducking["ramp_ticks"], fps)
    rs = fmt_decimal(r)
    envs = []
    for a, b in ducking["intervals"]:
        a_s, b_s = ticks_to_seconds(a, fps), ticks_to_seconds(b, fps)
        envs.append(f"clip(min((t-{fmt_decimal(a_s - r)})/{rs}\\,({fmt_decimal(b_s + r)}-t)/{rs})\\,0\\,1)")
    env = envs[0]
    for e in envs[1:]:
        env = f"max({env}\\,{e})"
    return f"1-{fmt_decimal(Fraction(1) - Fraction(repr(floor)))}*{env}"


def build_command(timeline: dict, out_path: Path, *, text_filters: list[str] | None = None,
                  copy_video_from: Path | None = None,editor_text_files:dict | None=None) -> list[str]:
    """Build the FFmpeg argv. Only generated numbers/labels/file names go into the filtergraph."""
    ffmpeg = require_tool("ffmpeg")
    fps = parse_fps(timeline["fps"])
    fps_s = timeline["fps"]
    w, h = timeline["canvas"]["width"], timeline["canvas"]["height"]
    bg = timeline["canvas"].get("background", "black")
    total = timeline["duration_ticks"]
    audio = timeline["audio"]
    sr = audio["sample_rate"]
    n_samples = ticks_to_samples(total, fps, sr)

    args = [ffmpeg, "-nostdin", "-hide_banner", "-y", "-v", "error",'-filter_complex_threads','1']
    graph: list[str] = []
    idx = 0
    vlabels = []
    if copy_video_from is not None:
        args += ['-i',media_arg(copy_video_from)]
        idx=1
    for clip in ([] if copy_video_from is not None else timeline["video_track"]):
        n = clip["duration_ticks"]
        path = clip["asset"]["path"] if clip["asset"] else None
        chain: list[str]
        if clip["kind"] == "card":
            color = _color(clip["card"]["background"])
            args += ["-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:r={fps_s}:d={_sec(n + 1, fps)},format=rgb24"]
            chain = [f"fps={fps_s}", f"trim=end_frame={n}", "setpts=PTS-STARTPTS", f"scale={w}:{h}:{SCALE_OPTS}"]
        elif clip["kind"] == "image":
            args += ["-f", "image2", "-pattern_type", "none", "-loop", "1", "-framerate", fps_s,
                     "-t", _sec(n + 1, fps), "-i", media_arg(path)]
            chain = [f"fps={fps_s}", f"trim=end_frame={n}", "setpts=PTS-STARTPTS"]
        else:
            args += ["-i", media_arg(path)]
            chain = video_source_filters(clip['source_in_ticks'],fps)
            if clip['freeze_tail_ticks']:
                chain.append(f"tpad=stop_mode=clone:stop={clip['freeze_tail_ticks']}")
            chain += [f"trim=end_frame={n}", "setpts=PTS-STARTPTS"]
        from .color import conversion_filters, grade_filters
        color=(clip.get('asset') or {}).get('color_policy')
        chain += conversion_filters(color)
        chain += grade_filters(clip.get('grade'))
        if (clip.get('asset') or {}).get('noncanonical_display_geometry'):
            # BUG-32: fit the display geometry, not the stored pixels (non-square SAR would be stretched)
            chain += ["scale='trunc(iw*sar/2)*2':ih", "setsar=1"]
        chain += (_fit_filters(clip["fit"], w, h, bg,color) if clip["kind"] != "card" else []) + [
            "format=yuv420p", "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709",
            "setsar=1","settb=AVTB"]
        label = f"v{clip['index']}"
        graph.append(f"[{idx}:v:0]" + ",".join(chain) + f"[{label}]")
        vlabels.append(f"[{label}]")
        idx += 1
    if copy_video_from is not None:
        pass  # exact parent video packets; text and transforms are already present
    else:
        current=vlabels[0]
        for index,clip in enumerate(timeline['video_track'][1:],1):
            label=f'join{index}';transition=clip['transition_in']
            if isinstance(transition,dict):
                from .production_intent import TRANSITIONS
                graph.append(current+vlabels[index]+f"xfade=transition={TRANSITIONS[transition['type']]['xfade']}:duration={_sec(transition['duration_ticks'],fps)}:offset={_sec(clip['timeline_in'],fps)}[{label}]")
            else:graph.append(current+vlabels[index]+f'concat=n=2:v=1:a=0[{label}]')
            current=f'[{label}]'
        if timeline.get('editor_layers'):
            from .editor_layers import append_graph
            current,idx=append_graph(timeline,args,graph,current,idx,text_files=editor_text_files)
        for index,item in enumerate(timeline.get('graphics',[])):
            x,y,gw,gh=item['box_xywh'];label=f'g{index}';joined=f'graphicjoin{index}'
            graph.append(f"color=c={_color(item['color'])}:s={gw}x{gh}:r={fps_s}:d={_sec(total+1,fps)},format=yuva420p,"
                f"fade=t=in:st={_sec(item['start_tick'],fps)}:d={_sec(item['fade_ticks']-1,fps)}:alpha=1[{label}]")
            graph.append(current+f'[{label}]overlay=x={x}:y={y}:shortest=1:enable=between(n\\,{item["start_tick"]}\\,{item["end_tick"]-1})[{joined}]')
            current=f'[{joined}]'
        if timeline.get('motion_graphics'):
            from .motion_layers import append_motion_graph
            current,idx=append_motion_graph(timeline,args,graph,current,idx)
        # Every input is already sampled at delivery fps. Re-running fps after
        # framesync can discard the last frame whose packet duration is unknown.
        # Preserve the actual frame sequence and assign one exact tick per frame.
        graph.append(current+f'trim=end_frame={total},settb=expr=1/({fps_s}),setpts=N[vcat]')
        graph.append('[vcat]'+(','.join(text_filters) if text_filters else 'null')+'[vout]')

    aout = None
    afmt = f"aresample={sr},aformat=sample_fmts=fltp:sample_rates={sr}:channel_layouts=stereo"
    if audio["mode"] == "silence":
        graph.append(f"anullsrc=r={sr}:cl=stereo,atrim=end_sample={n_samples}[aout]")
        aout = "[aout]"
    elif audio["mode"] == "mix":
        mix_inputs = []
        for k, tr in enumerate(audio["tracks"]):
            if tr["loop"]:
                args += ["-stream_loop", "-1"]
            args += ["-i", media_arg(tr["asset"]["path"])]
            chain = []
            if tr['role'] == 'foreground':
                # Keep the original stream offset against the first video frame.
                # first_pts pads a delayed stream or discards pre-roll before source time zero.
                offset = fmt_decimal(Fraction(tr['av_start_delta_s']))
                chain.extend([f'asetpts=PTS-STARTPTS+({offset})/TB', f'aresample={sr}:first_pts=0'])
            if tr["source_in_ticks"]:
                chain.append(f"atrim=start={_sec(tr['source_in_ticks'], fps)}")
            chain += ["asetpts=PTS-STARTPTS", afmt,
                      f"atrim=end_sample={ticks_to_samples(tr['duration_ticks'], fps, sr)}",
                      f"volume={tr['gain_db']:.2f}dB"]
            if tr["fade_in_ticks"]:
                chain.append(f"afade=t=in:st=0:d={_sec(tr['fade_in_ticks'], fps)}")
            if tr["fade_out_ticks"]:
                st = tr["duration_ticks"] - tr["fade_out_ticks"]
                chain.append(f"afade=t=out:st={_sec(st, fps)}:d={_sec(tr['fade_out_ticks'], fps)}")
            edge = tr.get("edge_fade_s")
            if edge:
                # Hard-cut declick: a few milliseconds at each edge without a tick-level fade.
                length = Fraction(tr["duration_ticks"], 1) / fps
                if not tr["fade_in_ticks"]:
                    chain.append(f"afade=t=in:st=0:d={edge}")
                if not tr["fade_out_ticks"]:
                    chain.append(f"afade=t=out:st={fmt_decimal(length - Fraction(edge), 6)}:d={edge}")
            if tr.get("pan"):
                # Linear balance: the far channel attenuates, the near channel is unchanged.
                p = float(tr["pan"])
                chain.append(f"pan=stereo|c0={min(1.0, 1.0 - p):.4f}*c0|c1={min(1.0, 1.0 + p):.4f}*c1")
            if tr["timeline_in"]:
                delay = ticks_to_samples(tr["timeline_in"], fps, sr)
                chain.append(f"adelay=delays={delay}S:all=1")
            if tr["role"] == "music" and audio.get("ducking"):
                # BUG-33: ducking intervals are timeline ticks, so apply after placement on the timeline
                chain.append(f"volume=volume='{_duck_expr(audio['ducking'], fps)}':eval=frame")
            chain.append(f"apad=whole_len={n_samples}")
            label = f"a{k}"
            graph.append(f"[{idx}:a:0]" + ",".join(chain) + f"[{label}]")
            mix_inputs.append(f"[{label}]")
            idx += 1
        limiter = ('alimiter=limit=0.84:level=false:latency=true,'
                   if any(t['role'] == 'foreground' for t in audio['tracks']) else '')
        if len(mix_inputs) == 1:
            graph.append(f"{mix_inputs[0]}{limiter}atrim=end_sample={n_samples},asetpts=N/SR/TB[aout]")
        else:
            graph.append("".join(mix_inputs)
                         + f"amix=inputs={len(mix_inputs)}:duration=longest:dropout_transition=0:normalize=0,"
                         + f"{limiter}atrim=end_sample={n_samples},asetpts=N/SR/TB[aout]")
        aout = "[aout]"

    if graph:
        args += ["-filter_complex", ";".join(graph)]
    args += ["-map", "0:v:0" if copy_video_from is not None else "[vout]"]
    if aout:
        args += ["-map", aout]
    args += (["-c:v","copy"] if copy_video_from is not None else VIDEO_ARGS + [
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
        "-color_trc", "bt709", "-r", fps_s])
    if aout:
        args += AUDIO_ARGS + ["-ar", str(sr), "-ac", "2"]
    else:
        args += ["-an"]
    args += ["-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
             "-flags:a", "+bitexact", "-movflags", "+faststart", "-f", "mp4", media_arg(out_path)]
    return args


def render_video(timeline: dict, out_path: Path, *, timeout: float = 3600,
                 copy_video_from: Path | None = None) -> dict:
    """Render to out_path atomically. Returns {"text_layout": [...]} (argv goes to the trace)."""
    if timeline.get("_environment_font") and copy_video_from is None:
        from copy import deepcopy
        from .environmental import prepare_sources
        timeline = deepcopy(timeline)
        out_path = Path(out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with prepare_sources(timeline, out_path, timeout):
            return _with_typography(timeline, out_path, timeout, copy_video_from)
    return _with_typography(timeline, out_path, timeout, copy_video_from)


def _with_typography(timeline, out_path, timeout, copy_video_from):
    has_text = timeline.get("text") or any(layer["type"] == "text" for layer in timeline.get("editor_layers", []))
    if has_text:
        # FFmpeg's font library may not open a relative font from a deeply nested Windows
        # working directory. Keep the already hash-checked font and text inputs in private scratch.
        with tempfile.TemporaryDirectory(prefix="unflat-text-") as folder:
            return _render_video(timeline, out_path, timeout, copy_video_from, Path(folder))
    return _render_video(timeline, out_path, timeout, copy_video_from, None)


def _render_video(timeline, out_path, timeout, copy_video_from, cwd):
    out_path = Path(out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if copy_video_from is not None:
        from core.fileops import assert_not_alias
        assert_not_alias(out_path,copy_video_from)
    text = timeline.get("text")
    layouts, text_filters = [], None
    if text:
        from . import typography as T

        font = T.prepare_workdir(cwd, {"font": text["font"]})
        style = text["style"]
        canvas = (timeline["canvas"]["width"], timeline["canvas"]["height"])
        layouts = T.layout_items(text["items"], style, canvas, cwd, font)
        text_filters = T.drawtext_filters(text["items"], layouts, style, font)
    from .production_intent import obstructions
    from .motion_layers import occluders
    blocked=obstructions((text or {}).get('items',[]),[lay.to_json() for lay in layouts],
        timeline.get('protected_regions',[]),timeline.get('graphics',[])+occluders(timeline))
    if blocked:
        raise CompileError('Text/graphics would obstruct source-bound required subject/logo regions',details=blocked)
    editor_text_files={}
    native_text=[layer for layer in timeline.get('editor_layers',[]) if layer['type']=='text']
    if native_text:
        from . import typography as T
        font=T.prepare_workdir(cwd,{'font':timeline['_editor_font']})
        for index,layer in enumerate(native_text):
            size=layer['fontSize']*layer['transform']['height']/layer.get('textBaseHeight',80)
            lines=layer['text'].split('\n')
            if len(lines)>32:raise CompileError('Native text exceeds line bound')
            measures=T._measure(cwd,font,max(1,round(size)),lines,
                (timeline['canvas']['width'],timeline['canvas']['height']))
            if any(width>layer['transform']['width'] for width,height in measures):
                raise CompileError('Native text needs unsupported horizontal compression; widen the saved text box')
            editor_text_files[layer['id']]=T._write_text(cwd,f'editor{index}.txt',layer['text'])
    # Each attempt owns its temporary file. A timed-out or concurrent encode
    # cannot accidentally publish another invocation's stale partial output.
    from core.fileops import temp_beside
    from core.execution import current_deadline
    from . import trace as _trace
    import time
    tmp = temp_beside(out_path, suffix=".mp4")
    try:
        args = build_command(timeline, tmp, text_filters=text_filters,copy_video_from=copy_video_from,editor_text_files=editor_text_files)
        res = run(args, timeout=timeout, cwd=cwd)
        if res.returncode != 0 or not tmp.is_file() or tmp.stat().st_size <= 0:
            raise RenderFailed("ffmpeg render failed", details=(res.stderr or "").splitlines()[-30:])
        # A brief file-sharing lock (e.g. Windows antivirus) does not require
        # another encode. Retry only the atomic rename, never generation.
        for attempt in range(3):
            deadline = current_deadline()
            if deadline is not None:
                deadline.admit("render.publish", min_s=0)
            tr = _trace.current()
            if tr is not None:
                tr.effective_timeout(None)
            try:
                os.replace(tmp, out_path)
                break
            except PermissionError as exc:
                if attempt == 2 or getattr(exc, "winerror", None) not in (32, 33):
                    raise
                delay = .1 * (attempt+1)
                if deadline is not None:
                    deadline.admit("render.publish.retry", min_s=delay)
                if tr is not None and tr.remaining() is not None and tr.remaining() < delay:
                    raise
                time.sleep(delay)
        return {"text_layout": [lay.to_json() for lay in layouts]}
    finally:
        # Cleanup failure must not replace the original timeout/encode error.
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def write_json(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
