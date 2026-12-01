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
from core.fileops import sha256_file

from .models import MaskBinding, MaskSequence, SemanticLayer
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


def bind_to_source(layers: Sequence[SemanticLayer], source: Path) -> list[SemanticLayer]:
    """Attach the exact source binding (sha256, size, fps, frame count) to masks measured on `source`."""
    width, height, fps = _video_geometry(source)
    frames = _frame_count(source)
    digest = sha256_file(source)
    out = []
    for layer in layers:
        b = MaskBinding(source_sha256=digest, width=width, height=height, fps=fps, frame_count=frames)
        out.append(SemanticLayer(layer.tracking_id, layer.name, layer.masks.bound(b), layer.locked,
                                 dict(layer.metadata)))
    return out


def serialize_layers(layers: Sequence[SemanticLayer], destination: Path, *, fps: float | None = None,
                     source: Path | str | None = None) -> str:
    """Persist locked-mask data as frontend-consumable JSON plus one NPY per layer.

    SEM-005: with `source`, every layer is bound to that exact video (sha256, size, fps, frame count) and the
    manifest records the binding plus a mask_sha256, so the masks cannot be applied to other bytes."""
    if not layers:
        raise ValueError("at least one semantic layer is required")
    if source is not None:
        layers = bind_to_source(layers, Path(source))
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    for index, layer in enumerate(layers):
        masks_path = destination / f"{_safe_name(layer.tracking_id, index)}.masks.npy"
        np.save(masks_path, np.stack([layer.masks.frame(frame) for frame in range(layer.masks.frame_count)]))
        b = layer.masks.binding
        entries.append({
            "tracking_id": layer.tracking_id,
            "name": layer.name,
            "locked": layer.locked,
            "frame_count": layer.masks.frame_count,
            "masks_uri": str(masks_path.resolve()),
            "mask_sha256": layer.masks.mask_sha256(),
            "binding": None if b is None else {
                "source_sha256": b.source_sha256, "width": b.width, "height": b.height, "fps": b.fps,
                "frame_count": b.frame_count, "coordinate_space": b.coordinate_space},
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
        raw_binding = item.get("binding")
        binding = None
        if raw_binding is not None:
            if not isinstance(raw_binding, Mapping):
                raise ValueError("semantic.repair mask binding is invalid")
            try:
                binding = MaskBinding(source_sha256=str(raw_binding["source_sha256"]),
                                      width=int(raw_binding["width"]), height=int(raw_binding["height"]),
                                      fps=float(raw_binding["fps"]), frame_count=int(raw_binding["frame_count"]),
                                      coordinate_space=str(raw_binding.get("coordinate_space", "pixel")))
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError("semantic.repair mask binding is invalid") from error
        sequence = MaskSequence(tracking_id, [frame.astype(bool) for frame in masks], binding)
        if item.get("mask_sha256") is not None and item["mask_sha256"] != sequence.mask_sha256():
            raise ValueError(f"semantic.repair mask asset for {tracking_id} was modified (mask_sha256 mismatch)")
        layers.append(SemanticLayer(
            tracking_id, name, sequence,
            locked=bool(item.get("locked")), metadata={str(key): str(value) for key, value in metadata.items()},
        ))
    return layers


def _repair_config(candidate: Candidate, report: Any) -> Mapping[str, Any]:
    config = candidate.params.get("semantic_repair", {})
    if not isinstance(config, Mapping):
        raise ValueError("candidate semantic_repair configuration is invalid")
    report_extra = getattr(report, "model_extra", {}) or {}
    return {**(dict(report_extra) if isinstance(report_extra, Mapping) else {}), **dict(config)}


def _frame_count(path: Path) -> int:
    capture = cv2.VideoCapture(str(path))
    n = 0
    while capture.isOpened():
        ok, _ = capture.read()
        if not ok:
            break
        n += 1
    capture.release()
    return n


def _video_geometry(path: Path) -> tuple[int, int, float]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"semantic.repair cannot decode source video: {path}")
    width, height, fps = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), capture.get(cv2.CAP_PROP_FPS)
    capture.release()
    if width <= 0 or height <= 0 or fps <= 0:
        raise ValueError("semantic.repair source video has invalid geometry")
    return width, height, fps


BACKGROUND_TARGETS = {"background", "bg", "backdrop", "environment", "scene"}


def _protected_objects(plan: Any, config: Mapping[str, Any]) -> list[str]:
    """SEM-004: what is locked comes from the plan's visual must_keep (or an explicit config list), never from
    the repair's edit targets."""
    explicit = config.get("protected_objects")
    if explicit is not None:
        if not isinstance(explicit, Sequence) or isinstance(explicit, (str, bytes)):
            raise ValueError("semantic_repair.protected_objects must be a list")
        return [str(x) for x in explicit]
    items = list(getattr(plan, "must_keep", []) or [])
    try:
        from core.requirements import must_keep_kind
        return [i for i in items if must_keep_kind(i, plan) != "text"]
    except Exception:                                   # noqa: BLE001 - plan-like test doubles
        return items


def _resolve_layers(*, candidate: Candidate, protected: Sequence[str], config: Mapping[str, Any],
                    kw: Mapping[str, Any]) -> tuple[list[SemanticLayer], bool]:
    """(layers, freshly_segmented_from_source)."""
    supplied = kw.get("layers") or config.get("layers") or candidate.params.get("semantic_layers")
    if isinstance(supplied, Sequence) and not isinstance(supplied, (str, bytes)) and all(isinstance(layer, SemanticLayer) for layer in supplied):
        return list(supplied), False
    manifest = kw.get("layers_uri") or config.get("layers_uri") or candidate.params.get("semantic_layers_uri")
    if manifest:
        return load_layers(manifest), False
    segmenter = kw.get("segmenter")
    if segmenter is None or not kw.get("allow_remote_segmentation"):
        raise ValueError("semantic.repair has no valid locked masks; provide semantic_repair.layers_uri")
    source = _local_file(candidate.asset_uri, "source video")
    width, height, _ = _video_geometry(source)
    if not protected:
        raise ValueError("semantic.repair cannot acquire masks without protected objects")
    layers = segmenter.segment_many(source, [(p, p) for p in protected], height=height, width=width)
    return list(layers), True


def _validate_layers(layers: Sequence[SemanticLayer], edit_targets: Sequence[str], protected: Sequence[str],
                     fps: float, *, allow_conflict: bool = False) -> None:
    if not layers or any(not layer.locked for layer in layers):
        raise ValueError("semantic.repair requires locked semantic layers")
    if any(not any(layer.masks.frame(index).any() for index in range(layer.masks.frame_count)) for layer in layers):
        raise ValueError("semantic.repair requires protected pixels in every repair layer")
    names = lambda layer: {layer.tracking_id.casefold(), layer.name.casefold()}  # noqa: E731
    # SEM-004: an object the repair must CHANGE can never be locked as a protected object
    conflicts = [t for t in edit_targets if t.casefold() not in BACKGROUND_TARGETS
                 and any(t.casefold() in names(layer) for layer in layers)]
    if conflicts and not allow_conflict:
        raise ValueError(f"semantic.repair edit targets would be locked as protected objects: {', '.join(conflicts)}")
    unsupported = [t for t in edit_targets if t.casefold() not in BACKGROUND_TARGETS and t not in conflicts]
    if unsupported:
        raise ValueError("semantic.repair only replaces the background around protected objects; unsupported "
                         f"edit targets: {', '.join(unsupported)}")
    unresolved = [p for p in protected if not any(p.casefold() in names(layer) for layer in layers)]
    if unresolved:
        raise ValueError(f"semantic.repair has no locked layer for protected objects: {', '.join(unresolved)}")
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
    edit_targets = list(getattr(action, "targets", []) or []) or ["background"]
    protected = _protected_objects(plan, config)
    layers, fresh = _resolve_layers(candidate=candidate, protected=protected, config=config, kw=kw)
    _validate_layers(layers, edit_targets, protected, fps,
                     allow_conflict=bool(config.get("allow_protect_edit_target")))
    if any(layer.masks.frame(0).shape != (height, width) for layer in layers):
        raise ValueError("semantic.repair mask dimensions do not match source video")
    if fresh:
        layers = bind_to_source(layers, source)       # measured on these exact bytes just now
    # SEM-005: masks must be bound to the exact source video (bytes, size, fps, frame count)
    unbound = [layer.tracking_id for layer in layers if layer.masks.binding is None]
    if unbound:
        raise ValueError(f"semantic.repair masks are not bound to the source video: {', '.join(unbound)}")
    digest, frames = sha256_file(source), _frame_count(source)
    for layer in layers:
        layer.masks.binding.check(source_sha256=digest, width=width, height=height, fps=fps, frame_count=frames)

    artifact_dir = Path(workdir) / "semantic" / f"{candidate.candidate_id}-repair-artifacts"
    layers_uri = serialize_layers(layers, artifact_dir, fps=fps)
    manifest = json.loads(Path(layers_uri).read_text())
    observations = [asdict(item) for layer in layers for item in tracking_manifest(layer, fps)]
    tracking_uri = artifact_dir / "tracking.json"
    tracking_uri.write_text(json.dumps({"schema": "semantic.tracking/v1", "source_video_uri": str(source), "observations": observations}, indent=2) + "\n")
    repaired = apply(candidate=candidate, workdir=workdir, layers=layers, background_asset_uri=str(background),
                     report=report, action=action, plan=plan, parent=parent, deadline=kw.get("deadline"))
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
                       "edit_targets": edit_targets, "protected_objects": protected, "layers_uri": layers_uri},
            result={"asset_uri": repaired.asset_uri, "artifacts": artifacts, "source_unchanged": True},
        )],
    })
