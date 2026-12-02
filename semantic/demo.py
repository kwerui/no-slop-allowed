"""Self-contained, deterministic semantic-editing MP4 demonstration."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from .compositor import replace_background_frames
from .models import SemanticLayer
from .protection import preservation_metrics, require_preservation


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
    except ImportError as error:
        raise RuntimeError("install imageio-ffmpeg in the project environment") from error
    return imageio_ffmpeg.get_ffmpeg_exe()


def _write_mp4(path: Path, frames: Sequence[np.ndarray], fps: int) -> None:
    height, width = frames[0].shape[:2]
    raw = b"".join(frame.astype(np.uint8).tobytes() for frame in frames)
    subprocess.run(
        [_ffmpeg(), "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{width}x{height}",
         "-framerate", str(fps), "-i", "-", "-an", "-c:v", "libx264rgb", "-crf", "0", str(path)],
        input=raw, check=True, capture_output=True,
    )


def _read_mp4(path: Path, width: int, height: int) -> list[np.ndarray]:
    result = subprocess.run(
        [_ffmpeg(), "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True,
    )
    raw = np.frombuffer(result.stdout, dtype=np.uint8)
    return list(raw.reshape((-1, height, width, 3)))


def _rle(mask: np.ndarray) -> str:
    values = mask.reshape(-1, order="F").astype(np.uint8)
    counts, last, run = [], 0, 0
    for value in values:
        if value == last:
            run += 1
        else:
            counts.append(run)
            last, run = int(value), 1
    counts.append(run)
    return " ".join(map(str, counts))


def run_demo(output_directory: Path | str = "outputs/semantic-demo") -> dict[str, object]:
    """Generate, edit, encode, decode, and validate a protected-product video."""
    started = time.perf_counter()
    directory = Path(output_directory)
    directory.mkdir(parents=True, exist_ok=True)
    width, height, fps, count = 96, 64, 12, 12
    originals, replacements, masks = [], [], []
    for index in range(count):
        original = np.zeros((height, width, 3), dtype=np.uint8)
        original[:, :, 2] = np.linspace(20, 100, width, dtype=np.uint8)
        original[:, :, 1] = 70
        background = np.zeros_like(original)
        background[:, :, 0] = 150
        background[:, :, 1] = np.linspace(40, 180, width, dtype=np.uint8)
        x, y = 20 + index * 2, 22
        mask = np.zeros((height, width), dtype=bool)
        mask[y:y + 20, x:x + 28] = True
        original[mask] = (238, 205, 45)  # protected synthetic product
        originals.append(original)
        replacements.append(background)
        masks.append(mask)
    layer = SemanticLayer.from_rles("demo-product-001", "product", [_rle(mask) for mask in masks], height, width, locked=True)
    edited = replace_background_frames(originals, replacements, [layer])
    pre_encode = preservation_metrics(originals, edited, [layer])
    require_preservation(pre_encode)
    original_video, edited_video, mask_file = directory / "original.mp4", directory / "edited.mp4", directory / "product_masks.npy"
    _write_mp4(original_video, originals, fps)
    _write_mp4(edited_video, edited, fps)
    np.save(mask_file, np.stack(masks))
    decoded_original, decoded_edited = _read_mp4(original_video, width, height), _read_mp4(edited_video, width, height)
    post_encode = preservation_metrics(decoded_original, decoded_edited, [layer])
    require_preservation(post_encode, max_channel_delta=12)
    report = {
        "original_video": str(original_video), "edited_video": str(edited_video), "masks": str(mask_file),
        "tracking_id": layer.tracking_id, "fps": fps, "frames": count,
        "pre_encode": pre_encode.as_dict(), "post_encode": post_encode.as_dict(),
        "execution_seconds": round(time.perf_counter() - started, 3), "mode": "deterministic-local",
        # SEM-026: a synthetic unit fixture (flat colours, exact masks). It proves the mechanics, never real-world
        # quality on motion, occlusion, lighting or soft edges; that needs a separate real-media report.
        "evidence_class": "synthetic_unit",
        "real_world_quality_evidence": False,
    }
    (directory / "metrics.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    print(json.dumps(run_demo(), indent=2))
