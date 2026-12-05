"""Global camera motion: per-frame homography into one reference (mosaic) space.

Pyramidal Lucas-Kanade on Shi-Tomasi corners + RANSAC homography, chained frame to frame. Object pixels
are excluded once masks are known (``exclude``), so the estimate follows the background, not the product.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class CameraPath:
    to_ref: list[np.ndarray]       # 3x3 per frame: frame t -> canvas coordinates
    canvas: tuple[int, int]        # (width, height) of the mosaic canvas
    ref_index: int
    inlier_ratio: list[float]

    def from_ref(self, t: int) -> np.ndarray:
        return np.linalg.inv(self.to_ref[t])

    def between(self, s: int, t: int) -> np.ndarray:
        """Homography frame s -> frame t."""
        return self.from_ref(t) @ self.to_ref[s]


def _pair_h(a: np.ndarray, b: np.ndarray, mask: np.ndarray | None) -> tuple[np.ndarray, float]:
    ga, gb = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), cv2.cvtColor(b, cv2.COLOR_RGB2GRAY)
    feat_mask = np.full(ga.shape, 255, np.uint8) if mask is None else (~mask).astype(np.uint8) * 255
    # features spread over a grid: the background covers most of the frame, so it must win the vote even
    # when a textured product concentrates the strongest corners
    hh, ww = ga.shape
    found = []
    gy, gx = 6, 8
    for i in range(gy):
        for j in range(gx):
            y0, y1, x0, x1 = i * hh // gy, (i + 1) * hh // gy, j * ww // gx, (j + 1) * ww // gx
            cell = np.zeros_like(feat_mask)
            cell[y0:y1, x0:x1] = feat_mask[y0:y1, x0:x1]
            p = cv2.goodFeaturesToTrack(ga, maxCorners=10, qualityLevel=0.001, minDistance=5, mask=cell)
            if p is not None:
                found.append(p)
    pts = np.concatenate(found).astype(np.float32) if found else None
    if pts is None or len(pts) < 12:
        return np.eye(3), 0.0
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(ga, gb, pts, None, winSize=(21, 21), maxLevel=3)
    back, st2, _ = cv2.calcOpticalFlowPyrLK(gb, ga, nxt, None, winSize=(21, 21), maxLevel=3)
    ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back - pts, axis=2).ravel() < 1.0)
    if ok.sum() < 12:
        return np.eye(3), 0.0
    # similarity (translation + rotation + uniform scale): chained over hundreds of frames a full
    # homography drifts badly; ad footage is pans, pushes and slight rolls
    p0, p1 = pts[ok].reshape(-1, 2), nxt[ok].reshape(-1, 2)
    thr = 0.8
    a, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=thr,
                                         maxIters=4000, confidence=0.995)
    # model selection: a pure translation (most ad camera moves) unless rotation/scale explains clearly more
    d = p1 - p0
    best_t, best_n = np.zeros(2), -1
    for cand in d[np.random.default_rng(0).choice(len(d), min(200, len(d)), replace=False)]:
        n = int((np.linalg.norm(d - cand, axis=1) < thr).sum())
        if n > best_n:
            best_t, best_n = cand, n
    in_t = np.linalg.norm(d - best_t, axis=1) < thr
    best_t = d[in_t].mean(axis=0)
    n_t = int((np.linalg.norm(d - best_t, axis=1) < thr).sum())
    n_a = int(inl.sum()) if a is not None and inl is not None else -1
    if n_a <= max(n_t * 1.08, n_t + 8):
        return np.array([[1, 0, best_t[0]], [0, 1, best_t[1]], [0, 0, 1]], float), n_t / len(d)
    if abs(np.sqrt(abs(np.linalg.det(a[:, :2]))) - 1) > 0.1:
        return np.eye(3), 0.0
    return np.vstack([a, [0, 0, 1]]), n_a / len(d)


def estimate_camera(frames: np.ndarray, exclude: np.ndarray | None = None, *, max_canvas_scale: float = 2.0) -> CameraPath:
    t_count, h, w, _ = frames.shape
    ref = t_count // 2
    step = [np.eye(3)] * t_count          # step[t] : t -> t+1
    ratios = [1.0] * t_count
    for t in range(t_count - 1):
        m = None if exclude is None else (exclude[t] | exclude[t + 1])
        step[t], ratios[t] = _pair_h(frames[t], frames[t + 1], m)
    to_ref = [np.eye(3) for _ in range(t_count)]
    for t in range(ref - 1, -1, -1):            # t -> t+1 -> ... -> ref
        to_ref[t] = to_ref[t + 1] @ step[t]
    for t in range(ref + 1, t_count):           # t -> t-1 -> ... -> ref
        to_ref[t] = to_ref[t - 1] @ np.linalg.inv(step[t - 1])
    corners = np.array([[0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]], float).T
    pts = np.hstack([(m @ corners)[:2] / (m @ corners)[2] for m in to_ref])
    x0, y0 = np.floor(pts.min(axis=1))
    x1, y1 = np.ceil(pts.max(axis=1))
    x0, y0 = max(x0, -w * (max_canvas_scale - 1) / 2), max(y0, -h * (max_canvas_scale - 1) / 2)
    x1, y1 = min(x1, w + w * (max_canvas_scale - 1) / 2), min(y1, h + h * (max_canvas_scale - 1) / 2)
    shift = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], float)
    to_ref = [shift @ m for m in to_ref]
    return CameraPath(to_ref, (int(x1 - x0), int(y1 - y0)), ref, ratios)


def warp(img: np.ndarray, h: np.ndarray, size: tuple[int, int], *, nearest: bool = False) -> np.ndarray:
    flags = cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR
    return cv2.warpPerspective(img, h, size, flags=flags, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
