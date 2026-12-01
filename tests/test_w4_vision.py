"""W4 vision repair lifecycle: admitted operations only (VIS-002), immutable child + spatial invalidation
(VIS-001/006), verified target improvement (VIS-007), bounded download (VIS-008), bounded encoder (VIS-009),
exact video length (VIS-020), no source overwrite (VIS-021). Offline only."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

import vision
from core.fetch import FetchError
from core.fileops import SourceAliasError
from core.schemas import Candidate, NextAction, RepairTarget, VisualReport
from rendering.tools import find_tool
from vision.admission import UnsupportedVisionRepair, admitted_ops, restrict_plan
from vision.correct import render_plan
from vision.media import probe_media
from vision.schemas import CandidateMedia, ColorGradeKeyframe, ShotPlan, VirtualCameraKeyframe

FFMPEG = find_tool("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")


def _video(path: Path, *, w=320, h=180, n=12, fps=12, dark=False, audio_s: float | None = None) -> Path:
    src = path.with_suffix(".src.mp4") if audio_s is not None else path
    vf = "eq=brightness=-0.35" if dark else "null"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={fps}",
                    "-frames:v", str(n), "-vf", vf, "-pix_fmt", "yuv420p", str(src)], check=True, timeout=60)
    if audio_s is not None:
        subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(src), "-f", "lavfi", "-i",
                        f"sine=frequency=440:duration={audio_s}", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                        "-c:a", "aac", str(path)], check=True, timeout=60)
    return path


def _frames(path: Path) -> int:
    cap, n = cv2.VideoCapture(str(path)), 0
    while cap.read()[0]:
        n += 1
    cap.release()
    return n


def _plan(info, ops=("exposure", "white_balance", "reframe", "stabilize", "horizon")):
    cam = VirtualCameraKeyframe(frame_index=0, timestamp_s=0, cx=0.4, cy=0.5, crop_w=0.5, crop_h=1.0,
                                rotation_deg=3.0, tx_norm=0.02, ty_norm=0.01, scale=1.05)
    grade = ColorGradeKeyframe(frame_index=0, timestamp_s=0, exposure_ev=0.8, gain_r=1.1, gain_b=0.9, contrast=1.1)
    return ShotPlan(operations=list(ops), target_width=100, target_height=180, active_source_bbox=(0, 0, 160, 180),
                    cameras=[cam], grades=[grade], mean_exposure_ev=0.8, mean_wb_gains=(1.1, 1.0, 0.9),
                    mean_horizon_correction_deg=3.0)


# ── VIS-002 ──────────────────────────────────────────────────────────────────────────────────────
def test_admitted_ops_from_typed_targets_and_suggested_edit_names():
    grade = NextAction(route_to="vision", instructions="fix", repair_targets=[RepairTarget(shot_ids=["s1"],
                                                                                          stage="grade")])
    assert admitted_ops(grade) == {"exposure", "white_balance"}
    assert admitted_ops(NextAction(route_to="vision", instructions="Apply your suggested edits: reframe {}")) == {
        "reframe", "deletterbox"}
    assert admitted_ops(NextAction(route_to="vision", instructions="make it nicer")) == set()


def test_exposure_only_edit_does_not_crop_stabilize_or_rotate(tmp_path):
    src = _video(tmp_path / "v.mp4", dark=True)
    info = probe_media(src, kind="video")
    plan, scope = restrict_plan(_plan(info), {"exposure"}, info)
    assert plan.operations == ["exposure"] and not scope["geometric"]
    assert (plan.target_width, plan.target_height) == (info.width, info.height)
    c, g = plan.cameras[0], plan.grades[0]
    assert (c.crop_w, c.crop_h, c.rotation_deg, c.tx_norm, c.scale) == (1.0, 1.0, 0.0, 0.0, 1.0)
    assert g.exposure_ev == 0.8 and (g.gain_r, g.gain_b) == (1.0, 1.0)
    out = tmp_path / "out.mp4"
    render_plan(info, plan, out)
    post = probe_media(out, kind="video")
    assert (post.width, post.height) == (info.width, info.height) and _frames(out) == _frames(src)


def test_nothing_admitted_is_an_unsupported_repair(tmp_path):
    src = _video(tmp_path / "v.mp4")
    info = probe_media(src, kind="video")
    with pytest.raises(UnsupportedVisionRepair):
        restrict_plan(_plan(info, ops=("reframe",)), {"exposure"}, info)


# ── VIS-001 / VIS-006 ────────────────────────────────────────────────────────────────────────────
def _apply(tmp_path, src, instructions, **params):
    cand = Candidate(candidate_id="parent", brief_id="b", plan_id="p", asset_uri=str(src), attempt_ids=["a1"],
                     fal_request_ids=["r1"], cost_usd=0.3, params={"semantic_layers_uri": "masks.json",
                                                                    "evaluation": {"x": 1}, **params})
    info = probe_media(src, kind="video")
    rep = VisualReport(candidate_id="parent", producer="vision", checks=[],
                              shot_plan=_plan(info).model_dump(), intent={})
    return cand, vision.apply(candidate=cand, report=rep, plan=None, workdir=tmp_path / "w",
                              action=NextAction(route_to="vision", instructions=instructions))


def test_grade_child_keeps_lineage_and_masks(tmp_path):
    src = _video(tmp_path / "v.mp4", dark=True)
    parent, child = _apply(tmp_path, src, "regrade the exposure")
    der = child.params["derivation"]
    assert child.parent_id == "parent" and child.attempt_ids == ["a1"] and child.fal_request_ids == ["r1"]
    assert child.cost_usd == 0.3 and "evaluation" not in child.params
    assert not der["spatial_evidence_stale"] and child.params["semantic_layers_uri"] == "masks.json"
    assert der["scope"]["operations"] == ["exposure", "white_balance"]
    assert set(der["scope"]["neutralised"]) == {"reframe", "stabilize", "horizon"}


def test_geometric_child_invalidates_masks(tmp_path):
    src = _video(tmp_path / "v.mp4")
    _, child = _apply(tmp_path, src, "reframe to 9:16")
    der = child.params["derivation"]
    assert der["spatial_evidence_stale"] and "semantic_layers_uri" not in child.params
    assert der["invalidated_params"] == ["semantic_layers_uri"]


def test_unsupported_vision_action_raises_and_writes_nothing(tmp_path):
    src = _video(tmp_path / "v.mp4")
    with pytest.raises(UnsupportedVisionRepair):
        _apply(tmp_path, src, "make the logo bigger")
    assert not list((tmp_path / "w").glob("vision-r*"))


# ── VIS-007 ──────────────────────────────────────────────────────────────────────────────────────
def test_correction_without_target_improvement_is_rolled_back(tmp_path, monkeypatch):
    from vision import engine
    src = _video(tmp_path / "dark.mp4", dark=True)
    real = engine.analyze_media
    calls = []

    def fake(cand, intent=None, options=None):
        calls.append(cand.path)
        rep, tcs = real(cand, intent=intent, options=options)
        if len(calls) == 1:
            fake.pre = rep
            return rep, tcs
        return fake.pre, tcs                     # post-check: the same issues and score -> nothing resolved
    monkeypatch.setattr(engine, "analyze_media", fake)
    rep = engine.evaluate_and_correct(CandidateMedia(asset_id="a", kind="video", path=str(src)),
                                      options=engine.VisionOptions(apply_corrections=True, output_dir=str(tmp_path / "o")))
    if rep.correction is None or not rep.correction.applied:
        pytest.skip("analyzer planned no correction for the fixture")
    v = rep.correction.verification
    assert not rep.correction.accepted and rep.correction.effective_path == str(src)
    assert "targeted_resolved=[]" in v.reason


# ── VIS-008 / VIS-009 / VIS-020 / VIS-021 ────────────────────────────────────────────────────────
def test_download_is_allowlisted_and_signature_is_never_echoed(tmp_path):
    from vision.engine import _localize_candidate_asset
    c = Candidate(brief_id="b", plan_id="p", asset_uri="https://evil.example/x.mp4?X-Goog-Signature=SECRET123")
    with pytest.raises(FetchError) as e:
        _localize_candidate_asset(c, tmp_path)
    assert "SECRET123" not in str(e.value)
    c = Candidate(brief_id="b", plan_id="p", asset_uri="http://fal.media/x.mp4")
    with pytest.raises(FetchError):
        _localize_candidate_asset(c, tmp_path)


def test_encoder_has_an_absolute_bound_and_leaves_nothing(tmp_path):
    src = _video(tmp_path / "v.mp4", n=48)
    info = probe_media(src, kind="video")
    plan, _ = restrict_plan(_plan(info), {"exposure"}, info)
    out = tmp_path / "out.mp4"
    with pytest.raises(TimeoutError):
        render_plan(info, plan, out, timeout_s=0.0)
    assert not out.exists() and not list(tmp_path.glob(".out.*"))


def test_short_audio_keeps_every_video_frame(tmp_path):
    src = _video(tmp_path / "v.mp4", n=24, audio_s=0.5)
    info = probe_media(src, kind="video")
    plan, _ = restrict_plan(_plan(info), {"exposure"}, info)
    out = tmp_path / "out.mp4"
    render_plan(info, plan, out)
    assert _frames(out) == _frames(src) == 24


def test_output_may_not_alias_the_source(tmp_path):
    src = _video(tmp_path / "v.mp4")
    before = src.read_bytes()
    info = probe_media(src, kind="video")
    plan, _ = restrict_plan(_plan(info), {"exposure"}, info)
    with pytest.raises(SourceAliasError):
        render_plan(info, plan, src)
    link = tmp_path / "hard.mp4"
    try:
        link.hardlink_to(src)
    except OSError:
        pytest.skip("hard links unsupported")
    with pytest.raises(SourceAliasError):
        render_plan(info, plan, link)
    assert src.read_bytes() == before
