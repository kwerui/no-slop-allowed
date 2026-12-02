"""Evidence-backed preference records (HAPE-019). Idea after VPO's chosen/rejected pairs; no upstream code,
weights, datasets or score margins are used. Correctness comes from Core's EvaluationReport/ComparisonResult.

A pair is decided only when both reports are bound to the exact media bytes, the same plan hash, the same expected
check inventory and the same evaluator version. Otherwise it is `incomparable`. Equal mandatory verdicts with no
Core winner are a `tie`. Ties and incomparable records are kept, never exported as training pairs.
"""
from __future__ import annotations

from core.lineage import canonical_hash
from core.schemas import ComparisonResult, EvaluationReport

from .schemas import PreferenceRecord, PromptVersion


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
    if why:
        decision, reason = "incomparable", why
    elif comparison.winner_id == cid and cid:
        decision, reason = "chosen_child", comparison.basis or "Core comparison selected the child"
    elif comparison.winner_id == pid and pid:
        decision, reason = "chosen_parent", comparison.basis or "Core comparison retained the parent"
    else:
        decision, reason = "tie", comparison.basis or "no eligible winner between parent and child"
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
        human_review=review, reviewer_ids=list(ctx.get("reviewer_ids", [])) if review == "reviewed" else [])


def export_pairs(records: list[PreferenceRecord]) -> list[dict]:
    """chosen/rejected prompt pairs from decided, comparable records only (no scores, no training here)."""
    out = []
    for r in records:
        if not r.trainable:
            continue
        chosen, rejected = ((r.child_prompt_hash, r.parent_prompt_hash) if r.decision == "chosen_child"
                            else (r.parent_prompt_hash, r.child_prompt_hash))
        out.append({"chosen_prompt": chosen, "rejected_prompt": rejected, "experiment_id": r.experiment_id,
                    "replicate_id": r.replicate_id, "evidence": [r.parent_report_sha256, r.child_report_sha256],
                    "human_review": r.human_review})
    return out
