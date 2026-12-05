import json
from types import SimpleNamespace

import pytest


def test_duplicate_vlm_ids_cannot_erase_a_failure():
    from core.analyzers import _judgement, _parse
    rows = [{"id": 0, "holds": False, "confidence": .95, "evidence": "The bag is deformed."},
            {"id": "0", "holds": True, "confidence": .95, "evidence": "The bag is intact."}]
    assert _judgement(_parse(json.dumps({"answers": rows})).get("0"), "fixture").state == "NOT_VERIFIED"
    assert _judgement(_parse(json.dumps({"answers": rows[1:]})).get("0"), "fixture").state == "PASS"


@pytest.mark.parametrize("change", [{"evidence": {"unrelated": True}}, {"confidence": True}])
def test_malformed_vlm_evidence_cannot_pass(change):
    from core.analyzers import _judgement
    control = {"holds": True, "confidence": .9, "evidence": "The original clasp is intact."}
    assert _judgement({**control, **change}, "fixture").state == "NOT_VERIFIED"
    assert _judgement(control, "fixture").state == "PASS"


@pytest.mark.parametrize("change", [{"coverage": True}, {"frame_observations": [{"frame_index": 999999}]},
                                    {"frame_observations": [{"frame_index": False}]}])
def test_semantic_coverage_requires_real_sample_indices(tmp_path, change):
    from core.fileops import sha256_file
    from semantic.core_adapter import MeasurementUnavailable, _multimodal_evidence
    path = tmp_path / "subject.mp4"; path.write_bytes(b"fixture")
    candidate = SimpleNamespace(asset_uri=str(path))
    control = {"source_sha256": sha256_file(path), "evidence": "The clasp is visible.", "coverage": .9,
               "creative_sampled_frames": [{"frame_index": i} for i in (0, 30, 60)],
               "frame_observations": [{"frame_index": 30}]}
    with pytest.raises(MeasurementUnavailable):
        _multimodal_evidence(candidate, {**control, **change})
    assert _multimodal_evidence(candidate, control)[0] == .9


def test_semantic_sampling_rejects_source_replaced_during_inference(media, tmp_path):
    from shutil import copyfile
    from core.schemas import Brief, Candidate, Plan
    from semantic.multimodal import analyze_video
    from semantic.core_adapter import _multimodal_evidence
    path = tmp_path / "subject.mp4"; copyfile(media / "moving.mp4", path)
    candidate = Candidate(asset_uri=str(path), brief_id="b", plan_id="p")
    plan = Plan(plan_id="p", brief_id="b", concept="show motion", format="video", duration_s=2, shots=[])
    brief = Brief(brief_id="b", path="brief", title="motion", text="Show motion")

    class Client:
        def upload_file(self, path):
            return "https://fixture.invalid/sheet"

        def subscribe(self, endpoint, arguments):
            if self.replace:
                copyfile(media / "frozen.mp4", path)
            index = json.JSONDecoder().raw_decode(arguments["prompt"].split("frame_index from ", 1)[1])[0][0]
            return {"output": {"coverage": .9, "evidence": "Visible motion",
                                "frame_observations": [{"frame_index": index}]}}

    client = Client()
    client.replace = False
    report, _ = analyze_video(candidate=candidate, plan=plan, brief=brief, client=client)
    assert _multimodal_evidence(candidate, report)[0] == .9
    client.replace = True
    with pytest.raises(ValueError, match="source changed"):
        analyze_video(candidate=candidate, plan=plan, brief=brief, client=client)


from test_evaluation_contract import media  # noqa: E402,F401


@pytest.mark.parametrize("stage", ["keyframe", "motion"])
def test_production_requires_applicable_art_direction_and_end_state(stage):
    from core.evaluation import asset_required_checks, plan_hash
    from core.schemas import CheckResult, EvaluationReport, MediaAsset
    from creative.production import AssetRejected, validate_report
    from test_evaluation_contract import plan, shot
    s = shot(end_state="The bag is fully open.")
    p = plan(s, style="Dark studio and warm side light")
    asset = MediaAsset(shot_id=s.shot_id, stage=stage, uri="fixture", sha256="a"*64,
                       actual_media_type="video" if stage == "motion" else "image", source_hashes=["b"*64])
    required = {"technical:decode": "technical"}
    if stage == "motion":
        required["action:s1"] = "action"
        missing = "end_state:s1"
    else:
        required.update({"composition:subject_visible@s1": "composition", "artifact:severe@s1": "artifact"})
        missing = "composition:art_direction@s1"
    for cid in asset_required_checks(p, s, stage):
        if cid != missing:
            required.setdefault(cid, cid.split(":")[0].split("@")[0])
    r = EvaluationReport(kind="clip" if stage == "motion" else "keyframe", subject_uri=asset.uri,
                         subject_sha256=asset.sha256, shot_ids=[s.shot_id], plan_id=p.plan_id, plan_hash=plan_hash(p),
                         checks=[CheckResult(check_id=k, family=v, state="PASS", mandatory=True,
                             observed={"keyframe_sha256":"b"*64} if k.startswith("provenance:keyframe") else {})
                             for k,v in required.items()])
    with pytest.raises(AssetRejected, match=missing):
        validate_report(r, asset, s, p)
    good = CheckResult(check_id=missing, family="action" if stage == "motion" else "composition",
                       state="PASS", mandatory=True)
    assert validate_report(r.model_copy(update={"checks": [*r.checks, good]}), asset, s, p).eligible


def test_delivered_ending_uses_the_rendered_trim(media, tmp_path):
    from core.evaluation import Analyzers, Judgement, advertisement_inventory, evaluate_advertisement
    from core.schemas import Candidate
    from test_evaluation_contract import plan, shot
    s = shot(end_state="The bag is fully open.")
    p = plan(s)
    c = Candidate(asset_uri=str(media/"moving.mp4"), brief_id=p.brief_id, plan_id=p.plan_id,
                  params={"render":{"reports":{"timeline":{"fps":24, "video_track":[
                      {"shot_id":"s1", "timeline_in":0, "duration_ticks":24}]}}}})
    def inspect(frames, questions, deadline=None):
        assert frames[-1][0] < 1
        return {q.question_id: Judgement("FAIL", evidence=("Closing frame still shows the bag shut.",)) for q in questions}
    r = evaluate_advertisement(candidate=c, plan=p, workdir=tmp_path, analyzers=Analyzers(inspect_frames=inspect))
    actual = next(c for c in r.checks if c.check_id == "delivered_end_state:s1")
    assert actual.state == "FAIL"
    assert actual.suggestion.target.shot_ids == ["s1"] and actual.suggestion.target.stage == "motion"
    assert "delivered_end_state:s1" in r.expected_checks
    good = evaluate_advertisement(candidate=c, plan=p, workdir=tmp_path,
                                  analyzers=Analyzers(inspect_frames=lambda frames, questions, deadline=None:
                                      {q.question_id: Judgement("PASS", evidence=("Open interior is visible.",))
                                       for q in questions}))
    assert next(c for c in good.checks if c.check_id == actual.check_id).state == "PASS"
    assert "delivered_end_state:s1" not in advertisement_inventory(
        plan(shot(motion_requirement="none", end_state=s.end_state)))


def test_essential_brief_omission_cannot_be_compensated_by_quality(media):
    from core.evaluation import sha256_file
    from core.policy import Policy, decide
    from core.requirements import essential_visual_checks
    from core.schemas import Brief, Candidate, SemanticReport
    from eval_fixtures import bound_report
    from test_core import vis
    from test_evaluation_contract import plan
    p = plan()
    c = Candidate(asset_uri=str(media/"cut.mp4"), brief_id=p.brief_id, plan_id=p.plan_id)
    brief = Brief(brief_id=p.brief_id, path="fixture", title="Product",
                  text="The advertisement must communicate the transformation from an unfinished object into a finished luxury product.")
    digest = sha256_file(c.asset_uri)
    semantic = SemanticReport(candidate_id=c.candidate_id, reference_id=brief.brief_id, brief_coverage=.95,
                              essential_visual_sha256=digest, essential_visual_evidence={"brief:visual:1": {
                                  "holds": False, "evidence": "Only complete products are visible.", "frame_indices": [0, 24]}})
    base = bound_report(c, p)
    for evidence, state in ((None, "NOT_VERIFIED"), (semantic, "FAIL")):
        checks = essential_visual_checks(brief, c, digest, evidence)
        assert checks[0].state == state
        r = base.model_copy(update={"checks": [*base.checks, *checks],
                                   "expected_checks": [*base.expected_checks, "brief:visual:1"]})
        result = decide(Policy(), p, c.candidate_id, vis(c.candidate_id, .95, .95), semantic, can_revise=True, evaluation=r)
        assert result.verdict != "accept" and not result.gates["mandatory_checks"]


def test_q_can_pass_with_low_brief_coverage_and_craft_claim_stays_advisory():
    from core.policy import Policy, quality
    from core.requirements import creative_finding_checks
    from test_evaluation_contract import plan, shot
    p = plan(shot(shot_id="s2"))
    dims = dict(visual=.95, brief_coverage=.30, preservation=1., engagement=.95)
    assert quality(Policy(), dims, True) >= Policy().accept_at
    finding = dict(shot_id="s2", timestamp_seconds=1., category="repetitive_composition", severity="fail",
                   confidence=.95, evidence="Repeats tight framing instead of the approved wide reveal.",
                   suggested_correction="Restore the wide reveal.", must_remain_unchanged=["product identity"])
    item, = creative_finding_checks(SimpleNamespace(creative_findings=[finding]), p)
    assert not item.mandatory and item.suggestion.operation == "none"


@pytest.mark.parametrize("modality,motion", [
    ("title_card", "none"), ("source_photo", "none"), ("motion_graphic", "graphic"),
])
def test_intentional_still_or_graphic_has_bound_motion_exemption(modality, motion):
    from core.requirements import motion_inventory, shot_evidence
    from core.schemas import aggregate_state
    from test_evaluation_contract import plan, shot
    s = shot(modality=modality, motion_requirement=motion, action="")
    checks = shot_evidence(plan(s), SimpleNamespace(assets=[]), [])
    assert aggregate_state(checks, motion_inventory(s)) == "PASS"
    assert aggregate_state([c for c in checks if c.family != "intent"], motion_inventory(s)) == "NOT_VERIFIED"
    undeclared = s.model_copy(update={"modality": "unspecified"})
    assert aggregate_state(shot_evidence(plan(undeclared), SimpleNamespace(assets=[]), []),
                           motion_inventory(undeclared)) == "NOT_VERIFIED"
