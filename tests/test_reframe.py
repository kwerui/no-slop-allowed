"""reframe: AI Expand + Intelligent Stabilise.

All tests are OFFLINE. Generative outpainting is replaced by reframe.providers.FixtureProvider (a
ground-truth wide render of a synthetic scene with provider-like distortions): these tests verify
geometry, request building against fal's official schemas, the paid-inference gate, alignment,
compositing, preservation, stabilisation and metrics — NOT the quality of real generative output.
"""

from __future__ import annotations

import math
import os
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from rendering.tools import have_ffmpeg

pytestmark = pytest.mark.skipif(not have_ffmpeg(), reason="ffmpeg required")

from reframe import (EditStack, FixtureProvider, FluxPlateOutpaint, LtxOutpaint, LumaReframe, Margins, PaidApproval,  # noqa: E402
                     PaidInferenceNotApproved, ProviderUnavailable, ai_expand, canvas_for_aspect, canvas_from_margins,
                     expand_stabilise, intelligent_stabilise, invert_expand, plan_stabilise, required_margins,
                     validate_arguments)
from reframe.fixtures import make_scene, write_scene  # noqa: E402
from reframe.io import media_summary, read_full  # noqa: E402
from reframe.providers import OutpaintRequest  # noqa: E402


@pytest.fixture(scope="module")
def scene(tmp_path_factory):
    sc = make_scene(width=320, height=180, seconds=1.5, shake_px=4.0, pan_px=70)
    d = tmp_path_factory.mktemp("reframe_scene")
    s = write_scene(sc, d)
    return sc, s


# ---------------------------------------------------------------- geometry

def test_canvas_for_aspect_places_source_1to1():
    c = canvas_for_aspect(640, 360, "9:16")
    assert c.width == 640 and c.height >= 1138 and c.height % 2 == 0
    assert (c.src_w, c.src_h) == (640, 360) and c.src_x == 0
    assert abs(c.src_y - (c.height - 360) / 2) <= 1
    c2 = canvas_for_aspect(640, 360, "16:9", expand=0.25, anchor=(0, 1))
    assert c2.src_x == 0 and c2.src_y + 360 == c2.height
    m = c2.margins
    assert m.left == 0 and m.right == c2.width - 640


def test_required_margins_translation_and_rotation():
    shift = np.array([[1, 0, 10], [0, 1, -6], [0, 0, 1]], float)       # content moved right 10, up 6
    m = required_margins([shift], 320, 180, 320, 180, pad=0)
    assert (m.left, m.top, m.right, m.bottom) == (10, 0, 0, 6)
    a = math.radians(2)
    rot = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    m2 = required_margins([rot], 320, 180, 320, 180, pad=0)
    assert m2.any


# ---------------------------------------------------------------- providers vs official schemas

def _req(w=640, h=360, frames=120, **kw):
    c = canvas_for_aspect(w, h, kw.pop("aspect", "16:9"), expand=kw.pop("expand", 0.2))
    return OutpaintRequest(Path("in.mp4"), c, Fraction(30), frames, "a product on a table", **kw)


def test_ltx_plan_matches_official_schema():
    p = LtxOutpaint().plan(_req())
    validate_arguments(p.endpoint, p.arguments)
    a = p.arguments
    assert a["generate_audio"] is False and (a["num_frames"] - 1) % 8 == 0 and a["num_frames"] >= 120
    assert 0.25 <= a["source_scale"] <= 1 and a["aspect_ratio"] == "16:9"
    assert abs(p.placement.src_w / p.placement.scale - 640) < 1e-6
    p2 = LtxOutpaint().plan(_req(aspect="9:16", expand=0.0))
    assert p2.arguments["aspect_ratio"] == "9:16"


def test_luma_and_flux_plans_match_official_schema(tmp_path):
    p = LumaReframe().plan(_req())
    validate_arguments(p.endpoint, p.arguments)
    pos = p.arguments["source_position"]
    assert 0 < pos["w_norm"] < 1 and 0 < pos["h_norm"] < 1
    with pytest.raises(ValueError):
        LumaReframe().plan(_req(frames=31 * 30))          # 31 s > 10 s limit
    import cv2
    img = tmp_path / "plate.png"
    cv2.imwrite(str(img), np.zeros((100, 200, 3), np.uint8))
    req = _req()
    fr = OutpaintRequest(req.source_video, req.canvas, req.fps, req.frame_count, req.prompt, plate_image=img,
                         plate_margins=Margins(10, 20, 30, 40))
    pf = FluxPlateOutpaint().plan(fr)
    validate_arguments(pf.endpoint, pf.arguments)
    assert (pf.placement.out_w, pf.placement.out_h) == (240, 160)
    with pytest.raises(ValueError):
        validate_arguments(pf.endpoint, {**pf.arguments, "expand_left": 5000})
    with pytest.raises(ValueError):
        validate_arguments(pf.endpoint, {**pf.arguments, "made_up": 1})


def test_paid_inference_needs_approval_and_core_gateway(tmp_path):
    assert not os.environ.get("FAL_KEY")                       # conftest strips it
    with pytest.raises(PaidInferenceNotApproved):
        LtxOutpaint().run(_req(), tmp_path, approval=None)
    with pytest.raises(PaidInferenceNotApproved):
        LtxOutpaint().run(_req(), tmp_path, approval=PaidApproval(frozenset({"fal-ai/flux-2-pro/outpaint"})))
    with pytest.raises(ProviderUnavailable, match="no Core provider gateway"):
        LtxOutpaint().run(_req(), tmp_path, approval=PaidApproval(frozenset({"fal-ai/ltx-2.3-quality/outpaint"})))


def test_paid_inference_goes_only_through_the_core_gateway(tmp_path, monkeypatch):
    """Upload, inference and the budget estimate all go to the gateway client; a refusal there spends nothing."""
    import core.providers as cp
    seen = {}

    class Refusing:
        def upload_file(self, path):
            seen.setdefault("uploads", []).append(Path(path).name)
            raise RuntimeError("gateway refused: paid calls not authorized")

        def subscribe(self, endpoint, arguments):
            raise AssertionError("no inference may run after a refused upload")

    def fake(**kw):
        seen["kw"] = kw
        return Refusing()
    monkeypatch.setattr(cp, "gateway_fal_client", fake)
    with pytest.raises(RuntimeError, match="gateway refused"):
        LtxOutpaint().run(_req(), tmp_path, approval=PaidApproval(frozenset({"fal-ai/ltx-2.3-quality/outpaint"})))
    assert seen["kw"]["operation"] == "reframe.ltx-2.3-quality-outpaint" and seen["kw"]["endpoint_class"] == "video"
    assert seen["kw"]["cost_estimate_usd"] > 0 and len(seen["uploads"]) == 1


def test_paid_discovery_needs_core_gateway():
    from decompose.discover import BudgetError, FalDiscoverer
    with pytest.raises(BudgetError, match="no Core provider gateway"):
        FalDiscoverer(budget_usd=5.0)._client()


def test_expand_never_falls_back_without_provider(scene, tmp_path):
    _, s = scene
    with pytest.raises(PaidInferenceNotApproved):
        ai_expand(s["video"], tmp_path / "x", aspect="16:9", expand=0.2, provider="ltx", prompt="x")
    assert not (tmp_path / "x" / "expand.mp4").exists()


# ---------------------------------------------------------------- smoothing reuse

def test_smoother_is_vision_algorithm():
    from reframe import smoothing
    raw = np.cumsum(np.random.default_rng(0).normal(size=(50, 2)), axis=0)
    a = smoothing._numpy_smooth(raw, 0.4, 12.0, 6.0)
    b = smoothing.smooth_series(raw, 0.4, 12.0, 6.0)
    assert np.allclose(a, b, atol=1e-8)


# ---------------------------------------------------------------- stabilise

def test_stabilise_removes_shake_keeps_intended_motion(scene, tmp_path):
    sc, s = scene
    r = intelligent_stabilise(s["video"], tmp_path / "stab")
    rep = r["report"]
    assert rep["jitter_reduction"] > 0.7, rep
    assert rep["zoom_applied"] == 1.0 and rep["source_unchanged"]
    # intended camera move survives: smoothed path follows the intended pan (relative), not a lock-off
    plan = r["plan"]
    net_smooth = plan.smooth_path[-1, :2] - plan.smooth_path[0, :2]
    net_intended = sc.intended[-1] - sc.intended[0]
    assert np.linalg.norm(net_smooth - net_intended) < 0.15 * np.linalg.norm(net_intended) + 3
    m = plan.margins
    assert m.any and plan.stats["required_background_area_px"] > 0
    # exact reversibility of the geometric transform
    for t in (0, len(plan.corrections) - 1):
        assert np.allclose(plan.inverse(t) @ plan.corrections[t], np.eye(3), atol=1e-9)
    info = media_summary(r["output"])
    assert info["has_audio"] and info["frames"] == sc.frames


# ---------------------------------------------------------------- expand

def test_expand_preserves_source_and_aligns_provider(scene, tmp_path):
    sc, s = scene
    r = ai_expand(s["video"], tmp_path / "exp", aspect="16:9", expand=0.25, provider=FixtureProvider(sc.render_canvas),
                  prompt="x", layers={"product": s["product_mask"]})
    rep = r.report
    assert rep["label"].startswith("FIXTURE") and rep["provider"]["generative"] is False
    assert rep["source_pixels_preserved_exact"] and rep["source_unchanged"]
    src, _ = read_full(s["video"])
    assert np.array_equal(invert_expand(r.frames, rep["canvas"]), src)          # exact inverse
    al = rep["alignment"]
    assert al["lag_frames"] == 0 and al["residual_drift_px_median"] < 1.0 and abs(al["global_rotation_deg"]) < 0.1
    # colour matching undoes the fixture provider's injected drift (gain 1.05, 0.97, 1.02)
    g = rep["colour_match"]["mean_gain"]
    assert abs(g[0] - 1 / 1.05) < 0.06 and abs(g[1] - 1 / 0.97) < 0.06
    # layers shifted into canvas coordinates
    c = rep["canvas"]
    lay = r.layers["product"]
    assert lay.shape[1:] == (c["height"], c["width"])
    assert np.array_equal(lay[:, c["src_y"]:c["src_y"] + c["src_h"], c["src_x"]:c["src_x"] + c["src_w"]], s["product_mask"])
    info = media_summary(r.output)
    assert (info["width"], info["height"]) == (c["width"], c["height"]) and info["frames"] == sc.frames and info["has_audio"]


# ---------------------------------------------------------------- combined

def test_expand_stabilise_no_zoom_no_holes(scene, tmp_path):
    sc, s = scene
    r = expand_stabilise(s["video"], tmp_path / "comb", provider=FixtureProvider(sc.render_canvas), prompt="x",
                         layers={"product": s["product_mask"]})
    rep = r["report"]
    assert rep["holes_px_total"] == 0 and rep["zoom_applied"] == 1.0 and not rep["crop_applied"]
    assert rep["jitter_reduction"] > 0.7
    assert rep["retained_source_area_fraction_mean"] > rep["conventional_crop"]["retained_source_area_fraction"]
    src_info, out_info = media_summary(s["video"]), media_summary(r["output"])
    assert (out_info["width"], out_info["height"], out_info["frames"]) == (src_info["width"], src_info["height"], src_info["frames"])
    assert out_info["has_audio"]


def test_edit_stack_is_non_destructive(scene, tmp_path):
    _, s = scene
    st = EditStack(tmp_path / "proj")
    st.init(s["video"])
    sha0 = st.load()["source"]["sha256"]
    op = st.apply("stabilise", {"strength": 0.8})
    assert Path(op["output"]).exists() and st.current_input() == Path(op["output"])
    st.undo()
    assert st.current_input() == Path(s["video"]).resolve()
    st.redo()
    assert st.current_input() == Path(op["output"])
    from reframe.io import sha256_file
    assert sha256_file(Path(s["video"])) == sha0
