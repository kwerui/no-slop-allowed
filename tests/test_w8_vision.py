"""W8 vision acceptance: VIS-010 (per-shot camera intent), VIS-017 (rendered tick boundaries), VIS-019 (gate)."""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import vision
import vision.cli as vcli
from core.schemas import Candidate, NextAction, Plan, Shot, VisualReport
from rendering.tools import find_tool
from vision.engine import _intent_from_plan, _shot_intents
from vision.media import probe_media
from vision.schemas import ColorGradeKeyframe, ShotPlan, VirtualCameraKeyframe

FFMPEG = find_tool("ffmpeg")


def _plan(*cams: str, durations=None) -> Plan:
    durations = durations or [1.0] * len(cams)
    return Plan(brief_id="b", concept="c", format="f", aspect_ratio="16:9", duration_s=sum(durations),
                shots=[Shot(shot_id=f"s{i + 1}", duration_s=d, description="x", camera=c)
                       for i, (c, d) in enumerate(zip(cams, durations))])


# ── VIS-010 ──────────────────────────────────────────────────────────────────────────────────────
def test_each_shot_keeps_its_own_camera_intent():
    for cams in (("handheld follow", "smooth gimbal glide"), ("smooth gimbal glide", "handheld follow")):
        by_shot = {s["shot_id"]: s["camera_motion_intent"] for s in _shot_intents(_plan(*cams), None, 2.0)}
        assert set(by_shot.values()) == {"handheld", "smooth"}
        # the clip-wide intent never licenses flattening the handheld shot, whichever order the shots come in
        assert _intent_from_plan(_plan(*cams)).camera_motion_intent == "handheld"


def _video(path: Path, n=12, fps=12) -> Path:
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={fps}",
                    "-frames:v", str(n), "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
    return path


def _stab_plan() -> ShotPlan:
    cam = VirtualCameraKeyframe(frame_index=0, timestamp_s=0, cx=0.5, cy=0.5, crop_w=1.0, crop_h=1.0,
                                rotation_deg=3.0, tx_norm=0.02, ty_norm=0.01, scale=1.05)
    grade = ColorGradeKeyframe(frame_index=0, timestamp_s=0)
    return ShotPlan(operations=["stabilize", "horizon"], target_width=320, target_height=180,
                    active_source_bbox=(0, 0, 320, 180), cameras=[cam], grades=[grade],
                    mean_horizon_correction_deg=3.0)


def _apply(tmp_path, plan, intent_by_shot):
    src = _video(tmp_path / "v.mp4")
    cand = Candidate(candidate_id="parent", brief_id="b", plan_id=plan.plan_id, asset_uri=str(src))
    rep = VisualReport(candidate_id="parent", producer="vision", checks=[], shot_plan=_stab_plan().model_dump(),
                       intent={"camera_motion_intent": "smooth"}, intent_by_shot=intent_by_shot)
    return vision.apply(candidate=cand, report=rep, plan=plan, workdir=tmp_path / "w",
                        action=NextAction(route_to="vision", instructions="stabilize_and_level"))


def test_handheld_scene_is_not_stabilized_because_of_an_adjacent_smooth_scene(tmp_path):
    # even when a stale/global intent says "smooth", one handheld shot withholds the clip-wide stabilization pass
    plan = _plan("handheld run", "smooth dolly")
    child = _apply(tmp_path, plan, _shot_intents(plan, None, 1.0))
    scope = child.params["derivation"]["scope"]
    assert "stabilize" not in scope["operations"] and "stabilize" in scope["neutralised"]
    assert scope["operations"] == ["horizon"]


def test_all_smooth_shots_still_get_stabilized(tmp_path):
    plan = _plan("smooth dolly", "gimbal orbit")
    child = _apply(tmp_path, plan, _shot_intents(plan, None, 1.0))
    assert "stabilize" in child.params["derivation"]["scope"]["operations"]


# ── VIS-017 ──────────────────────────────────────────────────────────────────────────────────────
def test_uneven_trim_maps_each_shot_to_its_rendered_ticks():
    plan = _plan("static", "handheld", durations=[2.0, 2.0])
    # the renderer trimmed s1 to 0.5 s and kept s2 at 2.0 s: plan-scaling would put the cut at 1.25 s
    timeline = {"fps": "24", "video_track": [{"shot_id": "s1", "timeline_in": 0, "duration_ticks": 12},
                                             {"shot_id": "s2", "timeline_in": 12, "duration_ticks": 48}]}
    cand = Candidate(brief_id="b", plan_id=plan.plan_id, asset_uri="x.mp4",
                     params={"render": {"reports": {"timeline": timeline}}})
    shots = {s["shot_id"]: s for s in _shot_intents(plan, cand, 2.5)}
    assert (shots["s1"]["start_s"], shots["s1"]["end_s"]) == (0.0, 0.5)
    assert (shots["s2"]["start_s"], shots["s2"]["end_s"]) == (0.5, 2.5)
    assert {s["localization"] for s in shots.values()} == {"rendered_timeline"}
    # without a rendered timeline the fallback is used, and it says so
    approx = {s["shot_id"]: s for s in _shot_intents(plan, Candidate(brief_id="b", plan_id="p", asset_uri="x"), 2.5)}
    assert approx["s1"]["end_s"] == 1.25 and approx["s1"]["localization"] == "plan_scaled_approximation"


# ── VIS-019 ──────────────────────────────────────────────────────────────────────────────────────
def _report(sev=(), status="consistent", accepted=None):
    return SimpleNamespace(issues=[SimpleNamespace(severity=s) for s in sev], physical_status=status,
                           correction=None if accepted is None else SimpleNamespace(accepted=accepted))


def test_gate_mode_fails_on_mandatory_failure_and_diagnostics_stay_zero(tmp_path, monkeypatch):
    assert vcli.gate_exit(_report()) == 0
    assert vcli.gate_exit(_report(sev=("warning",))) == 0
    assert vcli.gate_exit(_report(sev=("error",))) == vcli.GATE_FAIL
    assert vcli.gate_exit(_report(status="likely_impossible")) == vcli.GATE_FAIL
    assert vcli.gate_exit(_report(accepted=False)) == vcli.GATE_FAIL
    assert vcli.gate_exit(_report(status="abstain")) == vcli.GATE_UNVERIFIED

    bad = SimpleNamespace(**vars(_report(sev=("error",))), model_dump=lambda **k: {"verdict": "bad"})
    monkeypatch.setattr(vcli, "evaluate_and_correct", lambda *a, **k: bad)
    clip = str(tmp_path / "c.mp4")
    assert vcli.main(["analyze", clip]) == 0                 # diagnostic semantics unchanged
    assert vcli.main(["analyze", clip, "--gate"]) == vcli.GATE_FAIL


# ── VIS-011 ──────────────────────────────────────────────────────────────────────────────────────
def _styled(style: str, camera: str = "") -> Plan:
    return Plan(brief_id="b", concept="c", format="f", aspect_ratio="16:9", duration_s=1.0, style=style,
                shots=[Shot(shot_id="s1", duration_s=1.0, description="hero product", camera=camera)])


def test_deliberate_symmetric_and_off_center_framing_are_judged_in_context():
    from vision.engine import framing_fit
    from vision.schemas import CinematographyIntent

    centred = SimpleNamespace(rule_of_thirds_score=0.1, golden_ratio_score=0.1, vertical_symmetry_score=0.95,
                              saliency_centroid_x=0.5, saliency_centroid_y=0.5)
    sym = _intent_from_plan(_styled("perfectly symmetrical, centered composition"))
    assert sym.framing_intent == "symmetric"
    assert framing_fit(centred, sym) == 0.95 > framing_fit(centred, CinematographyIntent())

    edge = SimpleNamespace(rule_of_thirds_score=0.05, golden_ratio_score=0.05, vertical_symmetry_score=0.2,
                           saliency_centroid_x=0.9, saliency_centroid_y=0.5)
    off = _intent_from_plan(_styled("minimal", camera="off-centered subject, lots of negative space"))
    assert off.framing_intent == "off_center"
    assert framing_fit(edge, off) == 1.0 > framing_fit(edge, CinematographyIntent())
    # undeclared framing keeps the previous advisory grid behaviour
    assert _intent_from_plan(_styled("bright")).framing_intent == "any"


# ── VIS-012 / VIS-013 / VIS-016: synthetic clips ────────────────────────────────────────────────
def _texture(rng, w, h, cell):
    import cv2
    import numpy as np
    small = rng.integers(0, 255, (h // cell + 1, w // cell + 1, 3), dtype=np.uint8)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def _write(path: Path, frames, fps=16.0) -> Path:
    import cv2
    h, w = frames[0].shape[:2]
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in frames:
        wr.write(f)
    wr.release()
    return path


def test_real_parallax_is_flagged_ambiguous_not_a_severe_defect(tmp_path):
    import numpy as np
    from vision.schemas import CandidateMedia

    rng = np.random.default_rng(7)
    W, H = 640, 360
    # looking past slats at a background: two RIGID depth layers interleaved in 60-px bands, the near layer
    # moving 7x faster - real parallax. Before VIS-012 this was judged likely_impossible.
    far, near = _texture(rng, W + 300, H, 16), _texture(rng, W + 300, H, 16)
    frames = []
    for i in range(12):
        f = far[:, 2 * i: 2 * i + W].copy()
        for r in range(60, H, 120):
            f[r:r + 60] = near[r:r + 60, 14 * i: 14 * i + W]
        frames.append(f)
    rep, _ = vision.analyze_media(CandidateMedia(asset_id="px", kind="video", path=str(_write(tmp_path / "p.mp4",
                                                                                                frames))))
    geo = rep.measurements.geometry_physics
    assert rep.physical_status not in ("likely_impossible", "inconsistent"), rep.physical_status
    flagged = [v for v in rep.constraint_violations if v.type == "parallax_or_independent_rigid_motion"]
    assert flagged and all(v.status == "ambiguous_or_stylised" for v in flagged)
    # VIS-013: no confidence in the report claims calibration
    assert all(v.confidence.calibration == "heuristic_uncalibrated" for v in rep.constraint_violations)
    assert geo.confidence.calibration == "heuristic_uncalibrated"


def test_short_injected_artifact_is_sampled_and_coverage_recorded(tmp_path):
    import numpy as np
    from vision.media import probe_media, sample_media_frames

    rng = np.random.default_rng(3)
    big = _texture(rng, 640 + 240, 360, 16)
    frames = [big[:, 2 * i: 2 * i + 640].copy() for i in range(120)]
    frames[61] = 255 - frames[61]                    # one-frame glitch between the uniform anchors
    info = probe_media(_write(tmp_path / "g.mp4", frames, fps=24.0), kind="video")
    report: dict = {}
    _, _, idx, _ = sample_media_frames(info, max_frames=24, report=report)
    assert 61 in idx and 61 in report["suspicious_frames"]
    assert {"max_gap_s", "unsampled_intervals_s", "complete"} <= set(report)
    _, _, uniform, _ = sample_media_frames(info, max_frames=24, adaptive=False)
    assert 61 not in uniform                          # what the fixed sampler would have missed


# ── G2: variable frame rate keeps true timestamps ────────────────────────────────────────────────
def _vfr_clip(path: Path, size="160x96", colour=None) -> Path:
    """40 frames: 30 at 30 fps (0..0.967 s), then 10 at 10 fps (1.0..1.9 s) - true VFR, explicit timestamps."""
    src = f"color=c={colour}:s={size}:r=30" if colour else f"testsrc2=s={size}:r=30"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", src, "-frames:v", "40",
                    "-vf", "setpts='if(lt(N,30),N/30,1+(N-30)/10)/TB'", "-fps_mode", "vfr",
                    "-video_track_timescale", "300", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
    return path


def true_time(n: int) -> float:
    return n / 30 if n < 30 else 1 + (n - 30) / 10


def test_vfr_samples_carry_each_frames_true_timestamp(tmp_path):
    from vision.media import probe_media, sample_media_frames
    info = probe_media(str(_vfr_clip(tmp_path / "vfr.mp4")), kind="video")
    report: dict = {}
    _, ts, idx, _ = sample_media_frames(info, max_frames=40, report=report)
    assert len(idx) == 40
    for i, t in zip(idx, ts):                         # index/avg-fps put frame 39 at 1.755 s instead of 1.9 s
        assert abs(t - true_time(i)) < 0.002, (i, t)
