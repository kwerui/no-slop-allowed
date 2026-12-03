"""Authorized component-level prompt patches (HAPE-011/012). Pure: no provider calls, no file writes.

A patch is subordinate to a Core-authorized RepairTarget: same single shot, same stage, defect ids the target
names, and evidence bound by hash. It may only replace exact component paths the stage owns, never a locked
component, never immutable atoms/references/duration, never add an ungrounded fact. The child is re-verified;
a child that fails verification is rejected and the parent stays authoritative.
"""
from __future__ import annotations

import re

from core.lineage import canonical_hash
from core.schemas import Plan, RepairTarget

from .intent import facts_pattern_hits
from .schemas import IntentManifest, PromptComponent, PromptPatch, PromptVersion
from .verify import verify_deterministic

# Which component paths a repair of each stage may touch (spec §10). Overlay/grade/audio/edit change no prompt.
STAGE_PATHS = {
    "keyframe": {"subject", "materials", "composition", "lighting", "environment", "style", "palette"},
    "motion": {"motion", "camera", "continuity"},
}
ALLOWED_PARAMETER_CHANGES: dict[str, set[str]] = {"keyframe": set(), "motion": set()}   # none verified yet


class PatchRejected(ValueError):
    pass


def _evidence_hash(report) -> str:
    return canonical_hash(report)


def apply_patch(parent: PromptVersion, patch: PromptPatch, *, intent: IntentManifest, plan: Plan,
                repair_target: RepairTarget, evidence_report, rejected_hashes: frozenset[str] = frozenset()
                ) -> PromptVersion:
    """Return the verified child version or raise PatchRejected (parent is never modified)."""
    if patch.base_hash != parent.content_hash():
        raise PatchRejected("patch base hash does not match the parent version")
    if repair_target.full_cut or repair_target.shot_ids != [parent.shot_id] or patch.shot_id != parent.shot_id:
        raise PatchRejected("repair target must authorize exactly this one shot")
    if not (repair_target.stage == patch.stage == parent.stage):
        raise PatchRejected("patch stage must equal the authorized repair stage and the parent stage")
    if patch.stage not in STAGE_PATHS:
        raise PatchRejected(f"stage {patch.stage} is repaired without prompt generation (overlay/grade/audio/edit)")
    if not set(patch.defect_ids) <= set(repair_target.defect_ids):
        raise PatchRejected("patch names defects the repair target did not authorize")
    if patch.evidence_report_sha256 != _evidence_hash(evidence_report):
        raise PatchRejected("evidence report hash does not match the supplied evidence (stale or substituted)")
    if getattr(evidence_report, "subject_sha256", None) is None:
        raise PatchRejected("evidence report is not bound to measured media bytes")
    if set(patch.parameter_changes) - ALLOWED_PARAMETER_CHANGES.get(patch.stage, set()):
        raise PatchRejected("patch changes model parameters that are not allowlisted for this stage")
    shot = next((s for s in plan.shots if s.shot_id == parent.shot_id), None)
    if shot is None or parent.plan_sha256 != canonical_hash(plan) or parent.intent_sha256 != intent.content_hash():
        raise PatchRejected("parent is bound to a different plan or intent")

    grounded = {a.value for a in intent.atoms} | {a.source_text for a in intent.atoms}
    local = {c.name: c for c in parent.components}
    glob = {c.name: c for c in parent.global_components}
    segments = {s.segment_id: s for s in parent.temporal_segments}
    changed: list[str] = []
    for path, text in sorted(patch.replacements.items()):
        invented = [t for t in facts_pattern_hits(text) if not any(t in g or g in t for g in grounded if g)]
        if invented:
            raise PatchRejected(f"replacement for {path} introduces ungrounded facts: {invented}")
        m = re.fullmatch(r"(components|global_components)\.([a-z]+)", path)
        if m:
            scope, name = m.groups()
            if scope == "global_components":
                raise PatchRejected("a shot repair cannot change global art direction shared by other shots")
            if name not in STAGE_PATHS[patch.stage]:
                raise PatchRejected(f"component {name} is outside the {patch.stage} repair scope")
            if name in parent.locked_components:
                raise PatchRejected(f"component {name} is locked")
            old = local.get(name) or glob.get(name)
            if old is not None and old.text == text:
                continue
            local[name] = PromptComponent(name=name, text=text, atom_ids=list(old.atom_ids) if old else [],
                                          origin="repair", evidence_id=f"eval:{patch.evidence_report_sha256[:24]}")
            changed.append(path)
            continue
        seg_id, field = re.fullmatch(r"temporal\.([A-Za-z0-9_.:-]{1,64})\.(event|end_state)", path).groups()
        if patch.stage != "motion" or seg_id not in segments:
            raise PatchRejected(f"{path}: temporal wording is a motion-stage path of an existing segment")
        if getattr(segments[seg_id], field) != text:
            segments[seg_id] = segments[seg_id].model_copy(update={field: text})
            changed.append(path)
    if not changed:
        raise PatchRejected("no-op patch: nothing changes")
    child = PromptVersion(**{**parent.content(), "parent_hash": parent.content_hash(),
                             "components": sorted(local.values(), key=lambda c: c.name),
                             "temporal_segments": [segments[s.segment_id] for s in parent.temporal_segments],
                             "change_reason": patch.rationale, "changed_components": changed,
                             "evidence_ids": [*parent.evidence_ids, f"eval:{patch.evidence_report_sha256[:24]}"]})
    if child.content_hash() in rejected_hashes:
        raise PatchRejected("identical child content was already rejected")
    report = verify_deterministic(child, intent, plan=plan, shot=shot)
    if report.state == "FAIL":
        bad = [v.atom_id for v in report.verdicts if v.verdict in ("MISSING", "CONTRADICTED")]
        bad += [c.check_id for c in report.checks if c.state == "FAIL"]
        raise PatchRejected(f"patched prompt fails intent verification: {bad}")
    parent_report = verify_deterministic(parent, intent, plan=plan, shot=shot)
    was = {v.atom_id for v in parent_report.verdicts if v.verdict == "PRESERVED"}
    lost = [v.atom_id for v in report.verdicts if v.atom_id in was and v.verdict != "PRESERVED"]
    if lost:
        raise PatchRejected(f"patch loses previously preserved requirements: {lost}")
    return child
