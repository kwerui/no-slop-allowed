"""Evaluation contract 2.1 (core/evaluation.py): offline, ffmpeg-generated fixtures, fake analyzers."""
from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from core import textmatch
from core.evaluation import (Analyzers, Judgement, TextRead, compare_candidates, evaluate_advertisement,
                             evaluate_clip, evaluate_keyframe, sha256_file)
from core.schemas import (ArtisticObservation, BriefFact, Candidate, CheckResult, EvaluationReport, OverlaySpec, Plan,
                          Preservation, ReferenceAsset, SemanticReport, Shot, VisualCheck, VisualReport)
from rendering.tools import find_tool

FFMPEG = find_tool("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not available")


def ff(*args):
    subprocess.run([FFMPEG, "-v", "error", "-y", *args], check=True, timeout=60)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=1:duration=1", "-frames:v", "1", str(d / "still.png"))
    ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2", "-pix_fmt", "yuv420p", str(d / "moving.mp4"))
    ff("-loop", "1", "-i", str(d / "still.png"), "-t", "2", "-r", "24", "-vf", "scale=320:180", "-pix_fmt", "yuv420p",
       str(d / "frozen.mp4"))
    ff("-loop", "1", "-i", str(d / "still.png"), "-t", "2", "-r", "24", "-vf",
       "scale=w='trunc(640*(1+0.15*t)/2)*2':h=-2:eval=frame,crop=320:180,setsar=1", "-pix_fmt", "yuv420p",
       str(d / "push.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2", "-f", "lavfi", "-i",
       "sine=frequency=440:duration=2", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(d / "cut.mp4"))
    cv2.imwrite(str(d / "blank.png"), np.full((360, 640, 3), 128, np.uint8))
    cv2.imwrite(str(d / "square.png"), cv2.resize(cv2.imread(str(d / "still.png")), (400, 400)))
    (d / "corrupt.png").write_bytes(b"\x89PNG not really")
    (d / "corrupt.mp4").write_bytes(b"\x00\x00\x00 ftypisom" + b"\x00" * 200)
    ref = d / "hero.png"
    cv2.imwrite(str(ref), cv2.imread(str(d / "still.png"))[50:250, 100:300])
    return d


def shot(**kw):
    base = dict(shot_id="s1", duration_s=2.0, description="the hero bag rotates on a plinth", camera="",
                modality="generated_video", motion_requirement="subject", action="the bag rotates 90 degrees")
    base.update(kw)
    return Shot(**base)


def plan(*shots, **kw):
    base = dict(plan_id="p1", brief_id="b", concept="c", format="ad", duration_s=sum(s.duration_s for s in shots),
                shots=list(shots))
    base.update(kw)
    return Plan(**base)


def yes(*_a, **_k):
    return lambda subject, questions, deadline=None: {q.question_id: Judgement("PASS", 0.9, method="fake")
                                                      for q in questions}


ALL_PASS = Analyzers(ocr=lambda p, deadline=None: [], inspect_image=yes(), inspect_frames=yes(),
                     identity=lambda s, refs, deadline=None, time_s=None: Judgement("PASS", 0.9, method="fake"))


# ── schema ─────────────────────────────────────────────────────────────────────────────────────
def test_unverified_needs_reason():
    with pytest.raises(ValueError):
        CheckResult(check_id="x", family="fact", mandatory=True, state="NOT_VERIFIED")
    with pytest.raises(ValueError):
        CheckResult(check_id="x", family="fact", mandatory=True, state="NOT_APPLICABLE")


def test_verdict_aggregation_and_roundtrip():
    ok = CheckResult(check_id="a", family="technical", mandatory=True, state="PASS")
    diag_fail = CheckResult(check_id="b", family="temporal", mandatory=False, state="FAIL")
    nv = CheckResult(check_id="c", family="fact", mandatory=True, state="NOT_VERIFIED", reason="ocr down")
    fail = CheckResult(check_id="d", family="fact", mandatory=True, state="FAIL")
    assert EvaluationReport(kind="clip", subject_uri="x", checks=[ok, diag_fail]).verdict == "PASS"
    assert EvaluationReport(kind="clip", subject_uri="x", checks=[ok, nv]).verdict == "NOT_VERIFIED"
    assert EvaluationReport(kind="clip", subject_uri="x", checks=[ok, nv, fail]).verdict == "FAIL"
    assert EvaluationReport(kind="clip", subject_uri="x", checks=[diag_fail]).verdict == "NOT_VERIFIED"
    assert EvaluationReport(kind="clip", subject_uri="x", checks=[]).verdict == "NOT_VERIFIED"
    r = EvaluationReport(kind="clip", subject_uri="x", checks=[ok, nv])
    dumped = r.model_dump(mode="json")
    assert dumped["verdict"] == "NOT_VERIFIED"
    back = EvaluationReport.model_validate(dumped)
    assert back.verdict == "NOT_VERIFIED" and [c.check_id for c in back.blocking] == ["c"]


def test_artistic_scores_cannot_rescue_ineligible_candidates():
    ok = CheckResult(check_id="a", family="technical", mandatory=True, state="PASS")
    fail = CheckResult(check_id="fact:prize", family="fact", mandatory=True, state="FAIL")
    art = lambda s: [ArtisticObservation(dimension="originality", score=s, source="model_prediction")]  # noqa: E731
    good = EvaluationReport(kind="advertisement", subject_uri="a", candidate_id="cA", checks=[ok], artistic=art(1.5),
                            subject_sha256="a" * 64)
    pretty = EvaluationReport(kind="advertisement", subject_uri="b", candidate_id="cB", checks=[ok, fail],
                              subject_sha256="b" * 64,
                              artistic=art(5))
    res = compare_candidates([pretty, good])
    assert res.winner_id == "cA" and res.ranking == ["cA"] and res.ineligible == {"cB": ["fact:prize"]}
    none = compare_candidates([pretty])
    assert none.winner_id is None and none.best_effort_id == "cB"


# ── textmatch (QUA-004) ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("expected,observed,ok", [
    ("$4,000 in prizes", "$4,000 IN PRIZES", True),
    ("$4,000 in prizes", "£4,000 in prizes", False),
    ("$4,000 in prizes", "$40,000 in prizes", False),
    ("Visit unflat.ai/join", "visit https://www.unflat.ai/join", True),
    ("Visit unflat.ai/join", "visit unflat.io/join", False),
    ("Nike Air Max", "NIKE AIR MAX", True),
    ("Nike Air Max", "Nlke Air Max", False),
])
def test_exact_critical_text(expected, observed, ok):
    assert textmatch.match(expected, observed)[0] is ok


# ── keyframe ───────────────────────────────────────────────────────────────────────────────────
def test_keyframe_without_analyzers_is_not_verified(media):
    r = evaluate_keyframe(image_uri=str(media / "still.png"), shot=shot(), plan=plan(shot()))
    assert r.verdict == "NOT_VERIFIED" and r.subject_sha256 == sha256_file(media / "still.png")
    assert {c.state for c in r.checks if c.family == "technical"} == {"PASS"}


def test_keyframe_passes_with_analyzers(media):
    r = evaluate_keyframe(image_uri=str(media / "still.png"), shot=shot(), plan=plan(shot()), analyzers=ALL_PASS)
    assert r.verdict == "PASS", [(c.check_id, c.state, c.reason) for c in r.blocking]


@pytest.mark.parametrize("name,check", [("blank.png", "technical:not_blank"), ("square.png", "delivery:aspect"),
                                        ("corrupt.png", "technical:decode")])
def test_invalid_keyframes_fail(media, name, check):
    r = evaluate_keyframe(image_uri=str(media / name), shot=shot(), plan=plan(shot()), analyzers=ALL_PASS)
    assert r.verdict == "FAIL" and check in [c.check_id for c in r.blocking]
    c = next(c for c in r.blocking if c.check_id == check)
    assert c.suggestion.operation == "regenerate_keyframe" and c.suggestion.target.shot_ids == ["s1"]


def test_keyframe_model_drawn_text_fails_with_region(media):
    an = Analyzers(ocr=lambda p, deadline=None: [TextRead("SALE 50% OFF", 0.95, (10, 20, 120, 30))],
                   inspect_image=yes())
    r = evaluate_keyframe(image_uri=str(media / "still.png"), shot=shot(), plan=plan(shot()), analyzers=an)
    c = next(c for c in r.checks if c.check_id == "text:unintended@s1")
    assert c.state == "FAIL" and c.region == {"bbox": [10, 20, 120, 30]}


def test_keyframe_identity_uses_approved_reference_hash(media):
    ref = ReferenceAsset(reference_id="ref:hero", uri=str(media / "hero.png"), approved=True,
                         sha256=sha256_file(media / "hero.png"))
    s = shot(reference_ids=["ref:hero"], identity_ids=["ref:hero"])
    drift = Analyzers(ocr=ALL_PASS.ocr, inspect_image=yes(),
                      identity=lambda p, refs, deadline=None, time_s=None: Judgement(
                          "FAIL", 0.8, defects=("logo shape differs",), region={"bbox": [1, 2, 3, 4]}))
    r = evaluate_keyframe(image_uri=str(media / "still.png"), shot=s, plan=plan(s, references=[ref]), analyzers=drift)
    assert r.verdict == "FAIL" and r.reference_hashes == {"ref:hero": ref.sha256}
    assert next(c for c in r.blocking if c.family == "identity").region == {"bbox": [1, 2, 3, 4]}
    stale = ref.model_copy(update={"sha256": "0" * 64})
    r2 = evaluate_keyframe(image_uri=str(media / "still.png"), shot=s, plan=plan(s, references=[stale]),
                           analyzers=ALL_PASS)
    assert any(c.family == "provenance" and c.state == "FAIL" for c in r2.blocking)


def test_undeclared_intent_blocks_certification(media):
    legacy = Shot(shot_id="s1", duration_s=2.0, description="bag")
    r = evaluate_keyframe(image_uri=str(media / "still.png"), shot=legacy, plan=plan(legacy), analyzers=ALL_PASS)
    assert r.verdict == "NOT_VERIFIED" and "intent:declared@s1" in [c.check_id for c in r.blocking]


# ── clip ───────────────────────────────────────────────────────────────────────────────────────
def test_required_action_still_clip_fails(media):
    r = evaluate_clip(video_uri=str(media / "frozen.mp4"), shot=shot(), plan=plan(shot()), analyzers=ALL_PASS,
                      workdir=media)
    ids = {c.check_id: c.state for c in r.blocking}
    assert r.verdict == "FAIL" and ids.get("action:s1") == "FAIL" and ids.get("temporal:frozen@s1") == "FAIL"
    assert next(c for c in r.blocking if c.check_id == "action:s1").suggestion.target.stage == "motion"


def test_intentional_photography_is_not_a_failed_animation(media):
    s = shot(modality="generated_still", motion_requirement="none", action="", camera="static")
    r = evaluate_clip(video_uri=str(media / "frozen.mp4"), shot=s, plan=plan(s), analyzers=ALL_PASS, workdir=media)
    assert r.verdict == "PASS", [(c.check_id, c.state, c.reason) for c in r.blocking]
    assert next(c for c in r.checks if c.check_id == "temporal:frozen@s1").state == "NOT_APPLICABLE"


def test_camera_move_alone_does_not_satisfy_subject_action(media):
    s = shot(camera="slow push in")
    r = evaluate_clip(video_uri=str(media / "push.mp4"), shot=s, plan=plan(s), analyzers=ALL_PASS, workdir=media)
    states = {c.check_id: c.state for c in r.checks}
    assert states["action:s1"] != "PASS"
    s2 = shot(camera="slow push in", motion_requirement="camera", action="")
    r2 = evaluate_clip(video_uri=str(media / "push.mp4"), shot=s2, plan=plan(s2), analyzers=ALL_PASS, workdir=media)
    cam = next(c for c in r2.checks if c.check_id == "camera:s1")
    assert cam.state == "PASS" and cam.observed["camera"] == "push_in"
    s3 = shot(camera="pan left", motion_requirement="camera", action="")
    r3 = evaluate_clip(video_uri=str(media / "push.mp4"), shot=s3, plan=plan(s3), analyzers=ALL_PASS, workdir=media)
    assert next(c for c in r3.checks if c.check_id == "camera:s1").state != "PASS"


def test_moving_clip_passes_and_exposes_usable_intervals(media):
    # testsrc2's moving objects dominate the frame, so a "locked camera" claim stays NOT_VERIFIED there
    # (camera and subject motion cannot be separated); with no camera claim the clip certifies.
    s = shot(camera="")
    r = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s, plan=plan(s), analyzers=ALL_PASS, workdir=media,
                      keyframe_uri=str(media / "hero.png"))
    assert r.verdict == "PASS", [(c.check_id, c.state, c.reason) for c in r.blocking]
    iv = r.usable_intervals
    assert iv and iv[0].subject_motion is True and iv[0].action_state == "PASS"
    assert iv[0].end_s - iv[0].start_s >= 1.5


def test_clip_action_unverified_without_perception(media):
    r = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=shot(), plan=plan(shot()), workdir=media)
    assert r.verdict == "NOT_VERIFIED"
    assert next(c for c in r.checks if c.check_id == "action:s1").state == "NOT_VERIFIED"


def test_temporal_identity_drift_is_localized(media):
    ref = ReferenceAsset(reference_id="ref:hero", uri=str(media / "hero.png"), approved=True)
    s = shot(reference_ids=["ref:hero"])

    def identity(p, refs, deadline=None, time_s=None):
        return Judgement("FAIL" if time_s and time_s > 1.0 else "PASS", 0.8, defects=("bag colour changed",))

    an = Analyzers(inspect_frames=yes(), identity=identity)
    r = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s, plan=plan(s, references=[ref]), analyzers=an,
                      workdir=media)
    c = next(c for c in r.blocking if c.family == "identity")
    assert c.state == "FAIL" and c.time_s[0] > 1.0


def test_invalid_clip_fails_technical(media):
    r = evaluate_clip(video_uri=str(media / "corrupt.mp4"), shot=shot(), plan=plan(shot()), analyzers=ALL_PASS)
    assert r.verdict in ("FAIL", "NOT_VERIFIED") and r.verdict != "PASS"
    assert any(c.check_id == "technical:decode" for c in r.blocking)


# ── complete advertisement ─────────────────────────────────────────────────────────────────────
def _ad(media, **plan_kw):
    s = shot(audio="upbeat track", overlays=[OverlaySpec(overlay_id="o1", text="$4,000 in prizes",
                                                         fact_ids=["fact:prize"])])
    p = plan(s, facts=[BriefFact(fact_id="fact:prize", value="$4,000 in prizes", source_id="brief#L3")],
             must_keep=["bag"], **plan_kw)
    # D1: generated motion is measured against its actual approved keyframe (still.png), so the clip report carries
    # provenance:keyframe and the motion asset is bound to that anchor by id, URI, SHA-256 and conditioning.
    from eval_fixtures import approved_anchor
    anchor, binding, _ = approved_anchor(media, p, s, image=media / "still.png")
    clip = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s, plan=p, analyzers=ALL_PASS, workdir=media,
                         keyframe_uri=anchor.uri)
    # W2 contract: clip evidence counts only when bound to the candidate's exact motion asset bytes
    # (CORE-027), and must_keep preservation applies to a revision of a parent (SEM-001)
    from core.schemas import MediaAsset
    cand = Candidate(candidate_id="c1", brief_id="b", plan_id="p1", asset_uri=str(media / "cut.mp4"),
                     parent_id="c0", assets=[anchor, MediaAsset(asset_id="m1", shot_id="s1", stage="motion",
                                                        uri=str(media / "moving.mp4"), sha256=clip.subject_sha256,
                                                        actual_media_type="video", **binding)])
    vis = VisualReport(candidate_id="c1", checks=[VisualCheck(name="composition", score=0.8)])
    sem = SemanticReport(candidate_id="c1", reference_id="b", brief_coverage=0.9,
                         preservation=[Preservation(element="bag", score=0.9, status="kept")])
    return s, p, cand, clip, vis, sem


def test_advertisement_passes_with_complete_evidence(media):
    s, p, cand, clip, vis, sem = _ad(media)
    r = evaluate_advertisement(candidate=cand, plan=p, visual=vis, semantic=sem, shot_reports=[clip],
                               text_reads=[TextRead("$4,000 IN PRIZES", 0.9, time_s=1.0)])
    assert r.verdict == "PASS", [(c.check_id, c.state, c.reason, c.defects) for c in r.blocking]


def test_advertisement_without_measured_motion_anchor_is_not_verified(media):
    """Negative of the D1 migration: the same clip measured without its keyframe has no anchor evidence."""
    s, p, cand, _, vis, sem = _ad(media)
    unanchored = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s, plan=p, analyzers=ALL_PASS, workdir=media)
    r = evaluate_advertisement(candidate=cand, plan=p, visual=vis, semantic=sem, shot_reports=[unanchored],
                               text_reads=[TextRead("$4,000 IN PRIZES", 0.9, time_s=1.0)])
    coverage = next(c for c in r.checks if c.check_id == "asset_coverage@s1")
    assert r.verdict == "NOT_VERIFIED" and coverage.observed["missing"] == ["provenance:keyframe@s1"]


@pytest.mark.parametrize("case,expect,check_prefix", [
    ("wrong_currency", "FAIL", "text:rendered"),
    ("ocr_error", "NOT_VERIFIED", "text:rendered"),
    ("missing_visual", "NOT_VERIFIED", "visual:report"),
    ("missing_semantic", "NOT_VERIFIED", "preservation:bag"),
    ("logo_lost", "FAIL", "preservation:bag"),
    ("qc_false", "FAIL", "technical:renderer_qc"),
    ("stale_hash", "FAIL", "provenance:candidate"),
    ("critical_finding", "NOT_VERIFIED", "finding:product_identity"),
    ("no_clip_evidence", "NOT_VERIFIED", "motion:s1"),
    ("silent_fallback", "FAIL", "provenance:degradation@s1"),
])
def test_advertisement_blocks(media, case, expect, check_prefix):
    s, p, cand, clip, vis, sem = _ad(media)
    reads, err, shots = [TextRead("$4,000 in prizes", 0.9, time_s=1.0)], None, [clip]
    if case == "wrong_currency":
        reads = [TextRead("£4,000 in prizes", 0.9, time_s=1.0)]
    elif case == "ocr_error":
        reads, err = None, "TimeoutError"
    elif case == "missing_visual":
        vis = None
    elif case == "missing_semantic":
        sem = None
    elif case == "logo_lost":
        sem = sem.model_copy(update={"preservation": [Preservation(element="bag", score=0.1, status="lost")]})
    elif case == "qc_false":
        cand = cand.model_copy(update={"params": {"render": {"qc": {"technical_pass": False, "checks": [
            {"name": "loudness", "passed": False}]}}}})
    elif case == "stale_hash":
        cand = cand.model_copy(update={"sha256": "f" * 64})
    elif case == "critical_finding":
        sem = sem.model_copy(update={"creative_findings": [{
            "shot_id": "s1", "timestamp_seconds": 1.0, "category": "product_identity", "severity": "fail",
            "confidence": 0.9, "evidence": "bag has two handles", "suggested_correction": "one handle"}]})
    elif case == "no_clip_evidence":
        shots = []
    elif case == "silent_fallback":
        cand = cand.model_copy(update={"degraded": ["s1:still_instead_of_video:timeout"]})
    r = evaluate_advertisement(candidate=cand, plan=p, visual=vis, semantic=sem, shot_reports=shots,
                               text_reads=reads, text_error=err)
    assert r.verdict == expect, [(c.check_id, c.state) for c in r.blocking]
    assert any(c.check_id.startswith(check_prefix) and c.state == expect for c in r.blocking)


def test_overlay_amount_not_in_brief_fails_spec(media):
    s = shot(overlays=[OverlaySpec(overlay_id="o1", text="£4,000 in prizes")])
    p = plan(s, facts=[BriefFact(fact_id="fact:prize", value="$4,000 in prizes", source_id="brief")])
    cand = Candidate(candidate_id="c1", brief_id="b", plan_id="p1", asset_uri=str(media / "cut.mp4"))
    r = evaluate_advertisement(candidate=cand, plan=p, text_reads=[TextRead("£4,000 in prizes", 0.9, time_s=1)])
    assert any(c.check_id.startswith("fact:spec") and c.state == "FAIL" for c in r.blocking)


def test_missing_cut_is_not_verified(tmp_path):
    s = shot()
    cand = Candidate(candidate_id="c1", brief_id="b", plan_id="p1", asset_uri=str(tmp_path / "nope.mp4"))
    assert evaluate_advertisement(candidate=cand, plan=plan(s)).verdict == "NOT_VERIFIED"


# ── CORE-003/007: an action PASS is localized, and only intervals containing it keep the PASS ─────
def test_action_pass_carries_localized_range(media):
    s = shot(camera="")
    r = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s, plan=plan(s), analyzers=ALL_PASS, workdir=media)
    act = next(c for c in r.checks if c.check_id == "action:s1")
    assert act.state == "PASS"
    a, b = act.observed["action_range_s"]
    assert 0.0 <= a < b <= 2.0 + 1e-6 and list(act.time_s) == [a, b]
    for iv in r.usable_intervals:
        if iv.action_state == "PASS":
            assert iv.start_s <= a and b <= iv.end_s


def test_action_inside_holds_is_localized_to_the_motion(media):
    """CORE-003/007/009: 1 s hold, 1.5 s action, 1.5 s hold. The holds must not hide the action (CORE-009), the
    action PASS is localized to the moving span, and only an interval containing that span carries the PASS."""
    mid = media / "mid.mp4"
    ff("-i", str(media / "moving.mp4"), "-frames:v", "1", str(media / "mv_first.png"))
    ff("-ss", "1.45", "-i", str(media / "moving.mp4"), "-frames:v", "1", str(media / "mv_last.png"))
    ff("-loop", "1", "-i", str(media / "mv_first.png"), "-loop", "1", "-i", str(media / "mv_last.png"),
       "-i", str(media / "moving.mp4"), "-filter_complex",
       "[0:v]trim=0:1,fps=24,setpts=PTS-STARTPTS,format=yuv420p[a];"
       "[2:v]trim=0:1.5,fps=24,setpts=PTS-STARTPTS,format=yuv420p[b];"
       "[1:v]trim=0:1.5,fps=24,setpts=PTS-STARTPTS,format=yuv420p[c];[a][b][c]concat=n=3:v=1",
       "-pix_fmt", "yuv420p", str(mid))
    s = shot(camera="", duration_s=1.5)
    r = evaluate_clip(video_uri=str(mid), shot=s, plan=plan(s), analyzers=ALL_PASS, workdir=media)
    act = next(c for c in r.checks if c.check_id == "action:s1")
    assert act.state == "PASS", (act.defects, act.reason)
    a, b = act.observed["action_range_s"]
    assert a == pytest.approx(1.0, abs=0.1) and b == pytest.approx(2.5, abs=0.1)
    passing = [iv for iv in r.usable_intervals if iv.action_state == "PASS"]
    assert passing and all(iv.start_s <= a and b <= iv.end_s for iv in passing)
    holds = [iv for iv in r.usable_intervals if iv.end_s <= a + 1e-6 or iv.start_s >= b - 1e-6]
    assert all(iv.action_state != "PASS" for iv in holds)                                   # holds never certify


def _summary(**kw):
    base = {"cuts": [], "flicker_idx": [], "frozen_idx": [], "residual_p90_median": 1.0, "moving_idx": []}
    base.update(kw)
    return base


def test_usable_intervals_pass_only_where_the_action_fits():
    from core.clip_checks import action_range, usable_intervals
    s = _summary(cuts=[11], moving_idx=[2, 3, 4, 5])          # 24 frames @12fps, hard cut after frame 11
    rng = action_range(s)
    assert rng == (round(2 / 12, 3), 0.5)
    iv = usable_intervals(s, 24, shot(), "PASS", True, "static", rng)
    assert [(i.start_s, i.end_s, i.action_state) for i in iv] == [(0.0, round(11 / 12, 3), "PASS"),
                                                                 (1.0, 2.0, "NOT_VERIFIED")]
    assert "action range outside" in iv[1].action_evidence
    # PASS with no localized action → no interval can certify it
    iv2 = usable_intervals(s, 24, shot(), "PASS", True, "static", None)
    assert {i.action_state for i in iv2} == {"NOT_VERIFIED"}
    # a FAIL stays a FAIL everywhere; it is never upgraded
    iv3 = usable_intervals(s, 24, shot(), "FAIL", True, "static", rng)
    assert {i.action_state for i in iv3} == {"FAIL"}


def test_unlocalized_action_pass_is_downgraded():
    from core.clip_checks import localize_action
    c = CheckResult(check_id="action:s1", family="action", state="PASS", mandatory=True)
    got = localize_action(c, _summary())
    assert got.state == "NOT_VERIFIED" and "not localized" in got.reason
    ok = localize_action(c, _summary(moving_idx=[6, 7]))
    assert ok.state == "PASS" and ok.observed["action_range_s"] == [0.5, round(8 / 12, 3)]
    fail = CheckResult(check_id="action:s1", family="action", state="FAIL", mandatory=True)
    assert localize_action(fail, _summary()) is fail


def test_camera_move_pass_is_localized_for_interval_selection(media):
    """CORE-003/007 with Agent B's select_interval: a camera-required shot's camera PASS carries
    observed.action_range_s, and its usable intervals carry the required-motion state, not NOT_APPLICABLE."""
    s = shot(camera="slow push in", motion_requirement="camera", action="")
    r = evaluate_clip(video_uri=str(media / "push.mp4"), shot=s, plan=plan(s), analyzers=ALL_PASS, workdir=media)
    cam = next(c for c in r.checks if c.check_id == "camera:s1")
    assert cam.state == "PASS"
    a, b = cam.observed["action_range_s"]
    assert 0.0 <= a < b <= 2.0 + 1e-6
    passing = [iv for iv in r.usable_intervals if iv.action_state == "PASS"]
    assert passing and all(iv.start_s <= a and b <= iv.end_s for iv in passing)
    # a wrong camera direction is never a usable PASS interval
    s3 = shot(camera="pan left", motion_requirement="camera", action="")
    r3 = evaluate_clip(video_uri=str(media / "push.mp4"), shot=s3, plan=plan(s3), analyzers=ALL_PASS, workdir=media)
    assert all(iv.action_state != "PASS" for iv in r3.usable_intervals)


# ── CORE-008: transient identity drift is detected, or the identity check says it cannot be ─────────
def _blue_is_drift(p, refs, deadline=None, time_s=None):
    img = cv2.imread(str(p))
    drift = img is not None and img[..., 0].mean() > 150 and img[..., 2].mean() < 80
    return Judgement("FAIL" if drift else "PASS", 0.8, defects=("product turned blue",) if drift else ())


def test_transient_identity_drift_is_detected(media):
    clip = media / "flash.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=4", "-vf",
       "drawbox=x=0:y=0:w=iw:h=ih:color=blue@1:t=fill:enable='between(t,2.4,2.6)'", "-pix_fmt", "yuv420p", str(clip))
    ref = ReferenceAsset(reference_id="ref:hero", uri=str(media / "hero.png"), approved=True)
    s = shot(reference_ids=["ref:hero"], duration_s=4.0, camera="")
    an = Analyzers(inspect_frames=yes(), identity=_blue_is_drift)
    r = evaluate_clip(video_uri=str(clip), shot=s, plan=plan(s, references=[ref]), analyzers=an, workdir=media)
    c = next(c for c in r.checks if c.family == "identity")
    assert c.state == "FAIL" and 2.3 <= c.time_s[0] <= 2.7, (c.state, c.time_s, c.reason)


def test_identity_pass_needs_temporal_coverage(media):
    long = media / "long.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24:duration=20", "-pix_fmt", "yuv420p", str(long))
    ref = ReferenceAsset(reference_id="ref:hero", uri=str(media / "hero.png"), approved=True)
    s = shot(reference_ids=["ref:hero"], duration_s=20.0, camera="")
    an = Analyzers(inspect_frames=yes(), identity=_blue_is_drift)       # every checked frame matches
    r = evaluate_clip(video_uri=str(long), shot=s, plan=plan(s, references=[ref]), analyzers=an, workdir=media)
    c = next(c for c in r.checks if c.family == "identity")
    assert c.state == "NOT_VERIFIED" and "no checked frame" in c.reason and c.observed["max_gap_s"] > 1.0
    short = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=shot(reference_ids=["ref:hero"], camera=""),
                          plan=plan(shot(reference_ids=["ref:hero"], camera=""), references=[ref]), analyzers=an,
                          workdir=media)
    ok = next(c for c in short.checks if c.family == "identity")
    assert ok.state == "PASS" and ok.observed["max_gap_s"] <= 1.0
