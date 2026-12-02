"""HAPE end-to-end through the Core pipeline (HAPE-029), real-clip trims (HAPE-024), unexpected text (HAPE-025) and
the separated correctness / artistic / marketing preference axes (HAPE-019). Fake provider and fixture verdicts:
media bytes, renders and decisions are real; nothing is a quality claim."""
import asyncio
from pathlib import Path

import pytest

from core.schemas import ArtisticObservation, CheckResult, EvaluationReport, RepairTarget, UsableInterval
from creative.experiments.hape_offline import make_clip
from creative.experiments.hape_offline_e2e import run_scenario

KLING = "fal-ai/kling-video/v2.5-turbo/pro/image-to-video"
FLUX = "fal-ai/flux-2/edit"


@pytest.mark.parametrize("name", ["improved", "regressed"])
def test_hape_029_core_pipeline_runs_plan_hape_render_evidence_scoped_child_and_selection(tmp_path, name):
    r = asyncio.run(run_scenario(tmp_path, name))
    assert r["paid_transport"] is False and r["spend_usd"] == 0 and r["success"] is False
    assert r["generation_calls"] == [FLUX, KLING, KLING]          # Core's repair regenerated motion only
    versions = r["prompt_versions"]
    assert [(v["stage"], bool(v["parent_hash"])) for v in versions] == [("keyframe", False), ("motion", False),
                                                                       ("motion", True)]
    parent_id, child_id = r["candidates"]
    if name == "improved":
        assert r["final_candidate"] == child_id
        assert r["preference"]["correctness"] == "chosen_child" == r["preference"]["decision"]
        assert r["correctness_pairs"] == 1
    else:
        assert r["final_candidate"] == parent_id and r["state"] == "ROLLBACK_BEST_MEASURED"
        assert r["preference"]["decision"] == "tie" and r["correctness_pairs"] == 0
    assert r["preference"]["marketing"] == "not_measured"


def test_hape_024_real_clip_complete_action_survives_the_trim(tmp_path):
    from core.clip_checks import decode_proxy, localize_action, measure_pairs, summarize
    from core.schemas import Shot
    from creative.production import select_interval
    clip = make_clip(tmp_path / "static_then_move.mp4", 3, seconds=5, static_until=3.5)
    s = summarize(measure_pairs(decode_proxy(clip, 160, 90, timeout_s=60)))
    check = localize_action(CheckResult(check_id="action:s1", family="action", mandatory=True, state="PASS"), s)
    lo, hi = check.observed["action_range_s"]
    assert lo >= 3.0                                              # the measured action is late in the real clip
    shot = Shot(shot_id="s1", duration_s=3, description="x", modality="generated_video", motion_requirement="subject")
    report = EvaluationReport(kind="clip", subject_uri=str(clip), checks=[check], usable_intervals=[
        UsableInterval(start_s=0, end_s=5, action_state="PASS", action_evidence="Core optical-flow localization")])
    start = select_interval(shot, 5, report)
    assert start <= lo and start + shot.duration_s >= hi and start > 0      # a naive 0-3 s trim would drop it
    sampled = report.model_copy(update={"checks": [check.model_copy(update={"observed": {}})]})
    with pytest.raises(ValueError, match="No continuous usable"):
        select_interval(shot, 5, sampled)                         # sampled time alone cannot certify a crop


def test_hape_025_unexpected_text_without_overlays_is_admitted_bounded_and_repairable():
    from core.requirements import ocr_sample_plan, unexpected_text_checks
    from core.schemas import Plan, Shot
    from creative.prompt_engine.repair import bind_target, propose_patch
    from core.evaluation import TextRead
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=4, shots=[
        Shot(shot_id="s1", duration_s=2, description="red bottle on a table", modality="generated_video",
             action="bottle turns", motion_requirement="subject"),
        Shot(shot_id="s2", duration_s=2, description="red bottle close", modality="generated_video",
             action="bottle turns", motion_requirement="subject")])
    admitted, refused = ocr_sample_plan(plan, max_frames=1)
    assert admitted == [1.0] and refused == [3.0]                 # no overlays, still sampled, bounded
    checks = {c.check_id: c for c in unexpected_text_checks(plan, [TextRead(text="SNEKRZ", time_s=1.0)], None)}
    assert checks["text:unexpected@s1"].state == "FAIL" and checks["text:unexpected@s2"].state == "NOT_VERIFIED"
    report = EvaluationReport(kind="advertisement", subject_uri="cut.mp4", subject_sha256="a" * 64,
                              checks=list(checks.values()))
    from creative.prompt_engine.expand import structure_prompt
    from creative.prompt_engine import extract_atoms
    from core.config import ExecutionConfig
    from core.schemas import Brief
    brief = Brief(brief_id="b", path="x", title="t", text="A red bottle turns on a table.")
    intent = extract_atoms(brief, plan)
    v = structure_prompt(intent=intent, plan=plan, shot=plan.shots[0], stage="motion",
                         config=ExecutionConfig(hape_enabled=True), run_id="r")
    target = bind_target(RepairTarget(shot_ids=["s1"], stage="motion"), report, shot_id="s1", stage="motion")
    patch = propose_patch(v, plan=plan, shot=plan.shots[0], target=target, report=report)
    assert target.defect_ids == ["text:unexpected@s1"]
    assert "no generated lettering" in patch.replacements["components.continuity"] and "SNEKRZ" not in str(patch)
    with pytest.raises(ValueError, match="no measured"):
        bind_target(RepairTarget(shot_ids=["s2"], stage="motion"), report, shot_id="s2", stage="motion")


# ── preference axes ───────────────────────────────────────────────────────────────────────────────────

def _pair():
    from tests.hape_fixtures import manifest, plan, version
    from creative.prompt_engine.schemas import PromptComponent
    p = plan(); m = manifest(p=p); v = version(m, p)
    from core.lineage import canonical_hash
    c = v.model_copy(update={"parent_hash": v.content_hash(), "components": [
        *v.components[:2], PromptComponent(name="motion", origin="repair",
                                           text=v.components[2].text + "; performed clearly and completely")]})
    return p, v, c


def _rep(media, p, cand, score, source, states=None):
    from tests.hape_fixtures import report
    from core.lineage import canonical_hash
    r = report(media, canonical_hash(p), candidate=cand, checks=("fact:x",), states=states or {"fact:x": "PASS"})
    return r.model_copy(update={"artistic": [ArtisticObservation(dimension=d, score=score, source=source,
                                                                 rationale="FIXTURE") for d in ("visual_composition", "editing_rhythm")]})


CTX = {"parent_media_sha256": "a" * 64, "child_media_sha256": "b" * 64, "brief_sha256": "3" * 64,
       "profile_id": "kling", "experiment_id": "exp1", "replicate_id": "r1"}


@pytest.mark.parametrize("source", ["model_prediction", "human_review"])
def test_artistic_improvement_between_equally_correct_candidates_is_not_flattened_to_a_tie(source):
    from core.evaluation import compare_candidates
    from creative.prompt_engine.preferences import export_pairs, record_preference
    p, v, c = _pair()
    parent, child = _rep("a" * 64, p, "c1", 3, source), _rep("b" * 64, p, "c2", 4.5, source)
    comparison = compare_candidates([parent, child])
    assert comparison.winner_id == "c2" and comparison.artistic_basis["source"] == source
    ctx = {**CTX, **({"human_review": "reviewed", "reviewer_ids": ["rev1", "rev2"]} if source == "human_review" else {})}
    rec = record_preference(v, c, comparison=comparison, evidence=(parent, child), experiment_context=ctx)
    assert (rec.correctness, rec.artistic, rec.decision) == ("tie", "chosen_child", "chosen_child")
    assert rec.artistic_source == source and rec.marketing == "not_measured" and "advisory" in rec.reason
    assert export_pairs([rec]) == []                              # never presented as correctness
    art = export_pairs([rec], axis="artistic", artistic_sources=(source,))
    assert art and art[0]["axis"] == "artistic" and art[0]["advisory"] is True and art[0]["source"] == source
    assert (export_pairs([rec], axis="artistic") != []) == (source == "human_review")   # humans by default only


def test_correctness_outranks_artistic_and_marketing_needs_audience_evidence():
    from core.evaluation import compare_candidates
    from creative.prompt_engine.preferences import record_preference
    from creative.prompt_engine.schemas import PreferenceRecord
    p, v, c = _pair()
    parent = _rep("a" * 64, p, "c1", 5, "model_prediction", {"fact:x": "FAIL"})
    child = _rep("b" * 64, p, "c2", 2, "model_prediction", {"fact:x": "PASS"})
    rec = record_preference(v, c, comparison=compare_candidates([parent, child]), evidence=(parent, child),
                            experiment_context=CTX)
    assert (rec.correctness, rec.artistic, rec.decision) == ("chosen_child", "not_assessed", "chosen_child")
    data = rec.model_dump()
    with pytest.raises(ValueError, match="marketing"):
        PreferenceRecord.model_validate({**data, "marketing": "chosen_child"})
    with pytest.raises(ValueError, match="human artistic"):
        PreferenceRecord.model_validate({**data, "correctness": "tie", "artistic": "chosen_child",
                                         "artistic_source": "human_review", "artistic_dimensions": ["editing_rhythm"]})
    with pytest.raises(ValueError, match="identical mandatory"):
        PreferenceRecord.model_validate({**data, "artistic": "chosen_parent", "artistic_source": "model_prediction",
                                         "artistic_dimensions": ["editing_rhythm"]})
