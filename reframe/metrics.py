"""Measurements reported by Expand / Stabilise (all computed on the actual output frames)."""

from __future__ import annotations

import cv2
import numpy as np

from decompose.motion import estimate_camera

from .smoothing import smooth_series


def temporal_consistency(frames: np.ndarray, generated: np.ndarray, *, max_side: int = 480) -> dict:
    """Camera-compensated frame-to-frame error in the generated region vs the source-derived region.

    generated: (H,W) or (T,H,W) bool. Motion is estimated from the NON-generated pixels only, every frame
    t is warped onto t+1, and mean absolute error is taken separately inside and outside ``generated``.
    ratio ~1: the generated area is as temporally stable as real footage; >>1: flicker/boiling.
    Also: flicker index = RMS of the high-pass mean-luma signal of the generated region (grey levels).
    """
    t_count, h, w, _ = frames.shape
    gen = np.broadcast_to(generated, (t_count, h, w)) if generated.ndim == 2 else generated
    s = min(1.0, max_side / max(w, h))
    size = (max(2, int(round(w * s))), max(2, int(round(h * s))))
    small = np.stack([cv2.resize(f, size, interpolation=cv2.INTER_AREA) for f in frames])
    gsmall = np.stack([cv2.resize(g.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST).astype(bool) for g in gen])
    cam = estimate_camera(small, gsmall, max_canvas_scale=3.0)
    err_g, err_s, luma = [], [], []
    k = np.ones((5, 5), np.uint8)
    for t in range(t_count - 1):
        hmat = cam.between(t, t + 1)
        wt = cv2.warpPerspective(small[t], hmat, size, flags=cv2.INTER_LINEAR)
        valid = cv2.warpPerspective(np.full(size[::-1], 255, np.uint8), hmat, size, flags=cv2.INTER_NEAREST) > 0
        valid = cv2.erode(valid.astype(np.uint8), k).astype(bool)
        g0 = cv2.warpPerspective(gsmall[t].astype(np.uint8), hmat, size, flags=cv2.INTER_NEAREST).astype(bool)
        g = gsmall[t + 1] & g0 & valid
        sr = ~gsmall[t + 1] & ~g0 & valid
        # keep a 3 px guard around the seam out of both measurements
        g = cv2.erode(g.astype(np.uint8), k).astype(bool)
        sr = cv2.erode(sr.astype(np.uint8), k).astype(bool)
        d = np.abs(wt.astype(np.int16) - small[t + 1].astype(np.int16)).mean(axis=2)
        if g.sum() > 50:
            err_g.append(float(d[g].mean()))
        if sr.sum() > 50:
            err_s.append(float(d[sr].mean()))
    for t in range(t_count):
        if gsmall[t].sum() > 50:
            luma.append(float(cv2.cvtColor(small[t], cv2.COLOR_RGB2GRAY)[gsmall[t]].mean()))
    flicker = None
    if len(luma) > 4:
        l = np.array(luma)
        flicker = float(np.sqrt(np.mean((l - smooth_series(l, 0.5, 8.0, 4.0)) ** 2)))
    eg = float(np.mean(err_g)) if err_g else None
    es = float(np.mean(err_s)) if err_s else None
    return {"generated_region_mae": None if eg is None else round(eg, 3),
            "source_region_mae": None if es is None else round(es, 3),
            "generated_to_source_ratio": None if (eg is None or not es) else round(eg / es, 3),
            "generated_flicker_luma_rms": None if flicker is None else round(flicker, 4),
            "pairs": t_count - 1}


def seam_metric(frames: np.ndarray, src_mask: np.ndarray) -> dict:
    """Step across the source/generated border vs the step one pixel inside the source (natural gradient)."""
    k = np.ones((3, 3), np.uint8)
    inner = src_mask & ~cv2.erode(src_mask.astype(np.uint8), k).astype(bool)          # last source ring
    outer = cv2.dilate(src_mask.astype(np.uint8), k).astype(bool) & ~src_mask          # first generated ring
    inner2 = cv2.erode(src_mask.astype(np.uint8), k).astype(bool) & ~cv2.erode(src_mask.astype(np.uint8), k, iterations=2).astype(bool)
    if not outer.any():
        return {"seam_step": None, "interior_step": None, "seam_ratio": None}
    f = frames.astype(np.float32)
    seam = float(np.abs(f[:, outer].mean(axis=1) - f[:, inner].mean(axis=1)).mean())
    interior = float(np.abs(f[:, inner].mean(axis=1) - f[:, inner2].mean(axis=1)).mean())
    return {"seam_step": round(seam, 3), "interior_step": round(interior, 3),
            "seam_ratio": round(seam / max(interior, 0.25), 3)}


def psnr(a: np.ndarray, b: np.ndarray, mask: np.ndarray | None = None) -> float | None:
    d = ((a.astype(np.float64) - b.astype(np.float64)) ** 2).mean(axis=-1)       # per pixel
    if mask is not None:
        m = np.broadcast_to(mask, d.shape)
        if not m.any():
            return None
        d = d[m]
    mse = float(d.mean())
    return 99.0 if mse < 1e-10 else round(10 * np.log10(255 ** 2 / mse), 3)
