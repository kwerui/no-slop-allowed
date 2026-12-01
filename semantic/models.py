"""Serializable semantic layer data; source media is always referenced, never mutated."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import hashlib

import numpy as np


def _rle_count(value) -> int:
    """SEM-016: a run length is a non-negative integer; fractional, boolean or garbage values are rejected."""
    if isinstance(value, bool):
        raise ValueError(f"invalid RLE count {value!r}")
    if isinstance(value, str):
        if not value.strip().isdigit():
            raise ValueError(f"invalid RLE count {value!r}")
        return int(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return int(value)
    raise ValueError(f"invalid RLE count {value!r}")


def decode_uncompressed_rle(rle: str | Sequence[int], height: int, width: int) -> np.ndarray:
    """Decode COCO-style run lengths (alternating background/foreground, column-major)."""
    if height <= 0 or width <= 0:
        raise ValueError("RLE frame dimensions must be positive")
    counts = [_rle_count(value) for value in (rle.split() if isinstance(rle, str) else rle)]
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
class MaskBinding:
    """SEM-005: the exact video a mask track was measured on. Masks are valid only for these bytes."""
    source_sha256: str
    width: int
    height: int
    fps: float
    frame_count: int
    coordinate_space: str = "pixel"                # masks are full-resolution pixel grids of the source

    def check(self, *, source_sha256: str, width: int, height: int, fps: float, frame_count: int) -> None:
        problems = []
        if self.source_sha256 != source_sha256:
            problems.append("source bytes differ (sha256)")
        if (self.width, self.height) != (width, height):
            problems.append(f"size {self.width}x{self.height} != {width}x{height}")
        if abs(float(self.fps) - float(fps)) > 0.01:
            problems.append(f"fps {self.fps} != {fps}")
        if self.frame_count != frame_count:
            problems.append(f"frame count {self.frame_count} != {frame_count}")
        if self.coordinate_space != "pixel":
            problems.append(f"unsupported coordinate space {self.coordinate_space}")
        if problems:
            raise ValueError("mask track is not bound to this video: " + "; ".join(problems))


@dataclass(frozen=True)
class MaskSequence:
    tracking_id: str
    frames: Sequence[np.ndarray]
    binding: MaskBinding | None = None

    def __post_init__(self) -> None:
        if not self.tracking_id or len(self.frames) == 0:
            raise ValueError("a tracking ID and at least one mask frame are required")
        # SEM-015: store private read-only copies; a caller's array can no longer change the stored masks
        stored = []
        for frame in self.frames:
            a = np.array(frame, dtype=bool, copy=True)
            a.setflags(write=False)
            stored.append(a)
        object.__setattr__(self, "frames", tuple(stored))
        shape = self.frames[0].shape
        if len(shape) != 2 or any(frame.shape != shape for frame in self.frames):
            raise ValueError("all masks must be two-dimensional and share a shape")
        if self.binding is not None:
            if (self.binding.height, self.binding.width) != shape or self.binding.frame_count != len(self.frames):
                raise ValueError("mask binding does not describe these mask frames")

    @property
    def frame_count(self) -> int:
        return len(self.frames)

    def frame(self, index: int) -> np.ndarray:
        """Read-only mask of one frame. SEM-013: an index outside the track is an error, never the last mask."""
        if not 0 <= index < len(self.frames):
            raise IndexError(f"mask track {self.tracking_id} has no frame {index} ({len(self.frames)} frames)")
        return self.frames[index]

    def mask_sha256(self) -> str:
        h = hashlib.sha256()
        for frame in self.frames:
            h.update(np.packbits(frame).tobytes())
        h.update(f"{self.frames[0].shape}x{len(self.frames)}".encode())
        return h.hexdigest()

    def bound(self, binding: MaskBinding) -> "MaskSequence":
        return MaskSequence(self.tracking_id, self.frames, binding)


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
