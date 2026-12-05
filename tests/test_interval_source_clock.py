"""Follow-up 3: usable-interval and action boundaries use the clip's own frame clock and never pass its end."""
import shutil
import subprocess
from fractions import Fraction

import pytest

from core.clip_checks import (PROXY_FPS, action_range, decode_proxy, localize_action, measure_pairs,
                              source_time, summarize, usable_intervals)
from core.schemas import CheckResult, Shot


def shot(d=3.0):
    return Shot(shot_id="s1", duration_s=d, description="d", modality="generated_video",
                motion_requirement="subject", camera="static")


def base(**kw):
    return {"cuts": [], "flicker_idx": [], "frozen_idx": [], "residual_p90_median": 1.0, "moving_idx": [], **kw}


def test_source_time_snaps_to_frames_and_clamps_to_duration():
    clock = (Fraction(24), 97 / 24)                          # 97 frames: 4.0417 s
    assert source_time(49 / PROXY_FPS, clock) == 4.041        # 4.083 s proxy end -> clip end
    assert source_time(1 / PROXY_FPS, (Fraction(30), None)) == 0.067       # 2.5 source frames -> nearest frame
    assert source_time(0.5, None) == 0.5                                   # unknown clock: unchanged


def test_intervals_never_end_after_the_clip_and_keep_the_whole_action():
    clock = (Fraction(24), 97 / 24)
    s = base(moving_idx=list(range(1, 49)), clock=clock)     # action runs to the last proxy frame
    rng = action_range(s)
    assert rng[1] == 4.041
    iv = usable_intervals(s, 49, shot(4.0), "PASS", True, "static", rng)
    assert len(iv) == 1 and iv[0].end_s == 4.041 and iv[0].action_state == "PASS"
    assert iv[0].start_s <= rng[0] and rng[1] <= iv[0].end_s


def test_interior_boundaries_on_a_30fps_clock_preserve_containment():
    s = base(cuts=[11], moving_idx=[3, 4, 5, 6, 7, 8, 9, 10], clock=(Fraction(30), 2.0))
    rng = action_range(s)
    iv = usable_intervals(s, 24, shot(0.8), "PASS", True, "static", rng)
    first = iv[0]
    assert first.action_state == "PASS" and first.start_s <= rng[0] and rng[1] <= first.end_s
    for x in (first.start_s, first.end_s, *rng):            # every boundary is a 30 fps frame boundary
        assert abs(x * 30 - round(x * 30)) < 0.02


def test_localized_check_uses_the_same_clock():
    c = CheckResult(check_id="action:s1", family="action", state="PASS", mandatory=True)
    got = localize_action(c, base(moving_idx=[40, 47, 48], clock=(Fraction(24), 97 / 24)))
    assert got.observed["action_range_s"][1] == 4.041


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not available")
def test_real_97_frame_clip_proxy_overshoot_is_clamped(tmp_path):
    from rendering.probe import ffprobe_json, summarize as probe
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=24", "-frames:v", "97", "-pix_fmt", "yuv420p", str(clip)], check=True)
    info = probe(ffprobe_json(clip, timeout=30))
    frames = decode_proxy(clip, info.width, info.height, timeout_s=30)
    s = summarize(measure_pairs(frames))
    s["clock"] = (info.fps, float(info.duration))
    iv = usable_intervals(s, len(frames), shot(4.0), "NOT_VERIFIED", None, "static")
    assert iv and max(i.end_s for i in iv) <= float(info.duration) + 1e-9
    assert len(frames) / PROXY_FPS > float(info.duration)    # the proxy really overshoots the clip


# ── A4: unreliable tracks never confirm a static camera against a planned move ──────────────────────────
def _pairs(n, measured):
    out = []
    for i in range(n):
        rec = {"i": i, "mad": 3.0, "luma": 100.0}
        if i < measured:
            rec.update(dx=0.0, dy=0.0, log_scale=0.0, rot=0.0, residual_p90=0.1, features=60)
        else:
            rec.update(dx=None, dy=None, log_scale=None, rot=None, residual_p90=None, features=0)
        out.append(rec)
    return out


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not available")
@pytest.mark.parametrize("measured,state", [(4, "NOT_VERIFIED"), (40, "FAIL")])
def test_camera_move_is_not_failed_on_unreliable_tracks(tmp_path, monkeypatch, measured, state):
    import core.clip_checks as cc
    from core.evaluation import Analyzers
    from core.schemas import Plan
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=24", "-frames:v", "96", "-pix_fmt", "yuv420p", str(clip)], check=True)
    monkeypatch.setattr(cc, "measure_pairs", lambda frames: _pairs(len(frames) - 1, measured))
    s = Shot(shot_id="s1", duration_s=4.0, description="d", modality="generated_video", motion_requirement="camera",
             camera="slow tilt down")
    p = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=4.0, shots=[s])
    checks, _, _ = cc.temporal_checks(clip, s, p, analyzers=Analyzers(), ref_paths={}, deadline=None,
                                      workdir=tmp_path / "w")
    cam = next(c for c in checks if c.check_id == "camera:s1")
    assert cam.state == state                    # thresholds unchanged for reliably measured static footage
    if state == "NOT_VERIFIED":
        assert "feature tracks" in cam.reason and cam.suggestion.operation == "remeasure"
