"""Visual progression measured on decoded frames: the longest stretch of output with no meaningful change.

Rule: by default no interval may exceed MAX_STATIC_S (1.5 s) without verified progression. A deliberate
cinematic hold may exceed it only when the plan states a ``hold_reason``.

Method. Frames are decoded at the clip-check proxy (12 fps, 256 px grey, clip_checks.decode_proxy). Each frame t
is compared with the frame LAG_S (0.5 s) earlier:

* **Alignment.** A similarity transform is fitted from forward-backward-consistent LK tracks, with RANSAC, as in
  clip_checks.measure_pairs. Camera motion is therefore separated from content change.
* **Gain compensation.** The aligned earlier frame is matched in mean and spread to the later one, so global
  flicker and exposure drift are not counted as change.
* **Changed area.** The fraction of overlapping pixels whose aligned difference exceeds CHANGE_LUMA, after a 3x3
  morphological opening that removes compression noise and isolated pixels. This measures subject action, object
  state change, animation and new visual information inside the frame.
* **Camera progression.** The camera's net similarity change across the lag: scale, or translation of the frame
  centre. A move counts only when it is sustained. Over a REPETITION_WINDOW_S window centred on the frame, the net path must be at
  least NET_RATIO of the total path. Oscillating zoom and random shake fail this test and are not counted.
* **Cuts.** A cut at a planned timeline boundary is motivated and counts as progression. A cut anywhere else
  inside a shot is not counted, and its window is marked uncertain.

Per-frame labels, compared with the frame LAG_S earlier:
* **progress:** changed area of at least CHANGE_CLEAR, a sustained camera move, or a motivated cut.
* **none:** changed area below CHANGE_NONE and no sustained camera move. Oscillating camera motion also gives
  none.
* **uncertain:** everything between those bands, plus failed alignment with real pixel change, and unplanned cuts.

A progress frame t covers the part of [t - LAG_S, t] after the last bit-identical frame pair. Justified holds cover their own interval. What remains uncovered is
reported in three ways:
* the longest uncovered interval
* confirmed dead zones: uncovered runs longer than the limit with every frame labelled none
* uncertain intervals: uncovered runs longer than the limit that contain an uncertain frame. These are reported
  separately and never as confirmed.

Overall state:
* FAIL: there is a confirmed dead zone.
* PASS: the longest uncovered interval is within the limit.
* NOT_VERIFIED: otherwise.

The bands are provisional, like clip_checks.Bands. Every report records them, and they are not calibrated on
real advertisements. Audio is never decoded, so music alone can never count as progression.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

from .clip_checks import BANDS, PROXY_FPS, PROXY_W, decode_proxy

MAX_STATIC_S = 1.5


@dataclass(frozen=True)
class ProgressionBands:
    lag_s: float = 0.5
    change_luma: float = 24.0          # aligned, gain-compensated grey difference that counts as changed
    change_clear: float = 0.006        # changed-area fraction above this = meaningful change
    change_none: float = 0.0015        # ... below this = no change
    camera_progress: float = 0.02      # net |log scale| or centre shift / width over the lag
    repetition_window_s: float = 1.5
    net_ratio: float = 0.5             # net / total camera path over the window; below = oscillation
    boundary_tolerance_s: float = 0.15 # a cut this close to a planned boundary is motivated
    boundary_min_mad: float = 10.0     # change spike at a planned boundary: MAD at least this ...
    boundary_spike_ratio: float = 4.0  # ... and this many times the clip's median adjacent MAD


PB = ProgressionBands()


def _track_similarity(a, b):
    import cv2
    import numpy as np
    p0 = cv2.goodFeaturesToTrack(a, maxCorners=400, qualityLevel=0.01, minDistance=5)
    if p0 is None or len(p0) < 8:
        return None
    lk = dict(winSize=(21, 21), maxLevel=4)
    p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p0, None, **lk)
    pb, st2, _ = cv2.calcOpticalFlowPyrLK(b, a, p1, None, **lk)
    ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm((pb - p0).reshape(-1, 2), axis=1) < 0.7)
    q0, q1 = p0.reshape(-1, 2)[ok], p1.reshape(-1, 2)[ok]
    if len(q0) < 8:
        return None
    return cv2.estimateAffinePartial2D(q0, q1, method=cv2.RANSAC, ransacReprojThreshold=1.0)[0]


def _camera(M, w, h) -> tuple[float, float, float]:
    """(log_scale, dx/w, dy/w) of a similarity transform, translation measured at the frame centre."""
    import numpy as np
    s = math.sqrt(abs(np.linalg.det(M[:, :2])))
    c = np.array([w / 2, h / 2])
    shift = M[:, :2] @ c + M[:, 2] - c
    return (math.log(s) if s > 0 else 0.0), float(shift[0]) / w, float(shift[1]) / w


def _changed_fraction(a, b, M):
    import cv2
    import numpy as np
    h, w = b.shape
    if M is None:
        warped, valid = a.astype(np.float32), np.ones_like(b, np.uint8)
    else:
        warped = cv2.warpAffine(a.astype(np.float32), M, (w, h), flags=cv2.INTER_LINEAR)
        valid = cv2.warpAffine(np.ones_like(a, np.uint8), M, (w, h), flags=cv2.INTER_NEAREST)
        valid = cv2.erode(valid, np.ones((5, 5), np.uint8))
    m = valid.astype(bool)
    if m.sum() < 0.2 * m.size:
        return None
    bf = b.astype(np.float32)
    sa, sb = warped[m].std(), bf[m].std()
    gain = (sb / sa) if sa > 1e-3 else 1.0
    comp = (warped - warped[m].mean()) * gain + bf[m].mean()           # flicker / exposure drift removed
    diff = ((np.abs(comp - bf) > PB.change_luma) & m).astype(np.uint8)
    diff = cv2.morphologyEx(diff, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return float(diff.sum()) / float(m.sum())


def adjacent_cuts(frames) -> list[int]:
    """Indices i where frames i -> i+1 is a hard cut (pair MAD above the clip-check cut band)."""
    import numpy as np
    return [i for i in range(len(frames) - 1)
            if float(np.abs(frames[i].astype(np.int16) - frames[i + 1].astype(np.int16)).mean()) > BANDS.cut_mad]


def label_frames(frames, *, boundaries_s=(), fps: float = PROXY_FPS) -> list[dict]:
    """Per-frame record {t, label, changed, camera, cut, aligned} comparing each frame with the one LAG earlier."""
    import numpy as np
    n = len(frames)
    lag = max(1, round(PB.lag_s * fps))
    win = max(lag, round(PB.repetition_window_s * fps))
    h, w = frames.shape[1:] if n else (0, 0)
    mad = [float(np.abs(frames[k].astype(np.int16) - frames[k + 1].astype(np.int16)).mean()) for k in range(n - 1)]
    cuts = [k for k, v in enumerate(mad) if v > BANDS.cut_mad]
    # A planned timeline boundary is a motivated cut when the decoded frames show a clear change spike there
    # (real scene changes can stay under the conservative hard-cut band). Unplanned cuts use the hard band only.
    typical = float(np.median(mad)) if mad else 0.0
    spike = max(PB.boundary_min_mad, PB.boundary_spike_ratio * typical)
    for b in boundaries_s:
        near = [k for k in range(n - 1) if abs((k + 1) / fps - b) <= PB.boundary_tolerance_s]
        best = max(near, key=lambda k: mad[k], default=None)
        if best is not None and mad[best] >= spike and best not in cuts:
            cuts.append(best)
    cuts.sort()
    motivated = {i for i in cuts if any(abs((i + 1) / fps - b) <= PB.boundary_tolerance_s for b in boundaries_s)}
    # adjacent camera steps (for repetition): None across cuts or failed tracking
    step = [None] * n
    for i in range(1, n):
        if i - 1 in cuts:
            continue
        M = _track_similarity(frames[i - 1], frames[i])
        step[i] = _camera(M, w, h) if M is not None else None
    out = []
    for i in range(n):
        rec = {"t": round(i / fps, 4), "label": "uncertain", "changed": None, "camera": None, "cut": None,
               "aligned": None, "oscillating": None, "moved": i > 0 and mad[i - 1] >= BANDS.identical_mad}
        if i < lag:
            out.append(rec)
            continue
        in_window = [c for c in cuts if i - lag <= c < i]
        if in_window:
            rec["cut"] = "motivated" if all(c in motivated for c in in_window) else "unplanned"
            rec["label"] = "progress" if rec["cut"] == "motivated" else "uncertain"
            out.append(rec)
            continue
        a, b = frames[i - lag], frames[i]
        M = _track_similarity(a, b)
        rec["aligned"] = M is not None
        changed = _changed_fraction(a, b, M)
        rec["changed"] = None if changed is None else round(changed, 5)
        cam_net = 0.0
        if M is not None:
            ls, dx, dy = _camera(M, w, h)
            cam_net = max(abs(ls), math.hypot(dx, dy))
            rec["camera"] = [round(ls, 5), round(dx, 5), round(dy, 5)]
        # centred window (the whole video is available offline): the first swing of a repetitive zoom is known
        steps = [s for s in step[max(1, i - win // 2): min(n, i + win // 2 + 1)] if s is not None]
        path = sum(max(abs(s[0]), math.hypot(s[1], s[2])) for s in steps)
        net_vec = (sum(s[0] for s in steps), sum(s[1] for s in steps), sum(s[2] for s in steps))
        net = max(abs(net_vec[0]), math.hypot(net_vec[1], net_vec[2]))
        oscillating = path > BANDS.camera_clear and net < PB.net_ratio * path
        rec["oscillating"] = oscillating
        camera_progress = M is not None and not oscillating and cam_net >= PB.camera_progress
        if changed is None:
            rec["label"] = "uncertain"
        elif changed >= PB.change_clear and (M is not None or cam_net == 0.0):
            rec["label"] = "progress"
        elif camera_progress:
            rec["label"] = "progress"
        elif changed < PB.change_none and (oscillating or cam_net < PB.camera_progress / 2):
            rec["label"] = "none"
        else:
            rec["label"] = "uncertain"
        if M is None and rec["label"] == "progress":
            # without alignment a camera move could masquerade as content change: only a static-looking pair counts
            rec["label"] = "uncertain"
        out.append(rec)
    lag_label = next((r["label"] for r in out[lag:lag + 1]), "uncertain")
    for r in out[:lag]:                       # the first frames have no earlier frame; they share the first window
        r["label"] = "none" if lag_label == "none" else "uncertain" if lag_label == "uncertain" else "covered"
    return out


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    runs, start = [], None
    for k, f in enumerate(flags + [False]):
        if f and start is None:
            start = k
        elif not f and start is not None:
            runs.append((start, k))
            start = None
    return runs


def analyse(labels: list[dict], *, holds: list[dict] = (), fps: float = PROXY_FPS,
            max_static_s: float = MAX_STATIC_S) -> dict:
    """Coverage, dead zones and state from per-frame labels. `holds`: [{start_s, end_s, reason, ...}]."""
    n = len(labels)
    lag = max(1, round(PB.lag_s * fps))
    covered = [False] * n
    for i, r in enumerate(labels):
        if r["label"] == "progress":
            # the change happened after the last identical frame in the window, not across the whole lag
            start = next((k for k in range(max(1, i - lag + 1), i + 1) if labels[k].get("moved", True)), i)
            for k in range(start - 1 if start > 0 else 0, i + 1):
                covered[k] = True
        elif r["label"] == "covered":
            covered[i] = True
    held = [False] * n
    for h in holds:
        for k in range(n):
            if h["start_s"] - 1e-9 <= k / fps < h["end_s"] - 1e-9:
                held[k] = True
    gaps = _runs([not c and not h for c, h in zip(covered, held)])
    dur = lambda a, b: round((b - a) / fps, 3)                      # noqa: E731
    span = lambda a, b: [round(a / fps, 3), round(b / fps, 3)]       # noqa: E731
    longest = max((dur(a, b) for a, b in gaps), default=0.0)
    longest_at = next((span(a, b) for a, b in gaps if dur(a, b) == longest), None)
    confirmed, uncertain = [], []
    tol = 1.0 / fps + 1e-9
    for a, b in gaps:
        if dur(a, b) <= max_static_s + tol:
            continue
        none_runs = _runs([labels[k]["label"] == "none" for k in range(a, b)])
        dead = [(a + x, a + y) for x, y in none_runs if dur(x, y) > max_static_s + tol]
        confirmed += [{"interval_s": span(x, y), "duration_s": dur(x, y)} for x, y in dead]
        if any(labels[k]["label"] == "uncertain" for k in range(a, b)) or not dead:
            uncertain.append({"interval_s": span(a, b), "duration_s": dur(a, b),
                              "uncertain_frames": sum(labels[k]["label"] == "uncertain" for k in range(a, b)),
                              "reasons": sorted({_why(labels[k]) for k in range(a, b) if labels[k]["label"] == "uncertain"})})
    state = "FAIL" if confirmed else "PASS" if longest <= max_static_s + tol else "NOT_VERIFIED"
    counts = {k: sum(r["label"] == k for r in labels) for k in ("progress", "none", "uncertain", "covered")}
    return {"state": state, "max_static_s": max_static_s, "duration_s": round(n / fps, 3),
            "longest_without_verified_progression_s": longest, "longest_interval_s": longest_at,
            "confirmed_dead_zones": confirmed, "uncertain_intervals": uncertain,
            "justified_holds": [dict(h) for h in holds], "frame_label_counts": counts,
            "progress_intervals_s": [span(a, b) for a, b in _runs(covered)]}


def _why(r: dict) -> str:
    if r.get("cut") == "unplanned":
        return "unplanned cut inside a shot"
    if r.get("aligned") is False:
        return "camera alignment failed"
    if r.get("changed") is None:
        return "no comparison frame"
    return "change between bands"


def measure_video(path: Path, *, boundaries_s=(), holds=(), max_static_s: float = MAX_STATIC_S,
                  timeout_s: float = 300.0) -> dict:
    """Decode the actual video and measure progression. boundaries_s/holds are in this video's time."""
    from rendering.probe import ffprobe_json, summarize as probe_summary
    info = probe_summary(ffprobe_json(path, timeout=timeout_s))
    frames = decode_proxy(Path(path), info.width, info.height, timeout_s=timeout_s)
    labels = label_frames(frames, boundaries_s=boundaries_s)
    report = analyse(labels, holds=list(holds), max_static_s=max_static_s)
    report.update(method=f"lagged aligned change @{PROXY_FPS}fps/{PROXY_W}px (decoded frames)",
                  bands={**asdict(PB), "cut_mad": BANDS.cut_mad, "camera_clear": BANDS.camera_clear},
                  frames=len(frames), boundaries_s=[round(b, 4) for b in boundaries_s], labels=labels)
    return report


# ── plan / timeline mapping (original plan vs effective retimed output) ─────────────────────────────

def _fps(timeline: dict) -> Fraction:
    value = timeline.get("fps") or (timeline.get("time_base") or {}).get("ticks_per_second")
    return Fraction(str(value))


def clip_windows(timeline: dict) -> list[dict]:
    """Per video clip: output [in, out) seconds and the source seconds it shows, from the rendered timeline."""
    fps = _fps(timeline)
    out = []
    for c in timeline.get("video_track") or ():
        speed = Fraction(str(c.get("speed", 1)))
        t_in = Fraction(c["timeline_in"]) / fps
        used = Fraction(c["source_used_ticks"]) / fps
        out.append({"shot_id": c["shot_id"], "kind": c.get("kind"), "out_in_s": float(t_in),
                    "out_end_s": float(t_in + Fraction(c["duration_ticks"]) / fps),
                    "source_in_s": float(Fraction(c["source_in_ticks"]) / fps), "source_used_s": float(used),
                    "speed": float(speed), "freeze_tail_s": float(Fraction(c.get("freeze_tail_ticks", 0)) / fps),
                    "transition_in": c.get("transition_in")})
    return out


def to_output(window: dict, t0: float, t1: float) -> dict:
    """Map a source-clip interval to output seconds; reports trimming instead of inventing a time."""
    s_in, used, speed = window["source_in_s"], window["source_used_s"], window["speed"] or 1.0
    a, b = max(t0, s_in), min(t1, s_in + used)
    if b <= a:
        return {"output_interval_s": None, "trimmed": "all", "source_interval_s": [t0, t1]}
    trimmed = "none" if (a, b) == (t0, t1) else "partial"
    o0 = window["out_in_s"] + (a - s_in) / speed
    o1 = window["out_in_s"] + (b - s_in) / speed
    return {"output_interval_s": [round(o0, 3), round(o1, 3)], "trimmed": trimmed, "source_interval_s": [t0, t1]}


def boundaries(timeline: dict) -> list[float]:
    return sorted({w["out_in_s"] for w in clip_windows(timeline) if w["out_in_s"] > 0})


def planned_holds(plan_shots: list[dict], timeline: dict) -> list[dict]:
    """Justified hold stages mapped from the plan (shot time) onto the output through the actual timeline."""
    windows = {w["shot_id"]: w for w in clip_windows(timeline)}
    holds = []
    for spec in plan_shots:
        w = windows.get(spec.get("shot_id"))
        for st in spec.get("action_stages") or ():
            if st.get("hold_reason") and w:
                m = to_output(w, st["start_s"], st["end_s"])
                if m["output_interval_s"]:
                    holds.append({"shot_id": spec["shot_id"], "stage_id": st["stage_id"], "reason": st["hold_reason"],
                                  "start_s": m["output_interval_s"][0], "end_s": m["output_interval_s"][1]})
    return holds


def event_map(plan_shots: list[dict], timeline: dict, clip_checks: dict[str, list[dict]]) -> list[dict]:
    """Every planned stage: planned shot interval, original-plan output interval, observed clip interval and the
    effective output interval after editing (trim/transition/freeze), with the event/order/dependency states."""
    windows = {w["shot_id"]: w for w in clip_windows(timeline)}
    cursor, original = 0.0, {}
    for spec in plan_shots:
        original[spec["shot_id"]] = cursor
        cursor += float(spec.get("duration_s") or 0)
    rows = []
    for spec in plan_shots:
        sid, w = spec["shot_id"], windows.get(spec["shot_id"])
        checks = {c["check_id"]: c for c in clip_checks.get(sid, [])}
        for st in spec.get("action_stages") or ():
            ev = checks.get(f"event:{sid}:{st['stage_id']}") or {}
            seen = (ev.get("observed") or {}).get("observed_interval_s")
            row = {"shot_id": sid, "stage_id": st["stage_id"], "event": st["event"],
                   "planned_shot_interval_s": [st["start_s"], st["end_s"]],
                   "original_plan_output_interval_s": [round(original[sid] + st["start_s"], 3),
                                                       round(original[sid] + st["end_s"], 3)],
                   "event_state": ev.get("state", "NOT_VERIFIED"), "evidence": ev.get("evidence") or [],
                   "reason": ev.get("reason") or ("no event check recorded" if not ev else ""),
                   "observed_clip_interval_s": seen, "hold_reason": st.get("hold_reason") or ""}
            if w is None:
                row.update(effective_output_interval_s=None, trimmed="shot not in timeline")
            elif seen:
                m = to_output(w, seen[0], seen[1])
                row.update(effective_output_interval_s=m["output_interval_s"], trimmed=m["trimmed"])
            else:
                m = to_output(w, st["start_s"], st["end_s"])
                row.update(effective_output_interval_s=None, planned_output_after_edit_s=m["output_interval_s"],
                           trimmed=m["trimmed"])
            rows.append(row)
    return rows
