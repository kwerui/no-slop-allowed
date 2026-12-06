"""Deterministic compiler: storyboard.json + validated assets -> timeline.json.

Same inputs (storyboard content + asset hashes/metadata) always give the same
timeline and timeline_id. Absolute paths are kept in the timeline for the renderer
but excluded from the id, so the id is stable across machines.
"""

from __future__ import annotations

import hashlib
import json
from fractions import Fraction

from . import SCHEMA_VERSION
from .assets import AssetReport, ResolvedAsset
from .errors import CompileError
from .typography import DEFAULTS as TEXT_DEFAULTS
from .typography import POSITIONS as TEXT_POSITIONS
from .typography import clean_text
from .typography import parse_config as parse_typography
from .rational import (
    floor_ticks, fmt_decimal, fps_str, frame_span, parse_fps, seconds_to_ticks, ticks_to_seconds, to_fraction,
)

DEFAULT_OUTPUT = {"width": 1080, "height": 1920, "fps": "30/1", "fit": "cover", "background": "black"}
# size used when neither storyboard.output nor the caller gives width/height but storyboard.aspect is set
ASPECT_SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350)}
FITS = ("cover", "contain")
AUDIO_ON_MISSING = ("none", "silence")
DEFAULT_ON_MISSING = "silence"  # an MP4 with no audio stream fails "audio present" checks downstream
SAMPLE_RATE = 48000
CHANNELS = 2
MAX_DIM = 4096
DEFAULTS = {
    "music_gain_db": -8.0,
    "vo_gain_db": 0.0,
    "music_fade_in_s": "0.5",
    "music_fade_out_s": "1.0",
    "duck_db": -12.0,
    "duck_ramp_s": "0.25",
}


def _num(value, name, problems, *, default=None):
    if value is None:
        return default
    try:
        return to_fraction(value)
    except CompileError:
        problems.append(f"{name}: not a number ({value!r})")
        return default


def _db(value, name, problems, default):
    f = _num(value, name, problems, default=None)
    if f is None:
        return float(default)
    if not (-60 <= f <= 12):
        problems.append(f"{name}: gain {float(f)} dB outside [-60, 12]")
    return float(f)


def _canvas(storyboard: dict, overrides: dict, problems: list[str]):
    out = dict(DEFAULT_OUTPUT)
    sb_out = storyboard.get("output") or {}
    if not isinstance(sb_out, dict):
        problems.append("storyboard.output must be an object")
        sb_out = {}
    for src in (sb_out, overrides or {}):
        for k in ("width", "height", "fps", "fit", "background"):
            if src.get(k) is not None:
                out[k] = src[k]
    sized = any(src.get(k) is not None for src in (sb_out, overrides or {}) for k in ("width", "height"))
    aspect = storyboard.get("aspect")
    if not sized and aspect is not None:
        if aspect in ASPECT_SIZES:
            out["width"], out["height"] = ASPECT_SIZES[aspect]
        else:
            problems.append(f"storyboard.aspect {aspect!r} unknown (known: {', '.join(ASPECT_SIZES)}); "
                            "give output.width/height explicitly")
    try:
        width, height = int(out["width"]), int(out["height"])
    except (TypeError, ValueError):
        problems.append(f"output size must be integers, got {out['width']!r}x{out['height']!r}")
        width, height = DEFAULT_OUTPUT["width"], DEFAULT_OUTPUT["height"]
    if not (16 <= width <= MAX_DIM and 16 <= height <= MAX_DIM):
        problems.append(f"output size {width}x{height} out of range")
    if width % 2 or height % 2:
        problems.append(f"output size {width}x{height} must be even for yuv420p/H.264")
    try:
        fps = parse_fps(out["fps"])
    except CompileError as exc:
        problems.append(str(exc))
        fps = parse_fps(DEFAULT_OUTPUT["fps"])
    fit = out["fit"] if out["fit"] in FITS else None
    if fit is None:
        problems.append(f"output.fit must be one of {FITS}")
        fit = "cover"
    background = str(out["background"])
    if background not in ("black", "white") and not (
        background.startswith("#") and len(background) == 7
        and all(c in "0123456789abcdefABCDEF" for c in background[1:])
    ):
        problems.append("output.background must be black, white or #RRGGBB")
        background = "black"
    return width, height, fps, fit, background


def _asset_ref(asset: ResolvedAsset) -> dict:
    result={"asset_id": asset.asset_id, "sha256": asset.sha256, "uri": asset.uri, "path": str(asset.path)}
    if asset.extra.get('color_policy'):
        result['color_policy']=asset.extra['color_policy']
    if asset.extra.get('noncanonical_display_geometry'):
        result['noncanonical_display_geometry']=True
    return result


def _pick_visual(shot: dict, assets: AssetReport, problems: list[str]) -> ResolvedAsset | None:
    sid = shot.get("shot_id")
    if shot.get("asset_id") is not None:
        a = assets.assets.get(shot["asset_id"])
        if a is None:
            problems.append(f"shot {sid!r}: asset_id {shot['asset_id']!r} not in assets.json")
            return None
        if a.kind not in ("image", "video"):
            problems.append(f"shot {sid!r}: asset {a.asset_id!r} is {a.kind}, need image or video")
            return None
        return a
    cands = [assets.assets[a] for a in assets.order
             if assets.assets[a].shot_id == sid and assets.assets[a].kind in ("image", "video")]
    if not cands:
        problems.append(f"shot {sid!r}: no image/video asset with this shot_id")
        return None
    videos = [c for c in cands if c.kind == "video"]
    return (videos or cands)[0]


def _audio_asset(ref, role, assets: AssetReport, problems) -> ResolvedAsset | None:
    aid = ref.get("asset_id") if isinstance(ref, dict) else None
    a = assets.assets.get(aid) if aid else None
    if a is None:
        problems.append(f"audio {role}: asset_id {aid!r} not in assets.json")
        return None
    if not a.has_audio:
        problems.append(f"audio {role}: asset {aid!r} has no audio stream")
        return None
    if a.duration is None or a.duration <= 0:
        problems.append(f"audio {role}: asset {aid!r} has unknown duration")
        return None
    return a


def _merge_intervals(intervals):
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def _valid_bg(value) -> bool:
    s = str(value)
    return s in ("black", "white") or (s.startswith("#") and len(s) == 7
                                       and all(c in "0123456789abcdefABCDEF" for c in s[1:]))


def compile_timeline(storyboard: dict, assets: AssetReport, *, overrides: dict | None = None,
                     typography: dict | None = None, technical_handles: bool = False) -> dict:
    problems: list[str] = []
    warnings: list[str] = []
    if not isinstance(storyboard, dict):
        raise CompileError("storyboard must be a JSON object")
    if not assets.ok:
        raise CompileError("assets failed validation", details=assets.errors())

    width, height, fps, default_fit, background = _canvas(storyboard, overrides or {}, problems)
    typo = parse_typography(typography, problems)
    text_items: list[dict] = []
    dropped_text: list[dict] = []

    shots = storyboard.get("shots")
    if not isinstance(shots, list) or not shots:
        raise CompileError("storyboard needs a non-empty 'shots' list")

    clips = []
    cursor = 0
    requested_cursor = Fraction(0)
    seen = set()
    for idx, shot in enumerate(shots):
        if not isinstance(shot, dict):
            problems.append(f"shots[{idx}] is not an object")
            continue
        sid = shot.get("shot_id")
        if not isinstance(sid, str) or not sid:
            problems.append(f"shots[{idx}] has no shot_id")
            continue
        if sid in seen:
            problems.append(f"duplicate shot_id {sid!r}")
            continue
        seen.add(sid)
        dur_s = _num(shot.get("duration_s"), f"shot {sid!r} duration_s", problems)
        if dur_s is None or dur_s <= 0:
            problems.append(f"shot {sid!r}: duration_s must be > 0")
            continue
        requested_start = requested_cursor
        requested_cursor += dur_s
        dur = frame_span(requested_start,requested_cursor,fps)
        if dur < 1:
            problems.append(f"shot {sid!r}: duration_s {fmt_decimal(dur_s)} is shorter than one frame")
            continue
        text = clean_text(shot.get("on_screen_text"), f"shot {sid!r} on_screen_text", problems)
        layers = shot.get('text_layers', [])
        if not isinstance(layers, list) or len(layers) > 8:
            problems.append(f'shot {sid!r}: text_layers must contain at most eight exact overlays')
            layers = []
        if layers and typography is None:
            problems.append(f'shot {sid!r}: text_layers require an explicit font')
        for layer in layers:
            if not isinstance(layer, dict):
                problems.append(f'shot {sid!r}: text layer must be an object')
                continue
            copy = clean_text(layer.get('text'), f'shot {sid!r} text layer', problems)
            overlap=layer.get('allow_overlap',False)
            reason=layer.get('overlap_reason','')
            if type(overlap) is not bool or not isinstance(reason,str) or len(reason)>200 or overlap and not reason.strip():
                problems.append(f'shot {sid!r}: intentional overlay overlap requires a boolean and explicit reason')
                continue
            begin = _num(layer.get('start_s'), 'overlay start', problems, default=Fraction(0))
            end = _num(layer.get('end_s'), 'overlay end', problems, default=dur_s)
            scale = _num(layer.get('size_scale'), 'overlay size_scale', problems, default=Fraction(1))
            y = _num(layer.get('y_fraction'), 'overlay y_fraction', problems, default=Fraction(1,2))
            if not copy or begin is None or end is None or not 0 <= begin < end <= dur_s or scale is None or not Fraction(1,2) <= scale <= 2 or y is None or not Fraction(1,10) <= y <= Fraction(9,10):
                problems.append(f'shot {sid!r}: invalid overlay text, timing, size or placement')
                continue
            layer_start=max(cursor,seconds_to_ticks(requested_start+begin,fps))
            layer_end=min(cursor+dur,seconds_to_ticks(requested_start+end,fps))
            if layer_end <= layer_start:
                problems.append(f'shot {sid!r}: overlay interval is shorter than one output frame')
                continue
            text_items.append({'id': f't{len(text_items):03d}', 'clip_index': len(clips), 'shot_id': sid,
                'role': 'end_card' if shot.get('end_card') else 'caption', 'text': copy, 'position': 'center',
                'size_scale': float(scale), 'y_fraction': float(y),
                'start_tick': layer_start, 'end_tick': layer_end})
            if overlap:
                text_items[-1].update(allow_overlap=True,overlap_reason=reason.strip())
            if layer.get('animation') is not None:
                from .production_intent import animation
                text_items[-1]['animation']=animation(layer['animation'],layer_end-layer_start,fps)
        if shot.get("end_card") or shot.get('graphic_card'):
            bg = shot.get("background", background)
            if typography is None and not shot.get('graphic_card'):
                problems.append(f"shot {sid!r}: end_card needs the typography option (explicit font_file)")
                continue
            if not text and not layers and not shot.get('graphic_card'):
                problems.append(f"shot {sid!r}: end_card needs on_screen_text")
                continue
            if not _valid_bg(bg):
                problems.append(f"shot {sid!r}: background must be black, white or #RRGGBB")
                continue
            if text and not layers:
                text_items.append({"id": f"t{len(text_items):03d}", "clip_index": len(clips), "shot_id": sid,
                                   "role": "end_card", "text": text, "position": "center",
                                   "start_tick": cursor, "end_tick": cursor + dur})
            clips.append({
                "clip_id": f"c{len(clips):03d}", "index": len(clips), "shot_id": sid, "kind": "card",
                "asset": None, "card": {"background": bg}, "source_size": None,
                "timeline_in": cursor, "duration_ticks": dur, "source_in_ticks": 0, "source_used_ticks": dur,
                "freeze_tail_ticks": 0, "fit": "none", "transition_in": "cut",
            })
            cursor += dur
            continue
        if text and not layers:
            pos = shot.get("text_position")
            if pos is not None and pos not in TEXT_POSITIONS:
                problems.append(f"shot {sid!r}: text_position must be one of {TEXT_POSITIONS}")
                pos = None
            if typography is None:
                warnings.append(f"shot {sid!r}: on_screen_text NOT drawn: typography/font_file not configured "
                                "(QC check text_rendered fails)")
                dropped_text.append({"shot_id": sid, "text": text})
            else:
                text_items.append({"id": f"t{len(text_items):03d}", "clip_index": len(clips), "shot_id": sid,
                                   "role": "caption", "text": text, "position": pos,
                                   "start_tick": cursor, "end_tick": cursor + dur})
        fit = shot.get("fit", default_fit)
        if fit not in FITS:
            problems.append(f"shot {sid!r}: fit must be one of {FITS}")
            fit = default_fit
        asset = _pick_visual(shot, assets, problems)
        if asset is None:
            continue

        source_in = 0
        used = dur
        freeze = 0
        if asset.kind == "video":
            in_s = _num(shot.get("source_in_s"), f"shot {sid!r} source_in_s", problems, default=Fraction(0))
            if in_s < 0:
                problems.append(f"shot {sid!r}: source_in_s must be >= 0")
                in_s = Fraction(0)
            source_in = seconds_to_ticks(in_s, fps)
            if asset.duration is None:
                problems.append(f"shot {sid!r}: video {asset.asset_id!r} has unknown duration")
                continue
            available = floor_ticks(asset.duration, fps) - source_in
            if available < 1:
                problems.append(f"shot {sid!r}: source_in_s {fmt_decimal(in_s)} is past the end of "
                                f"{asset.asset_id!r} ({fmt_decimal(asset.duration)}s)")
                continue
            used = min(dur, available)
            freeze = dur - used
            if freeze:
                if shot.get('strict_source_duration'):
                    problems.append(f"shot {sid!r}: required source interval is {freeze} frame(s) short; freezing prohibited")
                else:
                    warnings.append(f"shot {sid!r}: source video is {freeze} frame(s) short; last frame is held")
        elif shot.get("source_in_s") not in (None, 0, "0"):
            warnings.append(f"shot {sid!r}: source_in_s ignored for image asset")

        clips.append({
            "clip_id": f"c{len(clips):03d}",
            "index": len(clips),
            "shot_id": sid,
            "kind": asset.kind,
            "asset": _asset_ref(asset),
            "source_size": [asset.width, asset.height],
            "timeline_in": cursor,
            "duration_ticks": dur,
            "source_in_ticks": source_in,
            "source_used_ticks": used,
            "freeze_tail_ticks": freeze,
            "fit": fit,
            "transition_in": "cut",
        })
        if shot.get("grade") is not None:
            from .color import normalise_grade
            try:
                clips[-1]["grade"] = normalise_grade(shot["grade"])
            except ValueError as exc:
                problems.append(f"shot {sid!r}: {exc}")
        cursor += dur

    from .production_intent import transitions,graphics,regions
    shot_map={s['shot_id']:s for s in shots}
    graphic_items=[g for c in clips for g in graphics(shot_map[c['shot_id']],c,width,height,fps)]
    transitions(shot_map,clips,assets,fps,technical_only=technical_handles)
    protected=[r for c in clips for r in regions(shot_map[c['shot_id']],c,width,height,fps)]
    total = cursor
    from .motion_layers import compile_motion_graphics
    motion_items=compile_motion_graphics(storyboard.get('motion_graphics'),assets,width,height,fps,total,problems)
    foreground = _foreground_tracks(shot_map, clips, assets, fps, problems)
    audio = _compile_audio(storyboard.get("audio", {} if foreground else None), assets, fps, total,
                           problems, warnings, foreground)

    referenced = ({c["asset"]["asset_id"] for c in clips if c["asset"]}
                  | {t["asset"]["asset_id"] for t in audio["tracks"]}
                  | {m["asset"]["asset_id"] for m in motion_items})
    if storyboard.get('editor_project'):
        referenced.update(v.get('assetId') for v in storyboard['editor_project'].get('layers',[])
            if v.get('visible') and v.get('type') in {'image','video','semantic','motion'})
    unused = [a for a in assets.order if a not in referenced and assets.assets[a].kind != "audio"]
    if unused:
        warnings.append(f"visual assets not used by the timeline: {', '.join(unused)}")

    if problems:
        raise CompileError("storyboard could not be compiled", details=problems)

    timeline = {
        "schema_version": SCHEMA_VERSION,
        "timeline_id": None,
        "brief_id": storyboard.get("brief_id") or assets.brief_id,
        "storyboard_id": storyboard.get("storyboard_id"),
        "time_base": {"unit": "frame", "ticks_per_second": fps_str(fps)},
        "fps": fps_str(fps),
        "canvas": {"width": width, "height": height, "sar": "1:1", "pix_fmt": "yuv420p",
                   "background": background},
        "duration_ticks": total,
        "duration_s": fmt_decimal(ticks_to_seconds(total, fps)),
        "video_track": clips,
        "audio": audio,
        "text": ({"font": typo["font"], "style": {k: typo[k] for k in TEXT_DEFAULTS}, "items": text_items}
                 if typo and text_items else None),
        "dropped_text": dropped_text,
        "warnings": warnings,
    }
    if graphic_items:timeline['graphics']=graphic_items
    if motion_items:timeline['motion_graphics']=motion_items
    if protected:timeline['protected_regions']=protected
    if storyboard.get('editor_project') is not None:
        from .editor_layers import compile_layers
        if typo:timeline['_editor_font']=typo['font']
        timeline['editor_layers']=compile_layers(storyboard['editor_project'],assets,timeline)
    surfaces = [(clip, shot_map[clip['shot_id']]['environmental_text'], clip['asset'], clip['kind'])
                for clip in clips if 'environmental_text' in shot_map[clip['shot_id']]]
    surfaces += [(layer, layer['environmental_text'], layer.get('source'), layer['type'])
                 for layer in timeline.get('editor_layers', []) if 'environmental_text' in layer]
    if surfaces:
        from .environmental import validate_surfaces
        if not typo:
            raise CompileError('Environmental text needs an approved font')
        timeline['_environment_font'] = typo['font']
        for item, spec, asset, kind in surfaces:
            if kind != 'video' or not asset or item.get('freeze_tail_ticks') or item.get('freezeTail'):
                raise CompileError('Environmental text needs a bound video without frozen padding')
            item['environmental_text'] = validate_surfaces(spec, asset_sha=asset['sha256'], font_sha=typo['font']['sha256'])
    if storyboard.get("visual_rhythm") is not None:
        from .rhythm.progression import compile_intent
        timeline["visual_rhythm"] = compile_intent(storyboard, clips, timeline)
    timeline["timeline_id"] = timeline_id(timeline)
    return timeline


AUDIO_KEYS = {"music", "voiceover", "ducking", "on_missing", "sfx", "ambience",'editor_tracks'}
TIMED_AUDIO_KEYS={'asset_id','start_s','duration_s','source_in_s','gain_db','fade_in_s','fade_out_s','loop','pan'}
EDGE_FADE_S = '0.003'   # declick at hard cuts on synchronized foreground sound (sub-frame, not a creative fade)


def _pan(value, where, problems):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not -1 <= value <= 1:
        problems.append(where + '.pan must be a number in -1..1 (left..right)')
        return None
    return round(float(value), 3) or None
MUSIC_KEYS = {"asset_id", "source_in_s", "gain_db", "fade_in_s", "fade_out_s", "loop"}
VO_KEYS = {"asset_id", "start_s", "gain_db"}
DUCK_KEYS = {"enabled", "duck_db", "ramp_s"}


def _unknown(obj: dict, allowed: set, where: str, warnings: list[str]):
    extra = sorted(set(obj) - allowed)
    if extra:
        warnings.append(f"{where}: ignored unsupported field(s) {', '.join(extra)}")


def _timed_audio(spec,role,assets,fps,total,problems):
    entries=spec.get(role,[])
    maximum=16 if role=='sfx' else 8
    if not isinstance(entries,list) or len(entries)>maximum:
        problems.append(f'audio.{role} must contain at most {maximum} timed tracks');return []
    tracks=[]
    for index,entry in enumerate(entries):
        where=f'audio.{role}[{index}]'
        if not isinstance(entry,dict):
            problems.append(where+' must be an object');continue
        if set(entry)-TIMED_AUDIO_KEYS:
            problems.append(where+' has unsupported timed-track fields');continue
        if role=='sfx' and 'start_s' not in entry:
            problems.append(where+'.start_s is required');continue
        asset=_audio_asset(entry,where,assets,problems)
        if not asset:continue
        start=_seconds(entry,'start_s',where,problems,0)
        source=_seconds(entry,'source_in_s',where,problems,0)
        start_tick=seconds_to_ticks(start,fps);source_tick=seconds_to_ticks(source,fps)
        available=floor_ticks(asset.duration,fps)-source_tick
        loop=entry.get('loop',False)
        if type(loop) is not bool:
            problems.append(where+'.loop must be boolean');continue
        if start_tick>=total or available<1:
            problems.append(where+' starts outside the timeline/source');continue
        default_duration=ticks_to_seconds(total-start_tick if loop else min(available,total-start_tick),fps)
        duration=_seconds(entry,'duration_s',where,problems,default_duration)
        ticks=seconds_to_ticks(duration,fps)
        if ticks<1 or start_tick+ticks>total or not loop and ticks>available:
            problems.append(where+' duration exceeds the declared timeline/source interval; no silent padding');continue
        fade_in=seconds_to_ticks(_seconds(entry,'fade_in_s',where,problems,0),fps)
        fade_out=seconds_to_ticks(_seconds(entry,'fade_out_s',where,problems,0),fps)
        if fade_in>ticks or fade_out>ticks:
            problems.append(where+' fades exceed the track duration');continue
        tracks.append({'role':role,'asset':_asset_ref(asset),'timeline_in':start_tick,'duration_ticks':ticks,
            'source_in_ticks':source_tick,'loop':loop,
            'gain_db':_db(entry.get('gain_db'),where+'.gain_db',problems,0 if role=='sfx' else -18),
            'fade_in_ticks':fade_in,'fade_out_ticks':fade_out})
        pan=_pan(entry.get('pan'),where,problems)
        if pan is not None:
            tracks[-1]['pan']=pan
    return tracks


def _seconds(obj, key, where, problems, default, *, minimum=Fraction(0)):
    val = _num(obj.get(key), f"{where}.{key}", problems, default=None)
    if val is None:
        return to_fraction(default)
    if val < minimum:
        problems.append(f"{where}.{key} must be >= {fmt_decimal(minimum, 2)}s, got {fmt_decimal(val, 3)}")
        return to_fraction(default)
    return val


def _foreground_tracks(shots, clips, assets, fps, problems):
    tracks = []
    for clip in clips:
        direction = shots[clip['shot_id']].get('foreground_audio')
        if direction is None:
            continue
        if (clip['kind'] != 'video' or clip['freeze_tail_ticks'] or not isinstance(direction, dict)
                or not clip['asset']['sha256'] or direction.get('source_sha256') != clip['asset']['sha256']):
            problems.append(f"{clip['shot_id']}: foreground audio must match an unfrozen verified video source")
            continue
        asset = assets.assets[clip['asset']['asset_id']]
        linked_video = None
        if direction.get('audio_asset_id'):
            linked_video = clip['asset']
            asset = assets.assets.get(direction['audio_asset_id'])
            if not asset or asset.kind != 'audio' or asset.sha256 != direction.get('audio_sha256'):
                problems.append(f"{clip['shot_id']}: corrected foreground does not match its verified audio bytes")
                continue
        if not _foreground_available(asset, clip['source_in_ticks'], clip['duration_ticks'], fps):
            problems.append(f"{clip['shot_id']}: missing aligned foreground audio across the selected source interval")
            continue
        transition = clip['transition_in']
        tracks.append(dict(role='foreground', asset=_asset_ref(asset), timeline_in=clip['timeline_in'],
            duration_ticks=clip['duration_ticks'], source_in_ticks=clip['source_in_ticks'], loop=False,
            gain_db=_db(direction.get('gain_db'), 'foreground_audio.gain_db', problems, -3),
            fade_in_ticks=transition['duration_ticks'] if isinstance(transition, dict) else 0,
            fade_out_ticks=clip.get('transition_handle_ticks', 0), shot_id=clip['shot_id'],
            av_start_delta_s=str(asset.audio_video_start_delta if asset.kind == 'video' else 0)))
        if not tracks[-1]['fade_in_ticks'] or not tracks[-1]['fade_out_ticks']:
            tracks[-1]['edge_fade_s'] = EDGE_FADE_S
        pan = _pan(direction.get('pan'), 'foreground_audio', problems)
        if pan is not None:
            tracks[-1]['pan'] = pan
        if linked_video is not None:
            tracks[-1]['source_video'] = linked_video
    return tracks


def _foreground_available(asset, start, duration, fps):
    end_s = ticks_to_seconds(start + duration, fps)
    if asset.kind == 'audio':
        return asset.has_audio and asset.duration is not None and end_s <= asset.duration + Fraction(1, 24000)
    offset = asset.audio_video_start_delta
    return (asset.kind == 'video' and asset.has_audio and asset.audio_duration is not None and offset is not None
            and offset < end_s <= asset.audio_duration + offset)


def _compile_audio(spec, assets: AssetReport, fps: Fraction, total: int, problems, warnings, foreground=()) -> dict:
    """storyboard.audio -> timeline.audio. Only explicitly referenced assets are used: audio files present
    in assets.json are never added automatically and roles are never guessed from file names."""
    out = {"mode": "none", "sample_rate": SAMPLE_RATE, "channels": CHANNELS, "tracks": [], "ducking": None}
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        problems.append("storyboard.audio must be an object")
        return out
    _unknown(spec, AUDIO_KEYS, "audio", warnings)
    on_missing = spec.get("on_missing", DEFAULT_ON_MISSING)
    if on_missing not in AUDIO_ON_MISSING:
        problems.append(f"audio.on_missing must be one of {AUDIO_ON_MISSING}, got {on_missing!r}")
        on_missing = DEFAULT_ON_MISSING
    total_s = ticks_to_seconds(total, fps)

    tracks = []
    music = spec.get("music")
    if music is not None and not isinstance(music, dict):
        problems.append("audio.music must be an object")
        music = None
    if music:
        _unknown(music, MUSIC_KEYS, "audio.music", warnings)
        a = _audio_asset(music, "music", assets, problems)
        loop = music.get("loop", False)
        if not isinstance(loop, bool):
            problems.append("audio.music.loop must be true or false")
            loop = False
        in_s = _seconds(music, "source_in_s", "audio.music", problems, 0)
        fi_s = _seconds(music, "fade_in_s", "audio.music", problems, DEFAULTS["music_fade_in_s"])
        fo_s = _seconds(music, "fade_out_s", "audio.music", problems, DEFAULTS["music_fade_out_s"])
        gain = _db(music.get("gain_db"), "audio.music.gain_db", problems, DEFAULTS["music_gain_db"])
        if a:
            in_ticks = seconds_to_ticks(in_s, fps)
            avail = floor_ticks(a.duration, fps) - in_ticks
            if avail < 1:
                problems.append(f"audio.music.source_in_s {fmt_decimal(in_s, 3)}s is past the end of "
                                f"{a.asset_id!r} ({fmt_decimal(a.duration, 3)}s)")
            else:
                dur = total if loop else min(total, avail)
                if not loop and avail < total:
                    warnings.append(f"music ends {total - avail} frame(s) before the video; set loop=true to repeat")
                fi, fo = seconds_to_ticks(fi_s, fps), seconds_to_ticks(fo_s, fps)
                if fi + fo > dur:
                    problems.append(f"audio.music fades ({fmt_decimal(fi_s, 3)}s + {fmt_decimal(fo_s, 3)}s) "
                                    f"are longer than the music in the video ({fmt_decimal(ticks_to_seconds(dur, fps), 3)}s)")
                tracks.append({
                    "role": "music", "asset": _asset_ref(a), "timeline_in": 0, "duration_ticks": dur,
                    "source_in_ticks": in_ticks, "loop": loop, "gain_db": gain,
                    "fade_in_ticks": fi, "fade_out_ticks": fo,
                })

    vo_spec = spec.get("voiceover")
    if vo_spec is None:
        vo_spec = []
    elif isinstance(vo_spec, dict):
        vo_spec = [vo_spec]
    if not isinstance(vo_spec, list):
        problems.append("audio.voiceover must be an object or a list")
        vo_spec = []
    for i, vo in enumerate(vo_spec):
        where = f"audio.voiceover[{i}]"
        if not isinstance(vo, dict):
            problems.append(f"{where} must be an object")
            continue
        _unknown(vo, VO_KEYS, where, warnings)
        a = _audio_asset(vo, where, assets, problems)
        if "start_s" not in vo:
            problems.append(f"{where}.start_s is required")
            continue
        start_s = _num(vo.get("start_s"), f"{where}.start_s", problems, default=None)
        gain = _db(vo.get("gain_db"), f"{where}.gain_db", problems, DEFAULTS["vo_gain_db"])
        if start_s is None:
            continue
        start = seconds_to_ticks(start_s, fps)
        if start_s < 0 or start >= total:
            problems.append(f"{where}.start_s {fmt_decimal(start_s, 3)}s is outside the video "
                            f"[0, {fmt_decimal(total_s, 3)})s")
            continue
        if not a:
            continue
        length = max(1, seconds_to_ticks(a.duration, fps))
        dur = min(length, total - start)
        if dur < length:
            warnings.append(f"{where} ({a.asset_id}) is cut by {length - dur} frame(s) at the end of the video")
        tracks.append({
            "role": "voiceover", "asset": _asset_ref(a), "timeline_in": start, "duration_ticks": dur,
            "source_in_ticks": 0, "loop": False, "gain_db": gain, "fade_in_ticks": 0, "fade_out_ticks": 0,
        })

    tracks.extend(foreground)
    tracks.extend(_timed_audio(spec,'sfx',assets,fps,total,problems))
    tracks.extend(_timed_audio(spec,'ambience',assets,fps,total,problems))
    editor_tracks=spec.get('editor_tracks',[])
    if not isinstance(editor_tracks,list) or len(editor_tracks)>32:
        problems.append('audio.editor_tracks must contain at most 32 tracks');editor_tracks=[]
    for entry in editor_tracks:
        if not isinstance(entry,dict) or entry.get('role') not in {'music','voiceover','original','foreground','sfx','ambience'}:
            problems.append('Invalid editor track role');continue
        compiled=_timed_audio({'sfx':[{k:v for k,v in entry.items() if k!='role'}]},'sfx',assets,fps,total,problems)
        for track in compiled:
            track['role'] = entry['role']
            if track['role'] == 'foreground':
                asset = assets.assets[track['asset']['asset_id']]
                if track['loop'] or not _foreground_available(
                        asset, track['source_in_ticks'], track['duration_ticks'], fps):
                    problems.append('Editor foreground audio is unavailable for the linked source interval')
                track['av_start_delta_s'] = str(asset.audio_video_start_delta if asset.kind == 'video' else 0)
                if not track['fade_in_ticks'] or not track['fade_out_ticks']:
                    track['edge_fade_s'] = EDGE_FADE_S
        tracks.extend(compiled)
    if len(tracks)>32:problems.append('Audio mix exceeds 32 total tracks')
    out["tracks"] = tracks
    if tracks:
        out["mode"] = "mix"
    else:
        out["mode"] = on_missing
        if on_missing == "none":
            warnings.append("no audio in storyboard: output has no audio stream (set audio.on_missing='silence' "
                            "for a silent AAC track)")
    referenced_audio = {t["asset"]["asset_id"] for t in tracks}
    unassigned = [aid for aid in assets.order
                  if assets.assets[aid].kind == "audio" and aid not in referenced_audio]
    if unassigned:
        warnings.append(f"audio assets not assigned to an explicit track (not used): {', '.join(unassigned)}")

    duck = spec.get("ducking")
    if duck is None:
        duck = {}
    if not isinstance(duck, dict):
        problems.append("audio.ducking must be an object")
        duck = {}
    _unknown(duck, DUCK_KEYS, "audio.ducking", warnings)
    enabled = duck.get("enabled", True)
    if not isinstance(enabled, bool):
        problems.append("audio.ducking.enabled must be true or false")
        enabled = True
    has_foreground = any(t['role'] == 'foreground' for t in tracks)
    duck_db = _db(duck.get("duck_db"), "audio.ducking.duck_db", problems, -18 if has_foreground else DEFAULTS["duck_db"])
    if duck_db >= 0:
        problems.append(f"audio.ducking.duck_db must be negative, got {duck_db}")
    ramp_s = _seconds(duck, "ramp_s", "audio.ducking", problems, DEFAULTS["duck_ramp_s"])
    has_music = any(t["role"] == "music" for t in tracks)
    vo_tracks = [t for t in tracks if t["role"] in {"voiceover", "foreground"}]
    if has_music and vo_tracks and enabled:
        out["ducking"] = {
            "method": "foreground_intervals" if has_foreground else "vo_intervals",
            "duck_db": duck_db,
            "ramp_ticks": max(1, seconds_to_ticks(ramp_s, fps)),
            "intervals": _merge_intervals(
                [[t["timeline_in"], t["timeline_in"] + t["duration_ticks"]] for t in vo_tracks]),
        }
    return out


def _for_id(obj):
    if isinstance(obj, dict):
        return {k: _for_id(v) for k, v in obj.items() if k not in ("path", "timeline_id", "uri")}
    if isinstance(obj, list):
        return [_for_id(v) for v in obj]
    return obj


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def timeline_id(timeline: dict) -> str:
    digest = hashlib.sha256(canonical_json(_for_id(timeline)).encode("utf-8")).hexdigest()
    return f"tl_{digest[:20]}"


def visual_timeline_id(timeline: dict) -> str:
    """Canonical visual intent for audio-only stream copying; source paths are excluded as in timeline_id."""
    keys=('time_base','fps','canvas','duration_ticks','duration_s','video_track','text','dropped_text',
        'graphics','motion_graphics','protected_regions','editor_layers','_editor_font','_environment_font')
    return timeline_id({key:timeline[key] for key in keys if key in timeline})


def dump_timeline(timeline: dict) -> str:
    return json.dumps(timeline, indent=2, ensure_ascii=False) + "\n"
