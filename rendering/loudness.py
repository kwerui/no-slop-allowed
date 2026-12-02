"""Two-pass EBU R128 loudness normalisation (FFmpeg loudnorm) of the final mix.

Targets are never invented: the caller must pass target_lufs and true_peak_dbtp explicitly
(they depend on the delivery profile). Only the QC tolerances have defaults, and those are
recorded in qc_report.json next to the result.

Pass 1 measures the encoded audio with loudnorm print_format=json.
Pass 2 re-encodes audio only (video stream copied) with the measured_* values and linear=true;
FFmpeg falls back to dynamic mode if a linear gain cannot meet the true-peak target, which is
reported as normalization_type.
"""

from __future__ import annotations

import json
import math
import os
import re
from fractions import Fraction
from dataclasses import asdict, dataclass
from pathlib import Path

from .errors import CompileError, RenderFailed
from .tools import media_arg, require_tool, run
from .rational import parse_fps,ticks_to_samples

LRA_RANGE = (1.0, 50.0)          # loudnorm's accepted LRA range
I_RANGE = (-70.0, -5.0)          # loudnorm's accepted integrated target range
TP_RANGE = (-9.0, 0.0)           # loudnorm's accepted true-peak target range


@dataclass(frozen=True)
class LoudnessTarget:
    target_lufs: float
    true_peak_dbtp: float
    lra: float | None = None             # None: keep the measured LRA (keeps linear mode possible)
    tolerance_lu: float = 1.0            # QC: |integrated - target| allowed
    true_peak_tolerance_db: float = 0.5  # QC: true peak may exceed target by this much (AAC re-encode)

    @classmethod
    def from_dict(cls, d: dict) -> "LoudnessTarget":
        if not isinstance(d, dict):
            raise CompileError("loudness must be an object")
        missing = [k for k in ("target_lufs", "true_peak_dbtp") if d.get(k) is None]
        if missing:
            raise CompileError(f"loudness target needs explicit {', '.join(missing)} (no defaults are assumed)")
        try:
            t = cls(target_lufs=float(d["target_lufs"]), true_peak_dbtp=float(d["true_peak_dbtp"]),
                    lra=None if d.get("lra") is None else float(d["lra"]),
                    tolerance_lu=float(d.get("tolerance_lu", 1.0)),
                    true_peak_tolerance_db=float(d.get("true_peak_tolerance_db", 0.5)))
        except (TypeError, ValueError) as exc:
            raise CompileError(f"loudness values must be numbers: {exc}") from exc
        if not I_RANGE[0] <= t.target_lufs <= I_RANGE[1]:
            raise CompileError(f"loudness.target_lufs must be in {I_RANGE}")
        if not TP_RANGE[0] <= t.true_peak_dbtp <= TP_RANGE[1]:
            raise CompileError(f"loudness.true_peak_dbtp must be in {TP_RANGE}")
        if t.lra is not None and not LRA_RANGE[0] <= t.lra <= LRA_RANGE[1]:
            raise CompileError(f"loudness.lra must be in {LRA_RANGE}")
        if t.tolerance_lu <= 0 or t.true_peak_tolerance_db < 0:
            raise CompileError("loudness tolerances must be positive")
        return t

    def to_dict(self) -> dict:
        return asdict(self)


def _last_json(text: str) -> dict:
    blocks = re.findall(r"\{[^{}]*\}", text or "", flags=re.S)
    for b in reversed(blocks):
        try:
            d = json.loads(b)
        except json.JSONDecodeError:
            continue
        if "input_i" in d:
            return d
    raise RenderFailed("loudnorm did not print its measurement JSON", details=(text or "").splitlines()[-10:])


def _f(d: dict, key: str) -> float | None:
    try:
        v = float(d[key])
    except (KeyError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def measure(path: Path, target: LoudnessTarget, lra: float) -> dict:
    exe = require_tool("ffmpeg")
    af = f"loudnorm=I={target.target_lufs:.1f}:TP={target.true_peak_dbtp:.1f}:LRA={lra:.1f}:print_format=json"
    res = run([exe, "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-i", media_arg(path),
               "-map", "0:a:0", "-af", af, "-f", "null", "-"], timeout=900)
    if res.returncode != 0:
        raise RenderFailed("loudnorm measurement failed", details=(res.stderr or "").splitlines()[-10:])
    return _last_json(res.stderr)


def normalize_loudness(video: Path, timeline: dict, target: LoudnessTarget) -> dict:
    """Normalise the audio of `video` in place (atomic replace). Returns what was done."""
    if timeline["audio"]["mode"] != "mix":
        return {"applied": False, "reason": f"audio mode {timeline['audio']['mode']!r}: nothing to normalise"}
    from .probe import ffprobe_json
    sr=timeline['audio']['sample_rate']
    samples=ticks_to_samples(timeline['duration_ticks'],parse_fps(timeline['fps']),sr)
    info=ffprobe_json(video)
    stream=next((s for s in info.get('streams',[]) if s.get('codec_type')=='audio'),{})
    try:actual=Fraction(str(stream['duration']))
    except (KeyError,ValueError,ZeroDivisionError):raise RenderFailed('Pre-normalization audio duration is unverified') from None
    if abs(actual-Fraction(samples,sr))>Fraction(1024,sr):
        raise RenderFailed('Pre-normalization audio duration differs from the exact timeline; no padding repair')
    lra_probe = target.lra if target.lra is not None else 50.0
    m1 = measure(video, target, lra_probe)
    i, tp, lra, thresh = _f(m1, "input_i"), _f(m1, "input_tp"), _f(m1, "input_lra"), _f(m1, "input_thresh")
    if i is None or thresh is None:
        return {"applied": False, "reason": "audio is silent (integrated loudness -inf)", "pass1": m1}
    lra_target = target.lra if target.lra is not None else min(max(lra or 1.0, LRA_RANGE[0]), LRA_RANGE[1])
    offset = _f(m1, "target_offset") or 0.0
    af = (f"loudnorm=I={target.target_lufs:.1f}:TP={target.true_peak_dbtp:.1f}:LRA={lra_target:.1f}"
          f":measured_I={i:.2f}:measured_TP={tp if tp is not None else -99:.2f}:measured_LRA={lra or 0:.2f}"
          f":measured_thresh={thresh:.2f}:offset={offset:.2f}:linear=true:print_format=json")
    sr = timeline["audio"]["sample_rate"]
    # Dynamic loudnorm may flush extra samples. Resample before counting samples
    # and trim its output; never conceal a truncated input with generated silence.
    af+=f',aresample={sr},atrim=end_sample={samples},asetpts=PTS-STARTPTS'
    tmp = video.with_name(video.stem + ".loudnorm.partial.mp4")
    exe = require_tool("ffmpeg")
    res = run([exe, "-nostdin", "-hide_banner", "-nostats", "-y", "-v", "info", "-i", media_arg(video),
               "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", af,
               "-c:a", "aac", "-b:a", "192k", "-ar", str(sr), "-ac", "2",
               "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact",
               "-movflags", "+faststart", "-f", "mp4", media_arg(tmp)], timeout=900)
    if res.returncode != 0 or not tmp.is_file():
        if tmp.exists():
            tmp.unlink()
        raise RenderFailed("loudnorm pass 2 failed", details=(res.stderr or "").splitlines()[-15:])
    m2 = _last_json(res.stderr)
    os.replace(tmp, video)
    return {"applied": True, "normalization_type": m2.get("normalization_type"),
            "target": target.to_dict(), "lra_target": lra_target,'target_samples':samples,
            "pass1": {k: m1.get(k) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")},
            "pass2": {k: m2.get(k) for k in ("output_i", "output_tp", "output_lra", "normalization_type")}}
