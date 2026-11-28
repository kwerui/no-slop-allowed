"""Computational Cinematography & Virtual Camera Planner (Research Doc 6).

Implements the ``analysis -> planning -> rendering`` separation:
- Visual hierarchy importance field H_t = alpha*S_t + beta*F_t + gamma*O_t + delta*M_t + eta*C_t
- Mathematical composition metrics: Rule-of-Thirds, Golden Ratio, Symmetry, Hough Leading Lines, Sharpness
- O(WH + K) integral-image candidate crop search with semantic cut penalties
- Offline banded least-squares trajectory smoother (velocity + acceleration + jerk penalties)
- Joint 2D similarity camera stabilization & aspect-ratio reframing without black borders
- Temporal linear-light exposure & damped von-Kries white-balance grade planning
"""

from __future__ import annotations

import math
from typing import Sequence

import cv2
import numpy as np
import scipy.linalg

from .schemas import (
    CinematographyIntent,
    ColorGradeKeyframe,
    CompositionMetrics,
    CorrectionOpName,
    ExposureLightingMetrics,
    GeometryPhysicsMetrics,
    MediaInfo,
    ShotBoundary,
    ShotPlan,
    StabilityMotionMetrics,
    SubjectRegion,
    VirtualCameraKeyframe,
    VisionOptions,
)


def parse_aspect_ratio(aspect_str: str | None, fallback: float) -> float:
    if not aspect_str:
        return fallback
    s = aspect_str.strip()
    if ":" in s:
        w_s, h_s = s.split(":", 1)
        w_v, h_v = float(w_s), float(h_s)
        return w_v / h_v if h_v > 0 else fallback
    if "/" in s:
        w_s, h_s = s.split("/", 1)
        w_v, h_v = float(w_s), float(h_s)
        return w_v / h_v if h_v > 0 else fallback
    val = float(s)
    return val if val > 0 else fallback


def _spectral_residual_saliency(gray: np.ndarray) -> np.ndarray:
    """Fast deterministic FFT Spectral Residual saliency map (Hou & Zhang CVPR)."""
    small_h, small_w = 64, 64
    resized = cv2.resize(gray, (small_w, small_h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    fft = np.fft.fft2(resized)
    log_amp = np.log(np.abs(fft) + 1e-6)
    phase = np.angle(fft)
    avg_log_amp = cv2.blur(log_amp, (3, 3))
    spectral_residual = log_amp - avg_log_amp
    sal = np.abs(np.fft.ifft2(np.exp(spectral_residual + 1j * phase))) ** 2
    sal = cv2.GaussianBlur(sal.astype(np.float32), (5, 5), sigmaX=1.5)
    sal_up = cv2.resize(sal, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    mx = float(sal_up.max())
    return (sal_up / mx) if mx > 1e-7 else np.zeros_like(sal_up, dtype=np.float32)


def _load_face_cascade():
    if not hasattr(cv2, "CascadeClassifier") or not hasattr(cv2, "data"):
        return None
    try:
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        clf = cv2.CascadeClassifier(cascade_path)
        return None if clf.empty() else clf
    except Exception:
        return None


def _detect_auto_boxes(
    frames_rgb: np.ndarray,
    existing_regions: list[SubjectRegion],
) -> list[list[SubjectRegion]]:
    """Combine caller-provided semantic boxes with lightweight Haar face detections per sampled frame."""
    t_len, h, w, _ = frames_rgb.shape
    per_frame: list[list[SubjectRegion]] = [[] for _ in range(t_len)]

    for reg in existing_regions:
        if reg.frame_index is None:
            for t in range(t_len):
                per_frame[t].append(reg)
        elif 0 <= reg.frame_index < t_len:
            per_frame[reg.frame_index].append(reg)

    clf = _load_face_cascade()
    if clf is not None:
        step = max(1, t_len // 8)
        last_faces: list[SubjectRegion] = []
        for t in range(t_len):
            if t % step == 0:
                gray = cv2.cvtColor(frames_rgb[t], cv2.COLOR_RGB2GRAY)
                faces = clf.detectMultiScale(
                    gray,
                    scaleFactor=1.15,
                    minNeighbors=4,
                    minSize=(max(20, w // 18), max(20, h // 18)),
                )
                detected: list[SubjectRegion] = []
                for idx, (fx, fy, fw, fh) in enumerate(faces):
                    detected.append(
                        SubjectRegion(
                            subject_id=f"face-{idx}",
                            label="face",
                            frame_index=t,
                            x1=float(np.clip(fx / w, 0.0, 1.0)),
                            y1=float(np.clip(fy / h, 0.0, 1.0)),
                            x2=float(np.clip((fx + fw) / w, 0.0, 1.0)),
                            y2=float(np.clip((fy + fh) / h, 0.0, 1.0)),
                            confidence=0.88,
                            importance=2.0,
                            protected=True,
                        )
                    )
                last_faces = detected
            per_frame[t].extend(last_faces)

    return per_frame


def build_importance_maps(
    frames_rgb: np.ndarray,
    subject_regions: list[SubjectRegion],
) -> tuple[np.ndarray, list[list[SubjectRegion]]]:
    """Compute per-frame visual hierarchy field H_t(x,y) normalized to sum=1 (Doc 6)."""
    t_len, h, w, _ = frames_rgb.shape
    per_frame_boxes = _detect_auto_boxes(frames_rgb, subject_regions)
    maps = np.zeros((t_len, h, w), dtype=np.float32)

    prev_gray: np.ndarray | None = None
    sigma_sem = max(2.0, 0.03 * w)

    for t in range(t_len):
        gray = cv2.cvtColor(frames_rgb[t], cv2.COLOR_RGB2GRAY)
        sal = _spectral_residual_saliency(gray)

        # Local gradient contrast C_t
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        contrast = np.hypot(gx, gy)
        c_max = float(contrast.max())
        if c_max > 1e-6:
            contrast /= c_max

        # Motion saliency M_t
        if prev_gray is not None:
            motion = np.abs(gray.astype(np.float32) - prev_gray.astype(np.float32)) / 255.0
            m_max = float(motion.max())
            if m_max > 1e-6:
                motion /= m_max
        else:
            motion = np.zeros_like(sal)
        prev_gray = gray

        # Semantic / face map F_t + O_t
        sem = np.zeros_like(sal)
        for box in per_frame_boxes[t]:
            ix1 = int(round(box.x1 * w))
            iy1 = int(round(box.y1 * h))
            ix2 = max(ix1 + 1, int(round(box.x2 * w)))
            iy2 = max(iy1 + 1, int(round(box.y2 * h)))
            sem[iy1:iy2, ix1:ix2] += box.confidence * box.importance
        if float(sem.max()) > 0.0:
            sem = cv2.GaussianBlur(sem, (0, 0), sigmaX=sigma_sem, sigmaY=sigma_sem)
            sem /= float(sem.max())

        h_map = 0.42 * sal + 0.30 * sem + 0.14 * motion + 0.14 * contrast
        total = float(h_map.sum())
        if total > 1e-7:
            maps[t] = h_map / total
        else:
            maps[t] = np.full((h, w), 1.0 / (h * w), dtype=np.float32)

    return maps, per_frame_boxes


def _gaussian_grid_score(cx: float, cy: float, pts: Sequence[tuple[float, float]], sigma: float = 0.16) -> float:
    d2 = min((cx - px) ** 2 + (cy - py) ** 2 for px, py in pts)
    return float(math.exp(-d2 / (2.0 * sigma * sigma)))


def analyze_composition_and_stability(
    frames_rgb: np.ndarray,
    importance_maps: np.ndarray,
    per_frame_boxes: list[list[SubjectRegion]],
    letterbox_bbox: tuple[int, int, int, int],
    letterbox_ratio: float,
    interframe_transforms: np.ndarray,
    frame_luma_diffs: list[float],
    jump_spikes: int,
    shots: list[ShotBoundary],
) -> tuple[CompositionMetrics, StabilityMotionMetrics]:
    """Evaluate Doc 6 mathematical composition & camera stability metrics."""
    t_len, h, w, _ = frames_rgb.shape
    ys, xs = np.mgrid[0:h, 0:w]
    xs_norm = (xs.astype(np.float32) + 0.5) / w
    ys_norm = (ys.astype(np.float32) + 0.5) / h

    thirds_pts = [(1 / 3, 1 / 3), (2 / 3, 1 / 3), (1 / 3, 2 / 3), (2 / 3, 2 / 3)]
    phi1 = 0.381966
    phi2 = 1.0 - phi1
    golden_pts = [(phi1, phi1), (phi2, phi1), (phi1, phi2), (phi2, phi2)]

    centroids_x: list[float] = []
    centroids_y: list[float] = []
    rot_scores: list[float] = []
    gold_scores: list[float] = []
    sym_scores: list[float] = []
    lead_scores: list[float] = []
    sharpness_vals: list[float] = []
    edge_cuts: list[float] = []
    coverages: list[float] = []
    headrooms: list[float] = []

    for t in range(t_len):
        imp = importance_maps[t]
        cx = float(np.sum(imp * xs_norm))
        cy = float(np.sum(imp * ys_norm))

        # If protected boxes exist, anchor primary subject to highest-weight box
        boxes = per_frame_boxes[t]
        if boxes:
            primary = max(boxes, key=lambda b: b.importance * b.confidence * max(1e-4, (b.x2 - b.x1) * (b.y2 - b.y1)))
            subj_cx = 0.5 * (primary.x1 + primary.x2)
            subj_cy = 0.5 * (primary.y1 + primary.y2)
            headrooms.append(primary.y1)
            cov = sum((b.x2 - b.x1) * (b.y2 - b.y1) for b in boxes)
            coverages.append(min(1.0, cov))
            # Edge-amputation check for protected subjects touching borders
            cut_amt = 0.0
            for b in boxes:
                if not b.protected:
                    continue
                if b.x1 < 0.015 or b.x2 > 0.985 or b.y1 < 0.015:
                    cut_amt += 0.35 * b.confidence
            edge_cuts.append(min(1.0, cut_amt))
        else:
            # Estimate subject coverage from top-25% saliency support
            thresh = float(np.percentile(imp, 78))
            mask = imp >= thresh
            subj_cx, subj_cy = cx, cy
            ys_active = np.where(mask.any(axis=1))[0]
            headrooms.append(float(ys_active[0]) / h if len(ys_active) else 0.15)
            coverages.append(float(np.mean(mask)))
            border_sal = float(
                imp[: max(1, h // 30), :].sum()
                + imp[:, : max(1, w // 30)].sum()
                + imp[:, -max(1, w // 30) :].sum()
            )
            edge_cuts.append(float(np.clip((border_sal - 0.14) * 3.0, 0.0, 1.0)))

        centroids_x.append(subj_cx)
        centroids_y.append(subj_cy)
        rot_scores.append(_gaussian_grid_score(subj_cx, subj_cy, thirds_pts, sigma=0.17))
        gold_scores.append(_gaussian_grid_score(subj_cx, subj_cy, golden_pts, sigma=0.17))

        gray = cv2.cvtColor(frames_rgb[t], cv2.COLOR_RGB2GRAY)
        sharpness_vals.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))

        # Edge-weighted vertical symmetry score S_v = exp(-E_v / tau)
        gray_f = gray.astype(np.float32) / 255.0
        edges = cv2.Canny(gray, 50, 150)
        w_map = (edges.astype(np.float32) / 255.0) + 0.05
        flipped = gray_f[:, ::-1]
        ev = float(np.sum(w_map * np.abs(gray_f - flipped)) / (np.sum(w_map) + 1e-6))
        sym_scores.append(math.exp(-ev / 0.25))

        # Leading-lines score S_lead toward (subj_cx, subj_cy)
        lines = cv2.HoughLinesP(
            edges, 1.0, np.pi / 180.0, threshold=35, minLineLength=max(16, min(w, h) // 10), maxLineGap=10
        )
        if lines is not None and len(lines) > 0:
            px, py = subj_cx * w, subj_cy * h
            sigma_l = 0.18 * math.hypot(w, h)
            num_acc = 0.0
            den_acc = 0.0
            for l in np.asarray(lines).reshape(-1, 4):
                x1, y1, x2, y2 = float(l[0]), float(l[1]), float(l[2]), float(l[3])
                length = math.hypot(x2 - x1, y2 - y1)
                if length < 1e-3:
                    continue
                # Point-to-infinite-line perpendicular distance (leading toward subject)
                dist = abs((y2 - y1) * px - (x2 - x1) * py + x2 * y1 - y2 * x1) / length
                num_acc += length * math.exp(-(dist * dist) / (2.0 * sigma_l * sigma_l))
                den_acc += length
            lead_scores.append(num_acc / (den_acc + 1e-6))
        else:
            lead_scores.append(0.35)

    comp = CompositionMetrics(
        saliency_centroid_x=round(float(np.mean(centroids_x)), 4),
        saliency_centroid_y=round(float(np.mean(centroids_y)), 4),
        rule_of_thirds_score=round(float(np.mean(rot_scores)), 4),
        golden_ratio_score=round(float(np.mean(gold_scores)), 4),
        vertical_symmetry_score=round(float(np.mean(sym_scores)), 4),
        leading_lines_score=round(float(np.mean(lead_scores)), 4),
        subject_coverage_ratio=round(float(np.mean(coverages)), 4),
        subject_edge_cut_ratio=round(float(np.mean(edge_cuts)), 4),
        headroom_ratio=round(float(np.mean(headrooms)), 4),
        sharpness_laplacian=round(float(np.median(sharpness_vals)), 2),
        letterbox_active_bbox=letterbox_bbox,
        letterbox_border_ratio=letterbox_ratio,
    )

    # Stability & camera trajectory smoothness metrics
    if t_len <= 2:
        stab = StabilityMotionMetrics(
            camera_shake_rms_px=0.0,
            camera_rotation_jitter_deg=0.0,
            camera_jerk_score=0.0,
            frozen_frame_ratio=0.0,
            jump_cut_spikes=jump_spikes,
            shot_count=len(shots),
        )
    else:
        norm_1080 = 1080.0 / max(float(min(w, h)), 1.0)
        raw_path = np.cumsum(interframe_transforms, axis=0)  # [T, 4]
        smooth = _smooth_series(raw_path, lam_vel=0.1, lam_acc=4.0, lam_jerk=2.0)
        high_freq = raw_path - smooth
        shake_rms = float(np.sqrt(np.mean(high_freq[:, 0] ** 2 + high_freq[:, 1] ** 2))) * norm_1080
        rot_jitter = float(np.degrees(np.sqrt(np.mean(high_freq[:, 2] ** 2))))

        d2 = np.diff(raw_path[:, :2], n=2, axis=0) * norm_1080
        d3 = np.diff(raw_path[:, :2], n=3, axis=0) * norm_1080 if t_len >= 4 else np.zeros_like(d2)
        jerk_raw = float(np.mean(np.sum(d2**2, axis=1))) + 0.25 * (
            float(np.mean(np.sum(d3**2, axis=1))) if len(d3) else 0.0
        )
        # Threshold 0.0055 (~1.4/255 MAD) catches H.264-encoded static fallback stills despite codec noise
        frozen_ratio = float(np.mean([d < 0.0055 for d in frame_luma_diffs])) if frame_luma_diffs else 0.0

        stab = StabilityMotionMetrics(
            camera_shake_rms_px=round(shake_rms, 3),
            camera_rotation_jitter_deg=round(rot_jitter, 4),
            camera_jerk_score=round(math.sqrt(max(0.0, jerk_raw)), 3),
            frozen_frame_ratio=round(frozen_ratio, 4),
            jump_cut_spikes=jump_spikes,
            shot_count=len(shots),
        )

    return comp, stab


def _finite_diff_matrix(n: int, order: int) -> np.ndarray:
    if n <= order:
        return np.zeros((0, n), dtype=np.float64)
    mat = np.eye(n, dtype=np.float64)
    for _ in range(order):
        mat = np.diff(mat, axis=0)
    return mat


def _smooth_series(
    raw: np.ndarray,
    lam_vel: float = 0.5,
    lam_acc: float = 8.0,
    lam_jerk: float = 4.0,
) -> np.ndarray:
    """Solve offline derivative-penalized trajectory smoother (Doc 6 lines 493-509)."""
    n = raw.shape[0]
    if n <= 2:
        return raw.copy()

    a_mat = np.eye(n, dtype=np.float64)
    if lam_vel > 0 and n > 1:
        d1 = _finite_diff_matrix(n, 1)
        a_mat += lam_vel * (d1.T @ d1)
    if lam_acc > 0 and n > 2:
        d2 = _finite_diff_matrix(n, 2)
        a_mat += lam_acc * (d2.T @ d2)
    if lam_jerk > 0 and n > 3:
        d3 = _finite_diff_matrix(n, 3)
        a_mat += lam_jerk * (d3.T @ d3)

    if raw.ndim == 1:
        return scipy.linalg.solve(a_mat, raw, assume_a="pos")

    out = np.empty_like(raw, dtype=np.float64)
    for col in range(raw.shape[1]):
        out[:, col] = scipy.linalg.solve(a_mat, raw[:, col], assume_a="pos")
    return out


def _integral_sum(sat: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
    return float(sat[y1, x1] - sat[y0, x1] - sat[y1, x0] + sat[y0, x0])


def _semantic_cut_penalty(
    cx0: float,
    cy0: float,
    cx1: float,
    cy1: float,
    boxes: list[SubjectRegion],
) -> float:
    penalty = 0.0
    for b in boxes:
        area = max(1e-5, (b.x2 - b.x1) * (b.y2 - b.y1))
        ix0 = max(cx0, b.x1)
        iy0 = max(cy0, b.y1)
        ix1 = min(cx1, b.x2)
        iy1 = min(cy1, b.y2)
        inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
        cut_frac = 1.0 - (inter / area)
        weight = b.confidence * b.importance * (2.0 if b.protected else 1.0)
        penalty += weight * cut_frac
    return penalty


def _best_crop_for_frame(
    imp: np.ndarray,
    boxes: list[SubjectRegion],
    active_norm: tuple[float, float, float, float],
    target_aspect: float,
    src_aspect: float,
    zoom_candidates: Sequence[float],
) -> tuple[float, float, float, float, float, float]:
    """O(WH + K) integral-image candidate crop search (Doc 6 lines 267-291).

    Returns ``(cx, cy, cw, ch, saliency_retained, cut_penalty)`` in normalized [0, 1] source coords.
    """
    h, w = imp.shape
    sat = cv2.integral(imp.astype(np.float64))
    total_sal = max(1e-7, _integral_sum(sat, 0, 0, w, h))

    ax0, ay0, aw, ah = active_norm
    ax1, ay1 = ax0 + aw, ay0 + ah
    active_aspect = (aw * src_aspect) / max(ah, 1e-6)

    # Base max crop inside active region that achieves target_aspect
    if target_aspect >= active_aspect:
        base_cw = aw
        base_ch = (aw * src_aspect) / target_aspect
    else:
        base_ch = ah
        base_cw = (ah * target_aspect) / src_aspect

    base_cw = min(aw, base_cw)
    base_ch = min(ah, base_ch)

    best_score = -1e9
    best_tuple = (ax0 + 0.5 * aw, ay0 + 0.5 * ah, base_cw, base_ch, 1.0, 0.0)

    ys_idx, xs_idx = np.mgrid[0:h, 0:w]
    sal_cx = float(np.sum(imp * ((xs_idx + 0.5) / w)))
    sal_cy = float(np.sum(imp * ((ys_idx + 0.5) / h)))

    thirds_pts = [(1 / 3, 1 / 3), (2 / 3, 1 / 3), (1 / 3, 2 / 3), (2 / 3, 2 / 3)]

    for z in zoom_candidates:
        cw = base_cw / z
        ch = base_ch / z
        min_cx = ax0 + 0.5 * cw
        max_cx = ax1 - 0.5 * cw
        min_cy = ay0 + 0.5 * cy_span if (cy_span := ch) else ay0
        max_cy = ay1 - 0.5 * ch

        xs_grid = np.linspace(min_cx, max_cx, num=9) if max_cx > min_cx + 1e-4 else np.array([0.5 * (ax0 + ax1)])
        ys_grid = np.linspace(min_cy, max_cy, num=7) if max_cy > min_cy + 1e-4 else np.array([0.5 * (ay0 + ay1)])

        for cx in xs_grid:
            for cy in ys_grid:
                x0 = cx - 0.5 * cw
                y0 = cy - 0.5 * ch
                x1 = cx + 0.5 * cw
                y1 = cy + 0.5 * ch

                px0 = int(np.clip(round(x0 * w), 0, w - 1))
                py0 = int(np.clip(round(y0 * h), 0, h - 1))
                px1 = int(np.clip(round(x1 * w), px0 + 1, w))
                py1 = int(np.clip(round(y1 * h), py0 + 1, h))

                retained = _integral_sum(sat, px0, py0, px1, py1) / total_sal
                cut_pen = _semantic_cut_penalty(x0, y0, x1, y1, boxes)

                # Project subject centroid into candidate crop coordinates
                rel_x = (sal_cx - x0) / max(cw, 1e-5)
                rel_y = (sal_cy - y0) / max(ch, 1e-5)
                if 0.05 <= rel_x <= 0.95 and 0.05 <= rel_y <= 0.95:
                    comp_score = _gaussian_grid_score(rel_x, rel_y, thirds_pts, sigma=0.20)
                else:
                    comp_score = 0.0

                # Slight preference for wider FoV unless composition/subject clearly benefits
                fov_bonus = 0.06 / z
                score = retained + 0.22 * comp_score + fov_bonus - 2.2 * cut_pen
                if score > best_score:
                    best_score = score
                    best_tuple = (float(cx), float(cy), float(cw), float(ch), float(retained), float(cut_pen))

    return best_tuple


def plan_shot_corrections(
    media_info: MediaInfo,
    timestamps_s: list[float],
    frame_indices: list[int],
    shots: list[ShotBoundary],
    importance_maps: np.ndarray,
    per_frame_boxes: list[list[SubjectRegion]],
    exp_metrics: ExposureLightingMetrics,
    raw_evs: list[float],
    raw_wb_gains: list[tuple[float, float, float]],
    geo_metrics: GeometryPhysicsMetrics,
    comp_metrics: CompositionMetrics,
    stab_metrics: StabilityMotionMetrics,
    interframe_transforms: np.ndarray,
    intent: CinematographyIntent,
    options: VisionOptions,
) -> ShotPlan:
    """Plan temporally smooth virtual camera, stabilization, horizon, and exposure/WB transforms."""
    allowed = set(options.allowed_corrections)
    ops: list[CorrectionOpName] = []

    lx, ly, lw, lh = comp_metrics.letterbox_active_bbox
    if "deletterbox" in allowed and comp_metrics.letterbox_border_ratio >= 0.06:
        ops.append("deletterbox")
    else:
        lx, ly, lw, lh = 0, 0, media_info.width, media_info.height

    active_norm = (
        lx / media_info.width,
        ly / media_info.height,
        lw / media_info.width,
        lh / media_info.height,
    )
    active_aspect = lw / max(lh, 1)
    target_aspect = parse_aspect_ratio(intent.target_aspect_ratio, active_aspect)

    needs_aspect_change = abs(target_aspect - active_aspect) / max(active_aspect, 1e-5) > 0.03
    needs_comp_reframe = (
        comp_metrics.rule_of_thirds_score < 0.35 and comp_metrics.subject_coverage_ratio < 0.35
    )
    do_reframe = "reframe" in allowed and (needs_aspect_change or needs_comp_reframe)
    if do_reframe:
        ops.append("reframe")

    # Horizon straighten
    horizon_corr_deg = 0.0
    if (
        "horizon" in allowed
        and not intent.allow_dutch_angle
        and 1.8 <= abs(geo_metrics.horizon_tilt_deg) <= 10.0
        and geo_metrics.horizon_confidence >= 0.45
    ):
        horizon_corr_deg = -geo_metrics.horizon_tilt_deg
        ops.append("horizon")

    # Stabilization
    do_stabilize = (
        "stabilize" in allowed
        and media_info.kind == "video"
        and len(frame_indices) >= 4
        and intent.camera_motion_intent not in {"handheld", "dynamic"}
        and (stab_metrics.camera_shake_rms_px >= 2.2 or stab_metrics.camera_rotation_jitter_deg >= 0.35)
    )
    if do_stabilize:
        ops.append("stabilize")

    # Exposure
    do_exposure = (
        "exposure" in allowed
        and intent.lighting_mood != "stylised"
        and (abs(exp_metrics.estimated_exposure_ev_delta) >= 0.25 or exp_metrics.diffuse_temporal_flicker >= 0.10)
    )
    if do_exposure:
        ops.append("exposure")

    # White balance (skip on stylized / warm / cool / monochrome or extreme single-color scenes)
    do_wb = (
        "white_balance" in allowed
        and intent.color_style == "natural"
        and 0.10 <= exp_metrics.color_cast_strength <= 0.55
    )
    if do_wb:
        ops.append("white_balance")

    # Target output dimensions (even integers for yuv420p)
    if intent.target_resolution is not None:
        out_w = max(2, (intent.target_resolution[0] // 2) * 2)
        out_h = max(2, (intent.target_resolution[1] // 2) * 2)
    elif needs_aspect_change:
        if target_aspect >= active_aspect:
            out_w = (lw // 2) * 2
            out_h = max(2, (int(round(out_w / target_aspect)) // 2) * 2)
        else:
            out_h = (lh // 2) * 2
            out_w = max(2, (int(round(out_h * target_aspect)) // 2) * 2)
    else:
        out_w = (lw // 2) * 2
        out_h = (lh // 2) * 2

    t_len = len(frame_indices)
    zoom_grid = [1.0, 1.06, 1.12] if (needs_comp_reframe and not needs_aspect_change) else [1.0, 1.04]

    raw_crops = np.zeros((t_len, 4), dtype=np.float64)
    sal_retained_list: list[float] = []
    cut_pen_list: list[float] = []

    for t in range(t_len):
        if do_reframe:
            cx, cy, cw, ch, s_ret, c_pen = _best_crop_for_frame(
                importance_maps[t],
                per_frame_boxes[t],
                active_norm,
                target_aspect,
                media_info.aspect_ratio,
                zoom_grid,
            )
        else:
            cx = active_norm[0] + 0.5 * active_norm[2]
            cy = active_norm[1] + 0.5 * active_norm[3]
            cw = active_norm[2]
            ch = active_norm[3]
            s_ret, c_pen = 1.0, 0.0
        raw_crops[t] = [cx, cy, cw, ch]
        sal_retained_list.append(s_ret)
        cut_pen_list.append(c_pen)

    # Smooth virtual camera & stabilization within each shot independently (never across cuts!)
    smooth_crops = raw_crops.copy()
    stab_tx_norm = np.zeros(t_len, dtype=np.float64)
    stab_ty_norm = np.zeros(t_len, dtype=np.float64)
    stab_rot_deg = np.full(t_len, horizon_corr_deg, dtype=np.float64)
    stab_scale = np.ones(t_len, dtype=np.float64)

    # Map frame_index -> position in sampled array
    for shot in shots:
        idxs = [i for i, f_idx in enumerate(frame_indices) if shot.start_frame <= f_idx <= shot.end_frame]
        if not idxs:
            continue
        s0, s1 = idxs[0], idxs[-1] + 1
        if do_reframe and (s1 - s0) >= 3:
            smooth_crops[s0:s1] = _smooth_series(raw_crops[s0:s1], lam_vel=1.5, lam_acc=14.0, lam_jerk=6.0)

        if do_stabilize and (s1 - s0) >= 3:
            seg_tf = interframe_transforms[s0:s1].copy()
            seg_tf[0] = 0.0
            raw_p = np.cumsum(seg_tf, axis=0)
            target_p = _smooth_series(raw_p, lam_vel=0.4, lam_acc=12.0, lam_jerk=6.0)
            delta = target_p - raw_p  # compensating warp

            ana_h, ana_w = importance_maps.shape[1], importance_maps.shape[2]
            dx_n = np.clip(delta[:, 0] / max(ana_w, 1), -0.06, 0.06)
            dy_n = np.clip(delta[:, 1] / max(ana_h, 1), -0.06, 0.06)
            drot_deg = np.clip(np.degrees(delta[:, 2]), -3.5, 3.5)

            stab_tx_norm[s0:s1] = dx_n
            stab_ty_norm[s0:s1] = dy_n
            stab_rot_deg[s0:s1] += drot_deg

    # Compute safe zoom factor so rotation + stabilization shift never expose black borders
    for t in range(t_len):
        rot_rad = abs(math.radians(stab_rot_deg[t]))
        aspect = media_info.aspect_ratio
        rot_zoom = math.cos(rot_rad) + max(aspect, 1.0 / max(aspect, 1e-4)) * math.sin(rot_rad)
        shift_zoom = 1.0 + 2.1 * max(abs(stab_tx_norm[t]), abs(stab_ty_norm[t]))
        req_zoom = min(options.max_stabilization_zoom, max(1.0, rot_zoom * shift_zoom))
        stab_scale[t] = req_zoom

        # Clamp crop center strictly inside active_norm
        cw = min(active_norm[2], max(0.1, smooth_crops[t, 2]))
        ch = min(active_norm[3], max(0.1, smooth_crops[t, 3]))
        cx = float(np.clip(smooth_crops[t, 0], active_norm[0] + 0.5 * cw, active_norm[0] + active_norm[2] - 0.5 * cw))
        cy = float(np.clip(smooth_crops[t, 1], active_norm[1] + 0.5 * ch, active_norm[1] + active_norm[3] - 0.5 * ch))
        smooth_crops[t] = [cx, cy, cw, ch]

    # Plan smoothed exposure & white-balance grades per shot
    ev_arr = np.array(raw_evs, dtype=np.float64) if do_exposure else np.zeros(t_len, dtype=np.float64)
    wb_arr = np.array(raw_wb_gains, dtype=np.float64) if do_wb else np.ones((t_len, 3), dtype=np.float64)
    if do_wb:
        # Damped 65% correction strength to preserve scene atmosphere
        wb_arr = 1.0 + 0.65 * (wb_arr - 1.0)

    for shot in shots:
        idxs = [i for i, f_idx in enumerate(frame_indices) if shot.start_frame <= f_idx <= shot.end_frame]
        if len(idxs) >= 3:
            s0, s1 = idxs[0], idxs[-1] + 1
            if do_exposure:
                ev_arr[s0:s1] = _smooth_series(ev_arr[s0:s1], lam_vel=2.0, lam_acc=20.0, lam_jerk=8.0)
            if do_wb:
                wb_arr[s0:s1] = _smooth_series(wb_arr[s0:s1], lam_vel=3.0, lam_acc=25.0, lam_jerk=10.0)

    cameras: list[VirtualCameraKeyframe] = []
    grades: list[ColorGradeKeyframe] = []
    for t in range(t_len):
        cameras.append(
            VirtualCameraKeyframe(
                frame_index=frame_indices[t],
                timestamp_s=timestamps_s[t],
                cx=round(float(smooth_crops[t, 0]), 5),
                cy=round(float(smooth_crops[t, 1]), 5),
                crop_w=round(float(smooth_crops[t, 2]), 5),
                crop_h=round(float(smooth_crops[t, 3]), 5),
                rotation_deg=round(float(stab_rot_deg[t]), 4),
                tx_norm=round(float(stab_tx_norm[t]), 5),
                ty_norm=round(float(stab_ty_norm[t]), 5),
                scale=round(float(stab_scale[t]), 5),
                confidence=round(float(geo_metrics.confidence.combined), 4),
                saliency_retained=round(sal_retained_list[t], 4),
                cut_penalty=round(cut_pen_list[t], 4),
            )
        )
        grades.append(
            ColorGradeKeyframe(
                frame_index=frame_indices[t],
                timestamp_s=timestamps_s[t],
                exposure_ev=round(float(np.clip(ev_arr[t], -1.75, 1.75)), 4),
                gain_r=round(float(wb_arr[t, 0]), 4),
                gain_g=round(float(wb_arr[t, 1]), 4),
                gain_b=round(float(wb_arr[t, 2]), 4),
                contrast=1.03 if do_exposure and exp_metrics.dynamic_range_stops < 3.2 else 1.0,
                saturation=1.0,
            )
        )

    return ShotPlan(
        operations=ops,
        target_width=out_w,
        target_height=out_h,
        active_source_bbox=(lx, ly, lw, lh),
        shots=shots,
        cameras=cameras,
        grades=grades,
        mean_exposure_ev=round(float(np.mean(ev_arr)), 4),
        mean_wb_gains=(
            round(float(np.mean(wb_arr[:, 0])), 4),
            round(float(np.mean(wb_arr[:, 1])), 4),
            round(float(np.mean(wb_arr[:, 2])), 4),
        ),
        mean_horizon_correction_deg=round(horizon_corr_deg, 4),
    )
