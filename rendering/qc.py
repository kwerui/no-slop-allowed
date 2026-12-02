"""Technical QC of the final encoded MP4.

Measurements only. This is NOT an assessment of advertising/creative quality, and it never
accepts or rejects a result: decision is always "pending_core" (acceptance belongs to core).
"""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path
from .errors import ProbeError

from .probe import decode_errors, ffprobe_json, summarize, video_stream_duration
from .rational import fmt_decimal, fps_str, parse_fps, ticks_to_seconds
from .tools import media_arg, require_tool, run

CLIP_DBTP = 0.0  # physical full-scale limit: above it the decoded signal can clip
SILENCE_GATE_LUFS = -70.0  # BS.1770 absolute gating threshold

QC_NOTE = ("Technical file QC only (decode, timing, format, loudness measurements). It is not an evaluation of "
           "creative or advertising quality and does not accept the video: the decision belongs to core (Nikolay).")


def _check(checks, name, passed, expected, actual, *, severity="error"):
    checks.append({"name": name, "passed": bool(passed), "severity": severity,
                   "expected": expected, "actual": actual})


def _num(m):
    if not m or m.group(1) in ("-inf", "inf", "nan"):
        return None
    return float(m.group(1))


def measure_signal(path: Path, *, has_audio: bool, timeout: float = 900) -> dict:
    """One decode pass: blackdetect on video, EBU R128 (BS.1770) loudness + true peak on audio."""
    exe = require_tool("ffmpeg")
    args = [exe, "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-i", media_arg(path),
            "-vf", "blackdetect=d=0.5:pix_th=0.10"]
    if has_audio:
        args += ["-af", "ebur128=peak=true"]
    args += ["-f", "null", "-"]
    res = run(args, timeout=timeout)
    if res.returncode != 0:
        raise ProbeError('FFmpeg signal measurement failed; no QC measurements are certified')
    err = res.stderr or ""
    out: dict = {"black_segments": []}
    for m in re.finditer(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", err):
        out["black_segments"].append({"start_s": float(m.group(1)), "end_s": float(m.group(2)),
                                      "duration_s": float(m.group(3))})
    if has_audio:
        summary = err[err.rfind("Summary:"):] if "Summary:" in err else ""
        if not summary or not re.search(r'I:\s+(-?[\d.]+|-inf) LUFS',summary) or not re.search(r'LRA:\s+(-?[\d.]+) LU',summary) or not re.search(r'True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS',summary):
            raise ProbeError('FFmpeg did not produce complete audio signal measurements')
        lufs = _num(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary))
        # ebur128 reports -70.0 (its absolute gate) when nothing passes the gate: treat as silent.
        out["integrated_lufs"] = lufs if lufs is not None and lufs > SILENCE_GATE_LUFS else None
        out["loudness_range_lu"] = _num(re.search(r"LRA:\s+(-?[\d.]+) LU", summary))
        out["true_peak_dbtp"] = _num(re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", summary))
    return out


def run_qc(path: Path, timeline: dict, *, loudness=None, text_layout: list | None = None) -> dict:
    fps = parse_fps(timeline["fps"])
    total = timeline["duration_ticks"]
    mode = timeline["audio"]["mode"]
    expect_audio = mode != "none"
    w, h = timeline["canvas"]["width"], timeline["canvas"]["height"]
    frame = Fraction(1) / fps
    expected_dur = ticks_to_seconds(total, fps)

    data = ffprobe_json(path, count_frames=True)
    info = summarize(data)
    checks: list[dict] = []
    _check(checks, "container_mp4", "mp4" in (info.format_name or ""), "mp4", info.format_name)
    _check(checks, "video_stream_count", info.video_streams == 1, 1, info.video_streams)
    _check(checks, "video_codec", info.video_codec == "h264", "h264", info.video_codec)
    _check(checks, "pix_fmt", info.pix_fmt == "yuv420p", "yuv420p", info.pix_fmt)
    _check(checks, "resolution", (info.width, info.height) == (w, h), f"{w}x{h}", f"{info.width}x{info.height}")
    _check(checks, "fps", info.fps == fps, fps_str(fps), fps_str(info.fps) if info.fps else None)
    _check(checks, "frame_count", info.nb_frames == total,
           total, info.nb_frames)
    vdur = video_stream_duration(data) or info.duration
    _check(checks, "video_duration", vdur is not None and abs(vdur - expected_dur) <= frame,
           f"{fmt_decimal(expected_dur)}s ±1 frame", fmt_decimal(vdur) if vdur is not None else None)
    _check(checks, "audio_present", info.has_audio == expect_audio, expect_audio, info.has_audio)
    if expect_audio and info.has_audio:
        _check(checks, "audio_codec", info.audio_codec == "aac", "aac", info.audio_codec)
        sr = timeline["audio"]["sample_rate"]
        _check(checks, "audio_sample_rate", info.sample_rate == sr, sr, info.sample_rate)
        _check(checks, "audio_channels", info.channels == 2, 2, info.channels)
        adur = None
        for s in data.get("streams") or []:
            if s.get("codec_type") == "audio" and s.get("duration") not in (None, "N/A"):
                adur = Fraction(str(s["duration"]))
        # AAC adds encoder priming; allow one video frame plus one AAC frame (1024 samples).
        a_tol = frame + Fraction(1024, sr)
        _check(checks, "audio_duration", adur is not None and abs(adur - expected_dur) <= a_tol,
               f"{fmt_decimal(expected_dur)}s ±{fmt_decimal(a_tol, 3)}s", fmt_decimal(adur) if adur else None)
    errs = decode_errors(path)
    _check(checks, "decodes_cleanly", not errs, [], errs[:10])
    dropped = timeline.get("dropped_text") or []
    if dropped:
        _check(checks, "text_rendered", False, "every on_screen_text drawn",
               [{"shot_id": d["shot_id"], "reason": "no typography/font_file"} for d in dropped])
    if text_layout:
        over = [t for t in text_layout if t["overflow"]]
        _check(checks, "text_fits_safe_area", not over, "all text inside the title-safe area",
               [{"id": t["id"], "reason": t["reason"]} for t in over] or "ok")
        from .typography import text_collisions
        collisions=text_collisions((timeline.get('text') or {}).get('items',[]),text_layout)
        _check(checks,'text_no_unintended_collisions',not any(not c['intentional'] for c in collisions),
               'no concurrent intersecting text boxes without explicit exceptions',collisions)
    if timeline.get('protected_regions'):
        from .production_intent import obstructions
        text_items=(timeline.get('text') or {}).get('items',[])
        _check(checks,'protected_regions_layout_evidence',len(text_layout or [])==len(text_items),
            'measured layout for every text item',{'expected':len(text_items),'measured':len(text_layout or [])})
        blocked=obstructions(text_items,text_layout or [],
            timeline['protected_regions'],timeline.get('graphics',[]))
        _check(checks,'protected_regions_unobstructed',not blocked,'source-bound required regions unobstructed',blocked)

    signal = measure_signal(path, has_audio=info.has_audio)
    warnings = []
    black_total = sum(s["duration_s"] for s in signal["black_segments"])
    if black_total > 0:
        warnings.append(f"{black_total:.2f}s of near-black video detected")
    lufs, tp = signal.get("integrated_lufs"), signal.get("true_peak_dbtp")
    loud = {"integrated_lufs": lufs, "true_peak_dbtp": tp, "loudness_range_lu": signal.get("loudness_range_lu"),
            "target": None}
    if mode == "mix":
        _check(checks, "audio_not_silent", lufs is not None, "measurable loudness", lufs)
    if loudness is not None and mode == "mix":
        loud["target"] = loudness.to_dict()
        _check(checks, "loudness_integrated",
               lufs is not None and abs(lufs - loudness.target_lufs) <= loudness.tolerance_lu,
               f"{loudness.target_lufs} ±{loudness.tolerance_lu} LUFS", lufs)
        _check(checks, "true_peak",
               tp is not None and tp <= loudness.true_peak_dbtp + loudness.true_peak_tolerance_db,
               f"<= {loudness.true_peak_dbtp + loudness.true_peak_tolerance_db:.1f} dBTP", tp)
    elif tp is not None and tp > CLIP_DBTP:
        warnings.append(f"true peak {tp:.1f} dBTP above 0 dBTP: decoded audio may clip "
                        "(no loudness target was given, so no threshold check was made)")

    return {
        "technical_pass": all(c["passed"] for c in checks if c["severity"] == "error"),
        "decision": "pending_core",
        "note": QC_NOTE,
        "checked_file": Path(path).name,
        "checks": checks,
        "loudness": loud,
        "text_layout": text_layout or [],
        "measurements": {"probe": info.to_json(), **signal},
        "warnings": warnings,
    }
