"""Serializable semantic layer data; source media is always referenced, never mutated."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import numpy as np


def decode_uncompressed_rle(rle: str | Sequence[int], height: int, width: int) -> np.ndarray:
    """Decode COCO-style run lengths (alternating background/foreground, column-major)."""
    counts = [int(value) for value in (rle.split() if isinstance(rle, str) else rle)]
    # SAM-3 emits an empty string for frames where the tracked object is absent.
    # It is an all-background frame, not an invalid RLE.
    if not counts:
        return np.zeros((height, width), dtype=bool)
    if any(count < 0 for count in counts) or sum(counts) != height * width:
        raise ValueError("RLE counts must be non-negative and cover exactly one frame")
    pixels = np.zeros(height * width, dtype=bool)
    start, foreground = 0, False
    for count in counts:
        if foreground:
            pixels[start : start + count] = True
        start += count
        foreground = not foreground
    return pixels.reshape((height, width), order="F")


@dataclass(frozen=True)
class MaskSequence:
    tracking_id: str
    frames: Sequence[np.ndarray]

    def __post_init__(self) -> None:
        if not self.tracking_id or len(self.frames) == 0:
            raise ValueError("a tracking ID and at least one mask frame are required")
        shape = self.frames[0].shape
        if len(shape) != 2 or any(frame.shape != shape for frame in self.frames):
            raise ValueError("all masks must be two-dimensional and share a shape")

    @property
    def frame_count(self) -> int:
        return len(self.frames)

    def frame(self, index: int) -> np.ndarray:
        return np.asarray(self.frames[index], dtype=bool)


@dataclass(frozen=True)
class SemanticLayer:
    tracking_id: str
    name: str
    masks: MaskSequence
    locked: bool = False
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.tracking_id != self.masks.tracking_id:
            raise ValueError("layer and mask sequence must share a tracking ID")

    @classmethod
    def from_rles(
        cls, tracking_id: str, name: str, frame_rles: Sequence[str | Sequence[int]],
        height: int, width: int, locked: bool = False,
    ) -> "SemanticLayer":
        return cls(
            tracking_id, name,
            MaskSequence(tracking_id, [decode_uncompressed_rle(rle, height, width) for rle in frame_rles]),
            locked,
        )


@dataclass(frozen=True)
class SemanticProject:
    """Edit graph referencing immutable media; rendered outputs belong elsewhere."""
    source_video: Path
    width: int
    height: int
    fps: float
    layers: Sequence[SemanticLayer] = ()

    def with_layer(self, layer: SemanticLayer) -> "SemanticProject":
        return SemanticProject(self.source_video, self.width, self.height, self.fps, (*self.layers, layer))
