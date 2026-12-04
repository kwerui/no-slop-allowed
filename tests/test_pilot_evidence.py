"""BUG-54/57/58: frame and motion evidence is current and missing measurements are never read as stillness. $0."""
from PIL import Image

from core.clip_checks import camera_label, sample_frames, summarize
from core.evaluation import Analyzers, Judgement, evaluate_clip
from test_evaluation_contract import media, plan, shot  # noqa: F401  (media is a fixture)


def test_failed_extraction_never_reuses_stale_frame(tmp_path):
    video = tmp_path / "clip.mp4"; video.write_bytes(b"invalid video")
    frames = tmp_path / "frames"; frames.mkdir()
    Image.new("RGB", (64, 64), "red").save(frames / "clip_t001.00.png")
    assert not sample_frames(video, duration_s=2.0, workdir=frames, n=1, timeout_s=5)


def test_valid_clip_still_samples_new_frames(media, tmp_path):
    got = sample_frames(media / "moving.mp4", duration_s=2.0, workdir=tmp_path, n=2, timeout_s=20)
    assert len(got) == 2 and all(p.stat().st_size > 0 for _, p in got)


UNTRACKED = [{"i": i, "mad": 2.0, "luma": 100.0, "dx": None, "dy": None, "log_scale": None, "rot": None,
              "residual_p90": None, "features": 0} for i in range(10)] + [{"i": 10, "luma": 100.0, "last": True}]


def test_missing_tracks_are_counted_not_read_as_zero_motion():
    s = summarize(UNTRACKED)
    assert s["changed_pairs"] == 10 and s["measured_pairs"] == 0


def test_untracked_changed_frames_are_not_verified_not_static_or_still(monkeypatch, media):
    import core.clip_checks as cc
    monkeypatch.setattr(cc, "measure_pairs", lambda frames: UNTRACKED)
    s1 = shot(camera="static camera")
    an = Analyzers(inspect_frames=lambda subject, qs, deadline=None: {q.question_id: Judgement("PASS", .9, method="fake")
                                                                      for q in qs})
    r = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s1, plan=plan(s1), analyzers=an, workdir=media)
    st = {c.check_id: c.state for c in r.checks}
    assert st.get("action:s1") != "FAIL" and st.get("camera:s1") != "PASS", st


def _asked(media, s1, answer):
    asked = []
    def frames(subject, qs, deadline=None):
        asked.extend(q.question_id for q in qs)
        return {q.question_id: Judgement(answer(q.question_id), .9, method="fake") for q in qs}
    r = evaluate_clip(video_uri=str(media / "moving.mp4"), shot=s1, plan=plan(s1),
                      analyzers=Analyzers(inspect_frames=frames), workdir=media)
    return r, asked


def test_required_end_state_is_verified_separately(media):
    s1 = shot(end_state="The handbag is completely open, with the interior visible.")
    r, asked = _asked(media, s1, lambda q: "FAIL" if q.startswith("end_state") else "PASS")
    assert "end_state:s1" in asked
    assert {c.check_id: c.state for c in r.checks}["end_state:s1"] == "FAIL" and r.verdict != "PASS"
    ok, _ = _asked(media, s1, lambda q: "PASS")
    assert {c.check_id: c.state for c in ok.checks}["end_state:s1"] == "PASS"


# ── BUG-56 ──
def _parent_and_plan(tmp_path):
    from types import SimpleNamespace
    from creative.experiments.hape_offline import fixture
    p = fixture(tmp_path)["plan"]
    s1 = p.shots[0].model_copy(update={"action": "Lift the clasp and open the bag.", "end_state": "Bag completely open.",
                                       "motion_requirement": "subject", "camera": "static"})
    p = p.model_copy(update={"shots": [s1, *p.shots[1:]]})
    return SimpleNamespace(params={"plan_snapshot": p.model_dump(mode="json")}), p


def _with(p, **change):
    return p.model_copy(update={"shots": [p.shots[0].model_copy(update=change), *p.shots[1:]]})


import pytest  # noqa: E402


@pytest.mark.parametrize("change", [{"end_state": "Bag remains closed."}, {"action": "Camera drifts past the bag."},
                                    {"motion_requirement": "camera"}, {"reference_ids": []}])
def test_targeted_repair_cannot_weaken_mandatory_intent(change, tmp_path):
    from creative.production import verify_preservation
    parent, p = _parent_and_plan(tmp_path)
    weaker = _with(p, **change)
    with pytest.raises(ValueError, match="mandatory creative intent"):
        verify_preservation(weaker, parent, {"s1": {"motion", "keyframe"}})


def test_implementation_level_rewording_is_still_permitted(tmp_path):
    from creative.production import verify_preservation
    parent, p = _parent_and_plan(tmp_path)
    ok = _with(p, camera="locked-off static camera")
    verify_preservation(ok, parent, {"s1": {"motion"}})


# ── BUG-59 ──
def _keyframe(media, answer):
    from core.evaluation import evaluate_keyframe
    asked = []
    def img(subject, qs, deadline=None):
        asked.extend(q.question_id for q in qs)
        return {q.question_id: Judgement(answer(q.question_id), .9, method="fake") for q in qs}
    s1 = shot(background="dark muted studio, soft warm side light")
    r = evaluate_keyframe(image_uri=str(media / "still.png"), shot=s1, plan=plan(s1, style="restrained luxury"),
                          analyzers=Analyzers(inspect_image=img, ocr=lambda p, deadline=None: []))
    return r, asked


def test_keyframe_art_direction_is_checked_in_the_same_request(media):
    bad, asked = _keyframe(media, lambda q: "FAIL" if "art_direction" in q else "PASS")
    assert "composition:art_direction@s1" in asked
    assert {c.check_id: c.state for c in bad.checks}["composition:art_direction@s1"] == "FAIL" and not bad.eligible
    good, _ = _keyframe(media, lambda q: "PASS")
    assert {c.check_id: c.state for c in good.checks}["composition:art_direction@s1"] == "PASS"


# ── BUG-49 ──
def test_technical_accept_is_never_commercial_approval():
    import core.policy as pol
    from core.schemas import ArtisticObservation
    from test_core import ok_eval, plan_, sem, vis
    def decide(score):
        ev = ok_eval("c1").model_copy(update={"artistic": [ArtisticObservation(
            dimension=d, score=score, source="model_prediction", rationale="fixture")
            for d in ("originality", "visual_composition")]})
        return pol.decide(pol.Policy(), plan_(), "c1", vis("c1", .95, .95), sem("c1", .95), can_revise=True,
                          evaluation=ev)
    weak, strong = decide(1), decide(5)
    assert weak.verdict == strong.verdict == "accept"                    # technical rules unchanged
    assert weak.commercial_status == "weak_artistic_evidence"
    assert strong.commercial_status == "pending_human_approval"          # never auto-approved
