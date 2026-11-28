"""Core-facing safe semantic repair orchestration.

The core repair slot deliberately accepts only local, serialised assets by default.  A caller may
explicitly inject a segmenter and opt in to remote acquisition, but this module never creates a
paid client or silently generates a replacement background.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.schemas import Candidate, ToolCall

from .apply import apply
from .models import MaskSequence, SemanticLayer
from .tracking import tracking_manifest


def _local_file(value: Any, label: str) -> Path:
    if not isinstance(value, str) or value.startswith(("http://", "https://")):
        raise ValueError(f"semantic.repair requires a local {label} path")
    path = Path(value)
    if not path.is_file():
        raise ValueError(f"semantic.repair {label} is unavailable: {path}")
    return path.resolve()


def _safe_name(value: str, index: int) -> str:
    return f"{index:02d}-{re.sub(r'[^A-Za-z0-9_.-]+', '-', value).strip('-') or 'layer'}"


def serialize_layers(layers: Sequence[SemanticLayer], destination: Path, *, fps: float | None = None) -> str:
    """Persist locked-mask data as frontend-consumable JSON plus one NPY per layer."""
    if not layers:
        raise ValueError("at least one semantic layer is required")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    for index, layer in enumerate(layers):
        masks_path = destination / f"{_safe_name(layer.tracking_id, index)}.masks.npy"
        np.save(masks_path, np.stack([layer.masks.frame(frame) for frame in range(layer.masks.frame_count)]))
        entries.append({
            "tracking_id": layer.tracking_id,
            "name": layer.name,
            "locked": layer.locked,
            "frame_count": layer.masks.frame_count,
            "masks_uri": str(masks_path.resolve()),
            "metadata": dict(layer.metadata),
        })
    manifest = destination / "layers.json"
    manifest.write_text(json.dumps({"schema": "semantic.layers/v1", "fps": fps, "layers": entries}, indent=2) + "\n")
    return str(manifest.resolve())


def load_layers(manifest_uri: str | Path) -> list[SemanticLayer]:
    """Load a checked JSON/NPY mask manifest; never deserialize executable object data."""
    manifest = _local_file(str(manifest_uri), "layers manifest")
    try:
        payload = json.loads(manifest.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"semantic.repair could not read layers manifest: {manifest}") from error
    if not isinstance(payload, Mapping):
        raise ValueError("semantic.repair layers manifest is invalid")
    raw_layers = payload.get("layers")
    if payload.get("schema") != "semantic.layers/v1" or not isinstance(raw_layers, list) or not raw_layers:
        raise ValueError("semantic.repair layers manifest is invalid")
    layers: list[SemanticLayer] = []
    for item in raw_layers:
        if not isinstance(item, Mapping):
            raise ValueError("semantic.repair layers manifest has an invalid layer")
        masks_uri = item.get("masks_uri")
        masks_path = Path(masks_uri) if isinstance(masks_uri, str) else None
        if masks_path is None or not masks_path.is_file():
            raise ValueError("semantic.repair mask asset is unavailable")
        masks = np.load(masks_path, allow_pickle=False)
        if masks.ndim != 3 or masks.shape[0] == 0:
            raise ValueError("semantic.repair mask asset has invalid dimensions")
        tracking_id, name = item.get("tracking_id"), item.get("name")
        if not isinstance(tracking_id, str) or not tracking_id or not isinstance(name, str) or not name:
            raise ValueError("semantic.repair layer is missing identity metadata")
        metadata = item.get("metadata", {})
        if not isinstance(metadata, Mapping):
            raise ValueError("semantic.repair layer metadata is invalid")
        layers.append(SemanticLayer(
            tracking_id, name, MaskSequence(tracking_id, [frame.astype(bool) for frame in masks]),
            locked=bool(item.get("locked")), metadata={str(key): str(value) for key, value in metadata.items()},
        ))
    return layers


def _repair_config(candidate: Candidate, report: Any) -> Mapping[str, Any]:
    config = candidate.params.get("semantic_repair", {})
    if not isinstance(config, Mapping):
        raise ValueError("candidate semantic_repair configuration is invalid")
    report_extra = getattr(report, "model_extra", {}) or {}
    return {**(dict(report_extra) if isinstance(report_extra, Mapping) else {}), **dict(config)}


def _video_geometry(path: Path) -> tuple[int, int, float]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"semantic.repair cannot decode source video: {path}")
    width, height, fps = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), capture.get(cv2.CAP_PROP_FPS)
    capture.release()
    if width <= 0 or height <= 0 or fps <= 0:
        raise ValueError("semantic.repair source video has invalid geometry")
    return width, height, fps


def _resolve_layers(*, candidate: Candidate, action: Any, config: Mapping[str, Any], kw: Mapping[str, Any]) -> list[SemanticLayer]:
    supplied = kw.get("layers") or config.get("layers") or candidate.params.get("semantic_layers")
    if isinstance(supplied, Sequence) and not isinstance(supplied, (str, bytes)) and all(isinstance(layer, SemanticLayer) for layer in supplied):
        return list(supplied)
    manifest = kw.get("layers_uri") or config.get("layers_uri") or candidate.params.get("semantic_layers_uri")
    if manifest:
        return load_layers(manifest)
    segmenter = kw.get("segmenter")
    if segmenter is None or not kw.get("allow_remote_segmentation"):
        raise ValueError("semantic.repair has no valid locked masks; provide semantic_repair.layers_uri")
    source = _local_file(candidate.asset_uri, "source video")
    width, height, _ = _video_geometry(source)
    targets = list(getattr(action, "targets", []) or [])
    if not targets:
        raise ValueError("semantic.repair cannot acquire masks without action targets")
    return list(segmenter.segment_many(source, [(target, target) for target in targets], height=height, width=width))


def _validate_layers(layers: Sequence[SemanticLayer], targets: Sequence[str], fps: float) -> None:
    if not layers or any(not layer.locked for layer in layers):
        raise ValueError("semantic.repair requires locked semantic layers")
    if any(not any(layer.masks.frame(index).any() for index in range(layer.masks.frame_count)) for layer in layers):
        raise ValueError("semantic.repair requires protected pixels in every repair layer")
    unresolved = [target for target in targets if not any(target in {layer.tracking_id, layer.name} for layer in layers)]
    if unresolved:
        raise ValueError(f"semantic.repair has no locked layer for targets: {', '.join(unresolved)}")
    for layer in layers:
        if any(item.state == "identity-risk" for item in tracking_manifest(layer, fps)):
            raise ValueError(f"semantic.repair rejects identity-risk mask track: {layer.tracking_id}")


def repair(
    *, candidate: Candidate, report: Any, action: Any, plan: Any, brief: Any, workdir: Path,
    parent: Candidate | None = None, **kw: Any,
) -> Candidate:
    """Core semantic-repair contract: resolve local assets, validate masks, and make a child edit."""
    source = _local_file(candidate.asset_uri, "source video")
    config = _repair_config(candidate, report)
    background_uri = kw.get("background_asset_uri") or config.get("background_asset_uri") or candidate.params.get("background_asset_uri")
    background = _local_file(background_uri, "background asset")
    width, height, fps = _video_geometry(source)
    layers = _resolve_layers(candidate=candidate, action=action, config=config, kw=kw)
    _validate_layers(layers, list(getattr(action, "targets", []) or []), fps)
    if any(layer.masks.frame(0).shape != (height, width) for layer in layers):
        raise ValueError("semantic.repair mask dimensions do not match source video")

    artifact_dir = Path(workdir) / "semantic" / f"{candidate.candidate_id}-repair-artifacts"
    layers_uri = serialize_layers(layers, artifact_dir, fps=fps)
    manifest = json.loads(Path(layers_uri).read_text())
    observations = [asdict(item) for layer in layers for item in tracking_manifest(layer, fps)]
    tracking_uri = artifact_dir / "tracking.json"
    tracking_uri.write_text(json.dumps({"schema": "semantic.tracking/v1", "source_video_uri": str(source), "observations": observations}, indent=2) + "\n")
    repaired = apply(candidate=candidate, workdir=workdir, layers=layers, background_asset_uri=str(background),
                     report=report, action=action, plan=plan, parent=parent)
    artifacts = {
        "layers_uri": layers_uri,
        "tracking_manifest_uri": str(tracking_uri.resolve()),
        "mask_uris": [entry["masks_uri"] for entry in manifest["layers"]],
        "background_asset_uri": str(background),
    }
    return repaired.model_copy(update={
        "params": {**repaired.params, "semantic_layers_uri": layers_uri, "semantic_repair_artifacts": artifacts},
        "tool_calls": [*repaired.tool_calls, ToolCall(
            tool="semantic.repair",
            arguments={"source_video_uri": str(source), "background_asset_uri": str(background),
                       "targets": list(getattr(action, "targets", []) or []), "layers_uri": layers_uri},
            result={"asset_uri": repaired.asset_uri, "artifacts": artifacts, "source_unchanged": True},
        )],
    })
