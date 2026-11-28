"""Opt-in live fal verification. Secrets stay in process memory and never enter reports."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

import cv2
import numpy as np

from .demo import run_demo
from .fal_sam import FalSamVideoSegmenter
from .tracking import tracking_manifest


def load_fal_key(env_path: Path | str = ".env") -> bool:
    """Load only FAL_KEY from a dotenv file; do not evaluate shell syntax or log values."""
    path = Path(env_path)
    if not path.is_file():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "FAL_KEY":
            value = value.strip().strip("'\"")
            if value:
                os.environ["FAL_KEY"] = value
                return True
    return False


def run_live_sam_demo(output_directory: Path | str = "outputs/semantic-live", env_path: Path | str = ".env") -> dict[str, object]:
    """Make exactly one SAM-3 request against the local product demo and verify its output geometry."""
    if not load_fal_key(env_path) and not os.environ.get("FAL_KEY"):
        raise RuntimeError("FAL_KEY was not found in the requested .env file")
    directory = Path(output_directory)
    directory.mkdir(parents=True, exist_ok=True)
    base = run_demo(directory)
    source = Path(str(base["original_video"]))
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    capture = cv2.VideoCapture(str(source))
    width, height, fps, frame_count = (int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), capture.get(cv2.CAP_PROP_FPS), int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    capture.release()
    started = time.perf_counter()
    layer = FalSamVideoSegmenter().segment(source, prompt="yellow product bottle", tracking_id="live-product-001", height=height, width=width)
    latency = time.perf_counter() - started
    if layer.masks.frame_count != frame_count:
        raise ValueError(f"SAM returned {layer.masks.frame_count} masks for {frame_count} video frames")
    if source_hash != hashlib.sha256(source.read_bytes()).hexdigest():
        raise RuntimeError("source video changed during segmentation")
    np.save(directory / "sam_product_masks.npy", np.stack(layer.masks.frames))
    report = {
        "source_video": str(source), "tracking_id": layer.tracking_id, "frame_count": frame_count,
        "width": width, "height": height, "fps": fps, "sam_latency_seconds": round(latency, 3),
        "observations": [asdict(item) for item in tracking_manifest(layer, fps)],
        "source_unchanged": True,
    }
    (directory / "live_sam_report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    print(json.dumps(run_live_sam_demo(), indent=2))
