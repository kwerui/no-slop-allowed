"""W4 repair lifecycle (Agent A policy side): degradation gating, remeasure before regeneration,
operation-specific round admission. Offline; no provider, no paid call."""
from __future__ import annotations

from core.deadline import StageBudgets
from core.pipeline import op_key, round_estimate
from core.policy import Policy, decide
from core.requirements import degradation_allowed, provenance
from core.schemas import (Candidate, CheckResult, EvaluationReport, MediaAsset, NextAction, Plan, RepairTarget,
                          SemanticReport, Shot, VisualCheck, VisualReport)


def _plan(**kw):
    shot = dict(shot_id="s1", duration_s=2, description="runner sprints", modality="generated_video",
                motion_requirement="subject")
    shot.update(kw)
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2, shots=[Shot(**shot)])


def _degraded_cand(actual="image", intended="video"):
    return Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4", assets=[
        MediaAsset(shot_id="s1", stage="motion", uri="s1.png", intended_media_type=intended,
                   actual_media_type=actual, fallback_reason="video model timeout")])


# ── CORE-021 ─────────────────────────────────────────────────────────────────────────────────────
def test_required_motion_degraded_to_still_is_never_accepted_even_if_fallback_declared():
    plan = _plan(allowed_fallbacks=["generated_still"])
    c = [x for x in provenance(_degraded_cand(), plan, "h") if x.check_id.startswith("provenance:degradation")]
    assert len(c) == 1 and c[0].state == "FAIL" and c[0].mandatory and "still" in c[0].defects[0]


def test_declared_matching_fallback_for_non_motion_shot_is_allowed():
    plan = _plan(modality="motion_graphic", motion_requirement="graphic", allowed_fallbacks=["title_card"])
    c = [x for x in provenance(_degraded_cand(actual="graphic", intended="video"), plan, "h")
         if x.check_id.startswith("provenance:degradation")][0]
    assert c.state == "PASS"


def test_fallback_of_an_undeclared_type_fails():
    plan = _plan(modality="motion_graphic", motion_requirement="graphic", allowed_fallbacks=["title_card"])
    shot = plan.shots[0]
    ok, why = degradation_allowed(shot, "image", "s1:motion:video->image:timeout")
    assert not ok and "not among the declared fallbacks" in why
    ok, _ = degradation_allowed(plan.shots[0].model_copy(update={"allowed_fallbacks": []}), "graphic", "x")
    assert not ok
    ok, why = degradation_allowed(_plan().shots[0], None, "s1:still_instead_of_video:timeout")   # untyped text
    assert not ok and "motion degraded to a still" in why


# ── CORE-022 ─────────────────────────────────────────────────────────────────────────────────────
def _low_q_visual(cid):
    return VisualReport(candidate_id=cid, producer="vision", checks=[
        VisualCheck(name="composition", score=0.2, severity="warn", confidence=0.9, evidence="weak")])


def test_missing_evaluation_never_causes_regeneration():
    plan = _plan()
    d = decide(Policy(), plan, "c1", _low_q_visual("c1"), None, can_revise=True, evaluation=None)
    assert d.verdict == "revise" and d.next_action.route_to == "remeasure"


def test_unverified_evaluation_with_low_q_remeasures_instead_of_rerendering():
    plan = _plan()
    ev = EvaluationReport(kind="advertisement", subject_uri="x", candidate_id="c1", checks=[
        CheckResult(check_id="technical:decode", family="technical", state="PASS", mandatory=True),
        CheckResult(check_id="motion:s1", family="action", state="NOT_VERIFIED", mandatory=True,
                    reason="no clip evaluation")])
    sem = SemanticReport(candidate_id="c1", reference_id="r", brief_coverage=0.2, preservation=[], producer="semantic")
    d = decide(Policy(), plan, "c1", _low_q_visual("c1"), sem, can_revise=True, evaluation=ev)
    assert d.next_action is not None and d.next_action.route_to == "remeasure"
    d = decide(Policy(), plan, "c1", _low_q_visual("c1"), sem, can_revise=True, evaluation=ev, can_remeasure=False)
    assert d.verdict == "reject" and d.next_action is None                # still no paid regeneration


def test_confirmed_failure_still_admits_a_targeted_repair():
    from core.schemas import CorrectionSuggestion
    plan = _plan()
    ev = EvaluationReport(kind="advertisement", subject_uri="x", candidate_id="c1", checks=[
        CheckResult(check_id="text:rendered:o1@s1", family="text", state="FAIL", mandatory=True, defects=["typo"],
                    suggestion=CorrectionSuggestion(operation="rerender_overlay",
                                                    target=RepairTarget(shot_ids=["s1"], stage="overlay")))])
    d = decide(Policy(), plan, "c1", None, None, can_revise=True, evaluation=ev)
    assert d.verdict == "revise" and d.next_action.route_to == "creative"
    assert [t.stage for t in d.next_action.repair_targets] == ["overlay"]


# ── CORE-020 ─────────────────────────────────────────────────────────────────────────────────────
def test_cheap_text_edit_is_not_priced_as_the_initial_render():
    b = StageBudgets()
    overlay_fix = NextAction(route_to="creative", instructions="fix text",
                             repair_targets=[RepairTarget(shot_ids=["s1"], stage="overlay")])
    regen = NextAction(route_to="creative", instructions="regen",
                       repair_targets=[RepairTarget(shot_ids=["s1"], stage="motion")])
    op_time = {"creative.render": 600.0}
    assert op_key(overlay_fix, 1) == "creative.edit" and op_key(regen, 1) == "creative.render"
    edit = round_estimate(overlay_fix, op_time, 20.0, b)
    full = round_estimate(regen, op_time, 20.0, b)
    assert full == 620.0 and edit < 100 < full
    assert round_estimate(NextAction(route_to="remeasure", instructions="m"), op_time, 20.0, b) == 20.0
    # once an edit has been observed, its own duration is used
    assert round_estimate(overlay_fix, {**op_time, "creative.edit": 42.0}, 20.0, b) == 62.0


def test_full_cut_scope_is_never_a_light_edit():
    a = NextAction(route_to="creative", instructions="x",
                   repair_targets=[RepairTarget(stage="overlay", full_cut=True)])
    assert op_key(a, 1) == "creative.render"


def test_cheap_local_fix_is_admitted_when_full_regeneration_is_not():
    """CORE-011 (same work item as CORE-020): with the same time left, a text fix is admitted and a full
    regeneration is not, and both keep the export/trace reserve."""
    from core.pipeline import admit_round
    b = StageBudgets()
    overlay_fix = NextAction(route_to="creative", instructions="fix text",
                             repair_targets=[RepairTarget(shot_ids=["s1"], stage="overlay")])
    regen = NextAction(route_to="creative", instructions="regen",
                       repair_targets=[RepairTarget(shot_ids=["s1"], stage="motion")])
    op_time = {"creative.render": 600.0}
    ok, need_edit = admit_round(overlay_fix, 300.0, op_time, 20.0, b)
    no, need_full = admit_round(regen, 300.0, op_time, 20.0, b)
    assert ok and not no and need_edit < 300.0 < need_full
    assert need_edit >= b.package_reserve and need_full >= b.package_reserve
    assert not admit_round(overlay_fix, need_edit, op_time, 20.0, b)[0]     # no admission into the reserve
