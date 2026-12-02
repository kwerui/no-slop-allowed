"""Timestamped tracking observations; caller IDs are labels, not proof of identity.

Identity evidence is kept apart (SEM-021/SEM-022):
  * `geometric_consistency` - mask overlap with the previous tracked frame (IoU). Overlap alone never proves
    identity: a similar object swapped in at the same place overlaps perfectly.
  * `model_score` - the segmentation model's own per-frame score, None when the model gave none.
  * `appearance_consistency` - when frames are supplied, similarity of the masked colour to the first tracked
    appearance (heuristic, uncalibrated: APPEARANCE_MAX_DELTA).
  * `tracking_confidence` - model_score x overlap, or None when there is no model score: no score never yields
    a confident identity. A frame whose appearance departs from the track, or a reappearance after occlusion
    whose appearance cannot be confirmed, is `identity-risk`.
"""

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
    tracking_confidence: float | None
    state: str  # tracked, occluded, or identity-risk
    geometric_consistency: float | None = None
    appearance_consistency: float | None = None


APPEARANCE_MAX_DELTA = 40.0     # mean BGR distance of masked pixels to the first appearance (heuristic)


def _appearance(frame: np.ndarray, mask: np.ndarray) -> np.ndarray | None:
    if frame is None or frame.shape[:2] != mask.shape or not mask.any():
        return None
    return frame[mask].reshape(-1, frame.shape[-1] if frame.ndim == 3 else 1).astype(np.float64).mean(axis=0)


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
    frames: Sequence[np.ndarray] | None = None,
) -> list[TrackingObservation]:
    if fps <= 0:
        raise ValueError("fps must be positive")
    observations, previous, reference, was_occluded = [], None, None, False
    for index in range(layer.masks.frame_count):
        mask = layer.masks.frame(index)
        score = model_scores[index] if model_scores and index < len(model_scores) else None
        box = _bbox(mask)
        appearance = None
        if box is None:
            state, overlap = "occluded", None
            confidence = None if score is None else score * 0.5
            was_occluded = previous is not None or was_occluded
        else:
            overlap = _iou(previous, mask) if previous is not None else 1.0
            state = "identity-risk" if previous is not None and overlap < min_iou else "tracked"
            if frames is not None and index < len(frames):
                look = _appearance(frames[index], mask)
                if look is not None and reference is None:
                    reference = look
                if look is not None and reference is not None:
                    delta = float(np.linalg.norm(look - reference))
                    appearance = max(0.0, 1.0 - delta / (2 * APPEARANCE_MAX_DELTA))
                    if delta > APPEARANCE_MAX_DELTA:
                        state = "identity-risk"          # same place, different look: a swap, not the track
            elif was_occluded:
                state = "identity-risk"                  # reappearance whose identity nothing confirms
            confidence = None if score is None else score * overlap
            was_occluded = False
        observations.append(TrackingObservation(layer.tracking_id, index, index / fps, box, score, confidence, state,
                                                geometric_consistency=overlap, appearance_consistency=appearance))
        if box is not None:
            previous = mask
    return observations


def vision_subject_regions(
    layer: SemanticLayer, fps: float, model_scores: Sequence[float] | None = None,
) -> list[dict[str, float | int | str | bool | None]]:
    """Adapt semantic tracks to vision.SubjectRegion's normalized per-frame contract. Identity-risk frames are
    left out; `confidence` is location consistency (what crop protection weighs), `identity_confidence` is the
    model-backed identity confidence or None."""
    height, width = layer.masks.frame(0).shape
    regions: list[dict[str, float | int | str | bool | None]] = []
    for observation in tracking_manifest(layer, fps, model_scores):
        if observation.bbox_xywh is None or observation.state == "identity-risk":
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
            # location evidence for protection (the mask is where the object is); NOT identity evidence
            "confidence": observation.geometric_consistency,
            "identity_confidence": observation.tracking_confidence,     # None = unknown identity (SEM-022)
            "importance": 1.0,
            "protected": layer.locked,
        })
    return regions
