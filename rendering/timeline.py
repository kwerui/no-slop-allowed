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
from .rational import (
    floor_ticks, fmt_decimal, fps_str, parse_fps, seconds_to_ticks, ticks_to_seconds, to_fraction,
)

DEFAULT_OUTPUT = {"width": 1080, "height": 1920, "fps": "30/1", "fit": "cover", "background": "black"}
FITS = ("cover", "contain")
AUDIO_ON_MISSING = ("none", "silence")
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
    return {"asset_id": asset.asset_id, "sha256": asset.sha256, "uri": asset.uri, "path": str(asset.path)}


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


def compile_timeline(storyboard: dict, assets: AssetReport, *, overrides: dict | None = None) -> dict:
    problems: list[str] = []
    warnings: list[str] = []
    if not isinstance(storyboard, dict):
        raise CompileError("storyboard must be a JSON object")
    if not assets.ok:
        raise CompileError("assets failed validation", details=assets.errors())

    width, height, fps, default_fit, background = _canvas(storyboard, overrides or {}, problems)

    shots = storyboard.get("shots")
    if not isinstance(shots, list) or not shots:
        raise CompileError("storyboard needs a non-empty 'shots' list")

    clips = []
    cursor = 0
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
        dur = seconds_to_ticks(dur_s, fps)
        if dur < 1:
            problems.append(f"shot {sid!r}: duration_s {fmt_decimal(dur_s)} is shorter than one frame")
            continue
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
        cursor += dur

    total = cursor
    audio = _compile_audio(storyboard.get("audio"), assets, fps, total, problems, warnings)

    referenced = {c["asset"]["asset_id"] for c in clips} | {t["asset"]["asset_id"] for t in audio["tracks"]}
    unused = [a for a in assets.order if a not in referenced]
    if unused:
        warnings.append(f"assets not referenced by the timeline: {', '.join(unused)}")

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
        "warnings": warnings,
    }
    timeline["timeline_id"] = timeline_id(timeline)
    return timeline


def _compile_audio(spec, assets: AssetReport, fps: Fraction, total: int, problems, warnings) -> dict:
    out = {"mode": "none", "sample_rate": SAMPLE_RATE, "channels": CHANNELS, "tracks": [], "ducking": None}
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        problems.append("storyboard.audio must be an object")
        return out
    on_missing = spec.get("on_missing", "none")
    if on_missing not in AUDIO_ON_MISSING:
        problems.append(f"audio.on_missing must be one of {AUDIO_ON_MISSING}")
        on_missing = "none"

    tracks = []
    music = spec.get("music")
    if music:
        a = _audio_asset(music, "music", assets, problems)
        if a:
            loop = bool(music.get("loop", False))
            in_ticks = seconds_to_ticks(_num(music.get("source_in_s"), "music.source_in_s", problems,
                                             default=Fraction(0)), fps)
            avail = floor_ticks(a.duration, fps) - in_ticks
            if avail < 1:
                problems.append("music.source_in_s is past the end of the music asset")
            else:
                dur = total if loop else min(total, avail)
                if not loop and avail < total:
                    warnings.append(f"music ends {total - avail} frame(s) before the video; set loop=true to repeat")
                fi = seconds_to_ticks(_num(music.get("fade_in_s"), "music.fade_in_s", problems,
                                           default=to_fraction(DEFAULTS["music_fade_in_s"])), fps)
                fo = seconds_to_ticks(_num(music.get("fade_out_s"), "music.fade_out_s", problems,
                                           default=to_fraction(DEFAULTS["music_fade_out_s"])), fps)
                fi, fo = max(0, min(fi, dur)), max(0, min(fo, dur))
                tracks.append({
                    "role": "music",
                    "asset": _asset_ref(a),
                    "timeline_in": 0,
                    "duration_ticks": dur,
                    "source_in_ticks": in_ticks,
                    "loop": loop,
                    "gain_db": _db(music.get("gain_db"), "music.gain_db", problems, DEFAULTS["music_gain_db"]),
                    "fade_in_ticks": fi,
                    "fade_out_ticks": fo,
                })

    vo_spec = spec.get("voiceover") or []
    if isinstance(vo_spec, dict):
        vo_spec = [vo_spec]
    if not isinstance(vo_spec, list):
        problems.append("audio.voiceover must be an object or a list")
        vo_spec = []
    for i, vo in enumerate(vo_spec):
        a = _audio_asset(vo, f"voiceover[{i}]", assets, problems)
        if not a:
            continue
        start = seconds_to_ticks(_num(vo.get("start_s"), f"voiceover[{i}].start_s", problems,
                                      default=Fraction(0)), fps)
        if start < 0 or start >= total:
            problems.append(f"voiceover[{i}]: start_s must be within the video (0..{fmt_decimal(ticks_to_seconds(total, fps))}s)")
            continue
        length = seconds_to_ticks(a.duration, fps)
        dur = min(length, total - start)
        if dur < length:
            warnings.append(f"voiceover[{i}] ({a.asset_id}) is cut by {length - dur} frame(s) at the end of the video")
        tracks.append({
            "role": "voiceover",
            "asset": _asset_ref(a),
            "timeline_in": start,
            "duration_ticks": dur,
            "source_in_ticks": 0,
            "loop": False,
            "gain_db": _db(vo.get("gain_db"), f"voiceover[{i}].gain_db", problems, DEFAULTS["vo_gain_db"]),
            "fade_in_ticks": 0,
            "fade_out_ticks": 0,
        })

    out["tracks"] = tracks
    if tracks:
        out["mode"] = "mix"
    else:
        out["mode"] = on_missing
        if on_missing == "none":
            warnings.append("no audio in storyboard: output has no audio stream (set audio.on_missing='silence' "
                            "for a silent AAC track)")

    has_music = any(t["role"] == "music" for t in tracks)
    vo_tracks = [t for t in tracks if t["role"] == "voiceover"]
    duck = spec.get("ducking") or {}
    if not isinstance(duck, dict):
        problems.append("audio.ducking must be an object")
        duck = {}
    if has_music and vo_tracks and duck.get("enabled", True):
        out["ducking"] = {
            "method": "vo_intervals",
            "duck_db": _db(duck.get("duck_db"), "ducking.duck_db", problems, DEFAULTS["duck_db"]),
            "ramp_ticks": max(1, seconds_to_ticks(_num(duck.get("ramp_s"), "ducking.ramp_s", problems,
                                                       default=to_fraction(DEFAULTS["duck_ramp_s"])), fps)),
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


def dump_timeline(timeline: dict) -> str:
    return json.dumps(timeline, indent=2, ensure_ascii=False) + "\n"
