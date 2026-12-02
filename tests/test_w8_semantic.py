"""Agent A W8 semantic recovery: SEM-007 bounded SAM output download, SEM-008 live demo through the Gateway.
Offline only: every transport here is a test double (paid = False) and no network is touched."""
from __future__ import annotations

import pytest

from core.config import ExecutionConfig
from core.fetch import FetchError
from core.providers import TransportResult
from semantic import fal_sam
from semantic.fal_sam import FalSamVideoSegmenter
from semantic.live import LiveDemoRefused, run_live_sam_demo


# ── SEM-007 ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", ["http://fal.media/x.json", "https://evil.example/x.json",
                                 "file:///etc/passwd", "https://fal.media.evil.example/x.json"])
def test_sam_rle_download_refuses_unsafe_destinations(url):
    with pytest.raises(FetchError):
        FalSamVideoSegmenter._download_text(url)


def test_sam_rle_download_is_bounded(monkeypatch):
    seen = {}

    def fake_fetch(url, dst, **kw):
        seen.update(kw)
        raise FetchError("download exceeded the limit")
    monkeypatch.setattr("core.fetch.fetch", fake_fetch)
    with pytest.raises(FetchError):
        FalSamVideoSegmenter._download_text("https://fal.media/rle.json")
    assert seen["max_bytes"] == fal_sam.RLE_MAX_BYTES and seen["timeout_s"] == fal_sam.RLE_DOWNLOAD_TIMEOUT_S


# ── SEM-008 ────────────────────────────────────────────────────────────────────────────────────
def test_live_sam_demo_refuses_without_authorization(tmp_path, monkeypatch):
    monkeypatch.delenv("FAL_KEY", raising=False)
    with pytest.raises(LiveDemoRefused):
        run_live_sam_demo(tmp_path / "out", env_path=tmp_path / "missing.env", config=ExecutionConfig.resolve(env={}))
    assert not (tmp_path / "out").exists()                  # nothing produced, uploaded or called


class FakeSam:
    paid = False                     # offline test double: never reaches a provider
    supports_cancel = False

    def __init__(self):
        self.uploads, self.calls = [], []

    async def upload(self, path):
        self.uploads.append(path)
        return "https://fal.media/files/demo.mp4"

    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, dict(arguments)))
        return "rid1"

    async def result(self, endpoint, rid):
        return TransportResult({"rle": [""] * 12}, actual_model="fake/sam")   # object absent in every frame


def test_live_sam_demo_routes_through_the_gateway(tmp_path):
    t = FakeSam()
    cfg = ExecutionConfig.resolve(env={}, uploads_authorized=True)
    report = run_live_sam_demo(tmp_path / "out", config=cfg, transport=t)
    assert len(t.uploads) == 1 and [c[0] for c in t.calls] == [fal_sam.SAM3_VIDEO_RLE_ENDPOINT]
    assert t.calls[0][1]["apply_mask"] is False
    ops = [(a["endpoint"], a["state"]) for a in report["provider_attempts"]]
    assert ("upload", "succeeded") in ops and (fal_sam.SAM3_VIDEO_RLE_ENDPOINT, "succeeded") in ops
    assert report["source_unchanged"] and report["frame_count"] == 12


# ── SEM-010: streamed composition; SEM-011: bounded encoder; SEM-014: feathered edges ─────────────
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
import tracemalloc  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

from core.procs import BoundedWriter, ProcessFailed  # noqa: E402
from core.schemas import Candidate  # noqa: E402
from semantic import MaskSequence  # noqa: E402
from semantic.compositor import FEATHER_PX, replace_background  # noqa: E402
from semantic.demo import _ffmpeg  # noqa: E402
from semantic.models import SemanticLayer  # noqa: E402


def _clip(path, colour, n, size="96x64"):
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s={size}:r=12",
                    "-frames:v", str(n), "-c:v", "libx264rgb", "-crf", "0", str(path)], check=True, timeout=60)


def _layer(n, h=64, w=96):
    m = np.zeros((h, w), bool)
    m[20:44, 30:66] = True
    return SemanticLayer("product", "product", MaskSequence("product", [m.copy() for _ in range(n)]), locked=True)


def _peak_apply(tmp_path, n):
    from semantic.apply import apply
    src, bg = tmp_path / f"src{n}.mp4", tmp_path / f"bg{n}.mp4"
    _clip(src, "red", n)
    _clip(bg, "blue", n)
    layer = _layer(n)
    cand = Candidate(candidate_id=f"c{n}", brief_id="b", plan_id="p", asset_uri=str(src))
    tracemalloc.start()
    child = apply(candidate=cand, workdir=tmp_path / f"w{n}", layers=[layer], background_asset_uri=str(bg))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return child, peak


def test_semantic_apply_memory_does_not_scale_with_clip_length(tmp_path, monkeypatch):
    sa = sys.modules["semantic.apply"]
    monkeypatch.setattr(sa, "_frames", lambda *a, **k: pytest.fail("whole-video decode used"))
    short, p_short = _peak_apply(tmp_path, 12)
    long, p_long = _peak_apply(tmp_path, 120)
    assert long.params["media_verification"]["frame_count"] == 120
    assert long.params["preservation_post"]["changed_protected_pixels"] == 0
    # 10x the frames: four whole decoded videos would need ~10x the memory; streaming stays flat
    assert p_long < 2.5 * p_short, (p_short, p_long)


def test_bounded_writer_kills_a_hung_encoder():
    hang = [sys.executable, "-c", "import time; time.sleep(60)"]
    t0 = time.monotonic()
    w = BoundedWriter(hang, timeout_s=0.5, operation="test.encode")
    with pytest.raises(ProcessFailed):
        while True:
            w.write(b"x" * 65536)
            time.sleep(0.05)
    assert time.monotonic() - t0 < 15 and w.res.timed_out and w.p.poll() is not None


def test_feathered_edge_is_soft_outside_and_exact_inside():
    orig = np.full((64, 96, 3), 200, np.uint8)
    bg = np.zeros((64, 96, 3), np.uint8)
    layer = _layer(1)
    mask = layer.masks.frame(0)
    hard = replace_background(orig, bg, [layer], feather_px=0)
    soft = replace_background(orig, bg, [layer], feather_px=FEATHER_PX)
    assert np.array_equal(soft[mask], orig[mask])                    # protected pixels unchanged, bit-exact
    ring = soft[19, 40, 0]                                            # one pixel outside the top edge
    assert hard[19, 40, 0] == 0 and 0 < ring < 200                    # hard step vs graded edge
    step_hard = np.abs(np.diff(hard[:, 40, 0].astype(int))).max()
    step_soft = np.abs(np.diff(soft[:, 40, 0].astype(int))).max()
    assert step_soft < step_hard
    assert soft[0, 0, 0] == 0 and soft[19 - 3, 40, 0] == 0            # beyond the feather: pure background


# ── SEM-021 / SEM-022: overlap is not identity; no model score is not 100% confidence ─────────────
from semantic.tracking import tracking_manifest, vision_subject_regions  # noqa: E402


def _track(n=4):
    m = np.zeros((8, 8), bool)
    m[2:6, 2:6] = True
    return SemanticLayer("bottle", "bottle", MaskSequence("bottle", [m.copy() for _ in range(n)]), locked=True)


def test_missing_model_score_never_yields_identity_confidence():
    obs = tracking_manifest(_track(), fps=10)
    assert all(o.model_score is None and o.tracking_confidence is None for o in obs)
    assert all(o.geometric_consistency == 1.0 for o in obs)              # geometry reported separately
    regions = vision_subject_regions(_track(), fps=10)
    assert regions and all(r["identity_confidence"] is None for r in regions)
    scored = tracking_manifest(_track(), fps=10, model_scores=[0.9] * 4)
    assert scored[1].tracking_confidence == pytest.approx(0.9)


def test_overlapping_swapped_lookalike_is_not_certified_by_iou():
    red = np.zeros((8, 8, 3), np.uint8)
    red[..., 2] = 220
    green = np.zeros((8, 8, 3), np.uint8)
    green[..., 1] = 220
    frames = [red, red, green, green]                     # same mask, perfect IoU, different object
    obs = tracking_manifest(_track(), fps=10, model_scores=[0.9] * 4, frames=frames)
    assert [o.state for o in obs] == ["tracked", "tracked", "identity-risk", "identity-risk"]
    assert obs[2].geometric_consistency == 1.0 and obs[2].appearance_consistency < obs[1].appearance_consistency
    # without a model score the identity is unknown, never certified, whatever the overlap
    assert all(o.tracking_confidence is None for o in tracking_manifest(_track(), fps=10, frames=frames))


def test_reappearance_after_occlusion_is_an_identity_risk_without_appearance():
    m = np.zeros((8, 8), bool)
    m[2:6, 2:6] = True
    layer = SemanticLayer("b", "b", MaskSequence("b", [m, np.zeros_like(m), m.copy()]), locked=True)
    obs = tracking_manifest(layer, fps=10, model_scores=[0.9, 0.9, 0.9])
    assert [o.state for o in obs] == ["tracked", "occluded", "identity-risk"]
    same = np.full((8, 8, 3), 120, np.uint8)
    confirmed = tracking_manifest(layer, fps=10, model_scores=[0.9] * 3, frames=[same, same, same])
    assert confirmed[2].state == "tracked"                # appearance confirms the same object came back


# ── SEM-017/018/019: multimodal sampling on the rendered timeline, bursts and detail frames ────────
from core.rendered import spans_from_timeline  # noqa: E402
from core.schemas import Brief, Plan, Shot  # noqa: E402
from semantic.multimodal import _shot_aware_contact_sheet, analyze_video  # noqa: E402


def _testsrc(path, seconds, size="320x180", extra_vf=None):
    vf = ["-vf", extra_vf] if extra_vf else []
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=24:duration={seconds}",
                    *vf, "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)


def _plan2():
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=4.0, must_keep=["logo"],
                shots=[Shot(shot_id="s1", duration_s=2.0, description="a"),
                       Shot(shot_id="s2", duration_s=2.0, description="b")])


def test_shots_are_sampled_on_rendered_tick_boundaries(tmp_path):
    v = tmp_path / "v.mp4"
    _testsrc(v, 4)
    timeline = {"fps": "24", "video_track": [{"shot_id": "s1", "timeline_in": 0, "duration_ticks": 24},
                                             {"shot_id": "s2", "timeline_in": 24, "duration_ticks": 72}]}
    spans = spans_from_timeline(timeline)
    assert [(s["shot_id"], s["start_s"], s["end_s"]) for s in spans] == [("s1", 0.0, 1.0), ("s2", 1.0, 4.0)]
    got = _shot_aware_contact_sheet(v, tmp_path / "sheet.jpg", _plan2(), spans)
    mid2 = next(s for s in got if s["shot_id"] == "s2" and s["phase"] == "mid")
    assert mid2["timestamp_seconds"] == pytest.approx(2.5, abs=0.05) and mid2["localization"] == "rendered_timeline"
    approx = _shot_aware_contact_sheet(v, tmp_path / "sheet2.jpg", _plan2())
    assert {s["localization"] for s in approx} == {"approximate"}   # plan scaling is labelled, never silent


def test_short_artifact_gets_a_neighbouring_burst(tmp_path):
    v = tmp_path / "flash.mp4"
    _testsrc(v, 4, extra_vf="drawbox=x=0:y=0:w=iw:h=ih:color=white@1:t=fill:enable='between(t,1.25,1.3)'")
    got = _shot_aware_contact_sheet(v, tmp_path / "sheet.jpg", _plan2())
    sus = [s for s in got if s["phase"].startswith("suspicious")]
    assert sus and any(1.2 <= s["timestamp_seconds"] <= 1.35 for s in sus)


def test_small_logo_is_given_detail_frames_and_coverage_is_explicit(tmp_path):
    v = tmp_path / "hd.mp4"
    _testsrc(v, 4, size="1280x720")

    class Client:
        urls = []

        def upload_file(self, path):
            Client.urls.append(path)
            return f"https://cdn/{Path(path).name}"

        def subscribe(self, endpoint, arguments):
            Client.images = arguments["image_urls"]
            return {"output": "{}"}
    cand = Candidate(brief_id="b", plan_id="p", asset_uri=str(v))
    analysis, _ = analyze_video(candidate=cand, plan=_plan2(), brief=Brief(brief_id="b", path="b", title="t", text="x"),
                                client=Client())
    assert len(Client.images) >= 3 and analysis["evaluated_resolution"]["detail_frames"] == 2
    assert analysis["evaluated_resolution"]["tile_scale"] < 0.5
    cov = analysis["sampling_coverage"]
    assert set(cov) == {"max_gap_s", "unsampled_intervals_s", "complete"}


# ── SEM-023: codec noise is not identity drift; exact and tolerant preservation are distinct ──────
def test_codec_noise_is_kept_within_tolerance_and_real_change_drifts(tmp_path):
    from semantic.apply import _frames, _write_video
    from semantic.core_adapter import CODEC_TOLERANCE, _preservation_evidence
    from semantic.demo import run_demo
    demo = run_demo(tmp_path / "demo")
    frames, fps = _frames(Path(demo["original_video"]))
    masks = np.load(demo["masks"])
    layer = SemanticLayer("product", "product", MaskSequence("product", masks), locked=True)
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=1, must_keep=["product"], shots=[])
    parent = Candidate(candidate_id="par", brief_id="b", plan_id="p", asset_uri=demo["original_video"])
    rng = np.random.default_rng(0)

    def child(name, mutate):
        out = tmp_path / name
        _write_video(out, [mutate(f.copy()) for f in frames], fps)
        cand = Candidate(candidate_id=name, brief_id="b", plan_id="p", asset_uri=str(out))
        return _preservation_evidence(candidate=cand, parent=parent, plan=plan, layers=[layer])[0][0]
    same = child("same.mp4", lambda f: f)
    noisy = child("noisy.mp4", lambda f: np.clip(f.astype(int) + rng.integers(-3, 4, f.shape), 0, 255).astype(np.uint8))
    changed = child("changed.mp4", lambda f: np.clip(f.astype(int) + 80, 0, 255).astype(np.uint8))
    assert same.status == "kept" and same.scope == "exact_pixels" and same.exact_pixels_kept
    assert noisy.status == "kept" and noisy.scope == "codec_tolerance" and noisy.exact_pixels_kept is False
    assert changed.status in {"drifted", "lost"} and changed.score < 1
    assert CODEC_TOLERANCE == 12


def test_synthetic_demo_declares_it_is_not_real_world_evidence(tmp_path):
    from semantic.demo import run_demo
    report = run_demo(tmp_path / "demo")
    assert report["evidence_class"] == "synthetic_unit" and report["real_world_quality_evidence"] is False


# ── SEM-024 / SEM-025 ─────────────────────────────────────────────────────────────────────────────
def test_failed_encoder_is_an_explicit_error_and_leaves_nothing(tmp_path):
    from semantic.video_io import EncoderUnavailable, composite_video

    class Capture:
        def isOpened(self): return True
        def get(self, prop): return {1: 2, 2: 2, 3: 24}[prop]
        def read(self): return True, np.zeros((2, 2, 3), np.uint8)
        def release(self): pass

    class Closed:
        def isOpened(self): return False
        def write(self, frame): raise AssertionError("wrote into an encoder that never opened")
        def release(self): pass

    class FakeCV2:
        CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT, CAP_PROP_FPS = 1, 2, 3
        def VideoCapture(self, path): return Capture()
        def VideoWriter_fourcc(self, *code): return 0
        def VideoWriter(self, *args): return Closed()

    layer = SemanticLayer.from_rles("item", "item", ["0 1 3"], 2, 2, locked=True)
    out = tmp_path / "render.mp4"
    with pytest.raises(EncoderUnavailable):
        composite_video(tmp_path / "o.mp4", tmp_path / "b.mp4", out, [layer], cv2_module=FakeCV2())
    assert list(tmp_path.iterdir()) == []            # no output, no partial temp file


def test_composite_keeps_the_original_approved_audio(tmp_path):
    import json

    from semantic.video_io import composite_video
    ff = _ffmpeg()
    src, bg, out = tmp_path / "src.mp4", tmp_path / "bg.mp4", tmp_path / "out.mp4"
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=96x64:r=12", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=2", "-frames:v", "24", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-shortest", str(src)], check=True, timeout=60)
    _clip(bg, "blue", 24)
    composite_video(src, bg, out, [_layer(24)])
    from rendering.tools import find_tool
    info = json.loads(subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(out)],
                                     capture_output=True, check=True, timeout=60).stdout)
    kinds = {s["codec_type"] for s in info["streams"]}
    assert kinds == {"video", "audio"}, kinds         # OpenCV alone would drop the audio
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert abs(float(audio["duration"]) - 2.0) < 0.15


# ── G2: variable-frame-rate sources ──────────────────────────────────────────────────────────────
def _vfr(path, colour):
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=96x64:r=30",
                    "-frames:v", "40", "-vf", "setpts='if(lt(N,30),N/30,1+(N-30)/10)/TB'", "-fps_mode", "vfr",
                    "-video_track_timescale", "300", "-c:v", "libx264rgb", "-crf", "0", str(path)],
                   check=True, timeout=60)
    return path


def test_vfr_source_is_refused_not_silently_retimed(tmp_path):
    from semantic.apply import VariableFrameRateSource, apply
    src, bg = _vfr(tmp_path / "src.mp4", "red"), _vfr(tmp_path / "bg.mp4", "blue")
    cand = Candidate(candidate_id="vfr", brief_id="b", plan_id="p", asset_uri=str(src))
    with pytest.raises(VariableFrameRateSource):
        apply(candidate=cand, workdir=tmp_path / "w", layers=[_layer(40)], background_asset_uri=str(bg))
    assert not list((tmp_path / "w").rglob("*.mp4"))  # nothing published, no partial file


def test_vfr_contact_sheet_samples_use_true_frame_times(tmp_path):
    import cv2

    from semantic.multimodal import _shot_aware_contact_sheet
    clip = _vfr(tmp_path / "v.mp4", "green")
    truth, cap = [], cv2.VideoCapture(str(clip))
    while cap.read()[0]:
        truth.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000)
    cap.release()
    plan = Plan(brief_id="b", concept="c", format="f", duration_s=2.0,
                shots=[Shot(shot_id="s1", duration_s=1.0, description="a"),
                       Shot(shot_id="s2", duration_s=1.0, description="b")])
    spans = [{"shot_id": "s1", "start_s": 0.0, "end_s": 1.0}, {"shot_id": "s2", "start_s": 1.0, "end_s": 1.9}]
    samples = _shot_aware_contact_sheet(clip, tmp_path / "sheet.jpg", plan, spans)
    for s in samples:
        assert abs(s["timestamp_seconds"] - truth[s["frame_index"]]) < 0.002, s
        assert (s["shot_id"] == "s2") == (truth[s["frame_index"]] >= 1.0), s
