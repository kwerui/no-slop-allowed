"""Hard acceptance gate for protected pixels before and after encoding."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from collections.abc import Sequence

import numpy as np

from .compositor import protected_mask
from .models import SemanticLayer


class PreservationError(ValueError):
    pass


@dataclass(frozen=True)
class PreservationMetrics:
    protected_pixels: int
    changed_protected_pixels: int
    max_channel_delta: int
    mean_channel_delta: float
    over_tolerance_pixels: int | None = None     # changed by more than the tolerance (SEM-023); None = not asked
    tolerance: int | None = None

    def as_dict(self) -> dict[str, int | float]:
        return asdict(self)


def feather_outside_protection(mask: np.ndarray, pixels: int) -> np.ndarray:
    """Return original-frame opacity; the hard protected region stays exactly 1.0."""
    if pixels < 0:
        raise ValueError("feather pixels must be non-negative")
    alpha = mask.astype(np.float32)
    frontier = mask.copy()
    for distance in range(1, pixels + 1):
        padded = np.pad(frontier, 1)
        expanded = np.zeros_like(frontier)
        for row in range(3):
            for column in range(3):
                expanded |= padded[row:row + frontier.shape[0], column:column + frontier.shape[1]]
        ring = expanded & ~frontier
        alpha[ring] = max(alpha[ring].max(initial=0.0), 1.0 - distance / (pixels + 1))
        frontier = expanded
    return alpha


class PreservationAccumulator:
    """Incremental preservation metrics, one frame at a time (SEM-010: no whole video in memory)."""

    def __init__(self, layers: Sequence[SemanticLayer], tolerance: int | None = None):
        self.layers, self.tolerance = layers, tolerance
        self.frames = self.protected = self.changed = self.max_delta = self.delta_sum = self.over = 0

    def add(self, index: int, original: np.ndarray, candidate: np.ndarray) -> None:
        if original.shape != candidate.shape:
            raise ValueError("original and candidate frame dimensions must match")
        mask = protected_mask(self.layers, index, original.shape[:2])
        deltas = np.abs(original.astype(np.int16) - candidate.astype(np.int16)).max(axis=2)
        values = deltas[mask]
        self.frames += 1
        self.protected += values.size
        self.changed += int(np.count_nonzero(values))
        if self.tolerance is not None:
            self.over += int(np.count_nonzero(values > self.tolerance))
        self.max_delta = max(self.max_delta, int(values.max(initial=0)))
        self.delta_sum += int(values.sum())

    def result(self) -> PreservationMetrics:
        return PreservationMetrics(self.protected, self.changed, self.max_delta,
                                   self.delta_sum / self.protected if self.protected else 0.0,
                                   self.over if self.tolerance is not None else None, self.tolerance)


def preservation_metrics(
    originals: Sequence[np.ndarray], candidates: Sequence[np.ndarray], layers: Sequence[SemanticLayer],
    tolerance: int | None = None,
) -> PreservationMetrics:
    if len(originals) != len(candidates):
        raise ValueError("original and candidate frame counts must match")
    acc = PreservationAccumulator(layers, tolerance)
    for index, (original, candidate) in enumerate(zip(originals, candidates)):
        acc.add(index, original, candidate)
    return acc.result()


def require_preservation(metrics: PreservationMetrics, max_channel_delta: int = 0) -> None:
    if metrics.protected_pixels <= 0:                  # SEM-006: an empty mask protects nothing
        raise PreservationError("no protected pixels: preservation cannot be certified")
    if metrics.max_channel_delta > max_channel_delta:
        raise PreservationError(
            f"protected pixels changed (max channel delta {metrics.max_channel_delta}, allowed {max_channel_delta})"
        )
