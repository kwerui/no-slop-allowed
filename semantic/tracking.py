"""Timestamped tracking observations; caller IDs are labels, not proof of identity."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

import numpy as np

from .models import SemanticLayer


@dataclass(frozen=True)
class TrackingObservation:
    tracking_id: str
    frame_index: int
    timestamp_seconds: float
    bbox_xywh: tuple[int, int, int, int] | None
    model_score: float | None
    tracking_confidence: float
    state: str  # tracked, occluded, or identity-risk


def _bbox(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    rows, columns = np.where(mask)
    if not len(rows):
        return None
    x0, x1, y0, y1 = columns.min(), columns.max(), rows.min(), rows.max()
    return int(x0), int(y0), int(x1 - x0 + 1), int(y1 - y0 + 1)


def _iou(first: np.ndarray, second: np.ndarray) -> float:
    union = np.logical_or(first, second).sum()
    return float(np.logical_and(first, second).sum() / union) if union else 0.0


def tracking_manifest(
    layer: SemanticLayer, fps: float, model_scores: Sequence[float] | None = None, min_iou: float = 0.05,
) -> list[TrackingObservation]:
    if fps <= 0:
        raise ValueError("fps must be positive")
    observations, previous = [], None
    for index in range(layer.masks.frame_count):
        mask = layer.masks.frame(index)
        score = model_scores[index] if model_scores and index < len(model_scores) else None
        box = _bbox(mask)
        if box is None:
            state, confidence = "occluded", (score or 0.0) * 0.5
        else:
            overlap = _iou(previous, mask) if previous is not None else 1.0
            state = "identity-risk" if previous is not None and overlap < min_iou else "tracked"
            confidence = (score if score is not None else 1.0) * (overlap if previous is not None else 1.0)
        observations.append(TrackingObservation(layer.tracking_id, index, index / fps, box, score, confidence, state))
        if box is not None:
            previous = mask
    return observations


def vision_subject_regions(
    layer: SemanticLayer, fps: float, model_scores: Sequence[float] | None = None,
) -> list[dict[str, float | int | str | bool | None]]:
    """Adapt semantic tracks to vision.SubjectRegion's normalized per-frame contract."""
    height, width = layer.masks.frame(0).shape
    regions: list[dict[str, float | int | str | bool | None]] = []
    for observation in tracking_manifest(layer, fps, model_scores):
        if observation.bbox_xywh is None:
            continue
        x, y, box_width, box_height = observation.bbox_xywh
        regions.append({
            "subject_id": observation.tracking_id,
            "label": layer.name,
            "frame_index": observation.frame_index,
            "x1": x / width,
            "y1": y / height,
            "x2": (x + box_width) / width,
            "y2": (y + box_height) / height,
            "confidence": observation.tracking_confidence,
            "importance": 1.0,
            "protected": layer.locked,
        })
    return regions
