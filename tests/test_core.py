import asyncio
import json
from pathlib import Path

import pytest

from agent.planner import read_brief, template_plan
from core import policy as pol
from core.modules import Modules, stub_measure_semantic, stub_measure_visual, stub_render
from core.pipeline import run_brief
from core.schemas import (Candidate, CheckResult, EvaluationReport, Preservation, SemanticReport, VisualCheck,
                          VisualReport)

BRIEF = Path(__file__).parent.parent / "briefs" / "02-nike.md"


def plan_():
    return template_plan(read_brief(BRIEF), seed=1)


def vis(cid, *scores, fail=False):
    return VisualReport(candidate_id=cid, checks=[VisualCheck(name=f"c{i}", score=s) for i, s in enumerate(scores)] +
                        ([VisualCheck(name="geometry", score=0.1, severity="fail", evidence="melted shoe")] if fail else []))


def sem(cid, cov=0.9, lost=False, eng=0.9):
    return SemanticReport(candidate_id=cid, reference_id="02-nike", brief_coverage=cov, engagement=eng,
                          preservation=[Preservation(element="swoosh", score=0.1 if lost else 0.9,
                                                     status="lost" if lost else "kept")])


def ok_eval(cid):
    return EvaluationReport(kind="advertisement", subject_uri="x", candidate_id=cid,
                            checks=[CheckResult(check_id="technical:decode", family="technical", mandatory=True,
                                                state="PASS")])


def test_accept_when_everything_good():
    d = pol.decide(pol.Policy(), plan_(), "c1", vis("c1", 0.9, 0.9), sem("c1"), can_revise=True,
                   evaluation=ok_eval("c1"))
    assert d.verdict == "accept" and d.score > 0.8


def test_high_q_without_mandatory_evaluation_is_not_accepted():
    # QUA-001: legacy Q alone (0.9 everywhere) never certifies; the missing evidence is re-measured
    d = pol.decide(pol.Policy(), plan_(), "c1", vis("c1", 0.9, 0.9), sem("c1"), can_revise=True)
    assert d.verdict == "revise" and d.gates["mandatory_checks"] is False and d.score > 0.8
    assert d.next_action.route_to == "remeasure"


def test_geometric_score_punishes_one_weak_dimension():
    p = pol.Policy()
    strong = pol.quality(p, {"visual": 1, "brief_coverage": 1, "preservation": 1, "engagement": 1}, True)
    one_bad = pol.quality(p, {"visual": 1, "brief_coverage": 1, "preservation": 0.1, "engagement": 1}, True)
    mean = (1 + 1 + 0.1 + 1) / 4
    assert strong == pytest.approx(1)
    assert one_bad < mean - 0.2


@pytest.mark.parametrize("v,s,gate", [
    (lambda: vis("c1", 0.9, fail=True), lambda: sem("c1"), "no_visual_fail"),
    (lambda: vis("c1", 0.9), lambda: sem("c1", lost=True), "nothing_lost"),
    (lambda: vis("c1", 0.9), lambda: sem("c1", cov=0.1), "brief_coverage"),
])
def test_hard_gates_zero_the_score_and_route_a_fix(v, s, gate):
    # CORE-022: a repair is admitted only on measured evidence, so the mandatory evaluation is present
    d = pol.decide(pol.Policy(min_brief_coverage=0.35), plan_(), "c1", v(), s(), can_revise=True,
                   evaluation=ok_eval("c1"))
    assert d.gates[gate] is False and d.score == 0 and d.verdict == "revise"
    assert d.next_action.route_to == "creative"


def test_reject_when_no_revision_allowed():
    d = pol.decide(pol.Policy(), plan_(), "c1", vis("c1", 0.3), sem("c1", cov=0.4), can_revise=False)
    assert d.verdict == "reject"


def test_report_for_other_candidate_is_refused():
    with pytest.raises(ValueError):
        pol.decide(pol.Policy(), plan_(), "c1", vis("c2", 0.9), sem("c1"), can_revise=True)


def test_small_visual_issue_goes_to_vision_when_it_suggested_an_edit():
    v = VisualReport(candidate_id="c1", checks=[VisualCheck(name="exposure", score=0.3, severity="warn")],
                     suggested_edits=[{"op": "regrade", "params": {"ev": 0.5}, "expected_effect": "brighter"}])
    d = pol.decide(pol.Policy(), plan_(), "c1", v, sem("c1"), can_revise=True, evaluation=ok_eval("c1"))
    assert d.next_action.route_to == "vision"


def _pass_eval(*, candidate, plan, **kw):
    from eval_fixtures import bound_report
    return bound_report(candidate, plan)


def _mods(**over):
    # legacy loop mechanics (rollback, timeouts, routing): mandatory evaluation stubbed to PASS here;
    # the real evaluation of stub output is covered in test_quality_gates.py
    m = dict(render=stub_render, measure_visual=stub_measure_visual, apply_visual=None, repair_semantic=None,
             measure_semantic=stub_measure_semantic, sources={}, evaluate=_pass_eval)
    m.update(over)
    return Modules(**m)


def _planner(**kw):
    return template_plan(kw["brief"], seed=1)


def test_end_to_end_writes_video_and_trace(tmp_path):
    res = asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(), tmp_path, budget_s=120))
    assert res.final_video.exists() and res.final_video.stat().st_size > 1000
    t = json.loads(res.trace_path.read_text())
    for k in ("brief", "output_video", "started_at", "finished_at", "steps"):
        assert t[k]
    assert {"plan", "render", "decide", "package"} <= {s["name"] for s in t["steps"]}
    assert all(s["duration_ms"] is not None for s in t["steps"])


def test_rollback_to_best_when_revisions_get_worse(tmp_path):
    def worse_each_round(*, candidate, **kw):
        return vis(candidate.candidate_id, 0.6 - 0.15 * candidate.round)

    res = asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(measure_visual=worse_each_round,
                                measure_semantic=lambda candidate, **kw: sem(candidate.candidate_id, eng=0.4)),
                                tmp_path, budget_s=120))
    t = json.loads(res.trace_path.read_text())
    first = t["lineage"][0]["candidate"]["candidate_id"]
    assert t["final"]["candidate_id"] == first and "rollback" in t["final"]["why"]


def test_broken_evaluator_does_not_kill_the_run(tmp_path):
    def boom(**kw):
        raise RuntimeError("model down")

    res = asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(measure_semantic=boom), tmp_path, budget_s=120))
    assert res.final_video.exists()
    t = json.loads(res.trace_path.read_text())
    assert any("model down" in r for l in t["lineage"] for r in l["decision"]["reasons"])


def test_no_revision_without_time(tmp_path):
    # Until EXE-002 was fixed the first render had no deadline, so a 1 s budget still produced a round.
    # Now every stage is bounded: give the run time for exactly one ~3 s round and check that no
    # revision starts when another round cannot fit.
    import time as _t

    def slow_render(**kw):
        _t.sleep(3.0)
        return stub_render(**kw)

    res = asyncio.run(run_brief(read_brief(BRIEF), _planner,
                                _mods(render=slow_render,
                                      measure_visual=lambda candidate, **kw: vis(candidate.candidate_id, 0.2)),
                                tmp_path, budget_s=10))
    assert res.rounds == 1 and res.final_video.exists()
    assert res.state == "REJECTED_BEST_AVAILABLE" and not res.success


def test_crashed_evaluator_never_wins_rollback(tmp_path):
    def flaky(*, candidate, **kw):
        if candidate.round > 0:
            raise RuntimeError("vision down")
        return vis(candidate.candidate_id, 0.5)

    res = asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(measure_visual=flaky,
                                measure_semantic=lambda candidate, **kw: sem(candidate.candidate_id, eng=0.4)),
                                tmp_path, budget_s=120))
    t = json.loads(res.trace_path.read_text())
    assert t["final"]["candidate_id"] == t["lineage"][0]["candidate"]["candidate_id"]


def test_coverage_gate_is_off_by_default():
    d = pol.decide(pol.Policy(), plan_(), "c1", vis("c1", 0.9), sem("c1", cov=0.1), can_revise=True)
    assert d.gates["brief_coverage"] is True


def test_hung_measure_times_out_and_run_still_packages(tmp_path, monkeypatch):
    import time as _t
    import core.pipeline as pl
    monkeypatch.setattr(pl, "MEASURE_TIMEOUT_S", 1.0)

    def hang(**kw):
        _t.sleep(5)

    res = asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(measure_semantic=hang), tmp_path, budget_s=60,
                                policy=pol.Policy(max_rounds=0)))
    assert res.final_video.exists()
    t = json.loads(res.trace_path.read_text())
    assert any("Timeout" in r for l in t["lineage"] for r in l["decision"]["reasons"])


def test_checkpoint_written_after_each_round(tmp_path):
    seen = []

    def render_and_peek(**kw):
        seen.append((tmp_path / "02-nike" / "final.mp4").exists())
        return stub_render(**kw)

    asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(render=render_and_peek), tmp_path, budget_s=120,
                          policy=pol.Policy(max_rounds=2, accept_at=0.99)))
    assert seen[0] is False and all(seen[1:])


def test_drifted_element_is_regenerated_not_locked_by_semantic_repair(tmp_path):
    # QUA-006: semantic.repair locks the tracked object and replaces the rest, so a DRIFTED (wrong) object
    # must not be routed there; Creative regenerates the affected shots from the reference instead.
    d = pol.decide(pol.Policy(), plan_(), "c1", vis("c1", 0.9),
                   SemanticReport(candidate_id="c1", reference_id="b", brief_coverage=0.9, engagement=0.3,
                                  preservation=[Preservation(element="swoosh", score=0.5, status="drifted")]),
                   can_revise=True, evaluation=ok_eval("c1"))
    assert d.next_action.route_to == "creative" and d.next_action.targets == ["swoosh"]
    calls = []

    def repair(**kw):
        calls.append("repair")
        raise RuntimeError("must not be called")

    def drift(*, candidate, **kw):
        return SemanticReport(candidate_id=candidate.candidate_id, reference_id="b", brief_coverage=0.9, engagement=0.3,
                              preservation=[Preservation(element="swoosh", score=0.5, status="drifted")])

    res = asyncio.run(run_brief(read_brief(BRIEF), _planner, _mods(repair_semantic=repair, measure_semantic=drift),
                                tmp_path, budget_s=120, policy=pol.Policy(max_rounds=1)))
    t = json.loads(res.trace_path.read_text())
    assert calls == [] and res.rounds == 2
    assert [s["name"] for s in t["steps"] if s["name"] in ("render", "repair_semantic")] == ["render", "render"]

@pytest.mark.parametrize("stage", ["measure_visual", "measure_semantic", "evaluate"])
@pytest.mark.parametrize("bad", [None, {"unexpected": "response"}])
def test_malformed_evaluator_result_preserves_completed_video(tmp_path, stage, bad):
    async def malformed(**kwargs):
        return bad
    res = asyncio.run(run_brief(read_brief(BRIEF), _planner,
        _mods(**{stage: malformed}), tmp_path, policy=pol.Policy(max_rounds=0), budget_s=120))
    assert res.final_video is not None and res.final_video.is_file()
    trace = json.loads(res.trace_path.read_text())
    assert trace["lineage"]
    if stage == "evaluate":
        assert not res.success
        assert trace["lineage"][0]["evaluation"] is None
    else:
        field = "visual" if stage == "measure_visual" else "semantic"
        assert trace["lineage"][0][field] is None
    assert trace["final"]["candidate_id"] == trace["lineage"][0]["candidate"]["candidate_id"]


@pytest.mark.parametrize("stage,report", [
    ("measure_visual", VisualReport(candidate_id="another-cut", checks=[])),
    ("measure_semantic", sem("another-cut")),
])
def test_wrong_candidate_evidence_preserves_completed_video(tmp_path, stage, report):
    async def wrong_candidate(**kwargs):
        return report
    result = asyncio.run(run_brief(read_brief(BRIEF), _planner,
        _mods(**{stage: wrong_candidate}), tmp_path, policy=pol.Policy(max_rounds=0), budget_s=120))
    assert result.final_video is not None and result.final_video.is_file()
    trace = json.loads(result.trace_path.read_text())
    assert trace["lineage"][0]["visual" if stage == "measure_visual" else "semantic"] is None
