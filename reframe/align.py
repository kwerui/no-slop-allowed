"""Temporal + spatial alignment of a provider's outpainted video to our canvas, and colour matching.

Providers return their own resolution and place (and slightly rescale) the source on their own canvas.
We never trust the nominal placement: the provider's rendition of the source region is registered
against the real source frames, giving ONE global similarity (provider px -> canvas px) for the clip
(per-frame fits are only used to measure residual drift, so alignment cannot introduce jitter).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from .geometry import Canvas
from .providers import Placement
from .smoothing import smooth_series


@dataclass
class Alignment:
    matrix: np.ndarray            # 2x3 provider px -> canvas px
    frame_map: list[int]          # canvas frame t -> provider frame index
    lag: int
    stats: dict = field(default_factory=dict)


def _initial(pl: Placement) -> np.ndarray:
    s = 1.0 / pl.scale
    return np.array([[s, 0, -pl.canvas_x * s], [0, s, -pl.canvas_y * s]], float)


def _src_features(gray: np.ndarray, n: int = 400) -> np.ndarray | None:
    h, w = gray.shape
    found = []
    for i in range(4):
        for j in range(6):
            cell = np.zeros_like(gray)
            y0, y1, x0, x1 = i * h // 4, (i + 1) * h // 4, j * w // 6, (j + 1) * w // 6
            cell[y0 + 4:y1 - 4, x0 + 4:x1 - 4] = 255
            p = cv2.goodFeaturesToTrack(gray, maxCorners=max(4, n // 24), qualityLevel=0.003, minDistance=6, mask=cell)
            if p is not None:
                found.append(p)
    return np.concatenate(found).astype(np.float32) if found else None


def align_provider(src: np.ndarray, prov: np.ndarray, canvas: Canvas, placement: Placement, *, samples: int = 8,
                   max_lag: int = 3) -> Alignment:
    """src: (T,h,w,3) source frames; prov: (Tp,H',W',3) provider frames."""
    t_count = src.shape[0]
    tp = prov.shape[0]
    base_map = [min(tp - 1, int(round(t * tp / t_count))) if tp != t_count else t for t in range(t_count)]
    m0 = _initial(placement)
    ys, xs = canvas.src_slice()

    def warped_src_region(i: int, m: np.ndarray) -> np.ndarray:
        full = cv2.warpAffine(prov[i], m, (canvas.width, canvas.height), flags=cv2.INTER_LINEAR)
        return full[ys, xs]

    def fit(frame_map: list[int], m: np.ndarray, iters: int = 2) -> tuple[np.ndarray, list[float]]:
        """Pooled LK correspondences source (canvas coords) <-> provider px over sampled frames."""
        per_frame: list[float] = []
        for it in range(iters):
            p_src, p_prov = [], []
            inv = cv2.invertAffineTransform(m)        # canvas -> provider
            per_frame = []
            for t in np.linspace(0, t_count - 1, min(samples, t_count)).astype(int):
                g_src = cv2.cvtColor(src[t], cv2.COLOR_RGB2GRAY)
                g_w = cv2.cvtColor(warped_src_region(frame_map[t], m), cv2.COLOR_RGB2GRAY)
                pts = _src_features(g_src)
                if pts is None:
                    continue
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(g_src, g_w, pts, None, winSize=(21, 21), maxLevel=3)
                back, st2, _ = cv2.calcOpticalFlowPyrLK(g_w, g_src, nxt, None, winSize=(21, 21), maxLevel=3)
                ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back - pts, axis=2).ravel() < 0.7)
                if ok.sum() < 8:
                    continue
                a = pts[ok].reshape(-1, 2) + [canvas.src_x, canvas.src_y]
                b = nxt[ok].reshape(-1, 2) + [canvas.src_x, canvas.src_y]
                per_frame.append(float(np.median(np.linalg.norm(b - a, axis=1))))
                p_src.append(a)
                p_prov.append((inv[:, :2] @ b.T).T + inv[:, 2])
            if not p_src:
                break
            est, _ = cv2.estimateAffinePartial2D(np.concatenate(p_prov).astype(np.float32),
                                                 np.concatenate(p_src).astype(np.float32), method=cv2.RANSAC,
                                                 ransacReprojThreshold=1.0, maxIters=5000, confidence=0.999)
            if est is None:
                break
            m = est
        return m, per_frame

    def mae(frame_map: list[int], m: np.ndarray) -> float:
        ts = np.linspace(0, t_count - 1, min(samples, t_count)).astype(int)
        return float(np.mean([np.abs(warped_src_region(frame_map[t], m).astype(np.float32) - src[t]).mean() for t in ts]))

    # spatial first (provider output is time-aligned in the normal case), then verify the temporal lag by
    # source-region error, and refit if a lag wins
    frame_map = list(base_map)
    m, _ = fit(frame_map, m0)
    errs = {}
    for lag in range(-max_lag, max_lag + 1):
        fm = [int(np.clip(i + lag, 0, tp - 1)) for i in base_map]
        errs[lag] = mae(fm, m)
    best_lag = min(errs, key=errs.get)
    best_c = None
    if best_lag != 0:
        frame_map = [int(np.clip(i + best_lag, 0, tp - 1)) for i in base_map]
        m, _ = fit(frame_map, m)
    m, per_frame = fit(frame_map, m, iters=1)
    # residual after alignment
    resid = []
    for t in np.linspace(0, t_count - 1, min(samples, t_count)).astype(int):
        reg = warped_src_region(frame_map[t], m).astype(np.float32)
        resid.append(float(np.abs(reg - src[t].astype(np.float32)).mean()))
    scale = float(np.sqrt(abs(np.linalg.det(m[:, :2]))))
    stats = {"lag_frames": best_lag, "lag_mae": {str(k): round(v, 3) for k, v in errs.items()},
             "provider_frames": tp, "global_scale_canvas_per_provider_px": round(scale, 6),
             "global_rotation_deg": round(float(np.degrees(np.arctan2(m[1, 0], m[0, 0]))), 4),
             "nominal_vs_aligned_shift_px": [round(float(v), 3) for v in (m - m0)[:, 2]],
             "residual_drift_px_median": round(float(np.median(per_frame)), 3) if per_frame else None,
             "source_region_mae_after_align": round(float(np.mean(resid)), 3)}
    return Alignment(m, frame_map, best_lag, stats)


def warp_provider(prov: np.ndarray, al: Alignment, canvas: Canvas) -> np.ndarray:
    out = np.empty((len(al.frame_map), canvas.height, canvas.width, 3), np.uint8)
    for t, i in enumerate(al.frame_map):
        out[t] = cv2.warpAffine(prov[i], al.matrix, (canvas.width, canvas.height), flags=cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_CONSTANT)
    return out


def colour_match(src: np.ndarray, aligned: np.ndarray, canvas: Canvas, *, ring: int = 24) -> tuple[np.ndarray, dict]:
    """Per-channel gain/offset that maps the provider's colours onto the source, fitted on a ring just inside
    the source border (where the generated content must join), smoothed over time (no colour flicker)."""
    t_count = src.shape[0]
    ys, xs = canvas.src_slice()
    h, w = src.shape[1:3]
    r = max(2, min(ring, h // 4, w // 4))
    band = np.zeros((h, w), bool)
    band[:r] = band[-r:] = True
    band[:, :r] = band[:, -r:] = True
    params = np.zeros((t_count, 6))
    for t in range(t_count):
        a = aligned[t][ys, xs][band].astype(np.float64)
        b = src[t][band].astype(np.float64)
        for c in range(3):
            x, y = a[:, c], b[:, c]
            vx = x.var()
            g = float(np.cov(x, y, bias=True)[0, 1] / vx) if vx > 1e-6 else 1.0
            g = float(np.clip(g, 0.6, 1.6))
            params[t, c], params[t, 3 + c] = g, y.mean() - g * x.mean()
    sm = smooth_series(params, 2.0, 20.0, 8.0) if t_count > 3 else params
    out = aligned.astype(np.float32)
    out = np.clip(out * sm[:, None, None, :3].astype(np.float32) + sm[:, None, None, 3:].astype(np.float32), 0, 255)
    return out.astype(np.uint8), {"ring_px": r, "mean_gain": np.round(sm[:, :3].mean(0), 4).tolist(),
                                  "mean_offset": np.round(sm[:, 3:].mean(0), 3).tolist()}
