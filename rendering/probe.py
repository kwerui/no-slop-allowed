"""ffprobe wrappers: actual media metadata and decode checks."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

from .errors import ProbeError
from .rational import fmt_decimal, fps_str
from .tools import media_arg, require_tool, run

STILL_CODECS = {"png", "mjpeg", "jpeg2000", "webp", "bmp", "tiff", "gif", "qoi", "jpegxl"}


@dataclass
class MediaInfo:
    format_name: str | None = None
    has_video: bool = False
    has_audio: bool = False
    is_still: bool = False
    width: int | None = None
    height: int | None = None
    fps: Fraction | None = None
    duration: Fraction | None = None
    nb_frames: int | None = None
    video_codec: str | None = None
    pix_fmt: str | None = None
    color_space: str | None = None
    color_primaries: str | None = None
    color_transfer: str | None = None
    color_range: str | None = None
    noncanonical_display_geometry: bool = False
    audio_codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    video_streams: int = 0
    audio_streams: int = 0
    audio_duration: Fraction | None = None
    audio_video_start_delta: Fraction | None = None

    def to_json(self) -> dict:
        d = asdict(self)
        d["fps"] = fps_str(self.fps) if self.fps else None
        d["duration_s"] = fmt_decimal(self.duration) if self.duration is not None else None
        del d["duration"]
        for key in ('audio_duration', 'audio_video_start_delta'):
            d[key] = fmt_decimal(d[key]) if d[key] is not None else None
        return d


def _rate(text) -> Fraction | None:
    if not text or not isinstance(text, str):
        return None
    try:
        num, _, den = text.partition("/")
        f = Fraction(int(num), int(den or 1))
    except (ValueError, ZeroDivisionError):
        return None
    return f if f > 0 else None


def _dur(text) -> Fraction | None:
    if text in (None, "", "N/A"):
        return None
    try:
        f = Fraction(str(text))
    except (ValueError, ZeroDivisionError):
        return None
    return f if f >= 0 else None


def ffprobe_json(path: Path, *, count_frames: bool = False, timeout: float = 300) -> dict:
    exe = require_tool("ffprobe")
    args = [exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams"]
    if count_frames:
        args.append("-count_frames")
    args.append(media_arg(path))
    res = run(args, timeout=timeout)
    if res.returncode != 0:
        raise ProbeError(f"ffprobe failed for {path}: {res.stderr.strip()[:2000]}")
    try:
        return json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ProbeError(f"ffprobe returned invalid JSON for {path}") from exc


def summarize(data: dict) -> MediaInfo:
    info = MediaInfo()
    fmt = data.get("format") or {}
    info.format_name = fmt.get("format_name")
    streams = data.get("streams") or []
    video = [
        s for s in streams
        if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")
    ]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    info.video_streams, info.audio_streams = len(video), len(audio)
    if video:
        v = video[0]
        info.has_video = True
        info.width, info.height = v.get("width"), v.get("height")
        sar=v.get('sample_aspect_ratio')
        info.noncanonical_display_geometry=(
            sar not in (None,'N/A','0:1','1:1')
            or str((v.get('tags') or {}).get('rotate','0')) not in ('0','0.0')
            or any(side.get('side_data_type')=='Display Matrix' for side in v.get('side_data_list',[]))
        )
        info.video_codec, info.pix_fmt = v.get("codec_name"), v.get("pix_fmt")
        for key in ('color_space','color_primaries','color_transfer','color_range'):
            setattr(info,key,v.get(key))
        info.fps = _rate(v.get("avg_frame_rate")) or _rate(v.get("r_frame_rate"))
        nb = v.get("nb_read_frames") or v.get("nb_frames")
        info.nb_frames = int(nb) if nb not in (None, "N/A") and str(nb).isdigit() else None
        fmt_name = info.format_name or ""
        info.is_still = (
            info.video_codec in STILL_CODECS
            and (fmt_name.endswith("_pipe") or "image2" in fmt_name or info.nb_frames is not None and info.nb_frames <= 1)
        )
    if audio:
        a = audio[0]
        info.has_audio = True
        info.audio_codec = a.get("codec_name")
        sr = a.get("sample_rate")
        info.sample_rate = int(sr) if sr and str(sr).isdigit() else None
        info.channels = a.get("channels")
        info.audio_duration = _dur(a.get('duration'))
        if info.audio_duration is None:
            ticks, base = _dur(a.get('duration_ts')), _dur(a.get('time_base'))
            if ticks is not None and base is not None:
                info.audio_duration = ticks * base
        if video:
            try:
                info.audio_video_start_delta = Fraction(str(a.get('start_time'))) - Fraction(str(video[0].get('start_time')))
            except (ValueError, ZeroDivisionError):
                pass
    if video:
        v = video[0]
        info.duration = _dur(v.get('duration'))
        if info.duration is None:
            ticks,base = _dur(v.get('duration_ts')),_dur(v.get('time_base'))
            if ticks is not None and base is not None:
                info.duration = ticks * base
        if info.duration is None and info.nb_frames is not None and _rate(v.get('avg_frame_rate')):
            info.duration = Fraction(info.nb_frames) / _rate(v['avg_frame_rate'])
        if info.duration is None and not audio:
            info.duration = _dur(fmt.get('duration'))
        # A long audio track/container cannot establish video availability.
    elif audio:
        info.duration = _dur(audio[0].get('duration')) or _dur(fmt.get('duration'))
    if info.is_still:
        info.duration = None  # a still has no intrinsic duration
    return info


def probe(path: Path, *, count_frames: bool = False) -> MediaInfo:
    return summarize(ffprobe_json(path, count_frames=count_frames))


def video_stream_duration(data: dict) -> Fraction | None:
    for s in data.get("streams") or []:
        if s.get("codec_type") == "video":
            return _dur(s.get("duration"))
    return None


def decode_errors(path: Path, *, timeout: float = 600) -> list[str]:
    """Fully decode every stream; return FFmpeg error lines (empty == decodable)."""
    exe = require_tool("ffmpeg")
    res = run(
        [exe, "-nostdin", "-hide_banner", "-v", "error", "-i", media_arg(path), "-f", "null", "-"],
        timeout=timeout,
    )
    lines = [ln for ln in (res.stderr or "").splitlines() if ln.strip()]
    if res.returncode != 0 and not lines:
        lines = [f"ffmpeg exited with code {res.returncode}"]
    return lines[:50]
