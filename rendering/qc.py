"""Technical QC of a rendered MP4. Measurements only: acceptance is decided by core."""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path

from .probe import decode_errors, ffprobe_json, summarize, video_stream_duration
from .rational import fmt_decimal, fps_str, parse_fps, ticks_to_seconds
from .tools import media_arg, require_tool, run

TRUE_PEAK_WARN_DBTP = -1.0
LOUDNESS_RANGE_LUFS = (-24.0, -9.0)


def _check(checks, name, passed, expected, actual, *, severity="error"):
    checks.append({"name": name, "passed": bool(passed), "severity": severity,
                   "expected": expected, "actual": actual})


def measure_signal(path: Path, *, has_audio: bool, timeout: float = 900) -> dict:
    """One decode pass: blackdetect on video, EBU R128 loudness + true peak on audio."""
    exe = require_tool("ffmpeg")
    args = [exe, "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-i", media_arg(path),
            "-vf", "blackdetect=d=0.5:pix_th=0.10"]
    if has_audio:
        args += ["-af", "ebur128=peak=true"]
    args += ["-f", "null", "-"]
    res = run(args, timeout=timeout)
    err = res.stderr or ""
    out: dict = {"black_segments": []}
    for m in re.finditer(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", err):
        out["black_segments"].append({"start_s": float(m.group(1)), "end_s": float(m.group(2)),
                                      "duration_s": float(m.group(3))})
    if has_audio:
        summary = err[err.rfind("Summary:"):] if "Summary:" in err else ""
        m = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary)
        out["integrated_lufs"] = float(m.group(1)) if m and m.group(1) != "-inf" else None
        m = re.search(r"LRA:\s+(-?[\d.]+) LU", summary)
        out["loudness_range_lu"] = float(m.group(1)) if m else None
        m = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
        out["true_peak_dbtp"] = float(m.group(1)) if m and m.group(1) != "-inf" else None
    return out


def run_qc(path: Path, timeline: dict) -> dict:
    fps = parse_fps(timeline["fps"])
    total = timeline["duration_ticks"]
    expect_audio = timeline["audio"]["mode"] != "none"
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
    _check(checks, "frame_count", info.nb_frames is not None and abs(info.nb_frames - total) <= 1,
           f"{total} ±1", info.nb_frames)
    vdur = video_stream_duration(data) or info.duration
    _check(checks, "video_duration", vdur is not None and abs(vdur - expected_dur) <= frame,
           f"{fmt_decimal(expected_dur)}s ±1 frame", fmt_decimal(vdur) if vdur is not None else None)
    _check(checks, "audio_present", info.has_audio == expect_audio, expect_audio, info.has_audio)
    if expect_audio and info.has_audio:
        _check(checks, "audio_codec", info.audio_codec == "aac", "aac", info.audio_codec)
        sr = timeline["audio"]["sample_rate"]
        _check(checks, "audio_sample_rate", info.sample_rate == sr, sr, info.sample_rate)
        _check(checks, "audio_channels", info.channels == 2, 2, info.channels)
    errs = decode_errors(path)
    _check(checks, "decodes_cleanly", not errs, [], errs[:10])

    signal = measure_signal(path, has_audio=info.has_audio)
    warnings = []
    black_total = sum(s["duration_s"] for s in signal["black_segments"])
    if black_total > 0:
        warnings.append(f"{black_total:.2f}s of near-black video detected")
    tp = signal.get("true_peak_dbtp")
    if tp is not None and tp > TRUE_PEAK_WARN_DBTP:
        warnings.append(f"true peak {tp:.1f} dBTP above {TRUE_PEAK_WARN_DBTP} dBTP (risk of clipping)")
    lufs = signal.get("integrated_lufs")
    if timeline["audio"]["mode"] == "mix" and lufs is not None and not (
            LOUDNESS_RANGE_LUFS[0] <= lufs <= LOUDNESS_RANGE_LUFS[1]):
        warnings.append(f"integrated loudness {lufs:.1f} LUFS outside {LOUDNESS_RANGE_LUFS}")

    return {
        "technical_pass": all(c["passed"] for c in checks if c["severity"] == "error"),
        "decision": "pending_core",
        "note": "Technical measurements only. Acceptance is decided by core (Nikolay).",
        "checks": checks,
        "measurements": {"probe": info.to_json(), **signal},
        "warnings": warnings,
    }
