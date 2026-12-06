"""Media helpers: decode/encode via decompose.media (FFmpeg argv, never in-place), audio passthrough."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from decompose.media import VideoInfo, read_video, sha256_file, write_video  # noqa: F401  (re-exported)
from rendering.probe import probe
from rendering.tools import media_arg, require_tool


def read_full(path: Path, max_frames: int | None = None) -> tuple[np.ndarray, VideoInfo]:
    return read_video(Path(path), max_side=8192, max_frames=max_frames)


def mux_audio(video_noaudio: Path, audio_source: Path, out: Path) -> Path:
    """Copy the source's audio stream unchanged next to the new video (duration/frames untouched)."""
    out = Path(out)
    if not probe(Path(audio_source)).has_audio:
        Path(video_noaudio).replace(out)
        return out
    tmp = out.with_name(out.stem + ".mux" + out.suffix)
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-i", media_arg(video_noaudio),
            "-i", media_arg(audio_source), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "copy",
            "-movflags", "+faststart", media_arg(tmp)]
    p = subprocess.run(args, capture_output=True, timeout=300)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg mux failed: {p.stderr.decode(errors='replace')[-300:]}")
    tmp.replace(out)
    Path(video_noaudio).unlink(missing_ok=True)
    return out


def media_summary(path: Path) -> dict:
    info = probe(Path(path), count_frames=True)
    return {"width": info.width, "height": info.height, "fps": str(info.fps) if info.fps else None,
            "frames": getattr(info, "frame_count", None) or getattr(info, "nb_frames", None),
            "duration_s": round(float(info.duration), 4) if getattr(info, "duration", None) else None,
            "has_audio": info.has_audio,
            "audio_duration_s": round(float(info.audio_duration), 4) if getattr(info, "audio_duration", None) else None}


def save_masks(path: Path, **arrays: np.ndarray) -> Path:
    """Bool mask stacks, bit-packed (layers / origin maps for the editor and downstream semantic edits)."""
    packed = {k: np.packbits(v.astype(bool), axis=-1) for k, v in arrays.items()}
    shapes = {k: list(v.shape) for k, v in arrays.items()}
    np.savez_compressed(path, _shapes=json.dumps(shapes), **packed)
    return Path(path)


def load_masks(path: Path) -> dict[str, np.ndarray]:
    z = np.load(path)
    shapes = json.loads(str(z["_shapes"]))
    return {k: np.unpackbits(z[k], axis=-1)[..., : s[-1]].astype(bool).reshape(s) for k, s in shapes.items()}
