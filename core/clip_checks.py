"""Temporal clip evidence for evaluate_clip: frozen/duplicated frames, camera vs subject motion, flicker,
usable intervals; plus analyzer-backed identity, deformation and action checks on sampled frames.

Motion is measured from dense optical flow (Farneback) on a decoded ~12 fps, 256-px-wide grey proxy.
A similarity transform fitted to the flow (cv2.estimateAffinePartial2D, RANSAC) is the camera motion; the
residual flow is subject motion. Only near-exact facts are used deterministically (bit-identical frames,
no residual motion at all, camera direction far outside noise). Everything in between is reported with
its measured value and becomes NOT_VERIFIED, not a guessed PASS/FAIL. The bands in `Bands` are provisional,
recorded in every report, and are not validated as universal quality thresholds.
"""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from .schemas import CheckResult, CorrectionSuggestion, RepairTarget, Shot, UsableInterval

PROXY_FPS = 12
PROXY_W = 256


@dataclass(frozen=True)
class Bands:
    """Provisional decision bands (proxy pixels at 256 px width, luma 0..255). Values between a 'none'
    and a 'clear' band are reported as NOT_VERIFIED."""
    identical_mad: float = 0.5           # pair mean-abs-diff below this = repeated frame
    cut_mad: float = 45.0                # pair MAD above this = hard cut / scene change
    residual_none_px: float = 0.3        # median-over-pairs p90 track residual below this = no subject motion
    residual_clear_px: float = 0.6       # ... above this = subject motion present
    camera_none: float = 0.004           # |cumulative log-scale| or |dx|/w below this = no camera move
    camera_clear: float = 0.03           # above this = camera move clearly present
    flicker_luma: float = 6.0            # luma second difference above this counts as a flicker spike
    min_frozen_run_s: float = 0.5        # frozen stretch longer than this splits usable intervals


BANDS = Bands()

CAMERA_WORDS = [
    (r"\b(push(?:es|ing)?[- ]in|dolly[- ]in|zoom(?:s|ing)?[- ]in|push(?:es)?\b|move[s]? in|closer)", "push_in"),
    (r"\b(pull(?:s|ing)?[- ](?:back|out)|dolly[- ]out|zoom(?:s|ing)?[- ]out|pull(?:s)?\b|move[s]? away)", "pull_out"),
    (r"\bpan(?:s|ning)?[- ]left\b", "pan_left"),
    (r"\bpan(?:s|ning)?[- ]right\b", "pan_right"),
    (r"\btilt(?:s|ing)?[- ]up\b", "tilt_up"),
    (r"\btilt(?:s|ing)?[- ]down\b", "tilt_down"),
    (r"\b(static|locked(?:[- ]off)?|hold|still camera|tripod|fixed camera)\b", "static"),
]


def intended_camera(shot: Shot) -> str | None:
    text = f"{shot.camera} {shot.action if shot.motion_requirement == 'camera' else ''}".lower()
    for pat, label in CAMERA_WORDS:
        if re.search(pat, text):
            return label
    return None


# ── decoding and measurement ───────────────────────────────────────────────────────────────────
def decode_proxy(path: Path, width: int, height: int, *, timeout_s: float):
    import numpy as np
    from rendering.tools import media_arg, require_tool
    h = max(2, int(round(PROXY_W * height / width / 2)) * 2)
    cmd = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-i", media_arg(path),
           "-vf", f"fps={PROXY_FPS},scale={PROXY_W}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    res = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"proxy decode failed: {res.stderr.decode(errors='replace')[:300]}")
    n = len(res.stdout) // (PROXY_W * h)
    return np.frombuffer(res.stdout[: n * PROXY_W * h], np.uint8).reshape(n, h, PROXY_W)


def measure_pairs(frames) -> list[dict]:
    import cv2
    import numpy as np
    out = []
    for i in range(len(frames) - 1):
        a, b = frames[i], frames[i + 1]
        mad = float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())
        rec = {"i": i, "mad": mad, "luma": float(a.mean())}
        p0 = cv2.goodFeaturesToTrack(a, maxCorners=400, qualityLevel=0.01, minDistance=5)
        if mad < BANDS.identical_mad:
            rec.update(dx=0.0, dy=0.0, log_scale=0.0, rot=0.0, residual_p90=0.0, features=0)
        elif p0 is None or len(p0) < 8:
            rec.update(dx=None, dy=None, log_scale=None, rot=None, residual_p90=None, features=0)
        else:
            lk = dict(winSize=(15, 15), maxLevel=3)
            p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p0, None, **lk)
            pb, st2, _ = cv2.calcOpticalFlowPyrLK(b, a, p1, None, **lk)
            ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm((pb - p0).reshape(-1, 2), axis=1) < 0.5)
            q0, q1 = p0.reshape(-1, 2)[ok], p1.reshape(-1, 2)[ok]   # forward-backward consistent tracks
            M = cv2.estimateAffinePartial2D(q0, q1, method=cv2.RANSAC, ransacReprojThreshold=0.5)[0] \
                if len(q0) >= 8 else None
            if M is None:
                rec.update(dx=None, dy=None, log_scale=None, rot=None, residual_p90=None, features=int(len(q0)))
            else:
                resid = np.linalg.norm(q1 - (q0 @ M[:, :2].T + M[:, 2]), axis=1)
                rec["features"] = int(len(q0))
                s = math.sqrt(abs(np.linalg.det(M[:, :2])))
                c = np.array([a.shape[1] / 2, a.shape[0] / 2])
                shift = M[:, :2] @ c + M[:, 2] - c          # translation of the frame centre (pan/tilt)
                rec.update(dx=float(shift[0]), dy=float(shift[1]), log_scale=math.log(s) if s > 0 else 0.0,
                           rot=math.atan2(M[1, 0], M[0, 0]), residual_p90=float(np.percentile(resid, 90)))
        out.append(rec)
    if len(frames):
        out.append({"i": len(frames) - 1, "luma": float(frames[-1].mean()), "last": True})
    return out


def summarize(pairs: list[dict], width_px: int = PROXY_W) -> dict:
    import numpy as np
    real = [p for p in pairs if not p.get("last")]
    cuts = [p["i"] for p in real if p["mad"] > BANDS.cut_mad]
    moving = [p for p in real if p["i"] not in cuts and p.get("residual_p90") is not None]
    frozen = [p["i"] for p in real if p["mad"] < BANDS.identical_mad]
    lumas = [p["luma"] for p in pairs]
    spikes = [i for i in range(1, len(lumas) - 1)
              if abs(lumas[i] - (lumas[i - 1] + lumas[i + 1]) / 2) > BANDS.flicker_luma
              and i - 1 not in cuts and i not in cuts]
    # Subject motion is judged over pairs that CHANGE (CORE-009): identical holds are measured by the frozen check
    # and must not dilute the median, or a short real action inside a longer clip reads as "no subject motion".
    res = [p["residual_p90"] for p in moving if p["i"] not in frozen]
    changed = [p for p in real if p["i"] not in cuts and p["i"] not in frozen]
    return {
        # BUG-58: changed pairs vs pairs whose motion was actually measured (missing tracks are not zero motion)
        "changed_pairs": len(changed), "measured_pairs": len(res),
        "pairs": len(real), "frozen_pairs": len(frozen), "frozen_idx": frozen, "cuts": cuts, "flicker_idx": spikes,
        # pairs whose non-camera residual shows clear subject motion: where the action can be (CORE-003)
        "moving_idx": [p["i"] for p in moving if p["residual_p90"] >= BANDS.residual_clear_px],
        "residual_p90_median": float(np.median(res)) if res else 0.0,
        "residual_p90_max": float(max(res)) if res else 0.0,
        "cum_log_scale": float(sum(p["log_scale"] for p in moving)),
        "cum_dx_frac": float(sum(p["dx"] for p in moving)) / width_px,
        "cum_dy_frac": float(sum(p["dy"] for p in moving)) / width_px,
        # per-pair camera components (index, log_scale, dx/w, dy/w) for localizing a camera move (CORE-003)
        "camera_pairs": [(p["i"], p["log_scale"], p["dx"] / width_px, p["dy"] / width_px) for p in moving],
    }


def camera_label(s: dict) -> tuple[str, float]:
    """Dominant measured camera motion and its magnitude (fraction of frame / log-scale)."""
    cands = {"push_in": s["cum_log_scale"], "pull_out": -s["cum_log_scale"],
             # content moving left (dx<0) = camera panning right
             "pan_right": -s["cum_dx_frac"], "pan_left": s["cum_dx_frac"],
             "tilt_down": -s["cum_dy_frac"], "tilt_up": s["cum_dy_frac"]}
    label, mag = max(cands.items(), key=lambda kv: kv[1])
    return (label, mag) if mag > BANDS.camera_none else ("static", mag)


def find_duplicate_sequences(frames, min_len: int = 3) -> list[tuple[int, int, int]]:
    """Non-adjacent repeated runs (a, b, length): frames a.. repeat at b.. (looped/duplicated footage)."""
    import numpy as np
    n = len(frames)
    if n < 2 * min_len:
        return []
    small = frames[:, ::4, ::4].astype(np.int16)
    hits = []
    for a in range(n - min_len):
        for b in range(a + min_len, n - min_len + 1):
            k = 0
            while b + k < n and a + k < b and np.abs(small[a + k] - small[b + k]).mean() < BANDS.identical_mad:
                k += 1
            if k >= min_len and not np.all(np.abs(small[a] - small[a + 1]).mean() < BANDS.identical_mad):
                hits.append((a, b, k))
                break
        if hits:
            break
    return hits


CAMERA_SIGN = {"push_in": (1, 1), "pull_out": (1, -1), "pan_right": (2, -1), "pan_left": (2, 1),
               "tilt_down": (3, -1), "tilt_up": (3, 1)}
CAMERA_PAIR_SHARE = 0.1   # heuristic (uncalibrated): a pair is part of the move if it carries >=10% of the peak step


def source_time(t: float, clock=None) -> float:
    """A proxy-clock boundary on the clip's own frame clock (follow-up 3). `clock` = (source fps, verified media
    duration), either may be None. The time snaps to the nearest source frame boundary (monotone, so an action
    contained in an interval stays contained) and never exceeds the verified duration: a 12 fps proxy of a clip
    whose frame count is not a multiple of the proxy step would otherwise end after the clip."""
    fps, duration = clock if clock else (None, None)
    if fps:
        from fractions import Fraction
        f = Fraction(fps)
        t = float(Fraction(round(Fraction(t) * f)) / f)
    t = round(max(0.0, t), 3)
    if duration is not None and math.isfinite(duration) and duration > 0 and t > duration:
        t = math.floor(float(duration) * 1000) / 1000        # reported to the ms, never past the last frame
    return t


def _span(idx, clock=None) -> tuple[float, float] | None:
    if not idx:
        return None
    dt = 1.0 / PROXY_FPS
    return source_time(min(idx) * dt, clock), source_time((max(idx) + 1) * dt, clock)


def action_range(s: dict) -> tuple[float, float] | None:
    """[start_s, end_s] spanning every frame pair with clear subject motion, i.e. the smallest interval that
    contains the whole observed action (CORE-003). None when no subject motion was localized."""
    return _span(s.get("moving_idx") or [], s.get("clock"))


def camera_range(s: dict, label: str) -> tuple[float, float] | None:
    """[start_s, end_s] spanning every pair that moves the camera in the measured direction `label`.
    None for a static/unknown label or when no per-pair motion was measured."""
    if label not in CAMERA_SIGN:
        return None
    k, sign = CAMERA_SIGN[label]
    steps = [(p[0], sign * p[k]) for p in s.get("camera_pairs") or []]
    peak = max((v for _, v in steps), default=0.0)
    if peak <= 0:
        return None
    return _span([i for i, v in steps if v >= CAMERA_PAIR_SHARE * peak], s.get("clock"))


def localize_action(check: CheckResult, s: dict, rng: tuple[float, float] | None = None) -> CheckResult:
    """A motion PASS (subject action or camera move) must say WHERE it happens (CORE-007): attach
    `observed.action_range_s`, or downgrade to NOT_VERIFIED when it cannot be localized, since a PASS without an
    interval cannot certify a trim. `rng` defaults to the subject-action range."""
    if check.state != "PASS":
        return check
    rng = action_range(s) if rng is None else rng
    if rng is None:
        return check.model_copy(update={"state": "NOT_VERIFIED", "suggestion": CorrectionSuggestion(operation="remeasure"),
                                        "reason": "action judged present but not localized in time; "
                                                  "a trim could drop it"})
    return check.model_copy(update={"observed": {**check.observed, "action_range_s": list(rng)}, "time_s": rng})


def usable_intervals(s: dict, n_frames: int, shot: Shot, action_state: str, subject_motion: bool | None,
                     camera: str, action: tuple[float, float] | None = None) -> list[UsableInterval]:
    """Split [0, n_frames) at hard cuts, flicker spikes and long frozen runs (when motion is required).
    A clip-level action PASS holds for an interval only if the interval contains the whole localized action
    range; otherwise that interval's action is NOT_VERIFIED (CORE-003/007)."""
    dt = 1.0 / PROXY_FPS
    bad = set(s["cuts"]) | set(s["flicker_idx"])
    need_motion = shot.motion_requirement in ("subject", "subject_and_camera", "camera")
    if need_motion:
        run, runs = [], []
        for i in s["frozen_idx"]:
            if run and i != run[-1] + 1:
                runs.append(run)
                run = []
            run.append(i)
        if run:
            runs.append(run)
        for r in runs:
            if len(r) * dt >= BANDS.min_frozen_run_s:
                bad |= set(r)
    out, start = [], 0
    for i in range(n_frames):
        if i in bad or i == n_frames - 1:
            end = i if i in bad else n_frames
            if end - start >= 2:
                # boundaries on the source frame clock, never past the verified media end (follow-up 3)
                a, b = source_time(start * dt, s.get("clock")), source_time(end * dt, s.get("clock"))
                dur = b - a
                state, evidence = action_state, f"residual_p90_median={s['residual_p90_median']:.3f}px, camera={camera}"
                if action_state == "PASS":
                    if action is None or not (a - 1e-6 <= action[0] and action[1] <= b + 1e-6):
                        state = "NOT_VERIFIED"
                        evidence += ", action range outside this interval" if action else ", action not localized"
                    else:
                        evidence += f", action_range_s=[{action[0]}, {action[1]}]"
                out.append(UsableInterval(
                    start_s=a, end_s=b, subject_motion=subject_motion,
                    camera_motion=camera, action_state=state,  # type: ignore[arg-type]
                    action_evidence=evidence,
                    defects=[f"flicker@{round(j * dt, 2)}s" for j in s["flicker_idx"] if start <= j < end],
                    satisfies_shot_duration=dur + 0.1 >= shot.duration_s))
            start = i + 1
    return out


# ── frame sampling for analyzers ───────────────────────────────────────────────────────────────
def sample_frames(path: Path, duration_s: float, workdir: Path, n: int, *, timeout_s: float,
                  times: list[float] | None = None, source_clock=False) -> list[tuple[float, Path]]:
    from rendering.tools import media_arg, require_tool
    workdir.mkdir(parents=True, exist_ok=True)
    out = []
    for t in (times if times is not None else [duration_s * (k + 0.5) / n for k in range(n)]):
        p = workdir / f"{path.stem}_t{t:06.2f}.png"
        p.unlink(missing_ok=True)              # BUG-57: never return a frame left by an earlier extraction
        clock = ["-copyts", "-start_at_zero"] if source_clock else []
        r = subprocess.run([require_tool("ffmpeg"), "-nostdin", "-v", "info" if source_clock else "error",
                        "-y", "-ss", f"{t:.3f}", *clock, "-i", media_arg(path), "-frames:v", "1", "-vf",
                        "showinfo,scale=768:-2" if source_clock else "scale=768:-2", str(p)],
                       capture_output=True, timeout=timeout_s, check=False)
        if r.returncode == 0 and p.exists() and p.stat().st_size > 0:
            if source_clock:
                from fractions import Fraction
                # First emitted frame only; the filter may inspect additional frames before ffmpeg stops.
                pts = re.search(rb"\bn:\s*0\s+pts:\s*(-?\d+)", r.stderr)
                base = re.search(rb"config in time_base:\s*(\d+/\d+)", r.stderr)
                if pts is None or base is None:
                    continue
                observed = float(int(pts[1])*Fraction(base[1].decode("ascii")))
                if not math.isfinite(observed) or observed < 0:
                    continue
            else:
                observed = round(t,3)
            if not source_clock or not out or observed > out[-1][0]:
                out.append((observed,p))
    return out


IDENTITY_MAX_GAP_S = 1.0      # an identity PASS needs a checked frame at least this often (CORE-008; heuristic)
IDENTITY_MAX_SAMPLES = 16     # bound on identity analyzer calls per clip
IDENTITY_SPIKE_FACTOR = 2.0   # a pair whose mean-abs-diff exceeds this x the median is a suspicious change


def identity_times(duration_s: float, pairs: list[dict], cuts=()) -> tuple[list[float], bool]:
    """Adaptive identity sampling (CORE-008): a uniform grid dense enough for IDENTITY_MAX_GAP_S, plus the
    moments of the largest appearance changes (pair MAD spikes, cuts excluded), where a transient drift shows.
    Returns (times, complete) - complete=False when the bound on samples cannot cover the clip."""
    import math as _m
    n = max(1, _m.ceil(duration_s / IDENTITY_MAX_GAP_S))
    complete = n <= IDENTITY_MAX_SAMPLES - 3
    n = min(n, IDENTITY_MAX_SAMPLES - 3)
    grid = [duration_s * (k + 0.5) / n for k in range(n)]
    real = [p for p in pairs if not p.get("last") and p["i"] not in set(cuts)]
    mads = sorted(p["mad"] for p in real)
    med = mads[len(mads) // 2] if mads else 0.0
    spikes = sorted((p for p in real if p["mad"] > max(IDENTITY_SPIKE_FACTOR * med, BANDS.identical_mad)),
                    key=lambda p: -p["mad"])[:3]
    dt = 1.0 / PROXY_FPS
    extra = [min(duration_s - 1e-3, (p["i"] + 1) * dt) for p in spikes]
    times = sorted({round(t, 2) for t in grid + extra})
    return times, complete


def coverage_gap(times: list[float], duration_s: float) -> float:
    """Largest stretch of the clip with no checked frame (from 0, between frames, to the end)."""
    if not times:
        return duration_s
    ts = sorted(times)
    return max([ts[0], duration_s - ts[-1], *[b - a for a, b in zip(ts, ts[1:])]])


# ── checks ─────────────────────────────────────────────────────────────────────────────────────
def _c(check_id, family, state, **kw) -> CheckResult:
    kw.setdefault("mandatory", True)
    return CheckResult(check_id=check_id, family=family, state=state, **kw)


def temporal_checks(path: Path, shot: Shot, plan, *, analyzers, ref_paths: dict, deadline, workdir=None):
    """Returns (checks, usable_intervals, deadline_limited)."""
    from rendering.probe import ffprobe_json, summarize as probe_summary
    from .evaluation import MIN_ANALYZER_S, Question, _ask, _from_judgement
    sid = shot.shot_id
    regen = CorrectionSuggestion(operation="regenerate_motion", target=RepairTarget(shot_ids=[sid], stage="motion"),
                                 must_remain_unchanged=["keyframe", "other shots"])
    left = deadline.remaining() if deadline is not None else None
    budget = 60.0 if left is None else max(1.0, min(60.0, left * 0.5))
    method = f"optical_flow:farneback@{PROXY_FPS}fps/{PROXY_W}px; bands={asdict(BANDS)}"
    try:
        info = probe_summary(ffprobe_json(path, timeout=budget))
        frames = decode_proxy(path, info.width, info.height, timeout_s=budget)
        pairs = measure_pairs(frames)
    except Exception as e:                    # noqa: BLE001
        why = f"temporal analysis failed: {type(e).__name__}: {e}"[:300]
        return [_c(f"temporal:analysis@{sid}", "temporal", "NOT_VERIFIED", shot_ids=[sid], reason=why,
                   suggestion=CorrectionSuggestion(operation="remeasure"))], [], False
    if len(frames) < 3:
        return [_c(f"temporal:analysis@{sid}", "temporal", "NOT_VERIFIED", shot_ids=[sid],
                   reason=f"only {len(frames)} frames decoded", suggestion=CorrectionSuggestion(operation="remeasure"))
                ], [], False
    s = summarize(pairs)
    s["clock"] = (info.fps, float(info.duration) if info.duration is not None else None)
    dt = 1.0 / PROXY_FPS
    dur = len(frames) * dt
    evidence = [f"pairs={s['pairs']} frozen={s['frozen_pairs']} cuts={len(s['cuts'])} "
                f"flicker_spikes={len(s['flicker_idx'])}",
                f"residual_p90 median={s['residual_p90_median']:.3f}px max={s['residual_p90_max']:.3f}px",
                f"camera: log_scale={s['cum_log_scale']:+.4f} dx={s['cum_dx_frac']:+.4f} dy={s['cum_dy_frac']:+.4f}"]
    checks: list[CheckResult] = []
    need_subject = shot.motion_requirement in ("subject", "subject_and_camera")
    need_camera = shot.motion_requirement in ("camera", "subject_and_camera")
    still_ok = shot.motion_requirement in ("none", "graphic")

    # frozen / duplicated frames
    all_frozen = s["frozen_pairs"] == s["pairs"]
    dups = find_duplicate_sequences(frames)
    frozen_state = "PASS"
    defects = []
    if all_frozen and not still_ok:
        frozen_state, defects = "FAIL", ["every frame identical: animation failed"]
    elif dups and not still_ok:
        a, b, k = dups[0]
        frozen_state, defects = "FAIL", [f"frames {a * dt:.2f}s.. repeat at {b * dt:.2f}s for {k} frames (loop)"]
    checks.append(_c(f"temporal:frozen@{sid}", "temporal", "NOT_APPLICABLE" if still_ok else frozen_state,
                     shot_ids=[sid], method=method, evidence=evidence[:1], defects=defects,
                     observed={"frozen_pairs": s["frozen_pairs"], "pairs": s["pairs"], "duplicate_runs": dups[:3]},
                     reason="intentional stillness declared" if still_ok else "",
                     suggestion=regen if frozen_state == "FAIL" and not still_ok else None))
    checks.append(_c(f"temporal:cuts@{sid}", "temporal", "FAIL" if s["cuts"] else "PASS", shot_ids=[sid],
                     mandatory=False, method=method, observed={"cuts_s": [round(i * dt, 2) for i in s["cuts"]]},
                     defects=["hard cut inside a single generated shot"] if s["cuts"] else []))
    checks.append(_c(f"temporal:flicker@{sid}", "temporal", "FAIL" if s["flicker_idx"] else "PASS", shot_ids=[sid],
                     mandatory=False, method=method, observed={"spikes_s": [round(i * dt, 2) for i in s["flicker_idx"]]},
                     evidence=[f"provisional band: luma 2nd difference > {BANDS.flicker_luma}"],
                     defects=["luma flicker"] if s["flicker_idx"] else []))

    # subject motion (camera movement alone never satisfies a required subject action)
    res_med, res_max = s["residual_p90_median"], s["residual_p90_max"]
    subject_motion = True if res_med >= BANDS.residual_clear_px else (False if res_med < BANDS.residual_none_px else None)
    # BUG-58: when most changed pairs had no reliable tracks, "no motion" / "static camera" is not established
    unmeasured = s.get("changed_pairs", 0) > 0 and s.get("measured_pairs", 0) * 2 < s.get("changed_pairs", 0)
    if unmeasured and subject_motion is False:
        subject_motion = None
    action_state = "NOT_APPLICABLE"
    if need_subject:
        if subject_motion is False or all_frozen:
            checks.append(_c(f"action:{sid}", "action", "FAIL", shot_ids=[sid], method=method, evidence=evidence,
                             expected={"action": shot.action}, observed={"residual_p90_max_px": res_max},
                             defects=["no subject motion (camera movement alone does not perform the action)"],
                             confidence=0.9, suggestion=regen))
            action_state = "FAIL"
        else:
            action_state = "NOT_VERIFIED"      # motion present; what it is needs perception (below)
    elif not still_ok and shot.motion_requirement == "camera":
        action_state = "NOT_APPLICABLE"

    # camera movement vs intent
    cam_label, cam_mag = camera_label(s)
    want = intended_camera(shot)
    if need_camera or (want == "static" and not still_ok):
        if want is None:
            state, why = "NOT_VERIFIED", "camera intent not parseable from shot.camera"
        elif want == "static":
            state = "PASS" if cam_mag < BANDS.camera_none else ("FAIL" if cam_mag > BANDS.camera_clear else "NOT_VERIFIED")
            why = "" if state != "NOT_VERIFIED" else f"camera drift {cam_mag:.4f} between bands"
            if unmeasured and state == "PASS":
                state, why = "NOT_VERIFIED", "too few reliable feature tracks on changed frames to confirm a static camera"
        elif cam_label == want and cam_mag > BANDS.camera_clear:
            state, why = "PASS", ""
        elif cam_mag < BANDS.camera_none and unmeasured:
            # A4: missing tracks are not zero motion; a camera move is not confirmed absent
            state, why = "NOT_VERIFIED", "too few reliable feature tracks on changed frames to confirm the camera did not move"
        elif cam_mag < BANDS.camera_none or (cam_label != want and cam_mag > BANDS.camera_clear):
            state, why = "FAIL", ""
        else:
            state, why = "NOT_VERIFIED", f"measured {cam_label} {cam_mag:.4f} between bands"
        checks.append(_c(f"camera:{sid}", "camera", state, shot_ids=[sid], method=method, evidence=evidence[2:],
                         expected={"camera": want, "text": shot.camera}, observed={"camera": cam_label,
                                                                                   "magnitude": round(cam_mag, 4)},
                         defects=[f"expected {want}, measured {cam_label}"] if state == "FAIL" else [], reason=why,
                         suggestion=regen if state == "FAIL" else
                         (CorrectionSuggestion(operation="remeasure") if state == "NOT_VERIFIED" else None)))
        if need_camera and want != "static":
            checks[-1] = localize_action(checks[-1], s, camera_range(s, cam_label))

    # Perception on one bounded sample set, including required events.
    from .temporal_events import event_questions, stage_checks
    staged = event_questions(plan, shot) if not still_ok else []
    limited = False
    wd = Path(workdir or path.parent) / f"eval_{sid}"
    frames_s: list = []
    want_frames = analyzers.inspect_frames is not None or (analyzers.identity is not None and ref_paths)
    left = deadline.remaining() if deadline is not None else None
    if want_frames and (left is None or left >= MIN_ANALYZER_S):
        try:
            frames_s = sample_frames(path, dur, wd, 6, timeout_s=min(20.0, budget), **({"source_clock":True} if staged else {}))
        except Exception:                      # noqa: BLE001
            frames_s = []
    elif want_frames:
        limited = True
    qs = []
    if shot.modality == 'generated_video':
        qs.append(Question(f"temporal:single_take@{sid}", "temporal",
            "These chronological source frames must depict a single continuous take in its opening setting. "
            "FAIL an internal cut, dissolve into another composition, scene replacement, or animated collage. "
            "A fast camera movement, lighting change or a continuously unfolding action alone is not a cut. "
            "If the sampled evidence cannot distinguish these, return NOT_VERIFIED.", sid))
    if need_subject and action_state == "NOT_VERIFIED":
        qs.append(Question(f"action:{sid}", "action",
                           f"Across these frames the subject itself performs: {shot.action or shot.description} "
                           f"(camera movement alone does not count)", sid))
    if need_subject and (getattr(shot, "end_state", "") or "").strip():
        # BUG-54: the required end state is asked independently of the action (same frame-inspection request)
        qs.append(Question(f"end_state:{sid}", "action",
                           f"In the last frames the required end state is clearly reached: {shot.end_state}", sid))
    if not still_ok:
        qs.append(Question(f"deformation:{sid}", "deformation",
                           "No critical deformation across frames: no melting/morphing product, extra or missing "
                           "limbs/fingers, warping faces, objects merging", sid))
    qs += staged                              # same bounded inspect_frames request; no new call or upload
    if qs:
        if frames_s or analyzers.inspect_frames is None:
            got, lim = _ask(analyzers.inspect_frames, frames_s, qs, deadline, suggestion_for=lambda q: regen,
                            label="frame inspection")
        else:
            got, lim = [_from_judgement(q, None, missing_reason="frames could not be sampled") for q in qs], False
        got = [localize_action(c, s, c.time_s) if c.check_id == f"action:{sid}" else c for c in got]
        if staged:
            ev_ids = {q.question_id for q in staged}
            got = [c for c in got if c.check_id not in ev_ids] + stage_checks(
                plan, shot, [c for c in got if c.check_id in ev_ids], duration=float(info.duration or dur))
        checks += got
        limited |= lim
        for c in got:
            if c.check_id == f"action:{sid}":
                action_state = c.state
    if shot.identity_ids or ref_paths:
        cid = f"identity@{sid}"
        if not ref_paths:
            checks.append(_c(cid, "identity", "NOT_VERIFIED", shot_ids=[sid], requirement_ids=list(shot.identity_ids),
                             reason="identity required but no approved local reference",
                             suggestion=CorrectionSuggestion(operation="provide_reference")))
        id_frames: list = []
        id_times, complete = identity_times(dur, pairs, s["cuts"])
        if ref_paths and analyzers.identity is not None and frames_s:
            try:
                id_frames = sample_frames(path, dur, wd, 0, timeout_s=min(20.0, budget), times=id_times)
            except Exception:                  # noqa: BLE001
                id_frames = []
        if not ref_paths:
            pass
        elif analyzers.identity is None or not id_frames:
            checks.append(_c(cid, "identity", "NOT_VERIFIED", shot_ids=[sid], requirement_ids=list(ref_paths),
                             reason="no identity analyzer" if analyzers.identity is None else "frames not sampled",
                             suggestion=CorrectionSuggestion(operation="remeasure")))
        else:
            js = []
            for t, fp in id_frames:
                try:
                    js.append((t, analyzers.identity(fp, ref_paths, deadline=deadline, time_s=t)))
                except Exception as e:         # noqa: BLE001
                    js.append((t, None))
            fails = [(t, j) for t, j in js if j is not None and j.state == "FAIL"]
            passes = [j for _, j in js if j is not None and j.state == "PASS"]
            if fails:
                t, j = fails[0]
                checks.append(_c(cid, "identity", "FAIL", shot_ids=[sid], requirement_ids=list(ref_paths),
                                 time_s=(t, t), defects=list(j.defects) or ["identity drift"], confidence=j.confidence,
                                 evidence=list(j.evidence), method=j.method or "identity", region=j.region,
                                 suggestion=CorrectionSuggestion(
                                     operation="regenerate_motion", target=RepairTarget(shot_ids=[sid], stage="motion",
                                                                                        instructions="keep the referenced identity"),
                                     must_remain_unchanged=["other shots"])))
            elif js and len(passes) == len(js) and complete and coverage_gap([t for t, _ in js], dur) <=                     IDENTITY_MAX_GAP_S + 1e-6:
                checks.append(_c(cid, "identity", "PASS", shot_ids=[sid], requirement_ids=list(ref_paths),
                                 time_s=(js[0][0], js[-1][0]), method=passes[0].method or "identity",
                                 confidence=min((j.confidence for j in passes if j.confidence is not None), default=None),
                                 observed={"sample_times_s": [t for t, _ in js],
                                           "max_gap_s": round(coverage_gap([t for t, _ in js], dur), 3)},
                                 evidence=[f"{len(passes)} sampled frames match (adaptive: grid <= "
                                           f"{IDENTITY_MAX_GAP_S}s plus appearance-change spikes)"]))
            elif js and len(passes) == len(js):
                gap = coverage_gap([t for t, _ in js], dur)
                checks.append(_c(cid, "identity", "NOT_VERIFIED", shot_ids=[sid], requirement_ids=list(ref_paths),
                                 observed={"sample_times_s": [t for t, _ in js], "max_gap_s": round(gap, 3)},
                                 reason=f"identity matched on every checked frame but {gap:.2f}s of the clip had "
                                        f"no checked frame (bound {IDENTITY_MAX_GAP_S}s): a transient drift could "
                                        "be missed",
                                 suggestion=CorrectionSuggestion(operation="remeasure")))
            else:
                checks.append(_c(cid, "identity", "NOT_VERIFIED", shot_ids=[sid], requirement_ids=list(ref_paths),
                                 reason="identity analyzer undecided on some sampled frames",
                                 suggestion=CorrectionSuggestion(operation="remeasure")))
    # An interval's action_state is the state of the shot's REQUIRED motion (subject action, camera move or
    # both), and its range the union of their localized ranges (Agent B's select_interval contract, CORE-003/007).
    motion_state = action_state
    motion_range = next((c.observed.get("action_range_s") for c in checks
                         if c.check_id == f"action:{sid}" and c.state == "PASS"), None)
    if need_camera:
        req = [c for c in checks if c.check_id in ({f"camera:{sid}"} | ({f"action:{sid}"} if need_subject else set()))]
        states = [c.state for c in req]
        if len(req) < (2 if need_subject else 1) or "NOT_VERIFIED" in states and "FAIL" not in states:
            motion_state = "FAIL" if "FAIL" in states else "NOT_VERIFIED"
        else:
            motion_state = "FAIL" if "FAIL" in states else "PASS"
        # A locked camera is still a mandatory observation, but it has no
        # movement interval to localize alongside the subject action.
        rngs = [c.observed.get("action_range_s") for c in req
                if not (c.check_id == f"camera:{sid}" and want == "static" and need_subject)]
        motion_range = ((min(r[0] for r in rngs), max(r[1] for r in rngs))
                        if motion_state == "PASS" and all(rngs) else None)
    # Residual optical flow is global. It can reject a motionless clip but cannot
    # prove that the intended subject moved instead of the background.
    localized_subject = True if need_subject and action_state == "PASS" else (
        False if need_subject and subject_motion is False else None)
    intervals = usable_intervals(s, len(frames), shot, motion_state, localized_subject, cam_label, motion_range)
    return checks, intervals, limited
