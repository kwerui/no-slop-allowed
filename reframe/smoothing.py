"""Trajectory smoothing: Kirill's derivative-penalised least-squares smoother from vision.cinematography.

``vision.cinematography._smooth_series`` is used whenever it imports. vision needs scipy only for the
banded solve; on machines without scipy the identical normal equations are solved with numpy below
(same matrix, same lambdas; tests/test_reframe.py checks both give the same answer when scipy exists).
"""

from __future__ import annotations

import numpy as np

try:  # pragma: no cover - depends on the environment
    from vision.cinematography import _smooth_series as _vision_smooth
    BACKEND = "vision.cinematography._smooth_series"
except Exception:  # scipy (or another vision dependency) missing
    _vision_smooth = None
    BACKEND = "numpy solve of vision.cinematography smoother system (scipy unavailable)"


def _diff(n: int, order: int) -> np.ndarray:
    if n <= order:
        return np.zeros((0, n))
    m = np.eye(n)
    for _ in range(order):
        m = np.diff(m, axis=0)
    return m


def _numpy_smooth(raw: np.ndarray, lam_vel: float, lam_acc: float, lam_jerk: float) -> np.ndarray:
    n = raw.shape[0]
    if n <= 2:
        return raw.astype(float).copy()
    a = np.eye(n)
    for lam, order in ((lam_vel, 1), (lam_acc, 2), (lam_jerk, 3)):
        if lam > 0 and n > order:
            d = _diff(n, order)
            a += lam * (d.T @ d)
    return np.linalg.solve(a, raw.astype(float))


def smooth_series(raw: np.ndarray, lam_vel: float, lam_acc: float, lam_jerk: float) -> np.ndarray:
    raw = np.asarray(raw, float)
    if _vision_smooth is not None:
        return np.asarray(_vision_smooth(raw, lam_vel=lam_vel, lam_acc=lam_acc, lam_jerk=lam_jerk), float)
    return _numpy_smooth(raw, lam_vel, lam_acc, lam_jerk)
