"""Actual rendered shot boundaries (SEM-019, VIS-017).

A renderer timeline (rendering/timeline.py, schema `video_track[*].{shot_id, timeline_in, duration_ticks}` on a
frame time base `fps`) says exactly where each shot is in the delivered cut. Evaluators that localize evidence
per shot use these tick boundaries; scaling *planned* durations to the media length is only a labelled
approximation (uneven trims would land on the wrong shot).
"""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path
from typing import Any


def _fps(value: Any) -> Fraction | None:
    try:
        f = Fraction(str(value))
    except (ValueError, ZeroDivisionError, TypeError):
        return None
    return f if f > 0 else None


def spans_from_timeline(timeline: dict) -> list[dict] | None:
    """[{shot_id, start_s, end_s, start_frame, end_frame}] in delivered order, or None if not a valid timeline.
    Several clips of one shot are merged into one span (first in .. last out)."""
    fps = _fps(timeline.get("fps"))
    track = timeline.get("video_track")
    if fps is None or not isinstance(track, list) or not track:
        return None
    out: dict[str, dict] = {}
    for clip in track:
        sid, tin, dur = clip.get("shot_id"), clip.get("timeline_in"), clip.get("duration_ticks")
        if not isinstance(sid, str) or not isinstance(tin, int) or not isinstance(dur, int) or tin < 0 or dur <= 0:
            return None
        span = out.setdefault(sid, {"shot_id": sid, "start_frame": tin, "end_frame": tin + dur})
        span["start_frame"], span["end_frame"] = min(span["start_frame"], tin), max(span["end_frame"], tin + dur)
    spans = sorted(out.values(), key=lambda s: s["start_frame"])
    for s in spans:
        s["start_s"] = float(Fraction(s["start_frame"]) / fps)
        s["end_s"] = float(Fraction(s["end_frame"]) / fps)
        s["fps"] = float(fps)
        s["source"] = "rendered_timeline"
    return spans


def rendered_spans(candidate: Any = None, *, timeline: dict | str | Path | None = None) -> list[dict] | None:
    """Spans from an explicit timeline (dict or JSON path) or from the candidate's render report
    (`params.render.reports.timeline`, written by rendering.api). None when no rendered timeline is available."""
    if timeline is None and candidate is not None:
        render = (getattr(candidate, "params", None) or {}).get("render") or {}
        timeline = (render.get("reports") or {}).get("timeline") if isinstance(render, dict) else None
    if timeline is None:
        return None
    if not isinstance(timeline, dict):
        try:
            timeline = json.loads(Path(timeline).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    return spans_from_timeline(timeline)


def approximate_spans(plan: Any, media_duration_s: float) -> list[dict]:
    """Planned durations scaled to the media length: an APPROXIMATION, labelled as such."""
    planned = sum(s.duration_s for s in plan.shots)
    scale = media_duration_s / planned if planned > 0 else 1.0
    out, cursor = [], 0.0
    for shot in plan.shots:
        d = shot.duration_s * scale
        out.append({"shot_id": shot.shot_id, "start_s": cursor, "end_s": cursor + d, "source": "plan_scaled_approximation"})
        cursor += d
    return out
