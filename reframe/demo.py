"""Before/after demonstrations + measured metrics on the offline fixture.

    python -m reframe.demo [out_dir]          (default outputs/reframe-demo)

Writes:
  stabilise_before_after.mp4                 real algorithm, no zoom (uncovered area left black + reported)
  expand_FIXTURE_before_after.mp4            AI Expand pipeline with the OFFLINE FIXTURE provider
  expand_stabilise_FIXTURE_before_after.mp4  combined mode with the OFFLINE FIXTURE provider
  metrics.json                               every report + reference metrics on ground truth
The FIXTURE provider is a ground-truth render, NOT generative outpainting: those two demos prove the
geometry/alignment/compositing/stabilisation path, not generative quality (pending live fal access).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from .api import intelligent_stabilise
from .combined import expand_stabilise
from .expand import ai_expand, finish
from .fixtures import make_scene, write_scene
from .geometry import Canvas
from .io import read_full
from .metrics import temporal_consistency
from .providers import FixtureProvider


def _label(f: np.ndarray, text: str, colour=(255, 255, 255)) -> np.ndarray:
    f = f.copy()
    cv2.rectangle(f, (0, 0), (f.shape[1], 26), (0, 0, 0), -1)
    cv2.putText(f, text, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)
    return f


def side_by_side(a: np.ndarray, b: np.ndarray, la: str, lb: str, *, warn: bool = False) -> np.ndarray:
    h = max(a.shape[1], b.shape[1])
    def fit(x):
        s = h / x.shape[1]
        return np.stack([cv2.resize(f, (int(round(f.shape[1] * s / 2)) * 2, h), interpolation=cv2.INTER_AREA) for f in x])
    a, b = fit(a), fit(b)
    gap = np.full((a.shape[0], h, 8, 3), 40, np.uint8)
    col = (255, 200, 0) if warn else (255, 255, 255)
    return np.concatenate([np.stack([_label(f, la) for f in a]), gap, np.stack([_label(f, lb, col) for f in b])], axis=2)


def run(out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    work = out_dir / "work"
    sc = make_scene()                                           # 640x360, 30 fps, 4 s, handheld shake + pan
    s = write_scene(sc, work)
    src, info = read_full(s["video"])
    layers = {"product": s["product_mask"]}
    fx = FixtureProvider(sc.render_canvas)
    metrics: dict = {"fixture": {"width": sc.width, "height": sc.height, "fps": sc.fps, "frames": sc.frames,
                                 "note": "synthetic handheld clip with known ground truth; NOT AI-generated"}}

    t = time.monotonic()
    st = intelligent_stabilise(s["video"], work / "stabilise")
    metrics["stabilise"] = st["report"]
    sbs = side_by_side(src, st["frames"], "BEFORE: handheld source", "AFTER: Intelligent Stabilise (no zoom)")
    finish(sbs, info.fps, s["video"], out_dir, "stabilise_before_after")

    ex = ai_expand(s["video"], work / "expand", aspect="16:9", expand=0.3, provider=fx, prompt="studio table", layers=layers,
                   truth=sc.render_canvas(Canvas(**{k: v for k, v in _canvas_of(src, 0.3).items()})))
    metrics["expand"] = ex.report
    metrics["expand"]["reference_truth_temporal_consistency"] = temporal_consistency(
        sc.render_canvas(ex.canvas), ex.generated)
    pad = np.zeros_like(ex.frames)
    ys, xs = ex.canvas.src_slice()
    pad[:, ys, xs] = src
    sbs = side_by_side(pad, ex.frames, "BEFORE: source on the expanded canvas", "AFTER: AI Expand pipeline - FIXTURE provider", warn=True)
    finish(sbs, info.fps, s["video"], out_dir, "expand_FIXTURE_before_after")

    cb = expand_stabilise(s["video"], work / "expand_stabilise", provider=fx, prompt="studio table", layers=layers)
    metrics["expand_stabilise"] = cb["report"]
    sbs = side_by_side(src, cb["frames"], "BEFORE: handheld source", "AFTER: Expand+Stabilise - FIXTURE provider", warn=True)
    finish(sbs, info.fps, s["video"], out_dir, "expand_stabilise_FIXTURE_before_after")
    metrics["demo_wall_s"] = round(time.monotonic() - t, 2)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    return metrics


def _canvas_of(src: np.ndarray, expand: float) -> dict:
    from .geometry import canvas_for_aspect
    c = canvas_for_aspect(src.shape[2], src.shape[1], "16:9", expand=expand)
    return {"width": c.width, "height": c.height, "src_x": c.src_x, "src_y": c.src_y, "src_w": c.src_w, "src_h": c.src_h}


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "outputs/reframe-demo")
    m = run(out)
    def g(d, *ks):
        for k in ks:
            d = d.get(k) if isinstance(d, dict) else None
        return d
    print(json.dumps({
        "stabilise": {"shake_rms_px": [g(m, "stabilise", "jitter_before", "shake_rms_px"), g(m, "stabilise", "jitter_after", "shake_rms_px")],
                      "jitter_reduction": g(m, "stabilise", "jitter_reduction"), "required_margins": g(m, "stabilise", "stabilise", "required_margins"),
                      "total_s": g(m, "stabilise", "timings", "total_s")},
        "expand_FIXTURE": {"exact": g(m, "expand", "source_pixels_preserved_exact"), "alignment_drift_px": g(m, "expand", "alignment", "residual_drift_px_median"),
                           "temporal": g(m, "expand", "temporal_consistency"), "truth_reference": g(m, "expand", "reference_truth_temporal_consistency"),
                           "psnr_vs_truth": g(m, "expand", "fixture_truth_psnr_generated"), "total_s": g(m, "expand", "timings", "total_s")},
        "expand_stabilise_FIXTURE": {k: g(m, "expand_stabilise", k) for k in ("jitter_reduction", "holes_px_total", "zoom_applied",
                                     "retained_source_area_fraction_mean", "conventional_crop")} | {"total_s": g(m, "expand_stabilise", "timings", "total_s")},
        "demo_wall_s": m["demo_wall_s"]}, indent=1))
