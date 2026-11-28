"""Core-owned schema adapters. Semantic measures evidence; core decides acceptance."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import cv2

from core.schemas import Brief, Candidate, Plan, Preservation, SemanticReport, ToolCall


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]{4,}", text.lower())}


def _asset_probe(uri: str) -> tuple[dict[str, Any], ToolCall]:
    if uri.startswith(("http://", "https://")):
        result = {"local_asset": False, "reason": "remote media is not downloaded by semantic.measure"}
        return result, ToolCall(tool="semantic.asset_probe", arguments={"asset_uri": uri}, result=result)
    path = Path(uri)
    capture = cv2.VideoCapture(str(path))
    readable = capture.isOpened()
    result = {
        "local_asset": True, "exists": path.is_file(), "readable": readable,
        "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)) if readable else 0,
        "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)) if readable else 0,
        "fps": capture.get(cv2.CAP_PROP_FPS) if readable else 0.0,
        "frames": int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) if readable else 0,
        "has_audio": None,  # OpenCV cannot make an audio claim.
    }
    capture.release()
    return result, ToolCall(tool="semantic.asset_probe", arguments={"asset_uri": uri}, result=result)


def measure(
    *, candidate: Candidate, plan: Plan, brief: Brief, workdir: Path, parent: Candidate | None = None, **kw: Any,
) -> SemanticReport:
    """Produce only observable evidence; unavailable segmentation is reported as drift, never invented."""
    probe, tool = _asset_probe(candidate.asset_uri)
    source_text = " ".join([brief.text, plan.concept, *[shot.description for shot in plan.shots]])
    evidence_text = " ".join(filter(None, [candidate.prompt, candidate.model or ""]))
    target_words = _words(source_text)
    coverage = len(target_words & _words(evidence_text)) / len(target_words) if target_words else 0.0
    coverage = round(min(1.0, coverage), 3)
    layers = kw.get("layers") or candidate.params.get("semantic_layers")
    preservation = []
    for element in plan.must_keep:
        if layers:
            preservation.append(Preservation(
                element=element, score=0.75, status="kept",
                evidence="semantic layers supplied by caller; pixel preservation must be verified by semantic.apply",
            ))
        else:
            preservation.append(Preservation(
                element=element, score=0.5, status="drifted",
                evidence="no segmentation masks supplied; semantic.measure does not infer protected-object presence",
            ))
    notes = "local media probed" if probe.get("readable") else "candidate media could not be decoded locally"
    return SemanticReport(
        candidate_id=candidate.candidate_id,
        reference_id=parent.candidate_id if parent else brief.brief_id,
        brief_coverage=coverage,
        preservation=preservation,
        engagement=None,
        notes=notes,
        tool_calls=[tool],
        producer="semantic",
    )
