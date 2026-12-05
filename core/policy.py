"""Acceptance policy: mandatory correctness first, then a weighted geometric quality score.

    accept  <=>  evaluation.verdict == PASS  and  all legacy hard gates pass  and  Q >= accept_at
    Q = 1[all hard gates pass] * exp( sum_i w_i * ln(max(eps, s_i)) ),  sum_i w_i = 1

The mandatory gate (contract 2.1, core/evaluation.py) is a required-check inventory: a missing, stale or
unavailable check is NOT_VERIFIED and blocks certification; no score can compensate (QUA-001/002/012).
Q stays as a diagnostic/ranking signal with its threshold unchanged. A geometric mean punishes one very
weak dimension much harder than an average does. Thresholds are starting values, not truths.

Routing (minimal safe correction, QUA-006/007): a mandatory FAIL is routed to the exact shot/stage its
evidence names; missing evidence goes to `remeasure` (same candidate, no generation); an ambiguous or
unsupported correction keeps the current candidate (reject) instead of regenerating the whole film; a
drifted protected object is regenerated from its reference, never "repaired" by a background-replacement
edit that would lock the wrong object in place.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .schemas import Decision, EvaluationReport, NextAction, Plan, RepairTarget, SemanticReport, VisualReport

POLICY_VERSION = "2.1"
EPS = 0.05


@dataclass(frozen=True)
class Policy:
    weights: dict[str, float] = field(default_factory=lambda: {
        "visual": 0.35,          # mean of vision checks
        "brief_coverage": 0.25,  # does it say what the brief needs
        "preservation": 0.25,    # product / brand / must_keep elements intact
        "engagement": 0.15,      # would a viewer keep watching (optional, neutral if missing)
    })
    accept_at: float = 0.72      # Q needed to accept
    min_gain: float = 0.02       # a revision must beat its parent by this much to count as progress
    max_rounds: int = 3          # revisions after the first render
    patience: int = 2            # stop after this many rounds without progress
    min_brief_coverage: float = 0.0    # hard gate; 0 = off until semantic measures coverage from the video
                                       # itself (2026-11-28: it was prompt-word overlap, 0.09-0.12 on good cuts)
    neutral: float = 0.6         # score used when a dimension wasn't measured (report missing)
    require_evaluation: bool = True    # 2.1: no certification without a mandatory-check evaluation
    max_remeasure: int = 1             # remeasure attempts per candidate before giving up on it
    min_candidates: int = 1            # quality-first: eligible candidates to collect before choosing (fresh full
                                       # cuts after an accept, within max_rounds, time and the admitted caps)
    version: str = POLICY_VERSION


def dimensions(policy: Policy, visual: VisualReport | None, semantic: SemanticReport | None) -> dict[str, float]:
    d: dict[str, float] = {}
    d["visual"] = (sum(c.score for c in visual.checks) / len(visual.checks)) if visual and visual.checks else policy.neutral
    if semantic:
        d["brief_coverage"] = semantic.brief_coverage
        d["preservation"] = (min(p.score for p in semantic.preservation) if semantic.preservation else policy.neutral)
        d["engagement"] = semantic.engagement if semantic.engagement is not None else policy.neutral
    else:
        d.update(brief_coverage=policy.neutral, preservation=policy.neutral, engagement=policy.neutral)
    return d


def gates(policy: Policy, plan: Plan, visual: VisualReport | None, semantic: SemanticReport | None) -> tuple[dict[str, bool], list[str]]:
    g: dict[str, bool] = {}
    why: list[str] = []
    fails = [c for c in (visual.checks if visual else []) if c.severity == "fail"]
    g["no_visual_fail"] = not fails
    for c in fails:
        why.append(f"vision/{c.name} failed ({c.score:.2f}): {c.evidence}".strip())
    lost = [p for p in (semantic.preservation if semantic else []) if p.status == "lost"]
    g["nothing_lost"] = not lost
    for p in lost:
        why.append(f"semantic: '{p.element}' lost ({p.score:.2f}): {p.evidence}".strip())
    cov = semantic.brief_coverage if semantic else None
    g["brief_coverage"] = cov is None or policy.min_brief_coverage <= 0 or cov >= policy.min_brief_coverage
    if not g["brief_coverage"]:
        why.append(f"semantic: brief coverage {cov:.2f} < {policy.min_brief_coverage}")
    return g, why


def quality(policy: Policy, dims: dict[str, float], gate_ok: bool) -> float:
    if not gate_ok:
        return 0.0
    w = {k: v for k, v in policy.weights.items() if k in dims}
    total = sum(w.values()) or 1.0
    return math.exp(sum((wi / total) * math.log(max(EPS, dims[k])) for k, wi in w.items()))


WEAK_SHOT_SCORE = 0.7     # shot-slop critic score below which a scene is regenerated (quality-first)


def route(plan: Plan, visual: VisualReport | None, semantic: SemanticReport | None, dims: dict[str, float]) -> NextAction:
    """Send the fix to whoever can make it. Measurements never fix things themselves."""
    weakest = min(dims, key=dims.get)
    notes: list[str] = []
    targets: list[str] = []
    if visual:
        bad = sorted((c for c in visual.checks if c.severity != "info"), key=lambda c: c.score)
        for c in bad[:4]:
            notes.append(f"[vision/{c.name} {c.score:.2f}] {c.evidence}")
            targets.append(str(c.name))
        if weakest == "visual" and visual.suggested_edits and not any(c.severity == "fail" for c in visual.checks):
            # small visual fixes: let vision apply its own suggested edit, no regeneration
            return NextAction(route_to="vision", targets=targets,
                              instructions="Apply your suggested edits: " +
                                           "; ".join(f"{e.op} {e.params} ({e.expected_effect})" for e in visual.suggested_edits))
    vision_fail = bool(visual and any(c.severity == "fail" for c in visual.checks))
    drifted = [p for p in (semantic.preservation if semantic else []) if p.status == "drifted"]
    if drifted and not vision_fail and not any(p.status == "lost" for p in semantic.preservation):
        # QUA-006: semantic.repair protects (locks) the tracked object and replaces the rest. Locking a
        # DRIFTED object would preserve the wrong object, so drift goes to Creative to regenerate the
        # affected shots from the approved reference instead.
        return NextAction(route_to="creative", targets=[p.element for p in drifted],
                          instructions="Restore these drifted elements from their approved references; regenerate "
                                       "only the shots where they appear, keep every other shot: " +
                                       "; ".join(f"{p.element} ({p.score:.2f}): {p.evidence}" for p in drifted))
    if semantic:
        for p in sorted(semantic.preservation, key=lambda p: p.score):
            if p.status != "kept":
                notes.append(f"[semantic/{p.element} {p.status} {p.score:.2f}] {p.evidence}")
                targets.append(p.element)
        if semantic.brief_coverage < 0.7:
            notes.append(f"[semantic/brief_coverage {semantic.brief_coverage:.2f}] {semantic.notes}")
    head = f"Revise the cut. Weakest dimension: {weakest} ({dims[weakest]:.2f}). Keep what works; change only what these notes point at."
    lost = bool(semantic and any(p.status == "lost" for p in semantic.preservation))
    weak = [(c.name.split(":", 1)[1], c) for c in (visual.checks if visual else [])
            if c.name.startswith("slop:") and c.name.split(":", 1)[1] in _shot_ids(plan) and c.score < WEAK_SHOT_SCORE]
    if weak and not vision_fail and not lost:
        # quality-first: the shot-slop critic localises weak scenes; regenerate only those shots (keyframe, then
        # motion, with the critic's FIX) and keep every strong shot unchanged
        return NextAction(route_to="creative", targets=[c.name for _, c in weak], instructions="\n".join([head, *notes]),
                          repair_targets=[RepairTarget(shot_ids=[sid], stage="keyframe",
                                                       instructions=f"weak scene ({c.score:.2f}): {c.evidence}")
                                          for sid, c in weak])
    # legacy evidence is not shot-localised: the whole-cut scope is declared explicitly, never implied
    return NextAction(route_to="creative", targets=targets, instructions="\n".join([head, *notes]),
                      repair_targets=[RepairTarget(stage="full_cut", full_cut=True,
                                                   instructions="legacy whole-cut revision (evidence not localised)")])


# -- mandatory evaluation -> safe routing ----------------------------------------------------------
REGENERATING = {"regenerate_keyframe", "regenerate_motion", "regenerate_shot", "restore_identity"}


def _shot_ids(plan: Plan) -> set[str]:
    return {s.shot_id for s in plan.shots}


def terminal_measurement(check: CheckResult) -> bool:
    return (check.check_id == "progression:physical" and check.state == "NOT_VERIFIED"
            and check.method == "decoded_final_frames" and check.suggestion is None)


def compatible_repair_batch(targets, shots):
    """Pick a single executor transaction, leaving other mandatory defects open."""
    media = {"keyframe", "motion", "overlay", "edit"}
    groups = (
        ("creative", [t for t in targets if t.stage in media]),
        ("vision", [t for t in targets if t.stage == "grade"]),
        ("creative", [t for t in targets if t.stage == "audio" and
                      (not t.shot_ids or set(t.shot_ids) == shots)]),
    )
    return next(((route, batch) for route, batch in groups if batch), (None, []))


def safe_route(plan: Plan, ev: EvaluationReport) -> tuple[NextAction | None, list[str]]:
    """Turn blocking checks into the smallest safe correction. Returns (action or None, reasons)."""
    blocking = ev.blocking
    fails = [c for c in blocking if c.state == "FAIL"]
    unverified = [c for c in blocking if c.state == "NOT_VERIFIED"]
    shots = _shot_ids(plan)
    why: list[str] = []
    if fails:
        targets: list[RepairTarget] = []
        notes = {}
        unsupported: list[str] = []
        for c in fails:
            sug = c.suggestion
            tgt = sug.target if sug is not None else None
            if sug is None or (sug.operation in ("none", "remeasure") and tgt is None):
                unsupported.append(f"{c.check_id}: no supported correction")
                continue
            if tgt is None:
                # identity/preservation failures name an object, not a shot: localise via the check's shots
                ids = [x for x in c.shot_ids if x in shots]
                if not ids:
                    unsupported.append(f"{c.check_id}: correction target is ambiguous (no shot)")
                    continue
                stage = ("motion" if sug.operation in REGENERATING else
                         "overlay" if sug.operation == "rerender_overlay" else "edit")
                tgt = RepairTarget(shot_ids=ids, stage=stage, instructions=sug.instructions)  # type: ignore[arg-type]
            if tgt.full_cut and (sug.operation in REGENERATING or tgt.stage in ("keyframe", "motion", "full_cut")):
                unsupported.append(f"{c.check_id}: full-cut regeneration is never chosen silently")
                continue                                  # whole-cut audio/overlay/edit fixes are allowed
            unknown = [x for x in tgt.shot_ids if x not in shots]
            if unknown:
                unsupported.append(f"{c.check_id}: unknown shot ids {unknown}")
                continue
            targets.append(tgt.model_copy(update={"defect_ids": [c.check_id]}))
            notes[c.check_id] = (f"[{c.check_id} @ {','.join(tgt.shot_ids)}:{tgt.stage}] "
                                 f"{'; '.join(c.defects) or c.check_id}"
                                 + (f" -> {sug.instructions}" if sug.instructions else ""))
        why += unsupported
        route_to, batch = compatible_repair_batch(targets, shots)
        selected = {d for t in batch for d in t.defect_ids}
        pending = [f"{d}: deferred from this compatible repair batch" for t in targets for d in t.defect_ids
                   if d not in selected]
        why += pending
        if not batch:
            return None, why + ["no safe correction for the failed checks; keeping the current candidate"]
        keep = sorted(shots - {x for t in batch for x in t.shot_ids})
        head = (f"Fix only these {len(batch)} targets; keep every other shot unchanged"
                + (f" ({', '.join(keep)})" if keep else "") + ".")
        return NextAction(route_to=route_to, instructions="\n".join([head, *(line for d,line in notes.items() if d in selected)]),
                          targets=sorted({x for t in batch for x in t.shot_ids}), repair_targets=batch), why
    if unverified:
        unverified = [c for c in unverified if not terminal_measurement(c)]
        if not unverified:
            return None, why + ["Deterministic progression needs new footage or a different measurement strategy"]
        names = [c.check_id for c in unverified]
        return NextAction(route_to="remeasure", targets=names,
                          instructions="Re-acquire evidence for the same candidate (no generation): "
                                       + "; ".join(f"{c.check_id}: {c.reason}" for c in unverified[:8])), why
    return None, why


def decide(policy: Policy, plan: Plan, candidate_id: str, visual: VisualReport | None,
           semantic: SemanticReport | None, *, can_revise: bool, evaluation: EvaluationReport | None = None,
           can_remeasure: bool = True) -> Decision:
    for r in (visual, semantic):
        if r is not None and r.candidate_id != candidate_id:
            raise ValueError(f"{r.producer} report is for {r.candidate_id}, not {candidate_id}")
    if evaluation is not None and evaluation.candidate_id not in (None, candidate_id):
        raise ValueError(f"evaluation is for {evaluation.candidate_id}, not {candidate_id}")
    dims = dimensions(policy, visual, semantic)
    g, why = gates(policy, plan, visual, semantic)
    legacy_ok = all(g.values())
    q = quality(policy, dims, legacy_ok)
    reasons = list(why)
    missing = [n for n, r in (("vision", visual), ("semantic", semantic)) if r is None]
    if missing:
        reasons.append(f"not measured: {', '.join(missing)} (neutral {policy.neutral} used for Q only)")
    if policy.require_evaluation:
        verdict = evaluation.verdict if evaluation is not None else "NOT_VERIFIED"
        g["mandatory_checks"] = verdict == "PASS"
        if evaluation is None:
            reasons.append("mandatory checks: no evaluation report (NOT_VERIFIED)")
        elif verdict != "PASS":
            reasons.append(f"mandatory checks: {verdict} - " + "; ".join(
                f"{c.check_id}={c.state}" + (f" ({c.reason})" if c.reason else "") for c in evaluation.blocking[:10]))
    ok = all(g.values())
    if ok and q >= policy.accept_at:
        reasons.insert(0, f"Q={q:.3f} >= {policy.accept_at}" + (", mandatory checks PASS" if policy.require_evaluation
                                                               else ""))
        art = [o.score for o in (getattr(evaluation, "artistic", None) or []) if o.score is not None]
        commercial = ("not_assessed" if not art else "weak_artistic_evidence" if min(art) <= 2
                      else "pending_human_approval")
        if commercial != "pending_human_approval":
            reasons.append("commercial quality: " + commercial + "; technical acceptance only")
        return Decision(candidate_id=candidate_id, verdict="accept", score=q, gates=g, dimensions=dims,
                        reasons=reasons, policy_version=policy.version, commercial_status=commercial)
    reasons.insert(0, f"Q={q:.3f} < {policy.accept_at}" if ok else "hard gate failed")
    action: NextAction | None = None
    unmeasured = policy.require_evaluation and (evaluation is None or evaluation.verdict == "NOT_VERIFIED")
    if evaluation is not None and evaluation.verdict == "FAIL":
        action, extra = safe_route(plan, evaluation)
        reasons += extra
    elif unmeasured or (missing and legacy_ok):
        # CORE-022: missing/stale evidence (or a low Q made of neutral placeholders) is re-measured on the
        # same candidate; only a confirmed defect admits a (possibly paid) repair
        if evaluation is None or not policy.require_evaluation:
            action = NextAction(route_to="remeasure", targets=["evaluation", *missing],
                                instructions="Measure the same candidate (no generation)")
        else:
            action, extra = safe_route(plan, evaluation)
            reasons += extra
        if not legacy_ok and action is None and not (
                evaluation and any(terminal_measurement(c) for c in evaluation.blocking)):
            action = route(plan, visual, semantic, dims)       # confirmed legacy hard-gate failure
    elif not legacy_ok or q < policy.accept_at:
        action = route(plan, visual, semantic, dims)          # legacy actionable evidence
    if action is not None and action.route_to == "remeasure" and not can_remeasure:
        reasons.append("evidence still missing after re-measurement; keeping the candidate uncertified")
        action = None
    if can_revise and action is not None:
        return Decision(candidate_id=candidate_id, verdict="revise", score=q, gates=g, dimensions=dims,
                        reasons=reasons, next_action=action, policy_version=policy.version)
    return Decision(candidate_id=candidate_id, verdict="reject", score=q, gates=g, dimensions=dims,
                    reasons=reasons, policy_version=policy.version)
