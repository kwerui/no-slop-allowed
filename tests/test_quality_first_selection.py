"""Quality-first candidate search: after an eligible cut is accepted the run keeps generating fresh full cuts
(deliberate replicates) up to `min_candidates`, then chooses the strongest ELIGIBLE one by the shared advisory
artistic rubric. Mandatory correctness always wins: an ineligible cut is never chosen over an eligible one.
Offline: stub renderer, scripted evaluation reports (no provider, nothing spent)."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from agent.planner import read_brief, template_plan
from core import policy as pol
from core.modules import Modules, stub_measure_semantic, stub_measure_visual, stub_render
from core.pipeline import run_brief
from core.schemas import (ArtisticObservation, CheckResult, EvaluationReport, Preservation, SemanticReport,
                          VisualCheck, VisualReport)
from rendering.tools import find_tool

BRIEF_PATH = Path(__file__).parent.parent / "briefs" / "02-nike.md"
pytestmark = pytest.mark.skipif(find_tool("ffmpeg") is None, reason="ffmpeg not available")


def _planner(**kw):
    return template_plan(kw["brief"], seed=1)


def _run(tmp_path, *, scores, eligible, min_candidates, max_rounds):
    """scores/eligible: per render order (first cut, replicate c2, replicate c3...)."""
    renders: list = []

    def render(*, replicate_id=None, **kw):
        renders.append(replicate_id)
        return stub_render(**kw)

    def evaluate(*, candidate, plan, **kw):
        from core.evaluation import plan_hash
        i = len([r for r in renders]) - 1
        digest = hashlib.sha256(Path(candidate.asset_uri).read_bytes()).hexdigest()
        state = "PASS" if eligible[i] else "FAIL"
        return EvaluationReport(
            kind="advertisement", subject_uri=candidate.asset_uri, subject_sha256=digest,
            candidate_id=candidate.candidate_id, plan_id=plan.plan_id, plan_hash=plan_hash(plan),
            evaluator_version="fixture-1",
            checks=[CheckResult(check_id="action:s1", family="action", mandatory=True, state=state)],
            artistic=[ArtisticObservation(dimension=d, score=scores[i], source="model_prediction",
                                          rationale="fixture") for d in ("originality", "visual_composition")])

    mods = Modules(render=render, measure_visual=lambda candidate, **kw: VisualReport(
                       candidate_id=candidate.candidate_id, checks=[VisualCheck(name="composition", score=0.95)]),
                   measure_semantic=lambda candidate, **kw: SemanticReport(
                       candidate_id=candidate.candidate_id, reference_id="b", brief_coverage=1.0, engagement=1.0,
                       preservation=[Preservation(element="x", score=1, status="kept")]),
                   apply_visual=None, repair_semantic=None, evaluate=evaluate, sources={})
    res = asyncio.run(run_brief(read_brief(BRIEF_PATH), _planner, mods, tmp_path, budget_s=300,
                                policy=pol.Policy(max_rounds=max_rounds, min_candidates=min_candidates)))
    return res, json.loads(res.trace_path.read_text()), renders


def test_first_eligible_cut_is_not_settled_for_and_the_strongest_eligible_wins(tmp_path):
    res, t, renders = _run(tmp_path, scores=[2.0, 4.5, 3.0], eligible=[True, True, True],
                           min_candidates=3, max_rounds=3)
    assert renders == [None, "c2", "c3"]                       # two deliberate fresh full cuts after the accept
    cands = [row["candidate"]["candidate_id"] for row in t["lineage"]]
    sel = t["notes"]["selection"] if "notes" in t else t["selection"]
    assert sel["candidates"] == cands and sel["chosen"] == cands[1]
    assert "model_prediction" in sel["basis"]
    assert t["final"]["candidate_id"] == cands[1] and t["final"]["why"] == "accepted"
    assert all(Path(row["candidate"]["asset_uri"]).exists() for row in t["lineage"])   # every cut preserved


def test_artistic_score_never_lifts_an_ineligible_cut(tmp_path):
    res, t, renders = _run(tmp_path, scores=[2.0, 5.0], eligible=[True, False], min_candidates=2, max_rounds=1)
    cands = [row["candidate"]["candidate_id"] for row in t["lineage"]]
    assert renders == [None, "c2"]
    assert t["final"]["candidate_id"] == cands[0]              # the eligible 2.0 beats the ineligible 5.0


def test_default_single_candidate_behaviour_is_unchanged(tmp_path):
    res, t, renders = _run(tmp_path, scores=[3.0], eligible=[True], min_candidates=1, max_rounds=3)
    assert renders == [None] and len(t["lineage"]) == 1


def test_weak_scene_is_regenerated_alone_and_strong_scenes_are_kept():
    from core.policy import route
    from core.schemas import Plan, Shot
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=6, shots=[
        Shot(shot_id="s1", duration_s=3, description="a"), Shot(shot_id="s2", duration_s=3, description="b")])
    visual = VisualReport(candidate_id="c", checks=[
        VisualCheck(name="slop:s1", score=0.92, severity="warn", evidence="clean. FIX: none"),
        VisualCheck(name="slop:s2", score=0.35, severity="warn", evidence="waxy skin. FIX: natural skin texture")])
    action = route(plan, visual, None, {"visual": 0.6, "brief_coverage": 0.9, "preservation": 0.9,
                                        "engagement": 0.9})
    (target,) = action.repair_targets
    assert target.shot_ids == ["s2"] and target.stage == "keyframe" and not target.full_cut
    assert "natural skin texture" in target.instructions
