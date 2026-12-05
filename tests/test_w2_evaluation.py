"""W2 evaluation and preservation: exact text, hash-bound evidence, no optimistic defaults, audio intent.

Offline only: local FFmpeg fixtures, fake OCR/VLM functions."""
from __future__ import annotations

import subprocess
import types
from pathlib import Path

import pytest

from core.evaluation import (EvaluationReport, TextRead, audio_intent, compare_candidates, evaluate_advertisement,
                             sha256_file)
from core.requirements import shot_evidence, text_checks
from core.schemas import Candidate, CheckResult, MediaAsset, OverlaySpec, Plan, Shot, aggregate_state
from core.textmatch import match
from rendering.tools import find_tool

FFMPEG = find_tool("ffmpeg")


# ── CORE-032/033/034, TXT-001: exact critical text ───────────────────────────────────────────────
@pytest.mark.parametrize("expected,observed,ok", [
    ("Buy 2 get 1", "Buy 1 get 2", False),
    ("Buy 2 get 1", "BUY 2 GET 1 FREE", True),
    ("Save 50%", "Save 50", False),
    ("Save 50%", "SAVE 50 %", True),
    ("$4,000 prize", "£4,000 prize", False),
    ("$4,000", "4,000 USD", True),
    ("¥5000", "5000 JPY", False),               # ¥ is JPY or CNY: never assumed
    ("₹999 only", "INR 999 only", True),
    ("₽1 990", "1990 RUB", True),
    ("£20 off", "GBP 20 off", True),
    ("Скидка 30%", "СКИДКА 30%", True),
    ("Скидка 30%", "Скидка 30", False),
    ("Café crème", "CAFE CREME", True),          # accents folded for words only
])
def test_critical_text_matching(expected, observed, ok):
    assert match(expected, observed)[0] is ok


def _plan(**shot_kw):
    shot = dict(shot_id="s1", duration_s=2.0, description="d",
                overlays=[OverlaySpec(overlay_id="o1", text="Prize $4,000", start_s=0.0, end_s=2.0)])
    shot.update(shot_kw)
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2.0, shots=[Shot(**shot)])


# ── CORE-029: a wrong value in any sampled frame blocks ──────────────────────────────────────────
def test_wrong_amount_in_one_frame_fails_even_if_another_frame_is_correct():
    reads = [TextRead(text="Prize $4,000", time_s=0.4), TextRead(text="Prize $5,000", time_s=1.0),
             TextRead(text="Prize $4,000", time_s=1.6)]
    c = [x for x in text_checks(_plan(), None, reads, None) if x.check_id.startswith("text:rendered")][0]
    assert c.state == "FAIL" and any("wrong amount" in d for d in c.defects)


def test_fade_frame_missing_words_is_not_a_contradiction():
    reads = [TextRead(text="Prize", time_s=0.4), TextRead(text="Prize $4,000", time_s=1.0)]
    c = [x for x in text_checks(_plan(), None, reads, None) if x.check_id.startswith("text:rendered")][0]
    assert c.state == "PASS"


# ── TXT-004: partial OCR keeps what succeeded ───────────────────────────────────────────────────
def test_partial_ocr_uses_successful_reads_and_marks_the_rest_unverified():
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=4, shots=[
        Shot(shot_id="s1", duration_s=2, description="a", overlays=[OverlaySpec(overlay_id="o1", text="Hello")]),
        Shot(shot_id="s2", duration_s=2, description="b", overlays=[OverlaySpec(overlay_id="o2", text="World")])])
    reads = [TextRead(text="Hello", time_s=1.0)]
    cs = {c.check_id: c for c in text_checks(plan, None, reads, "OCR failed at 3.00s: TimeoutError")}
    assert cs["text:rendered:o1@s1"].state == "PASS"
    assert cs["text:rendered:o2@s2"].state == "NOT_VERIFIED" and "TimeoutError" in cs["text:rendered:o2@s2"].reason


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")
def test_ocr_frames_are_shared_and_partial_on_failure(tmp_path, monkeypatch):
    import textcheck
    v = tmp_path / "v.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=2:r=10",
                    "-pix_fmt", "yuv420p", str(v)], check=True, timeout=60)
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2, shots=[
        Shot(shot_id="s1", duration_s=2, description="a",
             overlays=[OverlaySpec(overlay_id="o1", text="A"), OverlaySpec(overlay_id="o2", text="B")])])
    calls = []

    def fake_ocr(png, deadline=None):
        calls.append(png)
        if len(calls) == 3:
            raise TimeoutError("slow")
        return "A B", "fake"
    monkeypatch.setattr(textcheck, "_ocr", fake_ocr)
    monkeypatch.setattr(textcheck, "available", lambda *a, **k: True)
    monkeypatch.setattr(textcheck, "_OCR_CACHE", {})
    cand = Candidate(brief_id="b", plan_id="p", asset_uri=str(v))
    reads, err = textcheck.read_text(candidate=cand, plan=plan, workdir=tmp_path)
    # two overlays over the same interval share 3 timestamps, and identical gray frames share one OCR call
    assert len(calls) == 1 and len(reads) == 3 and err is None


def test_gx10_needs_explicit_transfer_authorization(monkeypatch, tmp_path):
    import textcheck
    monkeypatch.setattr(textcheck, "GX10", "http://127.0.0.1:9")
    monkeypatch.delenv("SLON_GX10_AUTHORIZED", raising=False)
    png = tmp_path / "f.png"
    png.write_bytes(b"x")
    n = len(textcheck.TRANSFERS)
    assert not textcheck.gx10_available()
    with pytest.raises(RuntimeError):
        textcheck._ask(png, "ocr")
    assert len(textcheck.TRANSFERS) == n


def test_gx10_never_starts_without_time(monkeypatch, tmp_path):
    import textcheck
    from core.deadline import Deadline
    monkeypatch.setattr(textcheck, "GX10", "http://127.0.0.1:9")
    monkeypatch.setenv("SLON_GX10_AUTHORIZED", "1")
    png = tmp_path / "f.png"
    png.write_bytes(b"x")
    with pytest.raises(TimeoutError):
        textcheck._ask(png, "ocr", deadline=Deadline.after(3))


# ── VIS-003 / VIS-004: failed or incomplete VLM answers are not evidence ─────────────────────────
def test_failed_vlm_returns_not_verified_without_scores(monkeypatch, tmp_path):
    import numpy as np
    from vision import vlm_critic

    def boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(vlm_critic, "call_fal_bounded", boom)
    monkeypatch.setattr(vlm_critic, "_upload", lambda *a, **k: "https://x/y.jpg")
    monkeypatch.setattr(vlm_critic, "remote_available", lambda: True)
    frames = np.zeros((2, 32, 32, 3), dtype=np.uint8)
    res = vlm_critic.run_vlm_contact_sheet_critic(frames_rgb=frames, timestamps_s=[0, 1],
                                                  contact_sheet_path=tmp_path / "c.jpg", style="ad")
    assert res.state == "NOT_VERIFIED" and res.physical_plausibility is None
    assert res.severe_slop is None and res.composition_appeal is None and "provider down" in res.error


def test_vlm_missing_fields_stay_unknown():
    from vision.vlm_critic import _flag, _unit
    assert _unit(None) is None and _unit("abc") is None and _unit(1.7) is None and _unit(float("nan")) is None
    assert _unit(0) == 0.0 and _unit("0.4") == 0.4 and _flag(None) is None and _flag("true") is None


# ── VIS-005 / VIS-018: zero confidence stays zero, inverted boxes rejected ───────────────────────
def test_subject_box_must_be_ordered():
    from vision.schemas import SubjectRegion
    with pytest.raises(ValueError):
        SubjectRegion(x1=0.5, y1=0.1, x2=0.4, y2=0.9)
    with pytest.raises(ValueError):
        SubjectRegion(x1=0.2, y1=0.3, x2=0.6, y2=0.3)
    SubjectRegion(x1=0.2, y1=0.3, x2=0.6, y2=0.7)


# ── CORE-012: intentional silence vs required audio ──────────────────────────────────────────────
def test_audio_intent_resolution():
    mk = lambda **kw: Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=1,
                           shots=[Shot(shot_id="s1", duration_s=1, description="d", **kw)])
    assert audio_intent(mk()) == "none"
    assert audio_intent(mk(audio="upbeat music")) == "required"
    assert audio_intent(mk(audio="Silence. Let the image breathe.")) == "silence"
    assert audio_intent(mk(audio_intent="silence", audio="")) == "silence"
    assert audio_intent(mk(audio_intent="music")) == "required"


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")
@pytest.mark.parametrize("with_tone,intent,state", [(False, "silence", "PASS"), (True, "silence", "FAIL"),
                                                     (False, "music", "FAIL")])
def test_silence_rule_and_required_music(tmp_path, with_tone, intent, state):
    v = tmp_path / "v.mp4"
    args = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1:r=24"]
    if with_tone:
        args += ["-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", "aac", "-shortest"]
    subprocess.run(args + ["-pix_fmt", "yuv420p", str(v)], check=True, timeout=60)
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=1, aspect_ratio="16:9",
                shots=[Shot(shot_id="s1", duration_s=1, description="d", audio_intent=intent,
                            modality="motion_graphic", motion_requirement="graphic")])
    rep = evaluate_advertisement(candidate=Candidate(brief_id="b", plan_id="p", asset_uri=str(v)), plan=plan,
                                 workdir=tmp_path)
    cid = "audio:silence" if intent == "silence" else "audio:present"
    assert {c.check_id: c.state for c in rep.checks}[cid] == state
    assert rep.plan_hash and rep.subject_sha256


# ── CORE-013: no winner from incomparable reports ───────────────────────────────────────────────
def _ok(cid, **kw):
    return EvaluationReport(kind="advertisement", subject_uri=cid, candidate_id=cid, subject_sha256="h" + cid,
                            plan_hash="P", evaluator_version="v1",
                            checks=[CheckResult(check_id="technical:decode", family="technical", mandatory=True, state="PASS")], **kw)


def test_incomparable_reports_select_no_winner():
    assert compare_candidates([_ok("a"), _ok("b")]).winner_id == "a"
    r = compare_candidates([_ok("a"), _ok("b").model_copy(update={"plan_hash": "OTHER"})])
    assert not r.comparable and r.winner_id is None and "remeasure" in r.basis
    r = compare_candidates([_ok("a"), _ok("b").model_copy(update={"evaluator_version": "v2"})])
    assert r.winner_id is None
    r = compare_candidates([_ok("a"), _ok("b").model_copy(update={"subject_sha256": None})])
    assert r.winner_id is None


# ── CORE-030: a partial list cannot pass the complete inventory ──────────────────────────────────
def test_missing_expected_mandatory_check_is_not_pass():
    ok = [CheckResult(check_id="technical:decode", family="technical", mandatory=True, state="PASS")]
    assert aggregate_state(ok) == "PASS"
    assert aggregate_state(ok, ["technical:decode", "delivery:aspect"]) == "NOT_VERIFIED"
    assert aggregate_state(ok + [CheckResult(check_id="action:s1", family="action", mandatory=True, state="PASS")],
                           ["technical:decode", "motion:s1|action:s1"]) == "PASS"


# ── CORE-027 / CORE-028 / CORE-001: hash-bound shot evidence ─────────────────────────────────────
ANCHOR_SHA = "K" * 64


def _base(sid="s1", anchor_sha=ANCHOR_SHA):
    # D1/D2: the complete generated-motion base inventory, including the measured anchor (scripted states)
    return [CheckResult(check_id=cid, family=fam, mandatory=True, state="PASS",
                        observed={"keyframe_sha256": anchor_sha} if fam == "provenance" else {})
            for cid, fam in (("technical:decode", "technical"), ("delivery:aspect", "delivery"),
                             ("delivery:duration", "delivery"), (f"provenance:keyframe@{sid}", "provenance"),
                             (f"temporal:single_take@{sid}", "temporal"))]


def _clip(sha, kind="clip", plan_id="p", checks=None, plan=None, anchor_sha=ANCHOR_SHA):
    # bound to the plan requirements and evaluator it judged (BUG-21); default: the plan of _motion_plan()
    from core.evaluation import EVALUATOR_VERSION, plan_hash
    measured = checks or [CheckResult(check_id="action:s1", family="action", mandatory=True, state="PASS")]
    if kind == "clip":
        measured = [*_base(anchor_sha=anchor_sha), *measured]
    return EvaluationReport(kind=kind, subject_uri="x", shot_ids=["s1"], plan_id=plan_id, subject_sha256=sha,
                            plan_hash=plan_hash(plan or _motion_plan()), evaluator_version=EVALUATOR_VERSION,
                            checks=measured)


def _motion_plan(**kw):
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=1, shots=[
        Shot(shot_id="s1", duration_s=1, description="d", modality="generated_video",
             motion_requirement="subject", **kw)])


def _cand(stage="motion", sha="AAA"):
    return Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4", assets=[
        MediaAsset(asset_id="m1", shot_id="s1", stage=stage, uri="m.mp4", sha256=sha, actual_media_type="video")])


def test_hashless_or_stale_clip_report_satisfies_nothing():
    plan = _motion_plan()
    for rep in (_clip(None), _clip("BBB"), _clip("AAA", plan_id="other")):
        st = {c.check_id: c.state for c in shot_evidence(plan, _cand(), [rep])}
        assert st.get("motion:s1") == "NOT_VERIFIED" and "action:s1" not in st
    st = {c.check_id: c.state for c in shot_evidence(plan, _cand(), [_clip("AAA")])}
    assert st == {"provenance:keyframe@s1": "PASS", "temporal:single_take@s1": "PASS", "action:s1": "PASS"}
    # a bound report that lacks the anchor measurement certifies nothing for the shot (D2 completeness)
    unanchored = _clip("AAA").model_copy(update={"checks": [c for c in _clip("AAA").checks
                                                             if not c.check_id.startswith("provenance:keyframe")]})
    st = {c.check_id: c.state for c in shot_evidence(plan, _cand(), [unanchored])}
    assert st["asset_coverage@s1"] == "NOT_VERIFIED"
    unbound = Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4", assets=[
        MediaAsset(asset_id="m1", shot_id="s1", stage="motion", uri="m.mp4", actual_media_type="video")])
    assert "action:s1" not in {c.check_id for c in shot_evidence(plan, unbound, [_clip("AAA")])}


def test_cut_requires_the_bound_camera_check_for_camera_only_and_combined_motion():
    from core.requirements import motion_inventory

    for intent, required in [("camera", ["camera:s1"]), ("subject_and_camera", ["action:s1", "camera:s1"])]:
        base = _motion_plan()
        shot = base.shots[0].model_copy(update={"motion_requirement": intent})
        p = base.model_copy(update={"shots": [shot]})
        camera = CheckResult(check_id="camera:s1", family="camera", mandatory=True, state="PASS")
        action = CheckResult(check_id="action:s1", family="action", mandatory=True, state="PASS")
        assert motion_inventory(shot) == required
        assert aggregate_state(shot_evidence(p, _cand(), [_clip("AAA", checks=[action], plan=p)]), required) == "NOT_VERIFIED"
        camera_evidence = shot_evidence(p, _cand(), [_clip("AAA", checks=[camera], plan=p)])
        assert aggregate_state(camera_evidence, required) == ("PASS" if intent == "camera" else "NOT_VERIFIED")
        assert aggregate_state(shot_evidence(p, _cand(), [_clip("AAA", checks=[camera, action], plan=p)]), required) == "PASS"


def test_still_shot_identity_uses_hash_bound_keyframe_evidence():
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=1, shots=[
        Shot(shot_id="s1", duration_s=1, description="d", modality="generated_still", motion_requirement="none",
             identity_ids=["product"])])
    kf = _clip("KKK", kind="keyframe", plan=plan, checks=[CheckResult(check_id="identity:product@s1", family="identity",
                                                                      mandatory=True, state="FAIL", defects=["wrong bottle"])])
    st = {c.check_id: c.state for c in shot_evidence(plan, _cand(stage="keyframe", sha="KKK"), [kf])}
    assert st["identity:product@s1"] == "FAIL"
    st = {c.check_id: c.state for c in shot_evidence(plan, _cand(stage="keyframe", sha="KKK"), [])}
    assert st["identity@s1"] == "NOT_VERIFIED"


def test_legacy_shot_reports_key_is_read_once(monkeypatch, tmp_path):
    from core import analyzers, evaluation
    seen = {}

    def fake_adv(**kw):
        seen["n"] = len(kw["shot_reports"])
        return EvaluationReport(kind="advertisement", subject_uri="x")
    monkeypatch.setattr(evaluation, "evaluate_advertisement", fake_adv)
    cand, sha, anchor = _anchored_cand(tmp_path)
    raw = _clip(sha, anchor_sha=anchor.sha256).model_dump(mode="json")
    cand = cand.model_copy(update={"params": {"shot_reports": [raw]}})
    analyzers.default_evaluate(candidate=cand, plan=_motion_plan(), brief=None, workdir=tmp_path,
                               deadline=None, visual=None, semantic=None)
    assert seen["n"] == 1


def _anchored_cand(tmp_path, plan=None):
    """A motion asset with real local bytes, bound to its real approved keyframe (production provenance)."""
    from eval_fixtures import approved_anchor
    plan = plan or _motion_plan()
    anchor, binding, _ = approved_anchor(tmp_path, plan, plan.shots[0])
    clip = tmp_path / "m.mp4"
    clip.write_bytes(b"clip bytes")
    sha = sha256_file(clip)
    cand = Candidate(brief_id="b", plan_id="p", asset_uri=str(tmp_path / "x.mp4"), assets=[
        anchor, MediaAsset(asset_id="m1", shot_id="s1", stage="motion", uri=str(clip), sha256=sha,
                           actual_media_type="video", **binding)])
    return cand, sha, anchor


@pytest.mark.parametrize("stale", ["sha", "plan", "evaluator", "shot", "malformed"])
def test_stale_clip_report_is_refreshed_and_quoted_by_the_same_rule(monkeypatch, tmp_path, stale):
    """A2: default_evaluate and final_cut._clip_items share one validity predicate."""
    from core import analyzers, evaluation
    from core.final_cut import _clip_items
    cand, sha, anchor = _anchored_cand(tmp_path)
    clip = Path(cand.assets[1].uri)
    good = _clip(sha, anchor_sha=anchor.sha256).model_dump(mode="json")
    bad = {"sha": _clip("BBB", anchor_sha=anchor.sha256).model_dump(mode="json"),
           "plan": _clip(sha, plan=_motion_plan(camera="pan left"), anchor_sha=anchor.sha256).model_dump(mode="json"),
           "evaluator": {**good, "evaluator_version": "unflat-eval/0.0.1"},
           "shot": {**good, "kind": "keyframe"},
           "malformed": {**good, "checks": "not a list"}}[stale]
    cand = cand.model_copy(update={"params": {"clip_reports": [bad]}})
    plan = _motion_plan()
    assert evaluation.clip_report_plan(cand, plan)[1]                       # missing evidence ...
    assert _clip_items(plan, cand)                                         # ... is quoted
    seen, fresh = {}, []
    # D1: the remeasurement is made against the motion's actual approved anchor bytes
    monkeypatch.setattr(evaluation, "evaluate_clip", lambda **kw: fresh.append((kw["video_uri"], kw["keyframe_uri"]))
                        or _clip(sha, anchor_sha=anchor.sha256).model_copy(update={"report_id": "fresh"}))
    monkeypatch.setattr(evaluation, "evaluate_advertisement",
                        lambda **kw: seen.update(ids=[r.report_id for r in kw["shot_reports"]]) or
                        EvaluationReport(kind="advertisement", subject_uri="x"))
    analyzers.default_evaluate(candidate=cand, plan=plan, brief=None, workdir=tmp_path, deadline=None,
                               visual=None, semantic=None)
    assert fresh == [(str(clip), str(Path(anchor.uri)))] and seen["ids"] == ["fresh"]   # ... refreshed, never trusted
    # the matching valid report is neither re-evaluated nor quoted
    ok = cand.model_copy(update={"params": {"clip_reports": [good]}})
    assert not evaluation.clip_report_plan(ok, plan)[1] and not _clip_items(plan, ok)


def test_changed_source_bytes_are_an_integrity_fault_not_remeasured(monkeypatch, tmp_path):
    from core import analyzers, evaluation
    clip = tmp_path / "m.mp4"
    clip.write_bytes(b"other bytes")
    cand = Candidate(brief_id="b", plan_id="p", asset_uri=str(tmp_path / "x.mp4"),
                     assets=[MediaAsset(asset_id="m1", shot_id="s1", stage="motion", uri=str(clip), sha256="AAA",
                                        actual_media_type="video")])
    monkeypatch.setattr(evaluation, "evaluate_clip", lambda **kw: pytest.fail("evaluated unbound bytes"))
    monkeypatch.setattr(evaluation, "evaluate_advertisement",
                        lambda **kw: EvaluationReport(kind="advertisement", subject_uri="x"))
    analyzers.default_evaluate(candidate=cand, plan=_motion_plan(), brief=None, workdir=tmp_path, deadline=None,
                               visual=None, semantic=None)


# ── SEM-001 / SEM-002 / SEM-006: initial compliance vs revision preservation, typed must_keep ────
def _keep_plan(must_keep, identity=()):
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2, must_keep=list(must_keep),
                facts=[], shots=[Shot(shot_id="s1", duration_s=2, description="d", identity_ids=list(identity),
                                      overlays=[OverlaySpec(overlay_id="o1", text="Only $49 today")])])


def test_initial_candidate_must_keep_is_reference_compliance_not_preservation():
    from core.requirements import preservation_checks
    initial = Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4")
    st = {c.check_id: c.state for c in preservation_checks(None, _keep_plan(["bag"], identity=["bag"]), initial.candidate_id,
                                                           initial)}
    assert st == {"preservation:bag": "NOT_APPLICABLE"}                       # identity checks cover it
    st = {c.check_id: c.state for c in preservation_checks(None, _keep_plan(["bag"]), initial.candidate_id, initial)}
    assert st == {"preservation:bag": "NOT_VERIFIED"}                         # nothing covers it: never a pass
    revision = initial.model_copy(update={"parent_id": "c0"})
    st = {c.check_id: c.state for c in preservation_checks(None, _keep_plan(["bag"], identity=["bag"]),
                                                           revision.candidate_id, revision)}
    assert st == {"preservation:bag": "NOT_VERIFIED"}                         # revision needs parent evidence


def test_text_must_keep_routes_to_ocr_not_masks():
    from core.requirements import must_keep_kind, preservation_checks
    plan = _keep_plan(["$49", "bag", "Free shipping"])
    assert must_keep_kind("$49", plan) == "text" and must_keep_kind("bag", plan) == "visual"
    revision = Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4", parent_id="c0")
    cs = {c.check_id: c for c in preservation_checks(None, plan, revision.candidate_id, revision)}
    assert cs["preservation:$49"].state == "NOT_APPLICABLE" and "OCR" in cs["preservation:$49"].reason
    assert cs["preservation:bag"].state == "NOT_VERIFIED"


def test_empty_protected_mask_never_certifies():
    from semantic.protection import PreservationError, PreservationMetrics, require_preservation
    with pytest.raises(PreservationError):
        require_preservation(PreservationMetrics(0, 0, 0, 0.0))
