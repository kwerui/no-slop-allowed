"""Evidence-backed preference records (HAPE-019). Pair shape after VPO's chosen/rejected pairs; `dominance`
adapts VPO's strict comparison (see vendor/NOTICE.md). VPO weights, datasets and score margins are not used.

Correctness, artistic preference and (future) marketing preference are separate axes. Correctness is Core's winner
only when it strictly dominates on mandatory checks. When both candidates have identical mandatory outcomes, Core's
advisory artistic ordering (one shared source and rubric dimensions, `core.evaluation.artistic_basis`) decides the
artistic axis, so a genuine artistic improvement is not flattened into a tie; it stays labelled with its source and
is never presented as correctness. Marketing preference has no producer yet and is `not_measured`. Correctness comes from Core's EvaluationReport/ComparisonResult.

A pair is decided only when both reports are bound to the exact media bytes, the same plan hash, the same expected
check inventory and the same evaluator version. Otherwise it is `incomparable`. Equal mandatory verdicts with no
Core winner are a `tie`. Ties and incomparable records are kept, never exported as training pairs.
"""
from __future__ import annotations

from core.lineage import canonical_hash
from core.schemas import ComparisonResult, EvaluationReport

from .schemas import PreferenceRecord, PromptVersion


def dominance(a: EvaluationReport, b: EvaluationReport) -> tuple[bool, list[str]]:
    """Adapted from VPO src/process_data.py `compare_fn_strict` (Apache-2.0, thu-coai/VPO@a2ffbe0): `a` is
    preferred only if it is no worse on every shared check and strictly better on at least one. VPO's yes/no
    answers map to Core check states (PASS = yes, anything else = no, so NOT_VERIFIED never counts as better).
    VPO's tuned score weights and 0.5 margin are not used. Returns (dominates, check ids where `a` regressed)."""
    sa = {c.check_id: c.state == "PASS" for c in a.checks if c.mandatory}
    sb = {c.check_id: c.state == "PASS" for c in b.checks if c.mandatory}
    shared = sorted(set(sa) & set(sb))
    worse = [k for k in shared if sb[k] and not sa[k]]
    better = [k for k in shared if sa[k] and not sb[k]]
    return (not worse and bool(better)), worse


def _comparable(p: EvaluationReport, c: EvaluationReport, parent_media: str, child_media: str) -> str:
    if not (p.subject_sha256 and c.subject_sha256):
        return "a report is not bound to media bytes"
    if p.subject_sha256 != parent_media or c.subject_sha256 != child_media:
        return "a report evaluated different bytes than the recorded media"
    if parent_media == child_media:
        return "parent and child media are identical"
    if not p.plan_hash or p.plan_hash != c.plan_hash:
        return "reports evaluated different plans"
    if p.evaluator_version != c.evaluator_version or not p.evaluator_version:
        return "evaluator versions differ"
    if sorted(p.expected_checks) != sorted(c.expected_checks):
        return "mandatory check inventories differ"
    return ""


def record_preference(parent: PromptVersion, child: PromptVersion, *, comparison: ComparisonResult,
                      evidence: tuple[EvaluationReport, EvaluationReport], experiment_context: dict) -> PreferenceRecord:
    """`evidence` = (parent report, child report); `experiment_context` carries media hashes, brief hash, ids,
    profile/seed support and observed cost/latency. Nothing is inferred or scored here."""
    p_rep, c_rep = evidence
    ctx = experiment_context
    if child.parent_hash != parent.content_hash():
        raise ValueError("child prompt does not descend from the parent prompt")
    if parent.intent_sha256 != child.intent_sha256 or parent.plan_sha256 != child.plan_sha256:
        raise ValueError("prompt versions bind different intent or plan")
    why = _comparable(p_rep, c_rep, ctx["parent_media_sha256"], ctx["child_media_sha256"])
    if not why and not comparison.comparable:
        why = "Core comparison marked the candidates non-comparable"
    pid, cid = p_rep.candidate_id, c_rep.candidate_id
    correctness, artistic, art_src, art_dims = "tie", "not_assessed", None, []
    if why:
        decision = correctness = artistic = "incomparable"
        reason = why
    else:
        reason = comparison.basis or "no eligible winner between parent and child"
        if comparison.winner_id in (cid, pid) and comparison.winner_id:
            win, lose = (c_rep, p_rep) if comparison.winner_id == cid else (p_rep, c_rep)
            side = "child" if comparison.winner_id == cid else "parent"
            ok, regressed = dominance(win, lose)
            if ok:
                correctness = f"chosen_{side}"
                reason = comparison.basis or f"Core selected the {side}; it dominates on mandatory checks"
            else:
                reason = (f"Core selected the {side} but it does not strictly dominate on mandatory checks"
                          + (f" (regressed: {', '.join(regressed)})" if regressed else " (identical mandatory outcome)"))
        if correctness == "tie" and _same_outcome(p_rep, c_rep) and p_rep.eligible and c_rep.eligible:
            artistic, art_src, art_dims = _artistic(comparison, pid, cid)
            if artistic in ("chosen_child", "chosen_parent"):
                reason += f"; artistic ({art_src}, advisory) prefers the {artistic.split('_')[1]}"
        decision = correctness if correctness != "tie" else (artistic if artistic.startswith("chosen") else "tie")
    review = ctx.get("human_review", "none")
    return PreferenceRecord(
        parent_media_sha256=ctx["parent_media_sha256"], child_media_sha256=ctx["child_media_sha256"],
        parent_prompt_hash=parent.content_hash(), child_prompt_hash=child.content_hash(),
        parent_report_sha256=canonical_hash(p_rep), child_report_sha256=canonical_hash(c_rep),
        brief_sha256=ctx["brief_sha256"], plan_sha256=parent.plan_sha256, intent_sha256=parent.intent_sha256,
        evaluator_version=p_rep.evaluator_version or "unknown", profile_id=ctx["profile_id"],
        seed_supported=bool(ctx.get("seed_supported", False)), seed=ctx.get("seed"),
        experiment_id=ctx["experiment_id"], replicate_id=ctx["replicate_id"],
        observed_cost_usd=ctx.get("observed_cost_usd"), observed_latency_ms=ctx.get("observed_latency_ms"),
        decision=decision, reason=reason[:4000], targeted_defect_ids=list(ctx.get("targeted_defect_ids", [])),
        correctness=correctness, artistic=artistic, artistic_source=art_src, artistic_dimensions=art_dims,
        human_review=review, reviewer_ids=list(ctx.get("reviewer_ids", [])) if review == "reviewed" else [])


def _same_outcome(a: EvaluationReport, b: EvaluationReport) -> bool:
    sa = {c.check_id: c.state for c in a.checks if c.mandatory}
    sb = {c.check_id: c.state for c in b.checks if c.mandatory}
    return sa == sb


def _artistic(comparison: ComparisonResult, pid: str, cid: str) -> tuple[str, str | None, list[str]]:
    """Mean of Core's shared rubric (same source and dimensions for both), exactly as Core ranks eligible ones."""
    basis = comparison.artistic_basis or {}
    obs = basis.get("observations") or {}
    if not basis.get("source") or pid not in obs or cid not in obs:
        return "not_assessed", None, []
    dims = list(basis["dimensions"])

    def mean(i):
        per = [sum(obs[i][d]) / len(obs[i][d]) for d in dims if obs[i].get(d)]
        return sum(per) / len(per) if len(per) == len(dims) else None

    mp, mc = mean(pid), mean(cid)
    if mp is None or mc is None:
        return "not_assessed", None, []
    verdict = "tie" if abs(mp - mc) < 1e-9 else ("chosen_child" if mc > mp else "chosen_parent")
    return verdict, basis["source"], dims


def export_pairs(records: list[PreferenceRecord], *, axis: str = "correctness",
                 artistic_sources: tuple[str, ...] = ("human_review",)) -> list[dict]:
    """chosen/rejected prompt pairs for ONE axis, from decided comparable records only (no scores, no training).
    Artistic pairs default to human-reviewed ones; model predictions must be requested explicitly and stay
    labelled. Marketing pairs require audience evidence, which no producer supplies yet."""
    if axis not in ("correctness", "artistic", "marketing"):
        raise ValueError("axis must be correctness, artistic or marketing")
    out = []
    for r in records:
        d = r.axis_decision(axis)
        if d not in ("chosen_child", "chosen_parent"):
            continue
        if axis == "artistic" and r.artistic_source not in artistic_sources:
            continue
        chosen, rejected = ((r.child_prompt_hash, r.parent_prompt_hash) if d == "chosen_child"
                            else (r.parent_prompt_hash, r.child_prompt_hash))
        pair = {"axis": axis, "chosen_prompt": chosen, "rejected_prompt": rejected, "experiment_id": r.experiment_id,
                "replicate_id": r.replicate_id, "evidence": [r.parent_report_sha256, r.child_report_sha256],
                "human_review": r.human_review}
        if axis == "artistic":
            pair.update(source=r.artistic_source, dimensions=list(r.artistic_dimensions), advisory=True)
        if axis == "marketing":
            pair["marketing_evidence_ids"] = list(r.marketing_evidence_ids)
        out.append(pair)
    return out
