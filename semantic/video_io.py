"""OpenCV file boundary for rendering a non-destructive semantic composite."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from .compositor import replace_background
from .models import SemanticLayer


def composite_video(
    original_video: str | Path, replacement_background_video: str | Path,
    output_video: str | Path, layers: Sequence[SemanticLayer], *, cv2_module: Any = None,
) -> None:
    """Read two equal video streams and write an edit; input files are never opened for writing."""
    if cv2_module is None:
        try:
            import cv2 as cv2_module  # type: ignore[import-not-found]
        except ImportError as error:
            raise RuntimeError("install semantic/requirements.txt to render video") from error
    original = cv2_module.VideoCapture(str(original_video))
    background = cv2_module.VideoCapture(str(replacement_background_video))
    if not original.isOpened() or not background.isOpened():
        raise ValueError("both input videos must be readable")
    width = int(original.get(cv2_module.CAP_PROP_FRAME_WIDTH))
    height = int(original.get(cv2_module.CAP_PROP_FRAME_HEIGHT))
    fps = original.get(cv2_module.CAP_PROP_FPS)
    writer = cv2_module.VideoWriter(str(output_video), cv2_module.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    try:
        frame_index = 0
        while True:
            has_original, original_frame = original.read()
            has_background, background_frame = background.read()
            if not has_original and not has_background:
                break
            if not has_original or not has_background:
                raise ValueError("input videos must contain the same number of frames")
            writer.write(replace_background(original_frame, background_frame, layers, frame_index))
            frame_index += 1
    finally:
        original.release()
        background.release()
        writer.release()
