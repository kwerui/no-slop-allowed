"""W2b: complete mandatory inventory (CORE-030), unexpected text with request admission (TXT-005),
no optimistic vision defaults (VIS-005/014/015), unpriced admission only outside production (CORE-023).

Offline only: local FFmpeg fixtures, fake OCR and fake provider responses; no paid call, no transfer."""
from __future__ import annotations

import subprocess

import numpy as np
import pytest

from core.config import ConfigError, ExecutionConfig
from core.evaluation import EvaluationReport, TextRead, evaluate_advertisement
from core.providers import SpendingPolicy
from core.requirements import expected_inventory, fact_coverage_checks, ocr_sample_plan, unexpected_text_checks
from core.schemas import (BriefFact, Candidate, CheckResult, OverlaySpec, Plan, Shot, aggregate_state)
from rendering.tools import find_tool

FFMPEG = find_tool("ffmpeg")


def _full_plan():
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=4,
                facts=[BriefFact(fact_id="fact:prize", value="$4,000", source_id="brief#L1"),
                       BriefFact(fact_id="fact:date", value="June 5", source_id="brief#L2")],
                must_keep=["hero bag"],
                shots=[Shot(shot_id="s1", duration_s=2, description="product", modality="generated_video",
                            motion_requirement="subject", identity_ids=["ref:hero-bag"],
                            overlays=[OverlaySpec(overlay_id="o1", text="Prize $4,000", fact_ids=["fact:prize"])]),
                       Shot(shot_id="s2", duration_s=2, description="end card", modality="title_card",
                            motion_requirement="none")])


# ── CORE-030 ─────────────────────────────────────────────────────────────────────────────────────
def test_expected_inventory_includes_fact_overlay_identity_and_text_requirements():
    inv = expected_inventory(_full_plan())
    for cid in ("fact:spec:o1@s1", "text:rendered:o1@s1", "fact:coverage:fact:prize", "fact:coverage:fact:date",
                "preservation:hero bag", "identity@s1", "text:unexpected@s1"):
        assert cid in inv
    assert "identity@s2" not in inv and "text:unexpected@s2" not in inv     # not applicable to s2


def test_inferred_or_optional_facts_are_not_mandatory():
    plan = _full_plan().model_copy(update={"facts": [
        BriefFact(fact_id="f:inf", value="best bag", source_id="planner", inferred=True),
        BriefFact(fact_id="f:opt", value="free shipping", source_id="brief#L3", required=False)]})
    inv = expected_inventory(plan)
    assert not any(i.startswith("fact:coverage") for i in inv)


def test_required_fact_not_on_screen_is_not_verified():
    cs = {c.check_id: c for c in fact_coverage_checks(_full_plan())}
    assert cs["fact:coverage:fact:prize"].state == "PASS"
    assert cs["fact:coverage:fact:date"].state == "NOT_VERIFIED"


def _pass(cid):
    return CheckResult(check_id=cid, family="technical", state="PASS", mandatory=True)


@pytest.mark.parametrize("drop", ["fact:spec:o1@s1", "text:rendered:o1@s1", "fact:coverage:fact:prize",
                                  "identity@s1", "text:unexpected@s1", "preservation:hero bag"])
def test_partial_check_list_never_passes_complete_inventory(drop):
    plan = _full_plan().model_copy(update={"facts": _full_plan().facts[:1]})
    inv = expected_inventory(plan)
    full = [_pass(c) for c in inv]
    assert aggregate_state(full, inv) == "PASS"
    partial = [c for c in full if c.check_id != drop]
    rep = EvaluationReport(kind="advertisement", subject_uri="x", checks=partial, expected_checks=inv)
    assert rep.verdict == "NOT_VERIFIED" and not rep.eligible


def test_duplicate_check_ids_take_the_worst_state():
    inv = ["identity@s1"]
    dup = [_pass("identity@s1"), CheckResult(check_id="identity@s1", family="identity", state="NOT_VERIFIED",
                                             mandatory=True, reason="stale")]
    assert aggregate_state(dup, inv) == "NOT_VERIFIED"


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")
def test_evaluated_advertisement_without_identity_evidence_is_not_accepted(tmp_path):
    """Integration: every other requirement measured, identity evidence missing -> never PASS."""
    from core.policy import Policy, decide
    v = tmp_path / "ad.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=4:r=10",
                    "-pix_fmt", "yuv420p", str(v)], check=True, timeout=60)
    plan = _full_plan().model_copy(update={"facts": _full_plan().facts[:1], "must_keep": []})
    cand = Candidate(brief_id="b", plan_id="p", asset_uri=str(v))
    reads = [TextRead(text="Prize $4,000", time_s=t) for t in (0.4, 1.0, 1.6)]
    rep = evaluate_advertisement(candidate=cand, plan=plan, text_reads=reads)
    assert set(expected_inventory(plan)) <= set(rep.expected_checks)
    states = {c.check_id: c.state for c in rep.checks}
    assert states["text:rendered:o1@s1"] == "PASS" and states["text:unexpected@s1"] == "PASS"
    assert states["identity@s1"] == "NOT_VERIFIED"
    assert rep.verdict != "PASS"
    d = decide(Policy(), plan, cand.candidate_id, None, None, evaluation=rep, can_revise=False)
    assert d.verdict != "accept"


# ── TXT-005 ──────────────────────────────────────────────────────────────────────────────────────
def _gen_plan(**kw):
    shot = dict(shot_id="s1", duration_s=2, description="bag on a table", modality="generated_video",
                motion_requirement="camera")
    shot.update(kw)
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2, shots=[Shot(**shot)])


def _unexpected(plan, reads, err=None):
    return {c.check_id: c for c in unexpected_text_checks(plan, reads, err)}["text:unexpected@s1"]


def test_gibberish_on_text_free_product_is_flagged():
    c = _unexpected(_gen_plan(), [TextRead(text="SNEKRZ BRAMDO", time_s=1.0)])
    assert c.state == "FAIL" and c.mandatory and c.suggestion.operation == "regenerate_motion"


def test_intentional_permitted_text_is_not_penalized():
    assert _unexpected(_gen_plan(permitted_text=["Nike"]), [TextRead(text="NIKE", time_s=1.0)]).state == "PASS"
    ov = _gen_plan(overlays=[OverlaySpec(overlay_id="o1", text="Summer sale", start_s=0.5, end_s=1.5)])
    assert _unexpected(ov, [TextRead(text="SUMMER SALE", time_s=1.0)]).state == "PASS"
    # the same words outside the overlay interval are model-drawn text
    assert _unexpected(ov, [TextRead(text="SUMMER SALE", time_s=1.9)]).state == "FAIL"


def test_unexpected_text_without_sample_is_not_verified():
    assert _unexpected(_gen_plan(), None, "no OCR backend").state == "NOT_VERIFIED"
    assert _unexpected(_gen_plan(), [], "OCR admission: 1 frame(s) not admitted").state == "NOT_VERIFIED"
    assert _unexpected(_gen_plan(), [TextRead(text="", time_s=1.0)]).state == "PASS"     # read, no text


def test_non_generative_shots_are_not_applicable():
    plan = _gen_plan(modality="motion_graphic", motion_requirement="graphic")
    assert unexpected_text_checks(plan, [], None) == []


def test_ocr_admission_prioritises_overlays_and_caps_frames():
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=6, shots=[
        Shot(shot_id="s1", duration_s=2, description="a", modality="generated_video",
             overlays=[OverlaySpec(overlay_id="o1", text="Hi")]),
        Shot(shot_id="s2", duration_s=2, description="b", modality="generated_video"),
        Shot(shot_id="s3", duration_s=2, description="c", modality="generated_still")])
    admitted, refused = ocr_sample_plan(plan, 99)
    assert admitted == [0.4, 1.0, 1.6, 3.0, 5.0] and refused == []        # s1 covered by its overlay frames
    admitted, refused = ocr_sample_plan(plan, 4)
    assert admitted == [0.4, 1.0, 1.6, 3.0] and refused == [5.0]
    assert ocr_sample_plan(plan, 0) == ([], [0.4, 1.0, 1.6, 3.0, 5.0])


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")
def test_read_text_respects_frame_cap_and_reports_refusal(tmp_path, monkeypatch):
    import textcheck
    v = tmp_path / "v.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x90:d=4:r=10",
                    "-pix_fmt", "yuv420p", str(v)], check=True, timeout=60)
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=4, shots=[
        Shot(shot_id="s1", duration_s=2, description="a", modality="generated_video"),
        Shot(shot_id="s2", duration_s=2, description="b", modality="generated_video")])
    calls = []
    monkeypatch.setattr(textcheck, "_ocr", lambda png, deadline=None: (calls.append(png) or "", "fake"))
    monkeypatch.setattr(textcheck, "available", lambda *a, **k: True)
    monkeypatch.setattr(textcheck, "_OCR_CACHE", {})
    monkeypatch.setenv("SLON_MAX_OCR_FRAMES", "1")
    reads, err = textcheck.read_text(candidate=Candidate(brief_id="b", plan_id="p", asset_uri=str(v)), plan=plan,
                                     workdir=tmp_path)
    assert len(calls) == 1 and [r.time_s for r in reads] == [1.0] and "not admitted" in err
    cs = {c.check_id: c.state for c in unexpected_text_checks(plan, reads, err)}
    assert cs == {"text:unexpected@s1": "PASS", "text:unexpected@s2": "NOT_VERIFIED"}
    monkeypatch.setenv("SLON_MAX_OCR_FRAMES", "garbage")
    assert textcheck.max_ocr_frames() == 0                                  # fail closed


def test_fal_ocr_without_declared_price_is_unpriced(monkeypatch):
    """No guessed price: without SLON_OCR_COST_USD the gateway gets no estimate (refused in production)."""
    import textcheck
    seen = {}

    class C:
        def upload_file(self, p):
            return "u"

        def subscribe(self, *a, **k):
            return {"results": "x"}

    def fake_client(**kw):
        seen.update(kw)
        return C()
    monkeypatch.setattr("core.providers.require_gateway_fal_client", fake_client)
    monkeypatch.delenv("SLON_OCR_COST_USD", raising=False)
    textcheck._fal_ocr("f.png")
    assert seen["cost_estimate_usd"] is None
    monkeypatch.setenv("SLON_OCR_COST_USD", "0.002")
    textcheck._fal_ocr("f.png")
    assert seen["cost_estimate_usd"] == 0.002


# ── CORE-023: unpriced admission never in production ─────────────────────────────────────────────
def test_production_refuses_allow_unpriced():
    with pytest.raises(ValueError):
        SpendingPolicy(paid_authorized=True, max_total_usd=1.0, allow_unpriced=True)
    with pytest.raises(ValueError):
        SpendingPolicy(purpose="staging")
    assert SpendingPolicy(paid_authorized=True, max_total_usd=1.0, allow_unpriced=True, purpose="diagnostic")


def test_config_and_env_need_explicit_diagnostic_purpose():
    with pytest.raises(ConfigError):
        ExecutionConfig.resolve(env={"SLON_ALLOW_UNPRICED": "1"})
    cfg = ExecutionConfig.resolve(env={"SLON_ALLOW_UNPRICED": "1", "SLON_RUN_PURPOSE": "diagnostic"})
    assert cfg.spending().allow_unpriced and cfg.spending().purpose == "diagnostic"
    assert cfg.manifest()["purpose"] == "diagnostic"
    assert ExecutionConfig.resolve(env={}).purpose == "production"


def test_from_env_production_unpriced_fails(monkeypatch):
    monkeypatch.setenv("SLON_ALLOW_UNPRICED", "1")
    monkeypatch.delenv("SLON_RUN_PURPOSE", raising=False)
    with pytest.raises(ValueError):
        SpendingPolicy.from_env()


def test_cli_allow_unpriced_requires_diagnostic():
    from agent.cli import main
    with pytest.raises(SystemExit) as e:
        main(["run", "b.md", "--allow-unpriced"])
    assert e.value.code == 2


# ── VIS-005 / VIS-014 / VIS-015 ──────────────────────────────────────────────────────────────────
def test_zero_tracking_confidence_stays_zero_and_invalid_is_rejected():
    from vision.semantic_bridge import ingest_tracking_manifest
    base = dict(bbox_xywh=[10, 10, 50, 50], frame_index=0, tracking_id="t")
    obs = [dict(base, tracking_confidence=0.0), dict(base, tracking_confidence=None),
           dict(base, tracking_confidence=float("nan")), dict(base, tracking_confidence=1.7),
           dict(base, tracking_confidence="junk"), dict(base, tracking_confidence=0.6)]
    s = ingest_tracking_manifest(obs, 100, 100, [0])
    assert s.accepted_tracked == 1 and s.rejected_identity_risk == 5
    assert [r.confidence for r in s.regions] == [0.6]


def test_normalized_region_without_confidence_is_not_trusted():
    from vision.semantic_bridge import ingest_tracking_manifest
    box = dict(x1=0.1, y1=0.1, x2=0.5, y2=0.5)
    s = ingest_tracking_manifest([box, dict(box, confidence=0), dict(box, confidence=0.7)], 100, 100, [0])
    assert s.accepted_tracked == 1 and s.rejected_identity_risk == 2 and s.regions[0].confidence == 0.7


def test_no_inlier_data_is_not_ideal_geometry():
    from vision.physics import analyze_geometry_and_motion
    from vision.schemas import CinematographyIntent, ShotBoundary
    frames = np.full((3, 64, 64, 3), 128, dtype=np.uint8)                  # featureless: nothing to track
    geo, *_ = analyze_geometry_and_motion(
        frames, [0.0, 0.1, 0.2], [0, 1, 2],
        [ShotBoundary(shot_index=0, start_frame=0, end_frame=2, start_time_s=0, end_time_s=0.2)],
        0.0, 0.0, 0.0, CinematographyIntent())
    assert geo.static_inlier_ratio is None and geo.physical_status == "abstain"


def test_single_fov_measurement_is_unknown_delta(monkeypatch, tmp_path):
    import vision.fal_geometry as fg
    monkeypatch.setattr(fg, "remote_available", lambda: True)
    answers = iter([{"fov_x": 50.0}, {"error": "timeout"}])
    monkeypatch.setattr(fg, "probe_fal_keyframe_geometry", lambda p, timeout_s=None: next(answers))
    frames = np.zeros((4, 32, 32, 3), dtype=np.uint8)
    r = fg.escalate_shot_geometry_moge(frames, tmp_path)["result"]
    assert r["fov_delta_deg"] is None and "insufficient data" in r["fov_delta_reason"]
    monkeypatch.setattr(fg, "probe_fal_keyframe_geometry", lambda p, timeout_s=None: {"fov_x": 50.0})
    r = fg.escalate_shot_geometry_moge(frames, tmp_path)["result"]
    assert r["fov_delta_deg"] == 0.0 and r["fov_delta_reason"] is None     # measured twice: constant FoV
