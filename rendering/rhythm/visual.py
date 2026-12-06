"""Visual motion, brightness and shot inventory of source footage for rhythm-aware editing.

Shot boundaries come from OpenKatana's reference_measure.detect_cuts (vendored unmodified; structure + colour change
on a 60 fps analysis clock, dips rejected). Per-interval motion and brightness come from beat-synced-edit's
analyze_clip_motion / analyze_clip_brightness, vendored with two UNFLAT patches (adjacent-frame motion, no silent
defaults).

A source interval is usable only when (a) the shot it belongs to carries no burned-in text according to the plan that
produced the footage, and (b) it keeps `HANDLE_S` away from each measured cut, so no frame of a neighbouring shot (or a
cut's motion blur) leaks in. Nothing here guesses: a footage file whose measured cuts cannot be matched to its plan
is rejected.
"""
from __future__ import annotations

import hashlib
import json
import math
import tempfile
from pathlib import Path

from .vendor.beat_synced_edit.clip_tag_motion import analyze_clip_brightness, analyze_clip_motion
from .vendor.openkatana import reference_measure as okm

SCHEMA = 'unflat.source_inventory/1'
HANDLE_S = 0.1
MATCH_TOLERANCE_S = 0.25


class InventoryError(RuntimeError):
    """Measured shot boundaries do not match the plan; the footage is not inventoried."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _duration(path: Path) -> float:
    import subprocess
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)],
                         capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return float(json.loads(out.stdout)['format']['duration'])


def measure_cuts(path, duration: float | None = None) -> list[float]:
    """Hard-cut times (s) measured on the picture. Dips (exposure/flash steps) are not cuts."""
    path = Path(path)
    duration = duration or _duration(path)
    with tempfile.TemporaryDirectory(prefix='unflat-cuts-') as tmp:
        summary = okm.measure(path, Path(tmp), 0, min(duration, 120), ['cuts'])
    return [c['time'] for c in summary['cuts'] if c['kind'] == 'cut']


def align_plan(cuts: list[float], planned: list[dict], duration: float) -> list[tuple[float, float]]:
    """Map planned shots (in order, with duration_s) to measured [t0, t1) intervals.

    Each planned boundary (cumulative planned duration, rescaled to the file length) must have exactly one measured
    cut within MATCH_TOLERANCE_S; extra measured cuts (a cut inside a planned shot) or missing ones raise.
    """
    total = sum(float(s['duration_s']) for s in planned)
    scale = duration / total if total else 1.0
    acc, bounds = 0.0, []
    for s in planned[:-1]:
        acc += float(s['duration_s'])
        bounds.append(acc * scale)
    used, measured = set(), []
    for b in bounds:
        near = [i for i, c in enumerate(cuts) if abs(c - b) <= MATCH_TOLERANCE_S and i not in used]
        if not near:
            raise InventoryError(f'no measured cut near planned boundary {b:.3f}s (cuts {cuts})')
        i = min(near, key=lambda i: abs(cuts[i] - b))
        used.add(i)
        measured.append(cuts[i])
    extra = [c for i, c in enumerate(cuts) if i not in used]
    if extra:
        raise InventoryError(f'measured cuts not in the plan at {extra}')
    edges = [0.0] + measured + [duration]
    return list(zip(edges, edges[1:]))


def inventory(path, planned: list[dict], *, label: str | None = None, sample_frames: int = 10) -> dict:
    """Shot inventory of one rendered/source video against the plan it was rendered from."""
    path = Path(path).resolve()
    duration = _duration(path)
    cuts = measure_cuts(path, duration)
    intervals = align_plan(cuts, planned, duration)
    shots = []
    for s, (t0, t1) in zip(planned, intervals):
        text = (s.get('on_screen_text') or '').strip()
        layers = [layer.get('text') for layer in s.get('text_layers') or [] if (layer.get('text') or '').strip()]
        u0 = t0 + (HANDLE_S if t0 > 0 else 0.0)
        u1 = t1 - (HANDLE_S if t1 < duration - 1e-3 else 0.04)
        row = {'shot_id': s.get('shot_id'), 't0': round(t0, 4), 't1': round(t1, 4),
               'burned_text': text or (layers[0] if layers else None)}
        if row['burned_text'] or s.get('end_card') or s.get('graphic_card'):
            row.update(usable=False, reason='burned-in text or card in the source plan')
        elif u1 - u0 < 0.5:
            row.update(usable=False, reason='shorter than 0.5 s after cut handles')
        else:
            motion, category = analyze_clip_motion(str(path), u0, u1, sample_frames)
            row.update(usable=True, usable_in=round(u0, 4), usable_out=round(u1, 4), motion=float(motion),
                       motion_category=category, brightness=float(analyze_clip_brightness(str(path), u0, u1)))
        shots.append(row)
    return {'schema': SCHEMA, 'label': label or path.stem, 'source': str(path), 'source_sha256': _sha256(path),
            'duration_s': round(duration, 4), 'measured_cuts': cuts, 'handle_s': HANDLE_S, 'shots': shots,
            'provenance': {'cuts': 'openkatana reference_measure.detect_cuts @ b9282bf',
                           'motion_brightness': 'beat-synced-edit clip_tag @ 48c09c9 (UNFLAT-PATCH BSE-D2/D3)'}}


def motion_profile(path, t0: float, t1: float, *, rate: float = 12.0, width: int = 160) -> list[tuple[float, float]]:
    """Adjacent-frame mean absolute luma difference (0-255) sampled at `rate` Hz over [t0, t1).

    Same measure as the patched Beat-Synced Edit motion tag (BSE-D2: adjacent frames, never first-vs-last), but as a
    time series so the editor can find where motion starts and peaks. Raises when frames cannot be read: no defaults.
    """
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise InventoryError(f'cannot open {path}')
    try:
        out, prev, t = [], None, t0
        step = 1.0 / rate
        while t < t1 - 1e-6:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok:
                break
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            h = max(1, round(g.shape[0] * width / g.shape[1]))
            g = cv2.resize(g, (width, h), interpolation=cv2.INTER_AREA).astype(np.float32)
            if prev is not None:
                out.append((round(t, 4), float(np.mean(np.abs(g - prev)))))
            prev, t = g, t + step
    finally:
        cap.release()
    if not out:
        raise InventoryError(f'no frames decoded from {path} in [{t0}, {t1})')
    return out


def cut_on_action_start(profile, lo: float, hi: float, *, window_s: float = 0.4, fps: float = 30.0) -> dict:
    """Choose a source in-point in [lo, hi] (seconds) whose first `window_s` carries the most motion.

    'Cut on action': the incoming shot starts as something moves instead of on a still lead-in. Returns the chosen
    frame-aligned in-point and the measured motion so the decision is auditable.
    """
    if hi < lo:
        raise ValueError('empty in-point range')
    first, last = math.ceil(lo * fps - 1e-8), math.floor(hi * fps + 1e-8)
    if first > last:
        raise ValueError('in-point range is shorter than one frame')
    best = None
    for tick in range(first, last + 1):
        s = tick / fps
        vals = [m for t, m in profile if s <= t < s + window_s]
        score = sum(vals) / len(vals) if vals else -1.0
        if best is None or score > best[0] + 1e-9:
            best = (score, s)
    base = [m for t, m in profile if lo <= t < lo + window_s]
    return {'source_in_s': best[1], 'motion_at_cut': round(best[0], 3),
            'motion_at_planned': round(sum(base) / len(base), 3) if base else None}


def usable_intervals(inv: dict) -> list[dict]:
    return [dict(s, source=inv['source'], source_sha256=inv['source_sha256'], label=inv['label'])
            for s in inv['shots'] if s.get('usable')]
