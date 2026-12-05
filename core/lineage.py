"""One immutable child-candidate factory (SEM-003, VIS-001, VIS-006, CORE-031).

Every correction (semantic composite, vision reframe/grade, overlay or audio edit, creative regeneration)
creates its child with `derive_child`. It

  * never mutates the parent: nested params/assets are deep-copied, so changing the child's data cannot
    reach the parent's (frozen pydantic models still hold mutable dicts/lists);
  * keeps the parent's lineage: assets that the operation did not change, attempt ids, fal request ids,
    declared degradations and cumulative cost;
  * hashes the new output bytes (streaming) and refuses an output that aliases the parent's file;
  * records the exact operation, scope, changed assets and *invalidated evidence*: evidence keyed to the
    parent's hash is never reused for the child (reports bind to subject_sha256), and spatial evidence
    (masks, boxes) is marked stale whenever the operation changed geometry;
  * strips parameters that described the parent's measurement (stale params), keeping production intent.

`canonical_hash(model)` is a stable content hash of any pydantic model (sorted JSON).
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from pydantic import BaseModel

from .fileops import assert_not_alias, sha256_file
from .schemas import Candidate, MediaAsset, ToolCall

# Operations that change pixel geometry: masks/boxes in the parent's coordinate space become stale.
GEOMETRIC_OPS = frozenset({"reframe", "crop", "stabilize", "rotate", "scale", "regenerate_keyframe",
                           "regenerate_motion", "regenerate_shot", "full_cut"})
# Parent params that describe measurements of the parent's bytes, never valid for the child.
# Spatial artefacts measured in the parent's pixel grid (masks, boxes, tracks): invalid after a geometric op.
SPATIAL_PARAMS = frozenset({"semantic_layers", "semantic_layers_uri", "semantic_repair", "semantic_repair_artifacts",
                            "subject_regions", "tracking_manifest", "vision_subject_regions"})
MEASUREMENT_PARAMS = frozenset({"evaluation", "visual_report", "semantic_report", "clip_reports",
                                "preservation_pre", "preservation_post", "media_verification", "qc",
                                "technical_qc", "text_reads", "ocr", "progression"})


def canonical_hash(obj: Any) -> str:
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def derive_child(parent: Candidate, *, asset_uri: str | Path, operation: str, producer: str,
                 scope: dict[str, Any] | None = None, model: str | None = None, prompt: str | None = None,
                 params: dict[str, Any] | None = None, replaced_assets: Iterable[MediaAsset] = (),
                 removed_asset_ids: Iterable[str] = (), tool_calls: Iterable[ToolCall] = (),
                 attempt_ids: Iterable[str] = (), fal_request_ids: Iterable[str] = (), cost_usd: float = 0.0,
                 duration_s: float | None = None, latency_ms: int | None = None,
                 geometric: bool | None = None, degraded: Iterable[str] = ()) -> Candidate:
    """Create the child of `parent` produced by `operation` (see module doc)."""
    out = Path(str(asset_uri))
    parent_path = Path(parent.asset_uri)
    if not str(parent.asset_uri).startswith(("http://", "https://")):
        assert_not_alias(out, parent_path)
    child_sha = sha256_file(out) if out.is_file() else None
    parent_sha = parent.sha256
    if parent_sha is None and not str(parent.asset_uri).startswith(("http://", "https://")) and parent_path.is_file():
        parent_sha = sha256_file(parent_path)          # hash the parent bytes when it was never recorded
        parent = parent.model_copy(update={"sha256": parent_sha})
    if child_sha is not None and parent_sha and child_sha == parent_sha:
        no_op = True
    else:
        no_op = False
    geometric = operation in GEOMETRIC_OPS if geometric is None else geometric

    replaced = list(replaced_assets)
    replaced_ids = {a.parent_asset_id for a in replaced if a.parent_asset_id} | set(removed_asset_ids)
    kept = [a.model_copy(deep=True) for a in parent.assets if a.asset_id not in replaced_ids]

    inherited = {k: copy.deepcopy(v) for k, v in parent.params.items()
                 if k not in MEASUREMENT_PARAMS and k != "derivation" and not (geometric and k in SPATIAL_PARAMS)}
    dropped_spatial = sorted(k for k in parent.params if geometric and k in SPATIAL_PARAMS)   # VIS-006
    history = list(copy.deepcopy(parent.params.get("derivation", {}).get("history", [])))
    history.append({"candidate_id": parent.candidate_id, "sha256": parent.sha256, "producer": parent.producer,
                    "operation": parent.params.get("derivation", {}).get("operation", "initial")})
    derivation = {
        "operation": operation,
        "scope": copy.deepcopy(scope or {}),
        "parent_candidate_id": parent.candidate_id,
        "parent_sha256": parent.sha256,
        "changed_asset_ids": [a.asset_id for a in replaced],
        "removed_asset_ids": sorted(set(removed_asset_ids)),
        "invalidated_evidence": ["all reports bound to parent_sha256"] + (
            ["spatial masks/boxes (geometry changed)"] if geometric else []),
        "spatial_evidence_stale": geometric,
        "invalidated_params": dropped_spatial,
        "no_op": no_op,
        "history": history,
    }
    return Candidate(
        brief_id=parent.brief_id, plan_id=parent.plan_id, parent_id=parent.candidate_id, round=parent.round + 1,
        kind=parent.kind, asset_uri=str(out), duration_s=duration_s if duration_s is not None else parent.duration_s,
        model=model or parent.model, prompt=prompt if prompt is not None else parent.prompt, seed=parent.seed,
        params={**inherited, **copy.deepcopy(params or {}), "derivation": derivation},
        fal_request_ids=[*parent.fal_request_ids, *fal_request_ids],
        cost_usd=float(parent.cost_usd) + float(cost_usd), latency_ms=latency_ms,
        tool_calls=[*tool_calls], producer=producer,
        assets=[*kept, *[a.model_copy(deep=True) for a in replaced]],
        degraded=[*parent.degraded, *degraded],
        attempt_ids=[*parent.attempt_ids, *attempt_ids], sha256=child_sha)


def spatial_evidence_valid(candidate: Candidate, evidence_sha256: str | None) -> bool:
    """Masks/boxes may be used only on the exact bytes they were measured on."""
    return bool(evidence_sha256) and evidence_sha256 == candidate.sha256
