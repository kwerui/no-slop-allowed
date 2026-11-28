"""Frame I/O through FFmpeg (rendering.tools), never writing to source files."""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from rendering.probe import probe
from rendering.tools import media_arg, require_tool


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def frames_digest(frames: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(frames).tobytes()).hexdigest()


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: Fraction
    frame_count: int
    duration_s: float
    has_audio: bool


def work_size(width: int, height: int, max_side: int) -> tuple[int, int]:
    s = min(1.0, max_side / max(width, height))
    w, h = max(2, int(round(width * s / 2)) * 2), max(2, int(round(height * s / 2)) * 2)
    return w, h


def read_video(path: Path, *, max_side: int = 960, max_frames: int | None = None) -> tuple[np.ndarray, VideoInfo]:
    """Decode every frame as RGB uint8 (T, H, W, 3), scaled so the long side is <= max_side."""
    path = Path(path)
    info = probe(path, count_frames=True)
    if not info.has_video or not info.width or not info.height or not info.fps:
        raise ValueError(f"{path.name}: no decodable video stream")
    w, h = work_size(info.width, info.height, max_side)
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-i", media_arg(path), "-map", "0:v:0",
            "-vf", f"scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-pix_fmt", "rgb24"]
    if max_frames:
        args += ["-frames:v", str(max_frames)]
    p = subprocess.run(args + ["-"], capture_output=True, timeout=600)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg decode failed: {p.stderr.decode(errors='replace')[-400:]}")
    n = len(p.stdout) // (w * h * 3)
    if n == 0:
        raise ValueError(f"{path.name}: decoded no frames")
    frames = np.frombuffer(p.stdout[: n * w * h * 3], np.uint8).reshape(n, h, w, 3).copy()
    vi = VideoInfo(info.width, info.height, info.fps, n, float(n / info.fps), info.has_audio)
    return frames, vi


def write_video(path: Path, frames: np.ndarray, fps: Fraction, *, crf: int = 12) -> Path:
    """Encode RGB frames to H.264 MP4 (no audio)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    t, h, w, _ = frames.shape
    tmp = path.with_name(path.stem + ".partial" + path.suffix)
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-video_size", f"{w}x{h}", "-framerate", f"{fps.numerator}/{fps.denominator}", "-i", "-",
            "-an", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-frames:v", str(t), "-movflags", "+faststart", media_arg(tmp)]
    p = subprocess.run(args, input=np.ascontiguousarray(frames).tobytes(), capture_output=True, timeout=600)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg encode failed: {p.stderr.decode(errors='replace')[-400:]}")
    tmp.replace(path)
    return path


def write_rgba_webm(path: Path, rgba: np.ndarray, fps: Fraction) -> Path:
    """Per-layer cut-out preview with alpha (VP9 yuva420p) for the editor."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    t, h, w, _ = rgba.shape
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
            "-video_size", f"{w}x{h}", "-framerate", f"{fps.numerator}/{fps.denominator}", "-i", "-",
            "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "32", "-deadline", "realtime",
            "-auto-alt-ref", "0", "-frames:v", str(t), media_arg(path)]
    p = subprocess.run(args, input=np.ascontiguousarray(rgba).tobytes(), capture_output=True, timeout=600)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg webm encode failed: {p.stderr.decode(errors='replace')[-400:]}")
    return path


def extract_audio(video: Path, out_wav: Path) -> Path | None:
    """Original audio of a bare MP4 as a separate 48 kHz stereo WAV track (None if there is none)."""
    if not probe(Path(video)).has_audio:
        return None
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-i", media_arg(video), "-map", "0:a:0",
            "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", media_arg(out_wav)]
    p = subprocess.run(args, capture_output=True, timeout=300)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extract failed: {p.stderr.decode(errors='replace')[-400:]}")
    return out_wav
