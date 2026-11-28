"""Bridge for Kristina's ``semantic.tracking.tracking_manifest(...)`` observations.

Contract from ``semantic/INTERFACE.md`` & ``semantic/tracking.py``:
- Each observation carries ``(tracking_id, frame_index, timestamp_seconds, bbox_xywh,
  model_score, tracking_confidence, state)`` where ``state`` is ``"tracked"``,
  ``"occluded"``, or ``"identity-risk"``.
- ``vision/`` MUST reject ``"identity-risk"`` (and empty ``"occluded"``) observations
  before any camera-dependent framing or background-motion analysis, while recording
  identity-risk counts as physical/continuity telemetry.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .schemas import SubjectRegion


@dataclass(frozen=True)
class ManifestIngestionSummary:
    regions: list[SubjectRegion]
    total_observations: int
    accepted_tracked: int
    rejected_identity_risk: int
    occluded_count: int


def _get_field(obs: Any, name: str, default: Any = None) -> Any:
    if isinstance(obs, dict):
        return obs.get(name, default)
    return getattr(obs, name, default)


def ingest_tracking_manifest(
    observations: Iterable[Any] | None,
    source_width: int,
    source_height: int,
    sampled_frame_indices: list[int],
) -> ManifestIngestionSummary:
    """Convert ``TrackingObservation`` items into normalized ``SubjectRegion`` boxes aligned to sampled frames."""
    if not observations or source_width <= 0 or source_height <= 0 or not sampled_frame_indices:
        return ManifestIngestionSummary([], 0, 0, 0, 0)

    regions: list[SubjectRegion] = []
    total = 0
    accepted = 0
    id_risk = 0
    occluded = 0

    for obs in observations:
        total += 1
        state = str(_get_field(obs, "state", "tracked"))
        if state == "identity-risk":
            id_risk += 1
            continue
        if state == "occluded":
            occluded += 1
            continue

        bbox = _get_field(obs, "bbox_xywh")
        if not bbox or len(bbox) != 4:
            continue

        x, y, bw, bh = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        if bw <= 0 or bh <= 0:
            continue

        src_frame = int(_get_field(obs, "frame_index", 0))
        # Map source frame index onto closest sampled frame index (within +/- half sampling stride)
        best_sample_pos = min(
            range(len(sampled_frame_indices)),
            key=lambda pos: abs(sampled_frame_indices[pos] - src_frame),
        )
        stride = (
            max(1, abs(sampled_frame_indices[1] - sampled_frame_indices[0]))
            if len(sampled_frame_indices) >= 2
            else 1
        )
        if abs(sampled_frame_indices[best_sample_pos] - src_frame) > max(2, stride):
            continue

        conf = float(_get_field(obs, "tracking_confidence", 0.9) or 0.9)
        conf = max(0.0, min(1.0, conf))
        tid = str(_get_field(obs, "tracking_id", "semantic-obj"))

        x1 = max(0.0, min(1.0, x / source_width))
        y1 = max(0.0, min(1.0, y / source_height))
        x2 = max(x1, min(1.0, (x + bw) / source_width))
        y2 = max(y1, min(1.0, (y + bh) / source_height))

        regions.append(
            SubjectRegion(
                subject_id=tid,
                label="tracked_product",
                frame_index=best_sample_pos,
                x1=round(x1, 5),
                y1=round(y1, 5),
                x2=round(x2, 5),
                y2=round(y2, 5),
                confidence=round(conf, 4),
                importance=2.2,
                protected=True,
            )
        )
        accepted += 1

    return ManifestIngestionSummary(
        regions=regions,
        total_observations=total,
        accepted_tracked=accepted,
        rejected_identity_risk=id_risk,
        occluded_count=occluded,
    )
