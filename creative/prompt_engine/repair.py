"""Evidence -> admissible prompt patch, and stage-level parent/child selection (HAPE-012/014/021-023/027, Agent A).

Core decides *whether* a shot/stage is repaired (`core.policy`); this module only decides *how the prompt changes*
for that already-authorized target, and whether the regenerated stage may replace the parent's.

- `bind_target` grounds a Core RepairTarget in the measured evidence: the defect ids are the FAIL checks of that
  shot in the bound report (Core targets usually carry no ids). NOT_VERIFIED is missing evidence -> remeasure,
  never a prompt change. No measured defect -> no patch.
- `propose_patch` is deterministic. Replacement text comes from the canonical plan and a fixed per-family
  wording; evaluator/model prose (`reason`, `instructions`, suggestions) is never copied into a prompt, so
  injected text in evidence cannot alter policy, endpoints, exact copy, references or budget (HAPE-027).
- `select_stage` keeps the parent unless the child is comparable, bound to its bytes and regresses no mandatory
  check (VPO strict dominance, `preferences.dominance`). Improvement on the targeted defect is recorded when the
  stage report measures it; otherwise it is left to Core's candidate-level evaluation and rollback.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.lineage import canonical_hash
from core.schemas import EvaluationReport, Plan, RepairTarget, Shot

from .patch import STAGE_PATHS
from .preferences import dominance
from .schemas import PromptPatch, PromptVersion

# check family -> {stage: component}; families absent here are repaired without prompt generation
# (technical/delivery/fact/audio/provenance: renderer, overlay or audio paths) or not by HAPE at all.
FAMILY_COMPONENT = {
    "action": {"motion": "motion"},
    "temporal": {"motion": "motion"},
    "camera": {"motion": "camera"},
    "deformation": {"motion": "continuity", "keyframe": "materials"},
    "artifact": {"motion": "continuity", "keyframe": "materials"},
    "identity": {"keyframe": "materials"},
    "composition": {"keyframe": "composition"},
    "text": {"keyframe": "composition", "motion": "continuity"},
}

def component_for_check(check, stage):
    if stage == "keyframe" and check.check_id.startswith("action:start_compatible@"):
        return "composition"
    return FAMILY_COMPONENT.get(check.family, {}).get(stage)


WORDING = {   # fixed, grounded clarifications; no facts, no copy, no camera-behaviour change
    "action": "performed clearly and completely within the shot",
    "temporal": "in one continuous, unbroken take",
    "camera": "camera behaviour exactly as planned for the whole shot",
    "deformation": "stable, consistent shapes and surfaces with no flicker, warping or deformation",
    "artifact": "clean surfaces with no visual artefacts",
    "identity": "match the approved reference exactly in shape, colour, proportions, markings and materials",
    "composition": "honour the opening framing and crop exactly; show only the subject parts required by this composition",
    "text": "no generated lettering, captions or signage in the frame; all copy is added later as overlays",
}


class NoAdmissiblePatch(ValueError):
    """Core authorized a repair, but the evidence supports no prompt change for it (keep the parent)."""


def _concerns(check, shot_id: str) -> bool:
    return shot_id in (check.shot_ids or []) or check.check_id.endswith((":" + shot_id, "@" + shot_id))


def bind_target(target: RepairTarget, report: EvaluationReport, *, shot_id: str, stage: str) -> RepairTarget:
    if target.full_cut or target.shot_ids != [shot_id] or target.stage != stage:
        raise NoAdmissiblePatch("prompt repair needs a target for exactly this one shot and stage")
    if not report.subject_sha256:
        raise NoAdmissiblePatch("evidence is not bound to measured media bytes; remeasure")
    failing = [c.check_id for c in report.checks if c.mandatory and c.state == "FAIL" and _concerns(c, shot_id)
               and component_for_check(c, stage) is not None]
    if target.defect_ids:
        unknown = set(target.defect_ids) - {c.check_id for c in report.checks}
        if unknown:
            raise NoAdmissiblePatch(f"target names defects absent from the evidence: {sorted(unknown)}")
        failing = [d for d in failing if d in target.defect_ids]
    if not failing:
        raise NoAdmissiblePatch(f"no measured {stage} defect for {shot_id} that a prompt change can address; "
                                "NOT_VERIFIED needs remeasurement, other families use deterministic repairs")
    return target.model_copy(update={"defect_ids": failing})


def propose_patch(parent: PromptVersion, *, plan: Plan, shot: Shot, target: RepairTarget,
                  report: EvaluationReport) -> PromptPatch:
    checks = {c.check_id: c for c in report.checks}
    replacements: dict[str, str] = {}
    for defect in target.defect_ids:
        family = checks[defect].family
        name = component_for_check(checks[defect], target.stage)
        if family == "camera" and name in parent.locked_components and "motion" in STAGE_PATHS[target.stage]:
            name = "motion"        # the planned move stays locked; the motion text asks for it to be performed
        if name in parent.locked_components or name not in STAGE_PATHS[target.stage]:
            continue                                   # e.g. a locked camera: never rewritten by a repair
        current = parent.component(name)
        base = (replacements.get(f"components.{name}") or (current.text if current else "")).strip()
        if name == "motion" and not base:
            base = shot.action.strip()
        from core.temporal_events import is_stage_check, stage_specs
        stages = stage_specs(plan, shot.shot_id) if is_stage_check(defect) else []
        if target.stage == "keyframe" and defect == f"action:start_compatible@{shot.shot_id}":
            addition = ("Show the exact opening state, with the visible subject and relevant contact points "
                        f"in position before movement begins: {shot.description}")
        elif stages:
            wanted = stages if not defect.startswith("event:") else [
                st for st in stages if defect == f"event:{shot.shot_id}:{st['stage_id']}"]
            if not wanted:
                continue
            events = " → ".join(st["event"].rstrip(".") for st in wanted)
            addition = "Make the canonical stage progression visibly distinct in its planned order: " + events + "."
        elif family == "camera" and name == "motion":
            planned = parent.component("camera")
            if planned is None or not planned.text.strip():
                continue
            # the locked planned move, restated verbatim with the motion it must accompany (no new behaviour)
            addition = f"Camera for the whole shot, exactly as planned: {planned.text.strip().rstrip('.')}"
        else:
            addition = WORDING[family]
        if addition.lower() in base.lower():
            continue
        separator = " " if base.endswith((".", "!", "?")) else "; "
        expanded = f"{base}{separator}{addition}" if base else addition
        if len(expanded) <= 2000:
            replacements[f"components.{name}"] = expanded
    if not replacements:
        raise NoAdmissiblePatch("the measured defects map only to locked or already-stated components")
    return PromptPatch(base_hash=parent.content_hash(), shot_id=shot.shot_id, stage=target.stage,
                       replacements=replacements, defect_ids=list(target.defect_ids),
                       evidence_report_sha256=canonical_hash(report),
                       invariants=["subject, camera behaviour, references, exact copy and duration unchanged"],
                       rationale="deterministic clarification for measured defects " + ", ".join(target.defect_ids))


@dataclass(frozen=True)
class StageSelection:
    keep: str                    # "child" | "parent"
    reason: str
    regressions: tuple[str, ...] = ()
    improved: tuple[str, ...] = ()
    targeted_measured: bool = False


def select_stage(parent: EvaluationReport, child: EvaluationReport, *, parent_sha256: str, child_sha256: str,
                 targeted: tuple[str, ...] = ()) -> StageSelection:
    if parent.subject_sha256 != parent_sha256 or child.subject_sha256 != child_sha256:
        return StageSelection("parent", "a stage report is not bound to the media it describes")
    if parent.evaluator_version != child.evaluator_version or parent.plan_hash != child.plan_hash or \
            sorted(c.check_id for c in parent.checks if c.mandatory) != sorted(c.check_id for c in child.checks if c.mandatory):
        return StageSelection("parent", "stage reports are not comparable (evaluator, plan or mandatory inventory)")
    if not child.eligible:
        return StageSelection("parent", "child stage has a FAIL or NOT_VERIFIED mandatory check",
                              tuple(c.check_id for c in child.blocking))
    _, worse = dominance(child, parent)
    if worse:
        return StageSelection("parent", "child regresses mandatory checks", tuple(worse))
    states_p = {c.check_id: c.state for c in parent.checks}
    states_c = {c.check_id: c.state for c in child.checks}
    # The defect may only be visible at cut level (the parent's stage report PASSed it). Improvement is required
    # at stage level only where the parent's stage report itself measured the defect.
    measured = tuple(t for t in targeted if t in states_c and states_p.get(t) not in (None, "PASS"))
    improved = tuple(t for t in measured if states_c[t] == "PASS")
    if measured and not improved:
        return StageSelection("parent", "no measured improvement on the targeted defect", (), (), True)
    return StageSelection("child", "no mandatory regression" + ("; targeted defect improved" if improved else
                          "; targeted defect not measured at stage level - Core evaluates the cut and keeps the "
                          "better candidate"), (), improved, bool(measured))
