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
