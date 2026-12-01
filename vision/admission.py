"""Admission of a vision correction to exactly the operations the repair action asked for (VIS-002).

A ShotPlan computed by analysis may contain every correction the analyzer found useful (crop, stabilize,
level, grade). A repair action admits only some of them; every other transform is neutralised, so an
exposure-only edit never crops, stabilizes or rotates the picture. Nothing admitted = unsupported repair
(the caller keeps the parent).
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from .schemas import MediaInfo, ShotPlan

GRADE_OPS = frozenset({"exposure", "white_balance"})
CROP_OPS = frozenset({"reframe", "deletterbox"})
MOTION_OPS = frozenset({"stabilize", "horizon"})
ALL_OPS = GRADE_OPS | CROP_OPS | MOTION_OPS
# vision's own suggested-edit names (VisualReport.suggested_edits[].op) -> correction operations
SUGGESTED = {"reframe": CROP_OPS, "regrade": GRADE_OPS, "stabilize_and_level": MOTION_OPS}
# repair-target stages -> correction operations
STAGE_OPS = {"grade": GRADE_OPS}


class UnsupportedVisionRepair(ValueError):
    """The action admits no operation vision can apply deterministically."""


def admitted_ops(action: Any) -> set[str]:
    """Operations named by the action: typed repair targets first, then explicit op names in its text."""
    ops: set[str] = set()
    for t in getattr(action, "repair_targets", []) or []:
        ops |= STAGE_OPS.get(getattr(t, "stage", ""), set())
    text = (getattr(action, "instructions", "") or "").lower()
    for name, fam in SUGGESTED.items():
        if re.search(rf"\b{name}\b", text):
            ops |= fam
    for op in ALL_OPS:
        if re.search(rf"\b{op}\b", text):
            ops.add(op)
    return ops


def restrict_plan(plan: ShotPlan, ops: Iterable[str], info: MediaInfo) -> tuple[ShotPlan, dict]:
    """(plan with only admitted transforms, scope). Raises UnsupportedVisionRepair when nothing remains."""
    ops = set(ops)
    keep = [o for o in plan.operations if o in ops]
    if not keep:
        raise UnsupportedVisionRepair(f"action admits {sorted(ops) or 'no'} operations; plan offers "
                                      f"{list(plan.operations)}: nothing to apply")
    kept = set(keep)
    grades = []
    for g in plan.grades:
        upd: dict = {}
        if "exposure" not in kept:
            upd.update(exposure_ev=0.0, contrast=1.0, saturation=1.0)
        if "white_balance" not in kept:
            upd.update(gain_r=1.0, gain_g=1.0, gain_b=1.0)
        grades.append(g.model_copy(update=upd))
    cameras = []
    for c in plan.cameras:
        upd = {}
        if not kept & CROP_OPS:
            upd.update(cx=0.5, cy=0.5, crop_w=1.0, crop_h=1.0)
        if not kept & MOTION_OPS:
            upd.update(rotation_deg=0.0, tx_norm=0.0, ty_norm=0.0, scale=1.0)
        elif "horizon" not in kept:
            upd.update(rotation_deg=0.0)
        elif "stabilize" not in kept:
            upd.update(tx_norm=0.0, ty_norm=0.0)
        cameras.append(c.model_copy(update=upd))
    size = (plan.target_width, plan.target_height) if kept & CROP_OPS else (info.width, info.height)
    restricted = plan.model_copy(update={
        "operations": keep, "grades": grades, "cameras": cameras, "target_width": size[0], "target_height": size[1],
        "mean_exposure_ev": plan.mean_exposure_ev if "exposure" in kept else 0.0,
        "mean_wb_gains": plan.mean_wb_gains if "white_balance" in kept else (1.0, 1.0, 1.0),
        "mean_horizon_correction_deg": plan.mean_horizon_correction_deg if "horizon" in kept else 0.0,
        "active_source_bbox": plan.active_source_bbox if kept & CROP_OPS else (0, 0, info.width, info.height)})
    geometric = bool(kept & (CROP_OPS | MOTION_OPS))
    scope = {"operations": keep, "stage": "grade" if not geometric else "edit", "temporal": "full",
             "geometric": geometric, "neutralised": sorted(set(plan.operations) - kept)}
    return restricted, scope
