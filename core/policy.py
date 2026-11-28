"""Acceptance policy: hard gates, then a weighted geometric quality score.

    Q = 1[all hard gates pass] * exp( sum_i w_i * ln(max(eps, s_i)) ),  sum_i w_i = 1

A geometric mean punishes one very weak dimension much harder than an average does, so a pretty video
that loses the product can't buy its way through on looks (research: auto-self-correction.md).
Thresholds are starting values to calibrate on our own outputs, not truths.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .schemas import Decision, NextAction, Plan, SemanticReport, VisualReport

POLICY_VERSION = "0.1"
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
        # protected element drifted but the cut is otherwise sound: targeted, non-destructive repair
        # (semantic.repair). Pipeline falls back to creative.render if it is missing or fails.
        return NextAction(route_to="semantic", targets=[p.element for p in drifted],
                          instructions="Repair only these drifted elements, keep every other pixel: " +
                                       "; ".join(f"{p.element} ({p.score:.2f}): {p.evidence}" for p in drifted))
    if semantic:
        for p in sorted(semantic.preservation, key=lambda p: p.score):
            if p.status != "kept":
                notes.append(f"[semantic/{p.element} {p.status} {p.score:.2f}] {p.evidence}")
                targets.append(p.element)
        if semantic.brief_coverage < 0.7:
            notes.append(f"[semantic/brief_coverage {semantic.brief_coverage:.2f}] {semantic.notes}")
    head = f"Revise the cut. Weakest dimension: {weakest} ({dims[weakest]:.2f}). Keep what works; change only what these notes point at."
    return NextAction(route_to="creative", targets=targets, instructions="\n".join([head, *notes]))


def decide(policy: Policy, plan: Plan, candidate_id: str, visual: VisualReport | None,
           semantic: SemanticReport | None, *, can_revise: bool) -> Decision:
    for r in (visual, semantic):
        if r is not None and r.candidate_id != candidate_id:
            raise ValueError(f"{r.producer} report is for {r.candidate_id}, not {candidate_id}")
    dims = dimensions(policy, visual, semantic)
    g, why = gates(policy, plan, visual, semantic)
    q = quality(policy, dims, all(g.values()))
    reasons = list(why)
    missing = [n for n, r in (("vision", visual), ("semantic", semantic)) if r is None]
    if missing:
        reasons.append(f"not measured: {', '.join(missing)} (neutral {policy.neutral} used)")
    if all(g.values()) and q >= policy.accept_at:
        reasons.insert(0, f"Q={q:.3f} >= {policy.accept_at}")
        return Decision(candidate_id=candidate_id, verdict="accept", score=q, gates=g, dimensions=dims,
                        reasons=reasons, policy_version=policy.version)
    reasons.insert(0, f"Q={q:.3f} < {policy.accept_at}" if all(g.values()) else "hard gate failed")
    if can_revise:
        return Decision(candidate_id=candidate_id, verdict="revise", score=q, gates=g, dimensions=dims,
                        reasons=reasons, next_action=route(plan, visual, semantic, dims), policy_version=policy.version)
    return Decision(candidate_id=candidate_id, verdict="reject", score=q, gates=g, dimensions=dims,
                    reasons=reasons, policy_version=policy.version)
