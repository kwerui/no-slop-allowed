"""Core-facing deterministic semantic edit that creates a new candidate, never a source mutation."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from core.schemas import Candidate, ToolCall

from .compositor import replace_background_frames
from .demo import _ffmpeg, _write_mp4
from .models import SemanticLayer
from .protection import preservation_metrics, require_preservation


def _frames(path: Path) -> tuple[list[np.ndarray], float]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot decode video: {path}")
    fps = capture.get(cv2.CAP_PROP_FPS)
    frames: list[np.ndarray] = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    if not frames or fps <= 0:
        raise ValueError(f"video has no decodable frames: {path}")
    return frames, fps


def _write_video(path: Path, frames: Sequence[np.ndarray], fps: float) -> None:
    # Lossless RGB avoids encoder drift in locked pixels before the audio remux.
    _write_mp4(path, [cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) for frame in frames], fps)


def _mux_source_audio(video: Path, source: Path, output: Path) -> None:
    subprocess.run(
        [_ffmpeg(), "-y", "-i", str(video), "-i", str(source), "-map", "0:v:0", "-map", "1:a?",
         "-c:v", "copy", "-c:a", "copy", "-shortest", str(output)],
        check=True, capture_output=True,
    )


def _decoded_audio(path: Path) -> bytes | None:
    """Decode the first audio stream to a canonical PCM representation for an evidence check."""
    result = subprocess.run(
        [_ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        capture_output=True,
    )
    return result.stdout if result.returncode == 0 else None


def apply(
    *, candidate: Candidate, workdir: Path, layers: Sequence[SemanticLayer], background_asset_uri: str,
    report: Any = None, action: Any = None, plan: Any = None, parent: Candidate | None = None, **kw: Any,
) -> Candidate:
    """Replace only unlocked pixels with background media and retain source audio when present."""
    source, background = Path(candidate.asset_uri), Path(background_asset_uri)
    if not source.is_file() or not background.is_file():
        raise ValueError("semantic.apply requires local source and background video paths")
    if not layers or any(not layer.locked for layer in layers):
        raise ValueError("semantic.apply requires at least one locked semantic layer")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    originals, fps = _frames(source)
    replacement, background_fps = _frames(background)
    if len(originals) != len(replacement) or abs(fps - background_fps) > 0.01:
        raise ValueError("source and background must have matching frame count and FPS")
    if any(layer.masks.frame_count != len(originals) for layer in layers):
        raise ValueError("each semantic mask track must align exactly with source frame count")
    if any(not any(mask.any() for mask in layer.masks.frames) for layer in layers):
        raise ValueError("each locked semantic layer must contain protected pixels")
    edited_frames = replace_background_frames(originals, replacement, layers)
    pre = preservation_metrics(originals, edited_frames, layers)
    require_preservation(pre)
    output_dir = Path(workdir) / "semantic"
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{candidate.candidate_id}-r{candidate.round + 1}"
    silent, output = output_dir / f"{stem}.silent.mp4", output_dir / f"{stem}.mp4"
    _write_video(silent, edited_frames, fps)
    _mux_source_audio(silent, source, output)
    encoded, _ = _frames(output)
    if len(encoded) != len(originals):
        raise RuntimeError("encoded output frame count differs from source")
    post = preservation_metrics(originals, encoded, layers)
    require_preservation(post, max_channel_delta=12)
    source_audio, output_audio = _decoded_audio(source), _decoded_audio(output)
    if source_audio is not None and source_audio != output_audio:
        raise RuntimeError("source audio was not preserved or synchronised")
    if source_hash != hashlib.sha256(source.read_bytes()).hexdigest():
        raise RuntimeError("source asset was modified")
    silent.unlink(missing_ok=True)
    return Candidate(
        brief_id=candidate.brief_id, plan_id=candidate.plan_id, parent_id=candidate.candidate_id,
        round=candidate.round + 1, asset_uri=str(output), duration_s=len(encoded) / fps,
        model="semantic/deterministic-background-composite", prompt=candidate.prompt, seed=candidate.seed,
        params={**candidate.params, "preservation_pre": pre.as_dict(), "preservation_post": post.as_dict(),
                "media_verification": {"frame_count": len(encoded), "fps": fps,
                                       "source_unchanged": True, "audio_preserved": source_audio is not None}},
        producer="semantic",
        tool_calls=[
            ToolCall(tool="semantic.apply", arguments={"background_asset_uri": str(background), "layers": len(layers)},
                     result={"asset_uri": str(output), "source_unchanged": True}),
            ToolCall(tool="ffmpeg.mux_audio", arguments={"source": str(source)}, result={"output": str(output)}),
        ],
    )
