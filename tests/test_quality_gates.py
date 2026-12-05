"""Mandatory quality gates and minimal safe routing (QUA-001..005, QUA-006/007, QUA-012), replaying the
05_QUALITY_REPAIR reproduction cases against the 2.1 policy. Offline; ffmpeg-generated media only."""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from agent.planner import read_brief, template_plan
from core import policy as pol
from core.evaluation import TextRead, evaluate_advertisement
from core.modules import Modules, stub_measure_semantic, stub_measure_visual, stub_render
from core.pipeline import run_brief
from core.schemas import (BriefFact, Candidate, CheckResult, CorrectionSuggestion, EvaluationReport, OverlaySpec,
                          Plan, Preservation, RepairTarget, SemanticReport, Shot, VisualCheck, VisualReport)
from rendering.tools import find_tool

FFMPEG = find_tool("ffmpeg")
BRIEF_PATH = Path(__file__).parent.parent / "briefs" / "02-nike.md"
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not available")

SHOT = Shot(shot_id="s1", duration_s=2.0, description="shoe rotates", camera="", modality="generated_video",
            motion_requirement="subject", action="the shoe rotates", audio="beat",
            overlays=[OverlaySpec(overlay_id="o1", text="$4,000 in prizes", fact_ids=["fact:prize"])])
PLAN = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2.0, must_keep=["shoe", "logo"],
            shots=[SHOT], facts=[BriefFact(fact_id="fact:prize", value="$4,000 in prizes", source_id="brief")])


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    d = tmp_path_factory.mktemp("cut")
    p = d / "cut.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(p)], check=True, timeout=60)
    return p


def vis(cid="c", score=1.0, checks=None):
    return VisualReport(candidate_id=cid, checks=checks if checks is not None else [VisualCheck(name="composition",
                                                                                                score=score)])


def sem(cid="c", coverage=1.0, pres=None, **extra):
    r = SemanticReport(candidate_id=cid, reference_id="b", brief_coverage=coverage, engagement=1.0,
                       preservation=pres if pres is not None else [Preservation(element="shoe", score=1, status="kept"),
                                                                   Preservation(element="logo", score=1, status="kept")])
    return r.model_copy(update=extra) if extra else r


CLIP_SHA = "c" * 64            # the clip report is bound to the candidate's motion asset bytes (CORE-027)
ANCHOR_SHA = "a" * 64          # the motion asset's approved keyframe (source_hashes / provenance:keyframe)


def clip_pass():
    from core.evaluation import EVALUATOR_VERSION, plan_hash
    # bound to the requirements and evaluator it judged (BUG-21)
    return EvaluationReport(kind="clip", subject_uri="clip.mp4", shot_ids=["s1"], plan_id="p",
                            plan_hash=plan_hash(PLAN), evaluator_version=EVALUATOR_VERSION,
                            subject_sha256=CLIP_SHA, checks=[
        # D2: complete generated-motion inventory including the measured anchor
        *[CheckResult(check_id=cid, family=fam, mandatory=True, state="PASS",
                      observed={"keyframe_sha256": ANCHOR_SHA} if fam == "provenance" else {})
          for cid, fam in (("technical:decode", "technical"), ("delivery:aspect", "delivery"),
                           ("delivery:duration", "delivery"), ("provenance:keyframe@s1", "provenance"),
                           ("temporal:single_take@s1", "temporal"))],
        CheckResult(check_id="action:s1", family="action", mandatory=True, state="PASS"),
        CheckResult(check_id="deformation:s1", family="deformation", mandatory=True, state="PASS")])


def decide_with(cut, v=None, s=None, *, reads=(TextRead("$4,000 in prizes", 0.9, time_s=1.0),), err=None,
                cand_update=None, shots=None):
    from core.schemas import MediaAsset
    # a revision (parent "c0"): must_keep preservation applies to revisions (SEM-001)
    cand = Candidate(candidate_id="c", brief_id="b", plan_id="p", asset_uri=str(cut), parent_id="c0",
                     assets=[MediaAsset(asset_id="m1", shot_id="s1", stage="motion", uri="clip.mp4", sha256=CLIP_SHA,
                                        actual_media_type="video", source_hashes=[ANCHOR_SHA], keyframe_asset_id="k1",
                                        conditioning={"input_hashes": [ANCHOR_SHA], "input_ids": ["asset:k1"]})])
    if cand_update:
        cand = cand.model_copy(update=cand_update)
    ev = evaluate_advertisement(candidate=cand, plan=PLAN, visual=v, semantic=s,
                                text_reads=list(reads) if reads is not None else None, text_error=err,
                                shot_reports=[clip_pass()] if shots is None else shots)
    return pol.decide(pol.Policy(), PLAN, "c", v, s, can_revise=True, evaluation=ev), ev


def test_complete_evidence_is_accepted_at_unchanged_threshold(cut):
    d, ev = decide_with(cut, vis(), sem())
    assert ev.verdict == "PASS" and d.verdict == "accept" and pol.Policy().accept_at == 0.72


# ── 05_QUALITY_REPAIR reproduction cases: none may be certified any more ───────────────────────
@pytest.mark.parametrize("case", [
    "missing_both", "missing_semantics", "missing_vision", "empty_vision", "preservation_missing",
    "required_logo_unreported", "brief_coverage_0_3_with_missing_logo", "currency_ocr_similarity",
    "ocr_error_policy", "semantic_critical_finding_ignored", "technical_qc_false_accepted",
    "required_motion_still", "stale_candidate_hash"])
def test_audit_cases_never_certify(cut, case):
    v, s, reads, err, upd, shots = vis(), sem(), [TextRead("$4,000 in prizes", 0.9, time_s=1.0)], None, None, None
    if case == "missing_both":
        v = s = None
    elif case == "missing_semantics":
        s = None
    elif case == "missing_vision":
        v = None
    elif case == "empty_vision":
        v = vis(checks=[])
    elif case == "preservation_missing":
        s = sem(pres=[])
    elif case == "required_logo_unreported":
        s = sem(pres=[Preservation(element="shoe", score=1, status="kept")])
    elif case == "brief_coverage_0_3_with_missing_logo":
        s = sem(coverage=0.3, pres=[Preservation(element="shoe", score=1, status="kept")])
    elif case == "currency_ocr_similarity":
        reads = [TextRead("£4,000 in prizes", 0.95, time_s=1.0)]
    elif case == "ocr_error_policy":
        reads, err = None, "RuntimeError: OCR backend down"
    elif case == "semantic_critical_finding_ignored":
        s = sem(creative_findings=[{"shot_id": "s1", "timestamp_seconds": 1.0, "category": "product_identity",
                                    "severity": "fail", "confidence": 0.99, "evidence": "logo mirrored",
                                    "suggested_correction": "restore logo"}])
    elif case == "technical_qc_false_accepted":
        upd = {"params": {"render": {"qc": {"technical_pass": False, "checks": [{"name": "pix_fmt", "passed": False}]}}}}
    elif case == "required_motion_still":
        shots = [EvaluationReport(kind="clip", subject_uri="clip.mp4", shot_ids=["s1"], checks=[
            CheckResult(check_id="action:s1", family="action", mandatory=True, state="FAIL",
                        defects=["no subject motion"],
                        suggestion=CorrectionSuggestion(operation="regenerate_motion",
                                                        target=RepairTarget(shot_ids=["s1"], stage="motion")))])]
    elif case == "stale_candidate_hash":
        upd = {"sha256": "0" * 64}
    d, ev = decide_with(cut, v, s, reads=reads, err=err, cand_update=upd, shots=shots)
    assert d.verdict != "accept" and d.gates["mandatory_checks"] is False, (case, ev.verdict)
    assert ev.verdict in ("FAIL", "NOT_VERIFIED")


def test_artistic_or_q_score_cannot_compensate_a_factual_failure(cut):
    d, ev = decide_with(cut, vis(score=1.0), sem(), reads=[TextRead("£4,000 in prizes", 0.99, time_s=1.0)])
    assert ev.verdict == "FAIL" and d.verdict == "revise" and d.score > 0.9


# ── routing ────────────────────────────────────────────────────────────────────────────────────
def test_wrong_currency_routes_to_overlay_rerender_for_that_shot_only(cut):
    d, _ = decide_with(cut, vis(), sem(), reads=[TextRead("£4,000 in prizes", 0.99, time_s=1.0)])
    na = d.next_action
    assert na.route_to == "creative" and [t.stage for t in na.repair_targets] == ["overlay"]
    assert na.repair_targets[0].shot_ids == ["s1"] and not na.repair_targets[0].full_cut


def test_missing_evidence_routes_to_remeasure_not_generation(cut):
    d, _ = decide_with(cut, None, sem())
    assert d.next_action.route_to == "remeasure" and d.next_action.repair_targets == []
    d2 = pol.decide(pol.Policy(), PLAN, "c", vis(), sem(), can_revise=True, evaluation=None, can_remeasure=False)
    assert d2.verdict == "reject" and d2.next_action is None          # keep the candidate, uncertified


def _fail(check_id, **sug):
    return CheckResult(check_id=check_id, family="identity", mandatory=True, state="FAIL", shot_ids=sug.pop("shots", []),
                       suggestion=CorrectionSuggestion(**sug) if sug else None)


def _ev(*checks):
    return EvaluationReport(kind="advertisement", subject_uri="x", candidate_id="c", checks=list(checks))


@pytest.mark.parametrize("check,why", [
    (_fail("identity@?", operation="restore_identity"), "ambiguous"),
    (_fail("x", operation="regenerate_motion", target=RepairTarget(shot_ids=["s9"], stage="motion")), "unknown shot"),
    (_fail("x", operation="regenerate_shot", target=RepairTarget(stage="full_cut", full_cut=True)), "never chosen"),
    (_fail("x"), "no supported correction"),
])
def test_unsafe_or_ambiguous_corrections_keep_the_candidate(check, why):
    d = pol.decide(pol.Policy(), PLAN, "c", vis(), sem(), can_revise=True, evaluation=_ev(check))
    assert d.verdict == "reject" and d.next_action is None
    assert any(why in r for r in d.reasons)


def test_identity_failure_is_localised_to_its_shot():
    plan2 = PLAN.model_copy(update={"shots": [SHOT, SHOT.model_copy(update={"shot_id": "s2"})], "duration_s": 4})
    ev = _ev(_fail("identity@s2", operation="restore_identity", shots=["s2"]))
    d = pol.decide(pol.Policy(), plan2, "c", vis(), sem(), can_revise=True, evaluation=ev)
    t = d.next_action.repair_targets
    assert d.next_action.route_to == "creative" and t[0].shot_ids == ["s2"] and t[0].stage == "motion"
    assert "keep every other shot unchanged (s1)" in d.next_action.instructions


def test_whole_cut_audio_fix_is_allowed_but_not_whole_cut_video():
    audio = _fail("audio:present", operation="remix_audio", target=RepairTarget(stage="audio", full_cut=True))
    d = pol.decide(pol.Policy(), PLAN, "c", vis(), sem(), can_revise=True, evaluation=_ev(audio))
    assert d.next_action.repair_targets[0].stage == "audio"


# ── pipeline ───────────────────────────────────────────────────────────────────────────────────
def _mods(**over):
    m = dict(render=stub_render, measure_visual=stub_measure_visual, apply_visual=None, repair_semantic=None,
             measure_semantic=stub_measure_semantic, sources={})
    m.update(over)
    return Modules(**m)


def _planner(**kw):
    return template_plan(kw["brief"], seed=1)


def test_stub_run_is_evaluated_and_never_certified(tmp_path):
    res = asyncio.run(run_brief(read_brief(BRIEF_PATH), _planner, _mods(), tmp_path, budget_s=120,
                                policy=pol.Policy(max_rounds=1)))
    t = json.loads(res.trace_path.read_text())
    ev = [s for s in t["steps"] if s["name"] == "evaluate"]
    assert ev and ev[0]["outputs"]["verdict"] in ("FAIL", "NOT_VERIFIED")
    assert res.state != "ACCEPTED" and not res.success and res.final_video.exists()
    assert t["lineage"][0]["evaluation"]["subject_sha256"]


def test_failed_evaluator_triggers_one_remeasure_without_rendering(tmp_path):
    renders, evals = [], []

    def render(**kw):
        renders.append(1)
        return stub_render(**kw)

    def evaluate(**kw):
        evals.append(1)
        raise TimeoutError("vlm down")

    # strong legacy reports: the ONLY problem is the missing mandatory evaluation
    good = dict(measure_visual=lambda candidate, **kw: vis(candidate.candidate_id, 0.95),
                measure_semantic=lambda candidate, **kw: sem(candidate.candidate_id))
    res = asyncio.run(run_brief(read_brief(BRIEF_PATH), _planner, _mods(render=render, evaluate=evaluate, **good),
                                tmp_path, budget_s=120, policy=pol.Policy(max_rounds=3)))
    t = json.loads(res.trace_path.read_text())
    names = [s["name"] for s in t["steps"] if s["name"] in ("render", "remeasure")]
    assert renders == [1] and evals == [1, 1] and names == ["render", "remeasure"]
    assert res.state != "ACCEPTED"
    assert t["lineage"][-1]["decision"]["verdict"] == "reject"
