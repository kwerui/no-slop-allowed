"""Bridge for Kristina's ``semantic.tracking`` outputs (``tracking_manifest`` & ``vision_subject_regions``).

Contracts from ``semantic/INTERFACE.md`` & ``semantic/tracking.py``:
1. ``tracking_manifest(...)`` emits ``(tracking_id, frame_index, timestamp_seconds, bbox_xywh,
   model_score, tracking_confidence, state)`` where ``state`` is ``"tracked"``,
   ``"occluded"``, or ``"identity-risk"``.
2. ``vision_subject_regions(...)`` (added in ``f18bd4a``) emits normalized ``x1, y1, x2, y2``
   records with **source video** ``frame_index`` and ``confidence = score * iou_overlap``
   (low confidence ``< 0.05`` indicates ``identity-risk`` jumps).

``vision/`` maps source ``frame_index`` onto its sampled frame positions ``0..T-1`` and drops
``identity-risk`` / ``occluded`` observations before any camera-dependent framing or homography math.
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


def _map_source_frame_to_sample_pos(
    src_frame: int | None,
    sampled_frame_indices: list[int],
) -> int | None:
    if src_frame is None:
        return None
    if not sampled_frame_indices:
        return None
    best_pos = min(
        range(len(sampled_frame_indices)),
        key=lambda pos: abs(sampled_frame_indices[pos] - src_frame),
    )
    stride = (
        max(1, abs(sampled_frame_indices[1] - sampled_frame_indices[0]))
        if len(sampled_frame_indices) >= 2
        else 1
    )
    if abs(sampled_frame_indices[best_pos] - src_frame) > max(2, stride):
        return None
    return best_pos


def ingest_tracking_manifest(
    observations: Iterable[Any] | None,
    source_width: int,
    source_height: int,
    sampled_frame_indices: list[int],
) -> ManifestIngestionSummary:
    """Convert ``TrackingObservation`` or ``vision_subject_regions`` items into sampled ``SubjectRegion``s."""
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

        # Branch A: already-normalized SubjectRegion dict/object (from Kristina's vision_subject_regions)
        if _get_field(obs, "x1") is not None and _get_field(obs, "x2") is not None:
            try:                                       # VIS-005: missing/invalid confidence is not 0.9
                raw = _get_field(obs, "confidence", None)
                conf = float(raw) if raw is not None and not isinstance(raw, bool) else None
            except (TypeError, ValueError):
                conf = None
            if conf is None or conf != conf or not 0.0 <= conf <= 1.0:
                id_risk += 1
                continue
            if conf < 0.05:
                id_risk += 1
                continue
            raw_f = _get_field(obs, "frame_index", None)
            mapped_f = _map_source_frame_to_sample_pos(int(raw_f), sampled_frame_indices) if raw_f is not None else None
            if raw_f is not None and mapped_f is None:
                continue
            x1 = max(0.0, min(1.0, float(_get_field(obs, "x1", 0.0))))
            y1 = max(0.0, min(1.0, float(_get_field(obs, "y1", 0.0))))
            x2 = max(x1, min(1.0, float(_get_field(obs, "x2", 1.0))))
            y2 = max(y1, min(1.0, float(_get_field(obs, "y2", 1.0))))
            if x2 <= x1 or y2 <= y1:
                continue                                   # empty box: no evidence (VIS-018)
            regions.append(
                SubjectRegion(
                    subject_id=str(_get_field(obs, "subject_id", "semantic-obj")),
                    label=str(_get_field(obs, "label", "tracked_product")),
                    frame_index=mapped_f,
                    x1=round(x1, 5),
                    y1=round(y1, 5),
                    x2=round(x2, 5),
                    y2=round(y2, 5),
                    confidence=round(min(1.0, conf), 4),
                    importance=max(1.5, float(_get_field(obs, "importance", 2.0))),
                    protected=bool(_get_field(obs, "protected", True)),
                )
            )
            accepted += 1
            continue

        # Branch B: pixel bbox_xywh TrackingObservation (from Kristina's tracking_manifest)
        bbox = _get_field(obs, "bbox_xywh")
        if not bbox or len(bbox) != 4:
            occluded += 1
            continue

        x, y, bw, bh = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        if bw <= 0 or bh <= 0:
            occluded += 1
            continue

        src_frame = int(_get_field(obs, "frame_index", 0))
        best_sample_pos = _map_source_frame_to_sample_pos(src_frame, sampled_frame_indices)
        if best_sample_pos is None:
            continue

        raw_conf = _get_field(obs, "tracking_confidence", None)
        try:
            conf = float(raw_conf) if raw_conf is not None else None      # 0 stays 0 (VIS-005)
        except (TypeError, ValueError):
            conf = None
        if conf is None or conf != conf or not 0.0 <= conf <= 1.0:
            id_risk += 1                                                 # unknown/invalid: not evidence
            continue
        if conf < 0.05:
            id_risk += 1
            continue
        conf = max(0.0, min(1.0, conf))
        tid = str(_get_field(obs, "tracking_id", "semantic-obj"))

        x1 = max(0.0, min(1.0, x / source_width))
        y1 = max(0.0, min(1.0, y / source_height))
        x2 = max(x1, min(1.0, (x + bw) / source_width))
        y2 = max(y1, min(1.0, (y + bh) / source_height))

        if x2 <= x1 or y2 <= y1:
            continue                                       # empty box: no evidence (VIS-018)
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
