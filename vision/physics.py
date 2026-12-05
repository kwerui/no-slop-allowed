"""Physics, Lighting, 3D/2.5D Geometry & Continuity Diagnostics (Research Doc 5).

Implements a layered, multi-witness verifier:
- Linear-light exposure, dynamic range, white balance, specular masking, and diffuse flicker
- Coarse illumination gradient stability within shots
- Horizon roll, vertical plumbness, and vanishing-point consistency via weighted Hough geometry
- Forward-backward pyramidal Lucas-Kanade tracking + RANSAC static/dynamic separation
- Rigid-background reprojection residuals & local non-rigid warp ('AI melting') detection
- Hierarchical confidence C = C_model * C_support * C_agreement * C_applicability + abstention
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .media import probe_media, sample_media_frames
from .schemas import (
    CinematographyIntent,
    ConstraintViolation,
    ContinuityMetrics,
    ExposureLightingMetrics,
    GeometryPhysicsMetrics,
    HierarchicalConfidence,
    PhysicalStatus,
    ShotBoundary,
    SubjectRegion,
)


def srgb_to_linear(rgb_norm: np.ndarray) -> np.ndarray:
    """Convert normalized [0, 1] sRGB array to linear light (IEC 61966-2-1)."""
    rgb = np.clip(rgb_norm, 0.0, 1.0).astype(np.float32)
    return np.where(
        rgb <= 0.04045,
        rgb / 12.92,
        np.power((rgb + 0.055) / 1.055, 2.4),
    ).astype(np.float32)


def linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    """Convert normalized [0, 1] linear-light array back to sRGB."""
    lin = np.clip(linear, 0.0, 1.0).astype(np.float32)
    return np.where(
        lin <= 0.0031308,
        lin * 12.92,
        1.055 * np.power(lin, 1.0 / 2.4) - 0.055,
    ).astype(np.float32)


def _target_linear_luma(mood: str) -> float:
    return {
        "neutral": 0.18,
        "high_key": 0.28,
        "low_key": 0.09,
        "moody": 0.11,
        "stylised": 0.18,
    }.get(mood, 0.18)


def analyze_exposure_and_lighting(
    frames_rgb: np.ndarray,
    shots: list[ShotBoundary],
    frame_indices: list[int],
    intent: CinematographyIntent,
) -> tuple[ExposureLightingMetrics, list[float], list[tuple[float, float, float]]]:
    """Compute linear-light exposure, WB cast, specular fraction, diffuse flicker, and light direction.

    Returns ``(metrics, per_frame_raw_ev_deltas, per_frame_wb_gains)``.
    """
    rgb_norm = frames_rgb.astype(np.float32) / 255.0
    lin = srgb_to_linear(rgb_norm)  # [T, H, W, 3]
    luma = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]  # [T, H, W]

    t_len = lin.shape[0]
    target_y = _target_linear_luma(intent.lighting_mood)

    frame_evs: list[float] = []
    frame_wb_gains: list[tuple[float, float, float]] = []
    rg_ratios: list[float] = []
    bg_ratios: list[float] = []
    light_angles: list[float] = []

    # Specular / glossy / emissive candidate mask: bright + low chroma saturation or sharp peak
    max_ch = np.max(lin, axis=-1)
    min_ch = np.min(lin, axis=-1)
    sat = (max_ch - min_ch) / (max_ch + 1e-5)
    specular_mask = (luma > 0.72) & (sat < 0.28)
    specular_fraction = float(np.mean(specular_mask))

    for t in range(t_len):
        yt = luma[t]
        p2, p98 = np.percentile(yt, [2.0, 98.0])
        valid = yt[(yt >= p2) & (yt <= p98)]
        if valid.size == 0:
            valid = yt.ravel()
        log_mean = float(np.exp(np.mean(np.log(valid + 1e-5))))
        raw_ev = float(np.clip(math.log2(target_y / max(log_mean, 1e-5)), -2.0, 2.0))

        # Penalize highlight clipping if boosting exposure
        if raw_ev > 0.0:
            boosted_clip = float(np.mean((yt * (2.0**raw_ev)) > 0.97))
            orig_clip = float(np.mean(yt > 0.97))
            excess_clip = max(0.0, boosted_clip - orig_clip)
            if excess_clip > 0.02:
                raw_ev *= max(0.0, 1.0 - min(1.0, excess_clip * 8.0))
        frame_evs.append(raw_ev)

        # Midtone non-specular pixels for white balance
        mid_mask = (yt > 0.02) & (yt < 0.85) & (~specular_mask[t])
        if np.count_nonzero(mid_mask) < 64:
            mid_mask = np.ones_like(yt, dtype=bool)
        r_m = float(np.mean(lin[t, ..., 0][mid_mask])) + 1e-5
        g_m = float(np.mean(lin[t, ..., 1][mid_mask])) + 1e-5
        b_m = float(np.mean(lin[t, ..., 2][mid_mask])) + 1e-5

        rg = r_m / g_m
        bg = b_m / g_m
        rg_ratios.append(rg)
        bg_ratios.append(bg)

        # Conservative damped von-Kries gains normalized to preserve luminance
        avg_m = (r_m + g_m + b_m) / 3.0
        gr = float(np.clip(avg_m / r_m, 0.75, 1.35))
        gg = float(np.clip(avg_m / g_m, 0.85, 1.20))
        gb = float(np.clip(avg_m / b_m, 0.75, 1.35))
        frame_wb_gains.append((gr, gg, gb))

        # Coarse illumination gradient direction on blurred log-luminance
        log_y = np.log(yt + 1e-3).astype(np.float32)
        sigma = max(3.0, 0.06 * min(yt.shape[0], yt.shape[1]))
        smooth = cv2.GaussianBlur(log_y, (0, 0), sigmaX=sigma, sigmaY=sigma)
        gx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3)
        mean_gx = float(np.mean(gx))
        mean_gy = float(np.mean(gy))
        if math.hypot(mean_gx, mean_gy) > 1e-4:
            light_angles.append(math.degrees(math.atan2(mean_gy, mean_gx)))
        else:
            light_angles.append(0.0)

    # Diffuse temporal flicker within shots (ignoring shot cuts & specular pixels)
    cut_frames = {s.start_frame for s in shots[1:]}
    flicker_vals: list[float] = []
    max_light_flip = 0.0
    for t in range(1, t_len):
        if frame_indices[t] in cut_frames:
            continue
        # Only run optical flow / homography / frozen-still checks on true adjacent frames (dt <= 2 frames)
        if (frame_indices[t] - frame_indices[t - 1]) > 2:
            continue
        diff_mask = (~specular_mask[t]) & (~specular_mask[t - 1])
        if np.count_nonzero(diff_mask) > 64:
            # Global diffuse illumination jump vs smooth change
            med_t = float(np.median(luma[t][diff_mask]))
            med_prev = float(np.median(luma[t - 1][diff_mask]))
            flicker_vals.append(abs(med_t - med_prev) / max(0.05, 0.5 * (med_t + med_prev)))

        ang_diff = abs((light_angles[t] - light_angles[t - 1] + 180.0) % 360.0 - 180.0)
        max_light_flip = max(max_light_flip, ang_diff)

    p5 = float(np.percentile(luma, 5.0))
    p95 = float(np.percentile(luma, 95.0))
    dr_stops = float(math.log2(max(p95, 1e-4) / max(p5, 1e-4)))
    mean_rg = float(np.mean(rg_ratios))
    mean_bg = float(np.mean(bg_ratios))
    cast_strength = float(math.hypot(math.log(max(mean_rg, 1e-3)), math.log(max(mean_bg, 1e-3))))

    # Circular mean of light direction
    sin_sum = sum(math.sin(math.radians(a)) for a in light_angles)
    cos_sum = sum(math.cos(math.radians(a)) for a in light_angles)
    mean_light_deg = math.degrees(math.atan2(sin_sum, cos_sum)) if light_angles else 0.0

    all_valid = luma[(luma >= np.percentile(luma, 2.0)) & (luma <= np.percentile(luma, 98.0))]
    if all_valid.size == 0:
        all_valid = luma.ravel()

    metrics = ExposureLightingMetrics(
        linear_luma_mean=round(float(np.mean(luma)), 5),
        linear_luma_log_mean=round(float(np.exp(np.mean(np.log(all_valid + 1e-5)))), 5),
        luma_p5=round(p5, 5),
        luma_p95=round(p95, 5),
        highlight_clip_ratio=round(float(np.mean(luma > 0.96)), 5),
        shadow_crush_ratio=round(float(np.mean(luma < 0.008)), 5),
        dynamic_range_stops=round(max(0.0, dr_stops), 3),
        estimated_exposure_ev_delta=round(float(np.median(frame_evs)), 4),
        wb_rg_ratio=round(mean_rg, 4),
        wb_bg_ratio=round(mean_bg, 4),
        color_cast_strength=round(cast_strength, 4),
        specular_fraction=round(specular_fraction, 5),
        diffuse_temporal_flicker=round(float(np.percentile(flicker_vals, 90)) if flicker_vals else 0.0, 5),
        lighting_dir_deg_mean=round(mean_light_deg, 2),
        lighting_dir_flip_deg_max=round(max_light_flip, 2),
    )
    return metrics, frame_evs, frame_wb_gains


def _analyze_hough_perspective(frames_rgb: np.ndarray) -> tuple[float, float, float, float]:
    """Estimate structural horizon tilt, confidence, vertical plumb deviation, and VP consistency."""
    horiz_angles: list[float] = []
    horiz_weights: list[float] = []
    vert_devs: list[float] = []
    vp_consistencies: list[float] = []

    step = max(1, frames_rgb.shape[0] // 8)
    for idx in range(0, frames_rgb.shape[0], step):
        gray = cv2.cvtColor(frames_rgb[idx], cv2.COLOR_RGB2GRAY)
        h, w = gray.shape
        min_len = max(20, int(0.10 * min(h, w)))
        edges = cv2.Canny(gray, 50, 150)
        lines = cv2.HoughLinesP(
            edges,
            rho=1.0,
            theta=np.pi / 180.0,
            threshold=40,
            minLineLength=min_len,
            maxLineGap=max(6, int(0.02 * min(h, w))),
        )
        if lines is None:
            continue

        frame_oblique: list[tuple[float, float, float, float, float]] = []
        for l in np.asarray(lines).reshape(-1, 4):
            x1, y1, x2, y2 = float(l[0]), float(l[1]), float(l[2]), float(l[3])
            dx = x2 - x1
            dy = y2 - y1
            length = math.hypot(dx, dy)
            if length < min_len:
                continue
            # Normalize angle into [-90, 90]
            if dx < 0:
                dx, dy = -dx, -dy
            angle_deg = math.degrees(math.atan2(dy, max(dx, 1e-6)))
            if abs(angle_deg) <= 20.0:
                horiz_angles.append(angle_deg)
                horiz_weights.append(length)
            elif abs(angle_deg) >= 70.0:
                dev = 90.0 - abs(angle_deg)
                vert_devs.append(dev)
            elif 22.0 <= abs(angle_deg) <= 68.0:
                frame_oblique.append((x1, y1, x2, y2, length))

        # Check pairwise intersections of strong oblique perspective lines
        if len(frame_oblique) >= 4:
            frame_oblique.sort(key=lambda item: item[4], reverse=True)
            top_lines = frame_oblique[:10]
            vps: list[tuple[float, float]] = []
            for i in range(len(top_lines)):
                for j in range(i + 1, len(top_lines)):
                    ax1, ay1, ax2, ay2, _ = top_lines[i]
                    bx1, by1, bx2, by2, _ = top_lines[j]
                    a1, b1, c1 = (ay2 - ay1), (ax1 - ax2), (ay2 - ay1) * ax1 + (ax1 - ax2) * ay1
                    a2, b2, c2 = (by2 - by1), (bx1 - bx2), (by2 - by1) * bx1 + (bx1 - bx2) * by1
                    det = a1 * b2 - a2 * b1
                    if abs(det) < 1e-3:
                        continue
                    vx = (b2 * c1 - b1 * c2) / det
                    vy = (a1 * c2 - a2 * c1) / det
                    if abs(vx) < 4.0 * w and abs(vy) < 4.0 * h:
                        vps.append((vx / w, vy / h))
            if len(vps) >= 3:
                vp_arr = np.array(vps, dtype=np.float32)
                med_vp = np.median(vp_arr, axis=0)
                dists = np.linalg.norm(vp_arr - med_vp, axis=1)
                inlier_frac = float(np.mean(dists < 0.35))
                vp_consistencies.append(inlier_frac)

    if horiz_angles:
        w_arr = np.array(horiz_weights, dtype=np.float64)
        a_arr = np.array(horiz_angles, dtype=np.float64)
        order = np.argsort(a_arr)
        cum_w = np.cumsum(w_arr[order])
        median_idx = int(np.searchsorted(cum_w, 0.5 * cum_w[-1]))
        tilt_deg = float(a_arr[order[min(median_idx, len(order) - 1)]])
        mad = float(np.average(np.abs(a_arr - tilt_deg), weights=w_arr))
        support_conf = min(1.0, len(horiz_angles) / 12.0)
        spread_conf = max(0.0, 1.0 - mad / 8.0)
        horiz_conf = round(support_conf * spread_conf, 4)
    else:
        tilt_deg = 0.0
        horiz_conf = 0.0

    vert_plumb = float(np.median(vert_devs)) if vert_devs else 0.0
    vp_cons = float(np.mean(vp_consistencies)) if vp_consistencies else 0.85
    return round(tilt_deg, 3), horiz_conf, round(vert_plumb, 3), round(vp_cons, 4)


PARALLAX_LAYER_MIN_INLIERS = 0.6   # share of residual tracks one second homography explains (heuristic)


def track_frame_pair(previous: np.ndarray, current: np.ndarray):
    """Forward/backward checked LK correspondences on a pair of grayscale frames."""
    empty = np.empty((0, 2), dtype=np.float32)
    height, width = previous.shape
    points = cv2.goodFeaturesToTrack(previous, maxCorners=500, qualityLevel=.01,
                                    minDistance=max(8, int(.02*min(width,height))), blockSize=7)
    if points is None or len(points)<8:
        return empty, empty, None
    moved, forward, _ = cv2.calcOpticalFlowPyrLK(previous,current,points,None,winSize=(21,21),maxLevel=3)
    if moved is None or forward is None:
        return empty, empty, 1.
    back, backward, _ = cv2.calcOpticalFlowPyrLK(current,previous,moved,None,winSize=(21,21),maxLevel=3)
    if back is None or backward is None:
        return empty, empty, 1.
    points, moved, back = (np.asarray(a,dtype=np.float32).reshape(-1,2) for a in (points,moved,back))
    valid = (forward.ravel()==1)&(backward.ravel()==1)&(np.linalg.norm(points-back,axis=1)<1.75)
    return points[valid], moved[valid], 1.-float(valid.mean())


def fit_similarity(previous, current, diagonal):
    """Existing robust camera transform fit shared with final-cut analysis."""
    return cv2.estimateAffinePartial2D(previous,current,method=cv2.RANSAC,
                                      ransacReprojThreshold=max(2.,.004*diagonal),
                                      maxIters=2000,confidence=.99)


def analyze_geometry_and_motion(
    frames_rgb: np.ndarray,
    timestamps_s: list[float],
    frame_indices: list[int],
    shots: list[ShotBoundary],
    specular_fraction: float,
    lighting_flip_max: float,
    diffuse_flicker: float,
    intent: CinematographyIntent,
    foreground_boxes: list[list[SubjectRegion]] | None = None,
) -> tuple[
    GeometryPhysicsMetrics,
    list[ConstraintViolation],
    np.ndarray,
    list[float],
    int,
]:
    """Run 2D/2.5D track + RANSAC camera/background consistency + perspective constraints.

    Returns ``(geo_metrics, constraint_violations, interframe_transforms [T, 4], frame_diffs, jump_spikes)``.
    ``interframe_transforms[t] = [dx_px, dy_px, dtheta_rad, log_scale]`` from t-1 -> t.
    """
    t_len, h, w, _ = frames_rgb.shape
    diag = math.hypot(w, h)
    tilt_deg, tilt_conf, vert_plumb_deg, vp_cons = _analyze_hough_perspective(frames_rgb)

    transforms = np.zeros((t_len, 4), dtype=np.float64)
    cut_frames = {s.start_frame for s in shots[1:]}

    tracked_counts: list[int] = []
    inlier_ratios: list[float] = []
    reproj_medians: list[float] = []
    reproj_p90s: list[float] = []
    warp_scores: list[float] = []
    layered_pairs = 0
    drop_ratios: list[float] = []
    frame_luma_diffs: list[float] = []
    jump_spikes = 0

    violations: list[ConstraintViolation] = []

    grays = [cv2.cvtColor(frames_rgb[i], cv2.COLOR_RGB2GRAY) for i in range(t_len)]

    for t in range(1, t_len):
        if frame_indices[t] in cut_frames:
            continue
        # Only run optical flow / homography / frozen-still checks on true adjacent frames (dt <= 2 frames)
        if (frame_indices[t] - frame_indices[t - 1]) > 2:
            continue

        prev_g = grays[t - 1]
        curr_g = grays[t]
        mad = float(np.mean(np.abs(curr_g.astype(np.float32) - prev_g.astype(np.float32)))) / 255.0
        frame_luma_diffs.append(mad)

        good0, good1, drop_ratio = track_frame_pair(prev_g, curr_g)
        if drop_ratio is not None:
            drop_ratios.append(drop_ratio)
        tracked_counts.append(len(good0))

        if len(good0) < 8:
            continue

        # Estimate 2D similarity camera motion for stabilization trajectory
        sim_mat, sim_inliers = fit_similarity(good0, good1, diag)
        if sim_mat is not None and sim_inliers is not None:
            a, b, tx = float(sim_mat[0, 0]), float(sim_mat[0, 1]), float(sim_mat[0, 2])
            c, d, ty = float(sim_mat[1, 0]), float(sim_mat[1, 1]), float(sim_mat[1, 2])
            scale = math.hypot(a, c)
            theta = math.atan2(c, a)
            if 0.75 <= scale <= 1.35 and abs(theta) < 0.35:
                transforms[t] = [tx, ty, theta, math.log(max(scale, 1e-4))]
                step_disp = math.hypot(tx, ty) / max(diag, 1.0)
                if step_disp > 0.12:
                    jump_spikes += 1

        # Separate static background from semantic foreground boxes before fitting background homography (Doc 5)
        bg0, bg1 = good0, good1
        if foreground_boxes and (t - 1) < len(foreground_boxes) and foreground_boxes[t - 1]:
            fg_mask = np.zeros(len(good0), dtype=bool)
            px_norm = good0[:, 0] / max(w, 1)
            py_norm = good0[:, 1] / max(h, 1)
            for b in foreground_boxes[t - 1]:
                fg_mask |= (px_norm >= b.x1) & (px_norm <= b.x2) & (py_norm >= b.y1) & (py_norm <= b.y2)
            if int(np.count_nonzero(~fg_mask)) >= 12:
                bg0 = good0[~fg_mask]
                bg1 = good1[~fg_mask]

        # Fit projective homography for static rigid-background consistency test (Doc 5)
        homog, h_inliers = cv2.findHomography(
            bg0,
            bg1,
            method=cv2.RANSAC,
            ransacReprojThreshold=max(2.5, 0.005 * diag),
        )
        if homog is not None and h_inliers is not None:
            inlier_mask = np.asarray(h_inliers).reshape(-1).astype(bool)
            inlier_ratio = float(np.mean(inlier_mask))
            inlier_ratios.append(inlier_ratio)

            pts0_h = cv2.perspectiveTransform(bg0.reshape(1, -1, 2), homog).reshape(-1, 2)
            residuals = np.linalg.norm(bg1 - pts0_h, axis=1)
            # Normalize residuals to 1080p-equivalent pixels for resolution invariance
            norm_scale = 1080.0 / max(float(min(w, h)), 1.0)
            res_norm = residuals * norm_scale

            med_res = float(np.median(res_norm))
            p90_res = float(np.percentile(res_norm, 90))
            reproj_medians.append(med_res)
            reproj_p90s.append(p90_res)

            # Non-rigid warp ('AI melting') check: high spatially incoherent residual dispersion
            # when overall displacement isn't just a single compact moving foreground object
            outliers = bg0[~inlier_mask]
            second_layer = None
            if len(outliers) >= 12 and inlier_ratio < 0.55:
                # VIS-012: do the outliers move as ONE second rigid layer? Then the residual is depth parallax or
                # an independent rigid object, not non-rigid deformation (heuristic: PARALLAX_LAYER_MIN_INLIERS).
                h2, m2 = cv2.findHomography(outliers, bg1[~inlier_mask], method=cv2.RANSAC,
                                            ransacReprojThreshold=max(2.5, 0.005 * diag))
                second_layer = float(np.mean(np.asarray(m2).reshape(-1))) if h2 is not None and m2 is not None else 0.0
            if second_layer is not None and second_layer >= PARALLAX_LAYER_MIN_INLIERS:
                layered_pairs += 1
                warp_val = float(np.clip((1.0 - second_layer) * min(1.5, p90_res / 18.0), 0.0, 1.0))
            elif len(outliers) >= 12 and inlier_ratio < 0.55:
                # Spatial spread of outliers across image quadrants -> global non-rigid deformation
                ox_std = float(np.std(outliers[:, 0]) / max(w, 1))
                oy_std = float(np.std(outliers[:, 1]) / max(h, 1))
                spatial_spread = min(1.0, (ox_std + oy_std) / 0.45)
                warp_val = float(np.clip((1.0 - inlier_ratio) * spatial_spread * min(1.5, p90_res / 18.0), 0.0, 1.0))
            else:
                warp_val = float(np.clip((med_res - 3.0) / 25.0, 0.0, 1.0))
            warp_scores.append(warp_val)

            if second_layer is not None and second_layer >= PARALLAX_LAYER_MIN_INLIERS and len(bg0) >= 30:
                violations.append(
                    ConstraintViolation(
                        type="parallax_or_independent_rigid_motion",
                        frame_range=(frame_indices[t - 1], frame_indices[t]),
                        timestamps_s=(timestamps_s[t - 1], timestamps_s[t]),
                        severity=round(float(np.clip(1.0 - inlier_ratio, 0.0, 1.0)), 4),
                        confidence=HierarchicalConfidence(model=0.5, support=round(min(1.0, len(bg0) / 120.0), 4),
                                                          agreement=round(second_layer, 4), applicability=1.0,
                                                          combined=round(0.5 * min(1.0, len(bg0) / 120.0)
                                                                         * second_layer, 4)),
                        physical_class="geometric",
                        status="ambiguous_or_stylised",
                        evidence={
                            "median_reprojection_px": round(med_res, 2),
                            "static_inlier_ratio": round(inlier_ratio, 3),
                            "second_rigid_layer_inlier_ratio": round(second_layer, 3),
                            "interpretation": "two rigid motions: depth parallax or an independent object",
                        },
                        recommended_correction="none",
                    )
                )
            elif warp_val > 0.48 and len(bg0) >= 30:
                c_mod = 0.85
                c_sup = min(1.0, len(bg0) / 120.0)
                c_agr = min(1.0, p90_res / 25.0)
                c_app = max(0.2, 1.0 - specular_fraction * 1.5)
                comb = round(c_mod * c_sup * c_agr * c_app, 4)
                violations.append(
                    ConstraintViolation(
                        type="static_reprojection_inconsistency",
                        frame_range=(frame_indices[t - 1], frame_indices[t]),
                        timestamps_s=(timestamps_s[t - 1], timestamps_s[t]),
                        severity=round(warp_val, 4),
                        confidence=HierarchicalConfidence(
                            model=c_mod,
                            support=round(c_sup, 4),
                            agreement=round(c_agr, 4),
                            applicability=round(c_app, 4),
                            combined=comb,
                        ),
                        physical_class="geometric",
                        status="inconsistent" if warp_val < 0.7 else "likely_impossible",
                        evidence={
                            "median_reprojection_px": round(med_res, 2),
                            "p90_reprojection_px": round(p90_res, 2),
                            "support_tracks": len(bg0),
                            "static_inlier_ratio": round(inlier_ratio, 3),
                        },
                        recommended_correction="geometry_guided_local_regeneration",
                    )
                )

    mean_tracks = float(np.mean(tracked_counts)) if tracked_counts else 0.0
    mean_inliers = float(np.mean(inlier_ratios)) if inlier_ratios else None   # no data != ideal (VIS-014)
    med_reproj = float(np.median(reproj_medians)) if reproj_medians else 0.0
    p90_reproj = float(np.percentile(reproj_p90s, 90)) if reproj_p90s else 0.0
    max_warp = float(np.percentile(warp_scores, 90)) if warp_scores else 0.0
    mean_drop = float(np.mean(drop_ratios)) if drop_ratios else 0.0

    # Perspective / horizon constraint check
    if not intent.allow_dutch_angle and abs(tilt_deg) > 2.2 and tilt_conf >= 0.45:
        c_comb = round(0.88 * tilt_conf * 0.85 * 0.95, 4)
        violations.append(
            ConstraintViolation(
                type="horizon_roll_tilt",
                frame_range=(frame_indices[0], frame_indices[-1]),
                timestamps_s=(timestamps_s[0], timestamps_s[-1]),
                severity=round(min(1.0, abs(tilt_deg) / 12.0), 4),
                confidence=HierarchicalConfidence(
                    model=0.88,
                    support=round(tilt_conf, 4),
                    agreement=0.85,
                    applicability=0.95,
                    combined=c_comb,
                ),
                physical_class="perspective",
                status="inconsistent",
                evidence={"horizon_tilt_deg": tilt_deg, "horizon_confidence": tilt_conf},
                recommended_correction="horizon_straighten",
            )
        )

    # Lighting flip / flicker constraint check
    if lighting_flip_max > 75.0 and diffuse_flicker > 0.14:
        c_app = max(0.2, 1.0 - specular_fraction * 1.6)
        c_comb = round(0.8 * 0.8 * 0.85 * c_app, 4)
        violations.append(
            ConstraintViolation(
                type="illumination_direction_discontinuity",
                frame_range=(frame_indices[0], frame_indices[-1]),
                timestamps_s=(timestamps_s[0], timestamps_s[-1]),
                severity=round(min(1.0, lighting_flip_max / 150.0), 4),
                confidence=HierarchicalConfidence(
                    model=0.8,
                    support=0.8,
                    agreement=0.85,
                    applicability=round(c_app, 4),
                    combined=c_comb,
                ),
                physical_class="lighting",
                status="inconsistent",
                evidence={
                    "lighting_dir_flip_deg_max": lighting_flip_max,
                    "diffuse_temporal_flicker": diffuse_flicker,
                },
                recommended_correction="temporal_exposure_smoothing_or_regen",
            )
        )

    # Overall hierarchical confidence & physical verdict (Doc 5 multi-witness principle)
    c_model = 0.86
    c_support = 0.85 if t_len == 1 else min(1.0, max(0.15, mean_tracks / 80.0))
    c_applicability = max(0.15, 1.0 - specular_fraction * 1.5)
    hard = [v for v in violations if v.status != "ambiguous_or_stylised"]
    distinct_classes = {v.physical_class for v in hard if v.confidence.combined >= 0.35}
    c_agreement = 0.9 if len(distinct_classes) != 1 else 0.72
    combined_conf = round(c_model * c_support * c_agreement * c_applicability, 4)

    if specular_fraction > 0.42 or (t_len > 1 and (mean_tracks < 10 or mean_inliers is None)):
        status: PhysicalStatus = "abstain"          # VIS-014: no inlier data = no geometry verdict
    elif len(distinct_classes) >= 2 and any(v.severity >= 0.65 for v in hard):
        status = "likely_impossible"
    elif max_warp >= 0.72 and mean_tracks >= 50:
        status = "likely_impossible"
    elif len(hard) >= 1:
        status = "inconsistent" if intent.lighting_mood != "stylised" else "ambiguous_or_stylised"
    elif violations:
        status = "ambiguous_or_stylised"        # only parallax-like evidence: flagged, never a defect verdict
    else:
        status = "consistent_under_model"

    geo_metrics = GeometryPhysicsMetrics(
        horizon_tilt_deg=tilt_deg,
        horizon_confidence=tilt_conf,
        vertical_plumb_dev_deg=vert_plumb_deg,
        vanishing_consistency=vp_cons,
        tracked_points_mean=round(mean_tracks, 2),
        static_inlier_ratio=None if mean_inliers is None else round(mean_inliers, 4),
        reprojection_median_px=round(med_reproj, 3),
        reprojection_p90_px=round(p90_reproj, 3),
        non_rigid_warp_score=round(max_warp, 4),
        abrupt_track_drop_ratio=round(mean_drop, 4),
        physical_status=status,
        confidence=HierarchicalConfidence(
            model=c_model,
            support=round(c_support, 4),
            agreement=round(c_agreement, 4),
            applicability=round(c_applicability, 4),
            combined=combined_conf,
        ),
    )
    return geo_metrics, violations, transforms, frame_luma_diffs, jump_spikes


def analyze_continuity(
    frames_rgb: np.ndarray,
    exp_metrics: ExposureLightingMetrics,
    sharpness: float,
    reference_paths: list[str],
) -> ContinuityMetrics:
    """Compare candidate luma, white-balance chromaticity, and sharpness against prior shot/reference."""
    valid_refs = [p for p in reference_paths if Path(p).exists()]
    if not valid_refs:
        return ContinuityMetrics(reference_compared=False)

    ref_info = probe_media(valid_refs[-1])
    ref_frames, _, _, _ = sample_media_frames(ref_info, max_frames=4, analysis_max_dim=480)
    # Compare last frame of reference shot to first frame of candidate shot
    ref_last = ref_frames[-1:].astype(np.float32) / 255.0
    ref_lin = srgb_to_linear(ref_last)[0]
    ref_y = 0.2126 * ref_lin[..., 0] + 0.7152 * ref_lin[..., 1] + 0.0722 * ref_lin[..., 2]
    ref_luma_mean = float(np.mean(ref_y))

    cand_first = srgb_to_linear(frames_rgb[:1].astype(np.float32) / 255.0)[0]
    cand_y = float(
        np.mean(0.2126 * cand_first[..., 0] + 0.7152 * cand_first[..., 1] + 0.0722 * cand_first[..., 2])
    )

    r_m = float(np.mean(ref_lin[..., 0])) + 1e-5
    g_m = float(np.mean(ref_lin[..., 1])) + 1e-5
    b_m = float(np.mean(ref_lin[..., 2])) + 1e-5
    ref_rg = r_m / g_m
    ref_bg = b_m / g_m
    wb_delta = math.hypot(
        math.log(max(exp_metrics.wb_rg_ratio, 1e-3) / max(ref_rg, 1e-3)),
        math.log(max(exp_metrics.wb_bg_ratio, 1e-3) / max(ref_bg, 1e-3)),
    )

    ref_gray = cv2.cvtColor(ref_frames[-1], cv2.COLOR_RGB2GRAY)
    ref_sharp = max(1.0, float(cv2.Laplacian(ref_gray, cv2.CV_64F).var()))

    return ContinuityMetrics(
        reference_compared=True,
        luma_delta_vs_ref=round(abs(cand_y - ref_luma_mean), 4),
        wb_cast_delta_vs_ref=round(wb_delta, 4),
        sharpness_ratio_vs_ref=round(sharpness / ref_sharp, 4),
    )
