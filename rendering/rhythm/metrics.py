"""Timing metrics shared by beat validation and rhythm QC (mir_eval conventions, implemented locally)."""
from __future__ import annotations

import statistics

F_WINDOW_S = 0.07


def match(est, ref, window: float = F_WINDOW_S) -> list[tuple[float, float]]:
    """Greedy one-to-one matching of estimated to reference times within `window` seconds."""
    est = sorted(est); used: set[int] = set(); pairs = []
    for r in sorted(ref):
        best = None
        for i, e in enumerate(est):
            if i in used or abs(e - r) > window:
                continue
            if best is None or abs(e - r) < abs(est[best] - r):
                best = i
        if best is not None:
            used.add(best); pairs.append((est[best], r))
    return pairs


def f_measure(est, ref, window: float = F_WINDOW_S) -> float | None:
    if not ref:
        return None
    hits = len(match(est, ref, window))
    p = hits / len(est) if est else 0.0
    r = hits / len(ref)
    return round(2 * p * r / (p + r), 4) if p + r else 0.0


def median_offset_ms(est, ref, window: float = F_WINDOW_S) -> float | None:
    pairs = match(est, ref, window)
    return round(statistics.median(e - r for e, r in pairs) * 1000, 2) if pairs else None


def octave_label(est_bpm, ref_bpm) -> str:
    """'ok' within 4 %, 'double'/'half' for octave errors, else 'other' (or 'none' without an estimate)."""
    if not est_bpm or not ref_bpm:
        return 'none'
    ratio = est_bpm / ref_bpm
    for label, target in (('ok', 1.0), ('double', 2.0), ('half', 0.5), ('triple', 3.0), ('third', 1 / 3)):
        if abs(ratio - target) / target < .04:
            return label
    return 'other'


def nearest_offset_s(t: float, grid) -> float | None:
    """Signed distance (s) from `t` to the nearest grid time."""
    return min((g - t for g in grid), key=abs, default=None)
