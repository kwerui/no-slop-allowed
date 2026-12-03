"""Unit and integration tests for ``vision/`` (Physics, Geometry & Computational Cinematography)."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path

import cv2
import numpy as np
import pytest

import vision
from core import modules as core_modules
from core import pipeline as core_pipeline
from core.schemas import Brief, Candidate as CoreCandidate, NextAction, Plan, Shot
from agent.planner import template_plan
from vision.schemas import CandidateMedia, CinematographyIntent, SubjectRegion, VisionOptions


def _write_test_video(path: Path, frames_bgr: list[np.ndarray], fps: float = 24.0) -> Path:
    h, w = frames_bgr[0].shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (w, h))
    assert writer.isOpened(), f"Failed to open VideoWriter for {path}"
    try:
        for f in frames_bgr:
            writer.write(f)
    finally:
        writer.release()
    return path


def _draw_textured_scene(w: int = 640, h: int = 360, tilt_deg: float = 0.0, brightness_scale: float = 1.0) -> np.ndarray:
    canvas = np.full((h, w, 3), (155, 160, 165), dtype=np.uint8)
    # Checkerboard architectural background for strong corners + lines
    tile = 40
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            if ((x // tile) + (y // tile)) % 2 == 0:
                canvas[y : y + tile, x : x + tile] = (120, 125, 130)

    # Strong horizontal horizon & architectural beams
    for y_line in (h // 3, h // 2, (2 * h) // 3):
        cv2.line(canvas, (20, y_line), (w - 20, y_line), (30, 35, 40), 3)
    for x_line in (w // 4, w // 2, (3 * w) // 4):
        cv2.line(canvas, (x_line, 20), (x_line, h - 20), (45, 50, 55), 2)

    # Hero subject off-center near right third
    subj_x, subj_y = int(0.66 * w), int(0.45 * h)
    cv2.circle(canvas, (subj_x, subj_y), 36, (40, 90, 220), -1)
    cv2.rectangle(canvas, (subj_x - 24, subj_y - 24), (subj_x + 24, subj_y + 24), (240, 240, 245), 2)

    if abs(tilt_deg) > 1e-3:
        mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), -tilt_deg, 1.15)
        canvas = cv2.warpAffine(canvas, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    if abs(brightness_scale - 1.0) > 1e-3:
        canvas = np.clip(canvas.astype(np.float32) * brightness_scale, 0, 255).astype(np.uint8)

    return canvas


def test_horizon_tilt_detection_and_correction(tmp_path: Path) -> None:
    tilted_path = tmp_path / "tilted.png"
    img = _draw_textured_scene(640, 360, tilt_deg=6.0)
    cv2.imwrite(str(tilted_path), img)

    rep = vision.evaluate_and_correct(
        CandidateMedia(asset_id="tilt-test", kind="image", path=str(tilted_path)),
        intent=CinematographyIntent(target_aspect_ratio="16:9"),
        options=VisionOptions(apply_corrections=True, output_dir=str(tmp_path)),
    )

    assert 4.0 <= rep.measurements.geometry_physics.horizon_tilt_deg <= 8.0
    assert "TILTED_HORIZON" in {i.code for i in rep.issues}
    assert rep.correction is not None and rep.correction.applied
    assert "horizon" in rep.correction.operations_applied

    post_rep, _ = vision.analyze_media(
        CandidateMedia(asset_id="tilt-post", kind="image", path=str(rep.correction.output_path))
    )
    assert abs(post_rep.measurements.geometry_physics.horizon_tilt_deg) < 2.0


def test_underexposed_letterboxed_reframe_and_grade(tmp_path: Path) -> None:
    base = _draw_textured_scene(640, 360, brightness_scale=0.28)
    # Tint strongly warm/reddish in BGR (boost R, drop B) and add thick top/bottom black cinema bars
    base[..., 2] = np.clip(base[..., 2].astype(np.float32) * 1.45, 0, 255).astype(np.uint8)
    base[..., 0] = np.clip(base[..., 0].astype(np.float32) * 0.65, 0, 255).astype(np.uint8)
    base[:44, :, :] = 0
    base[-44:, :, :] = 0

    vid_path = _write_test_video(tmp_path / "dark_lb.mp4", [base for _ in range(16)], fps=16.0)

    rep = vision.evaluate_and_correct(
        CandidateMedia(
            asset_id="dark-lb",
            kind="video",
            path=str(vid_path),
            subject_regions=[
                SubjectRegion(subject_id="hero", x1=0.58, y1=0.32, x2=0.74, y2=0.58, protected=True)
            ],
        ),
        intent=CinematographyIntent(target_aspect_ratio="9:16"),
        options=VisionOptions(apply_corrections=True, output_dir=str(tmp_path)),
    )

    codes = {i.code for i in rep.issues}
    assert "LETTERBOX_BORDERS" in codes
    assert "UNDEREXPOSED" in codes
    assert "ASPECT_RATIO_MISMATCH" in codes
    assert rep.correction is not None and rep.correction.applied
    assert "deletterbox" in rep.correction.operations_applied
    assert "reframe" in rep.correction.operations_applied
    assert "exposure" in rep.correction.operations_applied

    post_rep, _ = vision.analyze_media(
        CandidateMedia(asset_id="dark-lb-post", kind="video", path=str(rep.correction.output_path)),
        intent=CinematographyIntent(target_aspect_ratio="9:16"),
    )
    assert abs(post_rep.media_info.aspect_ratio - (9.0 / 16.0)) < 0.03
    assert post_rep.measurements.composition.letterbox_border_ratio < 0.03
    assert post_rep.measurements.exposure_lighting.linear_luma_mean > rep.measurements.exposure_lighting.linear_luma_mean


def test_camera_shake_detection_and_stabilization(tmp_path: Path) -> None:
    big = _draw_textured_scene(768, 432)
    rng = np.random.default_rng(123)
    frames: list[np.ndarray] = []
    out_w, out_h = 640, 360
    x_base, y_base = (768 - out_w) // 2, (432 - out_h) // 2
    for i in range(20):
        jx = int(rng.integers(-14, 15))
        jy = int(rng.integers(-10, 11))
        crop = big[y_base + jy : y_base + jy + out_h, x_base + jx : x_base + jx + out_w].copy()
        frames.append(crop)

    shaky_path = _write_test_video(tmp_path / "shaky.mp4", frames, fps=20.0)
    rep = vision.evaluate_and_correct(
        CandidateMedia(asset_id="shaky", kind="video", path=str(shaky_path)),
        intent=CinematographyIntent(target_aspect_ratio="16:9", camera_motion_intent="smooth"),
        options=VisionOptions(apply_corrections=True, output_dir=str(tmp_path), max_frames=20),
    )

    assert rep.measurements.stability_motion.camera_shake_rms_px > 4.0
    assert "EXCESSIVE_SHAKE" in {i.code for i in rep.issues}
    assert rep.correction is not None and "stabilize" in rep.correction.operations_applied

    post_rep, _ = vision.analyze_media(
        CandidateMedia(asset_id="shaky-post", kind="video", path=str(rep.correction.output_path)),
        options=VisionOptions(max_frames=20),
    )
    assert (
        post_rep.measurements.stability_motion.camera_shake_rms_px
        < rep.measurements.stability_motion.camera_shake_rms_px
    )


def test_core_module_discovery_and_end_to_end_loop(tmp_path: Path) -> None:
    mods = core_modules.load(stub={"creative", "semantic"})
    assert mods.sources["vision.measure"] == "vision.measure"
    assert mods.sources["vision.apply"] == "vision.apply"

    # Provide a drawtext-free synthetic creative render so macOS FFmpeg builds without libfreetype work cleanly
    def _mock_creative_render(*, plan: Plan, brief: Brief, feedback=None, parent=None, workdir: Path, **kw) -> CoreCandidate:
        rnd = 0 if parent is None else parent.round + 1
        frame = _draw_textured_scene(640, 360, brightness_scale=0.35 if rnd == 0 else 0.95)
        out_p = _write_test_video(Path(workdir) / f"mock-r{rnd}.mp4", [frame for _ in range(16)], fps=16.0)
        return CoreCandidate(
            brief_id=plan.brief_id,
            plan_id=plan.plan_id,
            parent_id=parent.candidate_id if parent else None,
            round=rnd,
            asset_uri=str(out_p),
            duration_s=1.0,
            producer="test.creative",
        )

    mods = core_modules.Modules(
        render=_mock_creative_render,
        measure_visual=mods.measure_visual,
        apply_visual=mods.apply_visual,
        measure_semantic=mods.measure_semantic,
        sources={**mods.sources, "creative.render": "test.creative"},
    )

    brief = Brief(
        brief_id="02-nike-test",
        path="briefs/02-nike.md",
        title="Nike",
        url="https://www.nike.com",
        text="# Nike\n\nPromote Nike performance footwear.",
    )
    res = asyncio.run(
        core_pipeline.run_brief(
            brief=brief,
            plan_fn=lambda **kw: template_plan(kw["brief"], seed=kw.get("seed") or 7),
            modules=mods,
            out_root=tmp_path / "outputs",
            budget_s=120.0,
            seed=7,
        )
    )
    assert res.final_video is not None and res.final_video.exists()
    assert res.trace_path.exists()

    # Also test direct vision.measure + vision.apply contract roundtrip
    plan = Plan(
        brief_id="02-nike-test",
        concept="Test",
        format="6s 9:16 spot",
        aspect_ratio="9:16",
        duration_s=6.0,
        shots=[Shot(shot_id="s1", duration_s=6.0, description="Hero shoe")],
    )
    wide_img = _draw_textured_scene(640, 360, brightness_scale=0.32)
    cand_vid = _write_test_video(tmp_path / "cand0.mp4", [wide_img for _ in range(12)], fps=12.0)
    cand0 = CoreCandidate(
        brief_id=plan.brief_id,
        plan_id=plan.plan_id,
        asset_uri=str(cand_vid),
        duration_s=1.0,
    )
    v_rep = vision.measure(candidate=cand0, plan=plan, parent=None, workdir=tmp_path)
    assert v_rep.candidate_id == cand0.candidate_id
    assert len(v_rep.checks) == 7
    assert all(0.0 <= c.score <= 1.0 for c in v_rep.checks)
    assert all(c.confidence is not None and 0.0 <= c.confidence <= 1.0 for c in v_rep.checks)
    assert len(v_rep.suggested_edits) >= 1

    cand1 = vision.apply(
        candidate=cand0,
        report=v_rep,
        action=NextAction(route_to="vision", instructions="Reframe & regrade", targets=["framing", "exposure"]),
        plan=plan,
        workdir=tmp_path,
    )
    assert cand1.parent_id == cand0.candidate_id
    assert cand1.round == 1
    assert Path(cand1.asset_uri).exists()
    assert cand1.asset_uri != cand0.asset_uri

    # Cross-round continuity measurement with parent=cand0
    v_rep1 = vision.measure(candidate=cand1, plan=plan, parent=cand0, workdir=tmp_path)
    assert v_rep1.candidate_id == cand1.candidate_id


def test_non_rigid_warp_vs_rigid_pan(tmp_path: Path) -> None:
    big = _draw_textured_scene(800, 450)
    out_w, out_h = 640, 360

    # 1. Clean rigid camera pan
    rigid_frames = [big[45 : 45 + out_h, 20 + i * 4 : 20 + i * 4 + out_w].copy() for i in range(12)]
    rigid_vid = _write_test_video(tmp_path / "rigid_pan.mp4", rigid_frames, fps=16.0)
    rigid_rep, _ = vision.analyze_media(CandidateMedia(asset_id="rigid", kind="video", path=str(rigid_vid)))
    assert rigid_rep.measurements.geometry_physics.non_rigid_warp_score < 0.25

    # 2. Spatially incoherent non-rigid melting distortion across quadrants
    yy, xx = np.mgrid[0:out_h, 0:out_w].astype(np.float32)
    warped_frames: list[np.ndarray] = []
    base = big[45 : 45 + out_h, 80 : 80 + out_w].copy()
    for i in range(12):
        amp = 22.0 * math.sin(i * 0.9)
        map_x = xx + amp * np.sin(yy / 28.0 + i * 0.7)
        map_y = yy + amp * np.cos(xx / 31.0 - i * 0.6)
        melted = cv2.remap(base, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
        warped_frames.append(melted)

    melt_vid = _write_test_video(tmp_path / "melted.mp4", warped_frames, fps=16.0)
    melt_rep, _ = vision.analyze_media(CandidateMedia(asset_id="melted", kind="video", path=str(melt_vid)))
    assert (
        melt_rep.measurements.geometry_physics.non_rigid_warp_score
        > rigid_rep.measurements.geometry_physics.non_rigid_warp_score + 0.25
    )


def test_specular_dominance_abstains_without_false_physics_fail(tmp_path: Path) -> None:
    # Bright low-saturation metallic/specular scene (>50% glossy highlight pixels)
    frames: list[np.ndarray] = []
    for i in range(8):
        img = np.full((360, 640, 3), 235, dtype=np.uint8)
        cv2.circle(img, (200 + i * 15, 180), 90, (250, 250, 252), -1)
        frames.append(img)
    spec_vid = _write_test_video(tmp_path / "specular.mp4", frames, fps=12.0)

    plan = Plan(
        brief_id="spec-test",
        concept="Glossy chrome",
        format="4s 16:9",
        aspect_ratio="16:9",
        duration_s=4.0,
        shots=[Shot(shot_id="s1", duration_s=4.0, description="Chrome highlight")],
    )
    cand = CoreCandidate(brief_id="spec-test", plan_id=plan.plan_id, asset_uri=str(spec_vid), duration_s=0.67)
    rep = vision.measure(candidate=cand, plan=plan, parent=None, workdir=tmp_path)
    phys_check = next(c for c in rep.checks if c.name == "physics")
    assert phys_check.severity != "fail"
    assert getattr(rep, "physical_status", None) == "abstain"


def test_cli_analyze_writes_json_report(tmp_path: Path) -> None:
    img_path = tmp_path / "scene.png"
    cv2.imwrite(str(img_path), _draw_textured_scene(640, 360, tilt_deg=4.5))
    json_out = tmp_path / "report.json"

    rc = vision.cli.main(
        [
            "analyze",
            str(img_path),
            "--target-aspect",
            "1:1",
            "--correct",
            "--output-dir",
            str(tmp_path / "out"),
            "--json-out",
            str(json_out),
        ]
    )
    assert rc == 0
    assert json_out.exists()


def test_tracking_manifest_bridge_filters_identity_risk_and_protects_subject(tmp_path: Path) -> None:
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class FakeObs:
        tracking_id: str
        frame_index: int
        timestamp_seconds: float
        bbox_xywh: tuple[int, int, int, int] | None
        model_score: float | None
        tracking_confidence: float
        state: str

    frames = [_draw_textured_scene(640, 360) for _ in range(10)]
    vid_path = _write_test_video(tmp_path / "tracked.mp4", frames, fps=10.0)

    manifest = [
        FakeObs("prod-1", 0, 0.0, (380, 120, 120, 120), 0.96, 0.96, "tracked"),
        FakeObs("prod-1", 3, 0.3, (384, 122, 120, 120), 0.95, 0.92, "tracked"),
        FakeObs("prod-1", 5, 0.5, None, 0.4, 0.2, "occluded"),
        FakeObs("prod-1", 8, 0.8, (20, 20, 80, 80), 0.7, 0.01, "identity-risk"),
    ]

    summary = vision.ingest_tracking_manifest(manifest, 640, 360, list(range(10)))
    assert summary.total_observations == 4
    assert summary.accepted_tracked == 2
    assert summary.rejected_identity_risk == 1
    assert summary.occluded_count == 1

    plan = Plan(
        brief_id="track-test",
        concept="Product spot",
        format="4s 9:16",
        aspect_ratio="9:16",
        duration_s=1.0,
        shots=[Shot(shot_id="s1", duration_s=1.0, description="Hero bottle")],
    )
    cand = CoreCandidate(
        brief_id="track-test",
        plan_id=plan.plan_id,
        asset_uri=str(vid_path),
        duration_s=1.0,
        params={"tracking_manifest": [o.__dict__ for o in manifest]},
    )
    rep = vision.measure(candidate=cand, plan=plan, workdir=tmp_path)
    motion_ck = next(c for c in rep.checks if c.name == "motion")
    assert "tracked_obs=2" in motion_ck.evidence
    assert "id_risk_rejected=1" in motion_ck.evidence


# ── remote calls go through the run's ProviderGateway (Round 2): fake provider behind a fake transport ──
class _ModuleTransport:
    """Adapts a fake fal module (upload_file / subscribe) to ProviderTransport, offline."""
    paid = False
    supports_cancel = True

    def __init__(self, fake, hang_s: float = 0.0):
        self.fake, self.hang_s, self.cancels, self.args = fake, hang_s, 0, {}

    async def submit(self, endpoint, arguments):
        rid = f"r{len(self.args) + 1}"
        self.args[rid] = arguments
        return rid

    async def result(self, endpoint, rid):
        import asyncio
        if self.hang_s:
            await asyncio.sleep(self.hang_s)
        return await asyncio.to_thread(self.fake.subscribe, endpoint, arguments=self.args[rid])

    async def cancel(self, endpoint, rid):
        self.cancels += 1
        return "requested"

    async def upload(self, path):
        return self.fake.upload_file(path)


def _in_run(transport, fn, **kw):
    """Run a sync evaluator the way the pipeline does: on a worker thread inside a run context."""
    import asyncio
    from core import execution
    from core.deadline import Deadline
    from core.modules import call
    from core.providers import ProviderGateway, SpendingPolicy

    async def go():
        gw = ProviderGateway(transport, spending=SpendingPolicy(uploads_authorized=True))
        ctx = execution.RunContext(run_id="t", deadline=Deadline.after(60), gateway=gw,
                                   loop=asyncio.get_running_loop())
        with execution.bind(ctx):
            return await call(fn, **kw)
    return asyncio.run(go())


def test_vlm_contact_sheet_critic_mocked_slop_and_garbled_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    fake_fal = types.ModuleType("fal_client")
    fake_fal.upload_file = lambda p: f"https://fal.media/mock/{Path(p).name}"  # type: ignore[attr-defined]
    fake_fal.subscribe = lambda endpoint, arguments: {  # type: ignore[attr-defined]
        "output": (
            '{"physical_plausibility": 0.25, "composition_appeal": 0.45, '
            '"text_legibility": 0.20, "severe_slop": true, '
            '"defects": ["garbled brand title N1KEEE on end card", "shoe sole melts through floor"]}'
        )
    }
    monkeypatch.setitem(sys.modules, "fal_client", fake_fal)
    monkeypatch.setenv("FAL_KEY", "mock_test_key")

    frames = [_draw_textured_scene(640, 360) for _ in range(8)]
    vid_path = _write_test_video(tmp_path / "slop.mp4", frames, fps=8.0)

    plan = Plan(
        brief_id="vlm-test",
        concept="Nike spot",
        format="4s 16:9",
        aspect_ratio="16:9",
        duration_s=1.0,
        must_keep=["Nike"],
        shots=[Shot(shot_id="s1", duration_s=1.0, description="End card", on_screen_text="NIKE")],
    )
    cand = CoreCandidate(
        brief_id="vlm-test",
        plan_id=plan.plan_id,
        asset_uri=str(vid_path),
        duration_s=1.0,
        producer="creative",
    )
    rep = _in_run(_ModuleTransport(fake_fal), vision.measure, candidate=cand, plan=plan, workdir=tmp_path)
    comp_ck = next(c for c in rep.checks if c.name == "composition")
    phys_ck = next(c for c in rep.checks if c.name == "physics")
    assert "garbled brand title" in comp_ck.evidence
    assert any(tc.tool == "openrouter/router/vision" for tc in rep.tool_calls)
    assert phys_ck.score < 0.75


def test_kristina_vision_subject_regions_source_frame_mapping(tmp_path: Path) -> None:
    # Simulate a 30-frame video sampled down to 6 frames [0, 6, 12, 18, 24, 29]
    sampled = [0, 6, 12, 18, 24, 29]
    kristina_regions = [
        {
            "subject_id": "shoe-1",
            "label": "product",
            "frame_index": 12,
            "x1": 0.4,
            "y1": 0.3,
            "x2": 0.7,
            "y2": 0.8,
            "confidence": 0.91,
            "importance": 1.0,
            "protected": True,
        },
        {
            "subject_id": "shoe-1",
            "label": "product",
            "frame_index": 24,
            "x1": 0.1,
            "y1": 0.1,
            "x2": 0.2,
            "y2": 0.2,
            "confidence": 0.01,  # low-IoU identity-risk jump -> must be rejected
            "importance": 1.0,
            "protected": True,
        },
    ]
    ing = vision.ingest_tracking_manifest(kristina_regions, 1280, 720, sampled)
    assert ing.accepted_tracked == 1
    assert ing.rejected_identity_risk == 1
    # Source frame 12 maps cleanly to sampled position index 2!
    assert ing.regions[0].frame_index == 2


def test_fal_timeout_cancels_queued_request_and_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import time
    import types
    from vision.fal_geometry import call_fal_bounded

    cancelled_flag = {"called": False}

    class SlowHandle:
        def get(self):
            time.sleep(2.0)
            return {"output": "{}"}

        def cancel(self):
            cancelled_flag["called"] = True

    fake_fal = types.ModuleType("fal_client")
    fake_fal.upload_file = lambda p: "https://fal.media/mock/sheet.jpg"  # type: ignore[attr-defined]
    fake_fal.subscribe = lambda endpoint, arguments: SlowHandle().get()  # type: ignore[attr-defined]
    transport = _ModuleTransport(fake_fal, hang_s=2.0)

    def bounded(**kw):
        with pytest.raises(TimeoutError):
            call_fal_bounded("fal-ai/any-llm/vision", {"prompt": "hi"}, timeout_s=0.15)
        return True

    assert _in_run(transport, bounded)
    assert transport.cancels == 1          # remote cancel requested (not claimed confirmed)
    del cancelled_flag


def test_ffmpeg_bin_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    from vision.media import get_ffmpeg_bin, get_ffprobe_bin

    monkeypatch.setenv("FFMPEG_BIN", "/custom/bin/ffmpeg")
    monkeypatch.setenv("FFPROBE_BIN", "/custom/bin/ffprobe")
    assert get_ffmpeg_bin() == "/custom/bin/ffmpeg"
    assert get_ffprobe_bin() == "/custom/bin/ffprobe"


def test_per_shot_slop_critic_emits_targeted_checks_and_routes_to_creative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys
    import types

    fake_fal = types.ModuleType("fal_client")
    fake_fal.upload_file = lambda p: "https://fal.media/mock/grid.jpg"  # type: ignore[attr-defined]
    fake_fal.subscribe = lambda endpoint, arguments: {  # type: ignore[attr-defined]
        "output": (
            '{"shots": ['
            '{"shot_id": "s1", "score": 0.9, "issues": [], "fix": ""},'
            '{"shot_id": "s2", "score": 0.3, "issues": ["misspelled / garbled / gibberish lettering"], '
            '"fix": "show the sign blank"}],'
            '"character_consistency": 0.6, "physical_plausibility": 0.6, "composition_appeal": 0.7, '
            '"severe_slop": false}'
        )
    }
    monkeypatch.setitem(sys.modules, "fal_client", fake_fal)
    monkeypatch.setenv("FAL_KEY", "mock_test_key")

    frames = [_draw_textured_scene(640, 360) for _ in range(48)]
    vid_path = _write_test_video(tmp_path / "two_shots.mp4", frames, fps=24.0)
    plan = Plan(
        brief_id="slop-test",
        concept="Two shots",
        format="2s 16:9",
        aspect_ratio="16:9",
        duration_s=2.0,
        shots=[
            Shot(shot_id="s1", duration_s=1.0, description="a"),
            Shot(shot_id="s2", duration_s=1.0, description="b"),
        ],
    )
    cand = CoreCandidate(
        brief_id="slop-test", plan_id=plan.plan_id, asset_uri=str(vid_path), duration_s=2.0, producer="creative"
    )
    rep = _in_run(_ModuleTransport(fake_fal), vision.measure, candidate=cand, plan=plan, workdir=tmp_path)
    names = {c.name: c for c in rep.checks}
    assert "slop" in names and names["slop"].severity == "warn"
    assert "slop:s2" in names and "slop:s1" not in names
    assert "FIX:" in names["slop:s2"].evidence and "no readable text" in names["slop:s2"].evidence
    # slop must be regenerated by creative, not patched by a grade
    assert rep.suggested_edits == []


def test_shot_windows_scale_to_real_duration() -> None:
    from vision.media import shot_windows

    wins = shot_windows([3.0, 4.0, 5.0], 6.0)
    assert wins[0] == (0.0, 1.5) and wins[-1][1] == pytest.approx(6.0)
