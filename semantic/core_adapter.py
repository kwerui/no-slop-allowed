"""Core-owned schema adapters. Semantic measures evidence; core decides acceptance."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any

import cv2

from core.schemas import Brief, Candidate, Plan, Preservation, SemanticReport, ToolCall
from .models import SemanticLayer
from .multimodal import analyze_video
from .protection import preservation_metrics


class MeasurementUnavailable(RuntimeError):
    """Raised when the core schema cannot represent an honest semantic measurement."""


CREATIVE_CATEGORIES = {
    "product_identity", "brand_consistency", "visual_continuity", "narrative_coherence", "originality",
    "commercial_authenticity", "commercial_appeal", "creative_appeal", "generic_ai_cliche", "generic_stock_imagery",
    "excessive_visual_effects", "repetition", "repetitive_composition", "unnecessary_visual_complexity",
    "unnecessary_spectacle",
}
CREATIVE_SEVERITIES = {"info", "warn", "fail"}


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


def _multimodal_evidence(candidate: Candidate, analysis: Any) -> tuple[float, str, list[dict[str, Any]]]:
    """Accept only analyser output tied to the exact local candidate bytes and sampled frames."""
    if not isinstance(analysis, Mapping):
        raise MeasurementUnavailable("brief coverage unavailable: no multimodal frame analysis was supplied")
    path = Path(candidate.asset_uri)
    if not path.is_file():
        raise MeasurementUnavailable("brief coverage unavailable: candidate is not a local video")
    observations = analysis.get("frame_observations")
    evidence = analysis.get("evidence")
    coverage = analysis.get("coverage")
    from core.fileops import sha256_file
    if (analysis.get("source_sha256") != sha256_file(path)
            or not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)) or not observations
            or not isinstance(evidence, str) or not evidence.strip()
            or type(coverage) not in (int, float) or not 0 <= coverage <= 1):
        raise MeasurementUnavailable("brief coverage unavailable: multimodal evidence is not frame-bound to this candidate")
    samples = analysis.get("creative_sampled_frames")
    if not isinstance(samples, list):
        raise MeasurementUnavailable("brief coverage unavailable: sampled frame manifest missing")
    indexes = {item["frame_index"] for item in samples if isinstance(item, Mapping)
               and type(item.get("frame_index")) is int and item["frame_index"] >= 0}
    if any(not isinstance(item, Mapping) or type(item.get("frame_index")) is not int
           or item["frame_index"] not in indexes for item in observations):
        raise MeasurementUnavailable("brief coverage unavailable: observation does not identify a sampled frame")
    cleaned = [dict(item) for item in observations]
    return float(coverage), evidence, cleaned


def _matching_layer(element: str, layers: Sequence[SemanticLayer]) -> SemanticLayer | None:
    wanted = element.casefold().strip()
    for layer in layers:
        if layer.locked and (layer.name.casefold().strip() == wanted or layer.tracking_id.casefold().strip() == wanted):
            return layer
    return None


def _essential_visual_evidence(analysis, brief):
    from core.requirements import essential_visual_requirements
    rows = analysis.get("essential_visual_checks")
    if not isinstance(rows, list):
        return {}
    known = essential_visual_requirements(brief)
    samples = {row["frame_index"] for row in analysis["creative_sampled_frames"]
               if isinstance(row, Mapping) and type(row.get("frame_index")) is int}
    out, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in known:
            continue
        key = row["id"]
        if key in seen:
            out.pop(key, None)
            continue
        seen.add(key)
        indices, evidence = row.get("frame_indices"), row.get("evidence")
        if (type(row.get("holds")) is bool and isinstance(evidence, str) and evidence.strip()
                and isinstance(indices, list) and indices and all(type(i) is int and i in samples for i in indices)):
            out[key] = {"holds": row["holds"], "evidence": evidence, "frame_indices": indices}
    return out


# Same bound as semantic.apply's post-encode gate. Heuristic, not calibrated per codec/bitrate: a change within
# it is reported as "kept within codec tolerance", never as exact.
CODEC_TOLERANCE = 12


def _preservation_evidence(
    *, candidate: Candidate, parent: Candidate | None, plan: Plan, layers: Sequence[SemanticLayer],
) -> tuple[list[Preservation], list[dict[str, str]], list[ToolCall]]:
    from core.requirements import must_keep_kind
    targets = [item for item in plan.must_keep if must_keep_kind(item, plan) != "text"]
    if not targets:
        return [], [], []  # exact copy is checked by OCR, without decoding two full cuts into memory
    if not parent or parent.asset_uri.startswith(("http://", "https://")) or candidate.asset_uri.startswith(("http://", "https://")):
        return [], [{"element": item, "reason": "no local reference video was supplied"} for item in targets], []
    reference, current = Path(parent.asset_uri), Path(candidate.asset_uri)
    if not reference.is_file() or not current.is_file():
        return [], [{"element": item, "reason": "reference or candidate video is unavailable locally"} for item in targets], []
    old = _read_frames(reference)
    new = _read_frames(current)
    if old is None or new is None or len(old) != len(new):
        return [], [{"element": item, "reason": "reference and candidate frames cannot be compared"} for item in targets], []
    preserved: list[Preservation] = []
    unavailable: list[dict[str, str]] = []
    calls: list[ToolCall] = []
    for element in targets:
        layer = _matching_layer(element, layers)
        if layer is None:
            unavailable.append({"element": element, "reason": "no locked mask matched requested element"})
            continue
        if layer.masks.frame_count != len(old):
            unavailable.append({"element": element, "reason": "locked mask track does not align to video frames"})
            continue
        metrics = preservation_metrics(old, new, [layer], tolerance=CODEC_TOLERANCE)
        if metrics.protected_pixels == 0:
            unavailable.append({"element": element, "reason": "locked mask contains no protected pixels"})
            continue
        # SEM-023: exact pixel identity and visual preservation within codec tolerance are separate scopes.
        # Re-encoding noise (every delta <= CODEC_TOLERANCE) is not identity drift; real change beyond it is.
        exact = metrics.changed_protected_pixels == 0
        over = metrics.over_tolerance_pixels or 0
        score = round(1 - over / metrics.protected_pixels, 6)
        status = "kept" if over == 0 else ("lost" if score == 0 else "drifted")
        scope = "exact_pixels" if exact else "codec_tolerance"
        evidence = (f"pixel comparison on {metrics.protected_pixels} masked pixels; {metrics.changed_protected_pixels} "
                    f"changed at all (max channel delta {metrics.max_channel_delta}); {over} beyond the codec "
                    f"tolerance {CODEC_TOLERANCE}; preservation scope: {scope}")
        preserved.append(Preservation(element=element, score=score, status=status, evidence=evidence,
                                      scope=scope, exact_pixels_kept=exact))
        calls.append(ToolCall(tool="semantic.preservation_pixels", arguments={"element": element, "tracking_id": layer.tracking_id},
                              result={"status": status, "score": score, **metrics.as_dict()}))
    return preserved, unavailable, calls


def _read_frames(path: Path) -> list[Any] | None:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return None
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames or None


def _creative_findings(analysis: Mapping[str, Any], plan: Plan) -> list[dict[str, Any]]:
    """Keep only creative evidence bound to an exact planned shot and sampled timestamp."""
    raw_findings = analysis.get("creative_findings")
    raw_samples = analysis.get("creative_sampled_frames")
    if not isinstance(raw_findings, Sequence) or isinstance(raw_findings, (str, bytes)):
        return []
    if not isinstance(raw_samples, Sequence) or isinstance(raw_samples, (str, bytes)):
        return []
    planned_shots = {shot.shot_id for shot in plan.shots}
    samples = [dict(item) for item in raw_samples if isinstance(item, Mapping)]
    findings: list[dict[str, Any]] = []
    for raw in raw_findings:
        if not isinstance(raw, Mapping):
            continue
        shot_id = raw.get("shot_id")
        timestamp = raw.get("timestamp_seconds")
        category = raw.get("category")
        severity = raw.get("severity")
        confidence = raw.get("confidence")
        evidence = raw.get("evidence")
        correction = raw.get("suggested_correction")
        protected = raw.get("must_remain_unchanged")
        if (not isinstance(shot_id, str) or shot_id not in planned_shots
                or not isinstance(timestamp, (int, float)) or not isinstance(category, str)
                or category not in CREATIVE_CATEGORIES or severity not in CREATIVE_SEVERITIES
                or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1
                or not isinstance(evidence, str) or not evidence.strip()
                or not isinstance(correction, str) or not correction.strip()
                or not isinstance(protected, Sequence) or isinstance(protected, (str, bytes))
                or not protected
                or not all(isinstance(item, str) and item.strip() for item in protected)):
            continue
        is_sampled = any(
            sample.get("shot_id") == shot_id
            and isinstance(sample.get("timestamp_seconds"), (int, float))
            and abs(float(sample["timestamp_seconds"]) - float(timestamp)) <= 0.051
            for sample in samples
        )
        if not is_sampled:
            continue
        findings.append({
            "shot_id": shot_id,
            "timestamp_seconds": float(timestamp),
            "category": category,
            "severity": severity,
            "confidence": float(confidence),
            "evidence": evidence.strip(),
            "suggested_correction": correction.strip(),
            "must_remain_unchanged": [item.strip() for item in protected],
        })
    return findings


def measure(
    *, candidate: Candidate, plan: Plan, brief: Brief, workdir: Path, parent: Candidate | None = None, **kw: Any,
) -> SemanticReport:
    """Produce measured evidence only; unavailable values are never converted into scores."""
    probe, tool = _asset_probe(candidate.asset_uri)
    analysis = kw.get("multimodal_analysis")
    vlm_call = None
    if analysis is None:
        client = kw.get("multimodal_client")
        if client is None:
            # only through the run's ProviderGateway: authorization, spending limit, deadline, trace
            from core.providers import gateway_fal_client
            client = gateway_fal_client(operation="semantic.vlm", endpoint_class="vlm", timeout_s=120)
            if client is None:
                raise MeasurementUnavailable("brief coverage unavailable: no multimodal frame analysis was supplied "
                                             "and no provider gateway is available")
        try:
            analysis, vlm_call = analyze_video(candidate=candidate, plan=plan, brief=brief, client=client)
        except Exception as error:
            raise MeasurementUnavailable(f"brief coverage unavailable: VLM evaluation failed: {error}") from error
    coverage, coverage_evidence, observations = _multimodal_evidence(candidate, analysis)
    supplied_layers = kw.get("layers") or candidate.params.get("semantic_layers") or []
    layers = [layer for layer in supplied_layers if isinstance(layer, SemanticLayer)]
    preservation, unavailable, preservation_calls = _preservation_evidence(
        candidate=candidate, parent=parent, plan=plan, layers=layers,
    )
    notes = coverage_evidence
    creative_findings = _creative_findings(analysis, plan)
    creative_call = []
    if creative_findings:
        creative_call = [ToolCall(
            tool="semantic.creative_quality",
            arguments={"sampled_frames": len(analysis.get("creative_sampled_frames", [])), "findings_schema": "v1"},
            result={"findings": len(creative_findings), "target_shot_ids": sorted({item["shot_id"] for item in creative_findings})},
        )]
    report = SemanticReport(
        candidate_id=candidate.candidate_id,
        reference_id=parent.candidate_id if parent else brief.brief_id,
        brief_coverage=coverage,
        preservation=preservation,
        engagement=float(analysis["engagement"]) if isinstance(analysis.get("engagement"), (int, float)) and 0 <= analysis["engagement"] <= 1 else None,
        notes=notes,
        tool_calls=[tool, *( [vlm_call] if vlm_call else [] ), ToolCall(tool="semantic.multimodal_analysis", arguments={"observed_frames": len(observations)},
                                   result={"brief_coverage": coverage, "evidence": coverage_evidence}), *creative_call, *preservation_calls],
        producer="semantic",
        essential_visual_sha256=analysis["source_sha256"],
        essential_visual_evidence=_essential_visual_evidence(analysis, brief),
    ).model_copy(update={"unavailable_preservation": unavailable})
    if "creative_findings" in analysis:
        report = report.model_copy(update={
            "creative_findings": creative_findings,
            "creative_quality_calibration": "unverified_until_calibrated_on_real_generated_footage",
        })
    return report
