"""Main orchestration engine for ``vision/`` + ``core/`` integration entry points.

Exposes:
1. ``vision.measure(*, candidate, plan, workdir, **kw) -> core.schemas.VisualReport``
2. ``vision.apply(*, candidate, report, action, workdir, **kw) -> core.schemas.Candidate``
3. Standalone ``analyze_media(...)`` and ``evaluate_and_correct(...) -> VisionReport``
"""

from __future__ import annotations

import math
import os
import time
import urllib.request
from pathlib import Path
from typing import Any, Iterable

from core.schemas import (
    Candidate as CoreCandidate,
    NextAction,
    Plan,
    SuggestedEdit,
    ToolCall,
    VisualCheck,
    VisualReport,
)

from .cinematography import (
    analyze_composition_and_stability,
    build_importance_maps,
    parse_aspect_ratio,
    plan_shot_corrections,
)
from core.lineage import derive_child
from core.rendered import approximate_spans, rendered_spans

from .admission import UnsupportedVisionRepair, admitted_ops, restrict_plan
from .correct import render_plan
from .fal_geometry import escalate_shot_geometry_moge, probe_fal_keyframe_geometry
from .media import (
    detect_letterbox_bbox,
    detect_shots,
    probe_media,
    sample_frames_at,
    sample_media_frames,
    shot_windows,
)
from .physics import analyze_continuity, analyze_exposure_and_lighting, analyze_geometry_and_motion
from .semantic_bridge import ManifestIngestionSummary, ingest_tracking_manifest
from .vlm_critic import run_vlm_contact_sheet_critic, run_vlm_shot_slop_critic
from .schemas import (
    CandidateMedia,
    CinematographyIntent,
    CorrectionResult,
    CorrectionVerification,
    ShotPlan,
    VisionIssue,
    VisionMeasurements,
    VisionOptions,
    VisionReport,
    VisionScores,
)


def _clamp01(x: float) -> float:
    return round(float(max(0.0, min(1.0, x))), 4)


def framing_fit(comp: Any, intent: CinematographyIntent) -> float:
    """How well the measured placement fits the INTENDED framing. Undeclared: best of thirds/golden/(damped)
    symmetry. Declared symmetric: the symmetry measurement itself. Declared off-center: distance of the subject
    centroid from the frame centre (0.25 of the frame = full credit). Heuristic, uncalibrated (VIS-013)."""
    if intent.framing_intent == "symmetric":
        return float(comp.vertical_symmetry_score)
    if intent.framing_intent == "off_center":
        off = math.hypot(comp.saliency_centroid_x - 0.5, comp.saliency_centroid_y - 0.5)
        return float(min(1.0, off / 0.25))
    return max(comp.rule_of_thirds_score, comp.golden_ratio_score, 0.75 * comp.vertical_symmetry_score)


def _compute_scores_and_issues(
    media_info,
    measurements: VisionMeasurements,
    intent: CinematographyIntent,
    plan_duration_s: float | None = None,
) -> tuple[VisionScores, list[VisionIssue]]:
    exp = measurements.exposure_lighting
    geo = measurements.geometry_physics
    comp = measurements.composition
    stab = measurements.stability_motion
    cont = measurements.continuity

    issues: list[VisionIssue] = []

    # 1. Exposure score & issues
    ev_pen = min(0.55, abs(exp.estimated_exposure_ev_delta) * 0.28)
    clip_pen = min(0.45, max(0.0, exp.highlight_clip_ratio - 0.04) * 2.2)
    crush_pen = min(0.35, max(0.0, exp.shadow_crush_ratio - 0.12) * 1.4)
    dr_pen = 0.12 if exp.dynamic_range_stops < 1.5 else 0.0
    s_exposure = _clamp01(1.0 - ev_pen - clip_pen - crush_pen - dr_pen)

    if abs(exp.estimated_exposure_ev_delta) >= 0.35 and intent.lighting_mood != "stylised":
        code = "UNDEREXPOSED" if exp.estimated_exposure_ev_delta > 0 else "OVEREXPOSED"
        issues.append(
            VisionIssue(
                code=code,
                severity="warning",
                category="exposure",
                message=f"Exposure offset {exp.estimated_exposure_ev_delta:+.2f} EV (linear log-mean={exp.linear_luma_log_mean:.3f})",
                metric_value=exp.estimated_exposure_ev_delta,
                threshold=0.35,
                fixable_by_vision=True,
                recommended_action="post_correct",
                prompt_feedback="Balanced natural exposure without crushed shadows or blown highlights.",
            )
        )
    if exp.highlight_clip_ratio > 0.18:
        issues.append(
            VisionIssue(
                code="CLIPPED_HIGHLIGHTS",
                severity="warning",
                category="exposure",
                message=f"Clipped highlights cover {exp.highlight_clip_ratio * 100:.1f}% of pixels",
                metric_value=exp.highlight_clip_ratio,
                threshold=0.18,
                fixable_by_vision=exp.highlight_clip_ratio < 0.40,
                recommended_action="post_correct" if exp.highlight_clip_ratio < 0.40 else "regenerate",
                prompt_feedback="Soft studio highlight roll-off, avoid overexposed blown-out regions.",
            )
        )
    if exp.linear_luma_mean < 0.004 or exp.dynamic_range_stops < 0.25:
        issues.append(
            VisionIssue(
                code="NEAR_BLANK_OR_SOLID_FRAME",
                severity="error" if exp.linear_luma_mean < 0.0015 else "warning",
                category="exposure",
                message=f"Near-blank or flat frame (mean luma={exp.linear_luma_mean:.4f}, DR={exp.dynamic_range_stops:.2f} stops)",
                metric_value=exp.linear_luma_mean,
                threshold=0.004,
                fixable_by_vision=False,
                recommended_action="regenerate",
                prompt_feedback="Ensure visible well-lit scene content across the full frame.",
            )
        )

    # 2. Lighting & color score
    cast_pen = (
        min(0.40, max(0.0, exp.color_cast_strength - 0.10) * 0.9)
        if intent.color_style == "natural"
        else 0.0
    )
    flicker_pen = min(0.45, max(0.0, exp.diffuse_temporal_flicker - 0.06) * 2.2)
    flip_pen = min(0.30, max(0.0, exp.lighting_dir_flip_deg_max - 65.0) / 220.0)
    s_lighting = _clamp01(1.0 - cast_pen - flicker_pen - flip_pen)

    if intent.color_style == "natural" and exp.color_cast_strength >= 0.16:
        issues.append(
            VisionIssue(
                code="COLOR_CAST",
                severity="warning",
                category="lighting",
                message=f"Unintended chromaticity cast={exp.color_cast_strength:.3f} (R/G={exp.wb_rg_ratio:.2f}, B/G={exp.wb_bg_ratio:.2f})",
                metric_value=exp.color_cast_strength,
                threshold=0.16,
                fixable_by_vision=exp.color_cast_strength <= 0.55,
                recommended_action="post_correct",
                prompt_feedback="Neutral accurate white balance on product and neutral surfaces.",
            )
        )
    if exp.diffuse_temporal_flicker >= 0.14:
        issues.append(
            VisionIssue(
                code="TEMPORAL_FLICKER",
                severity="warning",
                category="lighting",
                message=f"Diffuse illumination flicker={exp.diffuse_temporal_flicker:.3f}",
                metric_value=exp.diffuse_temporal_flicker,
                threshold=0.14,
                fixable_by_vision=exp.diffuse_temporal_flicker < 0.30,
                recommended_action="post_correct" if exp.diffuse_temporal_flicker < 0.30 else "regenerate",
                prompt_feedback="Consistent steady lighting without exposure pumping or flicker.",
            )
        )

    # 3. Geometry & Physics score
    tilt_pen = (
        min(0.35, max(0.0, abs(geo.horizon_tilt_deg) - 1.5) * 0.05 * geo.horizon_confidence)
        if not intent.allow_dutch_angle
        else 0.0
    )
    warp_pen = min(0.65, geo.non_rigid_warp_score * 0.75)
    vp_pen = min(0.20, max(0.0, 0.55 - geo.vanishing_consistency) * 0.4)
    s_geo_phys = _clamp01(1.0 - tilt_pen - warp_pen - vp_pen)

    if not intent.allow_dutch_angle and abs(geo.horizon_tilt_deg) >= 2.0 and geo.horizon_confidence >= 0.45:
        issues.append(
            VisionIssue(
                code="TILTED_HORIZON",
                severity="warning",
                category="geometry",
                message=f"Horizon tilted by {geo.horizon_tilt_deg:+.2f} deg (conf={geo.horizon_confidence:.2f})",
                metric_value=geo.horizon_tilt_deg,
                threshold=2.0,
                fixable_by_vision=abs(geo.horizon_tilt_deg) <= 10.0,
                recommended_action="post_correct" if abs(geo.horizon_tilt_deg) <= 10.0 else "regenerate",
                prompt_feedback="Level horizontal camera alignment with plumb architectural verticals.",
            )
        )
    if geo.physical_status == "likely_impossible":
        issues.append(
            VisionIssue(
                code="GEOMETRY_PHYSICS_IMPOSSIBLE",
                severity="error",
                category="physics",
                message=(
                    f"Multi-witness geometric inconsistency (warp={geo.non_rigid_warp_score:.2f}, "
                    f"p90_reproj={geo.reprojection_p90_px:.1f}px, conf={geo.confidence.combined:.2f})"
                ),
                metric_value=geo.non_rigid_warp_score,
                threshold=0.68,
                fixable_by_vision=False,
                recommended_action="regenerate",
                prompt_feedback="Maintain rigid 3D background geometry and coherent camera parallax without warping.",
            )
        )
    elif geo.non_rigid_warp_score >= 0.45:
        issues.append(
            VisionIssue(
                code="GEOMETRY_WARP",
                severity="warning",
                category="physics",
                message=f"Local non-rigid background warp={geo.non_rigid_warp_score:.2f} (p90_reproj={geo.reprojection_p90_px:.1f}px)",
                metric_value=geo.non_rigid_warp_score,
                threshold=0.45,
                fixable_by_vision=False,
                recommended_action="local_inpaint",
                prompt_feedback="Keep rigid structures stable across camera motion.",
            )
        )

    # 4. Composition & Framing score
    target_ar = parse_aspect_ratio(intent.target_aspect_ratio, media_info.aspect_ratio)
    ar_mismatch = abs(media_info.aspect_ratio - target_ar) / max(target_ar, 1e-4)

    sharp_factor = min(1.0, math.log1p(max(0.0, comp.sharpness_laplacian)) / math.log1p(120.0))
    # VIS-011: grid placement is advisory and judged against declared framing intent, never a universal rule
    grid_best = framing_fit(comp, intent)
    base_comp = 0.45 * grid_best + 0.25 * sharp_factor + 0.15 * comp.leading_lines_score + 0.15
    cut_pen = min(0.45, comp.subject_edge_cut_ratio * 0.8)
    lb_pen = min(0.35, comp.letterbox_border_ratio * 1.4)
    ar_pen = min(0.40, ar_mismatch * 0.7) if ar_mismatch > 0.03 else 0.0
    s_composition = _clamp01(base_comp - cut_pen - lb_pen - ar_pen)

    if comp.letterbox_border_ratio >= 0.06:
        issues.append(
            VisionIssue(
                code="LETTERBOX_BORDERS",
                severity="warning",
                category="composition",
                message=f"Dead letterbox/pillarbox bars occupy {comp.letterbox_border_ratio * 100:.1f}% of frame",
                metric_value=comp.letterbox_border_ratio,
                threshold=0.06,
                fixable_by_vision=True,
                recommended_action="post_correct",
                prompt_feedback="Full-bleed framing with zero black cinema bars or borders.",
            )
        )
    if ar_mismatch > 0.04:
        issues.append(
            VisionIssue(
                code="ASPECT_RATIO_MISMATCH",
                severity="warning",
                category="composition",
                message=f"Aspect ratio {media_info.aspect_ratio:.3f} differs from target {target_ar:.3f}",
                metric_value=ar_mismatch,
                threshold=0.04,
                fixable_by_vision=True,
                recommended_action="post_correct",
                prompt_feedback=f"Compose natively for {intent.target_aspect_ratio} aspect ratio.",
            )
        )
    if comp.subject_edge_cut_ratio >= 0.25:
        issues.append(
            VisionIssue(
                code="SUBJECT_EDGE_CLIP",
                severity="warning",
                category="composition",
                message=f"Protected subject/face near frame boundary (cut_ratio={comp.subject_edge_cut_ratio:.2f})",
                metric_value=comp.subject_edge_cut_ratio,
                threshold=0.25,
                fixable_by_vision=False,
                recommended_action="regenerate",
                prompt_feedback="Leave comfortable headroom and margin around the hero subject and text.",
            )
        )
    if comp.sharpness_laplacian < 18.0:
        issues.append(
            VisionIssue(
                code="LOW_SHARPNESS",
                severity="warning",
                category="composition",
                message=f"Blurry or low-detail imagery (Laplacian variance={comp.sharpness_laplacian:.1f})",
                metric_value=comp.sharpness_laplacian,
                threshold=18.0,
                fixable_by_vision=False,
                recommended_action="regenerate",
                prompt_feedback="Crisp tack-sharp focus on the hero subject.",
            )
        )

    # 5. Stability & Motion score
    shake_pen = (
        min(0.45, max(0.0, stab.camera_shake_rms_px - 1.8) * 0.045)
        if intent.camera_motion_intent not in {"handheld", "dynamic"}
        else 0.0
    )
    frozen_pen = min(0.50, max(0.0, stab.frozen_frame_ratio - 0.35) * 0.80) if media_info.kind == "video" else 0.0
    jump_pen = min(0.30, stab.jump_cut_spikes * 0.08)
    dur_pen = 0.0
    if plan_duration_s and media_info.kind == "video" and plan_duration_s > 0:
        rel_dur_err = abs(media_info.duration_s - plan_duration_s) / plan_duration_s
        if rel_dur_err > 0.35:
            dur_pen = min(0.35, (rel_dur_err - 0.35) * 0.6)

    s_stability = _clamp01(1.0 - shake_pen - frozen_pen - jump_pen - dur_pen)

    if intent.camera_motion_intent not in {"handheld", "dynamic"} and stab.camera_shake_rms_px >= 2.5:
        issues.append(
            VisionIssue(
                code="EXCESSIVE_SHAKE",
                severity="warning",
                category="stability",
                message=f"High-frequency camera jitter={stab.camera_shake_rms_px:.2f}px RMS",
                metric_value=stab.camera_shake_rms_px,
                threshold=2.5,
                fixable_by_vision=stab.camera_shake_rms_px <= 18.0,
                recommended_action="post_correct" if stab.camera_shake_rms_px <= 18.0 else "regenerate",
                prompt_feedback="Smooth tripod or gimbal camera movement without jitter.",
            )
        )
    if media_info.kind == "video" and media_info.frame_count >= 12 and stab.frozen_frame_ratio >= 0.88:
        issues.append(
            VisionIssue(
                code="STATIC_FROZEN_VIDEO",
                severity="warning",
                category="stability",
                message=f"Video is {stab.frozen_frame_ratio * 100:.0f}% static/frozen frames",
                metric_value=stab.frozen_frame_ratio,
                threshold=0.88,
                fixable_by_vision=False,
                recommended_action="regenerate",
                prompt_feedback="Include natural subject motion and purposeful camera movement.",
            )
        )

    # 6. Continuity score
    if cont.reference_compared:
        s_continuity = _clamp01(1.0 - min(0.5, cont.luma_delta_vs_ref * 1.5) - min(0.4, cont.wb_cast_delta_vs_ref * 0.9))
    else:
        s_continuity = 1.0

    # Weighted geometric mean across active vision sub-dimensions
    weights = [
        (s_exposure, 0.22),
        (s_lighting, 0.16),
        (s_geo_phys, 0.24),
        (s_composition, 0.20),
        (s_stability, 0.18),
    ]
    overall = math.exp(sum(w * math.log(max(0.05, s)) for s, w in weights))
    scores = VisionScores(
        exposure=s_exposure,
        lighting=s_lighting,
        geometry_physics=s_geo_phys,
        composition=s_composition,
        stability=s_stability,
        continuity=s_continuity,
        overall=_clamp01(overall),
    )
    return scores, issues


def analyze_media(
    candidate: CandidateMedia,
    intent: CinematographyIntent | None = None,
    options: VisionOptions | None = None,
    plan_duration_s: float | None = None,
    tracking_observations: Iterable[Any] | None = None,
) -> tuple[VisionReport, list[dict[str, Any]]]:
    """Run full Physics, Lighting, Geometry & Computational Cinematography analysis + ShotPlan."""
    t0 = time.perf_counter()
    intent = intent or CinematographyIntent()
    options = options or VisionOptions()
    tool_calls_raw: list[dict[str, Any]] = []

    t_probe = time.perf_counter()
    info = probe_media(candidate.path, kind=candidate.kind)
    sampling: dict[str, Any] = {}
    frames_rgb, timestamps_s, frame_indices, _ = sample_media_frames(
        info,
        max_frames=options.max_frames,
        analysis_max_dim=options.analysis_max_dim,
        report=sampling,
    )
    info = info.model_copy(update={"sampled_frames": int(frames_rgb.shape[0]), "sampling": sampling})
    probe_ms = int(round((time.perf_counter() - t_probe) * 1000))
    tool_calls_raw.append(
        {
            "tool": "ffprobe+opencv.sample",
            "arguments": {"path": candidate.path, "max_frames": options.max_frames},
            "result": {
                "kind": info.kind,
                "size": [info.width, info.height],
                "fps": info.fps,
                "duration_s": info.duration_s,
                "sampled_frames": info.sampled_frames,
                "sampling": sampling,
            },
            "duration_ms": probe_ms,
        }
    )

    manifest_summary: ManifestIngestionSummary = ingest_tracking_manifest(
        tracking_observations,
        info.width,
        info.height,
        frame_indices,
    )
    all_regions = list(candidate.subject_regions) + manifest_summary.regions

    shots = detect_shots(frames_rgb, timestamps_s, frame_indices)
    lb_bbox, lb_ratio = detect_letterbox_bbox(frames_rgb, info.width, info.height)

    imp_maps, per_frame_boxes = build_importance_maps(frames_rgb, all_regions)
    exp_metrics, raw_evs, raw_wbs = analyze_exposure_and_lighting(frames_rgb, shots, frame_indices, intent)
    geo_metrics, violations, transforms, frame_diffs, jump_spikes = analyze_geometry_and_motion(
        frames_rgb=frames_rgb,
        timestamps_s=timestamps_s,
        frame_indices=frame_indices,
        shots=shots,
        specular_fraction=exp_metrics.specular_fraction,
        lighting_flip_max=exp_metrics.lighting_dir_flip_deg_max,
        diffuse_flicker=exp_metrics.diffuse_temporal_flicker,
        intent=intent,
        foreground_boxes=per_frame_boxes,
    )
    comp_metrics, stab_metrics = analyze_composition_and_stability(
        frames_rgb=frames_rgb,
        importance_maps=imp_maps,
        per_frame_boxes=per_frame_boxes,
        letterbox_bbox=lb_bbox,
        letterbox_ratio=lb_ratio,
        interframe_transforms=transforms,
        frame_luma_diffs=frame_diffs,
        jump_spikes=jump_spikes,
        shots=shots,
    )
    cont_metrics = analyze_continuity(
        frames_rgb=frames_rgb,
        exp_metrics=exp_metrics,
        sharpness=comp_metrics.sharpness_laplacian,
        reference_paths=candidate.reference_paths,
    )

    if options.enable_fal_escalation and info.kind == "image":
        t_fal = time.perf_counter()
        fal_res = probe_fal_keyframe_geometry(info.path)
        if fal_res is not None:
            tool_calls_raw.append(
                {
                    "tool": "fal-ai/moge-3",
                    "arguments": {"image_path": info.path},
                    "result": {"keys": list(fal_res.keys())[:8]},
                    "duration_ms": int(round((time.perf_counter() - t_fal) * 1000)),
                }
            )

    measurements = VisionMeasurements(
        exposure_lighting=exp_metrics,
        geometry_physics=geo_metrics,
        composition=comp_metrics,
        stability_motion=stab_metrics,
        continuity=cont_metrics,
    )
    scores, issues = _compute_scores_and_issues(info, measurements, intent, plan_duration_s=plan_duration_s)

    shot_plan = plan_shot_corrections(
        media_info=info,
        timestamps_s=timestamps_s,
        frame_indices=frame_indices,
        shots=shots,
        importance_maps=imp_maps,
        per_frame_boxes=per_frame_boxes,
        exp_metrics=exp_metrics,
        raw_evs=raw_evs,
        raw_wb_gains=raw_wbs,
        geo_metrics=geo_metrics,
        comp_metrics=comp_metrics,
        stab_metrics=stab_metrics,
        interframe_transforms=transforms,
        intent=intent,
        options=options,
    )

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    trace_step = {
        "id": f"vision-{candidate.asset_id}",
        "name": "vision.analyze",
        "model": None,
        "inputs": {"asset_id": candidate.asset_id, "path": candidate.path},
        "prompt": None,
        "tool_calls": tool_calls_raw,
        "outputs": {
            "physical_status": geo_metrics.physical_status,
            "scores": scores.model_dump(),
            "issue_codes": [i.code for i in issues],
            "planned_ops": list(shot_plan.operations),
        },
        "duration_ms": elapsed_ms,
    }

    report = VisionReport(
        asset_id=candidate.asset_id,
        shot_id=candidate.shot_id,
        media_info=info,
        physical_status=geo_metrics.physical_status,
        measurements=measurements,
        constraint_violations=violations,
        issues=issues,
        scores=scores,
        plan=shot_plan,
        correction=None,
        duration_ms=elapsed_ms,
        trace_step=trace_step,
    )
    return report, tool_calls_raw


def evaluate_and_correct(
    candidate: CandidateMedia,
    intent: CinematographyIntent | None = None,
    options: VisionOptions | None = None,
) -> VisionReport:
    """Standalone analyze + optional deterministic correction + mandatory re-verification pass (Doc 5)."""
    intent = intent or CinematographyIntent()
    options = options or VisionOptions()
    report, tool_calls_raw = analyze_media(candidate, intent=intent, options=options)

    if not options.apply_corrections or report.plan is None or not report.plan.operations:
        return report.model_copy(
            update={
                "correction": CorrectionResult(
                    applied=False,
                    accepted=False,
                    output_path=None,
                    effective_path=candidate.path,
                    operations_applied=[],
                    plan_summary={"reason": "no_corrections_requested_or_needed"},
                )
            }
        )

    src_p = Path(candidate.path)
    out_dir = Path(options.output_dir) if options.output_dir else src_p.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = ".mp4" if report.media_info.kind == "video" else (src_p.suffix or ".png")
    out_path = out_dir / f"{src_p.stem}.vision_corrected{ext}"

    render_tc = render_plan(report.media_info, report.plan, out_path)
    tool_calls_raw.append(render_tc)

    verification: CorrectionVerification | None = None
    accepted = True
    if options.verify_corrections:
        post_cand = CandidateMedia(
            asset_id=f"{candidate.asset_id}-post",
            kind=report.media_info.kind,
            path=str(out_path),
            shot_id=candidate.shot_id,
            iteration=candidate.iteration + 1,
            reference_paths=candidate.reference_paths,
        )
        post_rep, _ = analyze_media(
            post_cand,
            intent=intent,
            options=options.model_copy(update={"apply_corrections": False}),
        )
        pre_high = {i.code for i in report.issues if i.severity == "error"}
        post_high = {i.code for i in post_rep.issues if i.severity == "error"}
        new_high = sorted(post_high - pre_high)

        # VIS-007: adopt only a verified improvement of the targeted defects - a targeted issue resolved (or the
        # requested output geometry reached), no new high-severity issue and no score decrease at all
        structural_op = bool({"reframe", "deletterbox"} & set(report.plan.operations))
        targeted = {i.code for i in report.issues if i.fixable_by_vision}
        resolved = sorted(targeted - {i.code for i in post_rep.issues})
        geometry_reached = structural_op and (post_rep.media_info.width, post_rep.media_info.height) == (
            report.plan.target_width, report.plan.target_height)
        improved = bool(resolved) or geometry_reached
        score_ok = post_rep.scores.overall >= report.scores.overall
        accepted = (len(new_high) == 0) and score_ok and improved
        reason = (
            f"accepted: resolved={resolved or 'geometry'}; post_score={post_rep.scores.overall:.3f} vs "
            f"pre_score={report.scores.overall:.3f}"
            if accepted
            else (f"rejected (rollback to original): post_score={post_rep.scores.overall:.3f} vs "
                  f"{report.scores.overall:.3f}, new_errors={new_high}, targeted_resolved={resolved}")
        )
        verification = CorrectionVerification(
            verified=True,
            pre_overall_score=report.scores.overall,
            post_overall_score=post_rep.scores.overall,
            pre_issue_codes=[i.code for i in report.issues],
            post_issue_codes=[i.code for i in post_rep.issues],
            new_high_severity_issues=new_high,
            accepted=accepted,
            reason=reason,
        )

    corr = CorrectionResult(
        applied=True,
        accepted=accepted,
        output_path=str(out_path),
        effective_path=str(out_path) if accepted else candidate.path,
        operations_applied=list(report.plan.operations),
        plan_summary={
            "target_size": [report.plan.target_width, report.plan.target_height],
            "mean_exposure_ev": report.plan.mean_exposure_ev,
            "mean_wb_gains": list(report.plan.mean_wb_gains),
            "mean_horizon_correction_deg": report.plan.mean_horizon_correction_deg,
        },
        verification=verification,
    )
    updated_trace = dict(report.trace_step)
    updated_trace["tool_calls"] = tool_calls_raw
    updated_trace["outputs"] = {**updated_trace.get("outputs", {}), "correction": corr.model_dump()}
    return report.model_copy(update={"correction": corr, "trace_step": updated_trace})


# ── core/ integration contracts (Nikolay's core.modules loader) ───────────────────────────────


NO_STABILIZE_INTENTS = {"handheld", "dynamic"}


def _motion_intent(camera_text: str) -> str:
    cam = (camera_text or "").lower()
    if "handheld" in cam:
        return "handheld"
    if any(k in cam for k in ("static", "locked", "tripod")):
        return "static"
    if any(k in cam for k in ("smooth", "dolly", "gimbal", "orbit", "pan")):
        return "smooth"
    return "any"


def _shot_intents(plan: Plan | None, candidate: Any = None, media_duration_s: float | None = None) -> list[dict]:
    """VIS-010: each shot's own camera intent, placed on the delivered cut (VIS-017: rendered tick boundaries when
    the render report carries a timeline, else plan durations scaled to the media - labelled approximate)."""
    if plan is None or not plan.shots:
        return []
    spans = rendered_spans(candidate) if candidate is not None else None
    localization = "rendered_timeline"
    if not spans:
        spans = approximate_spans(plan, media_duration_s or plan.duration_s or 0.0)
        localization = "plan_scaled_approximation"
    where = {sp["shot_id"]: sp for sp in spans}
    out = []
    for shot in plan.shots:
        sp = where.get(shot.shot_id)
        out.append({"shot_id": shot.shot_id, "camera_motion_intent": _motion_intent(shot.camera),
                    "start_s": round(sp["start_s"], 3) if sp else None,
                    "end_s": round(sp["end_s"], 3) if sp else None,
                    "localization": localization if sp else "not_in_render"})
    return out


def _intent_from_plan(plan: Plan | None) -> CinematographyIntent:
    if plan is None:
        return CinematographyIntent()
    style_low = (plan.style or "").lower()
    cam_text = " ".join(s.camera.lower() for s in plan.shots)

    mood = "neutral"
    if any(k in style_low for k in ("low-key", "low key", "noir", "dark")):
        mood = "low_key"
    elif any(k in style_low for k in ("moody", "dramatic", "chiaroscuro")):
        mood = "moody"
    elif any(k in style_low for k in ("high-key", "high key", "bright", "airy")):
        mood = "high_key"

    color = "natural"
    if any(k in style_low for k in ("monochrome", "black and white", "b&w")):
        color = "monochrome"
    elif "warm" in style_low or "golden hour" in style_low:
        color = "warm"
    elif "cool" in style_low or "cyber" in style_low:
        color = "cool"

    # Clip-wide corrections (one stabilization pass over the whole cut) are admitted only when EVERY shot permits
    # them: one handheld shot keeps the whole clip unstabilized rather than flattening its intended motion (VIS-010).
    per_shot = [_motion_intent(s.camera) for s in plan.shots]
    motion_intent = next((m for m in ("handheld", "static", "smooth") if m in per_shot), "any")

    allow_dutch = "dutch" in style_low or "dutch" in cam_text or "tilted" in cam_text
    framing_text = style_low + " " + cam_text + " " + " ".join(s.description.lower() for s in plan.shots)
    framing = "any"
    if any(k in framing_text for k in ("off-center", "off-centre", "off center", "off centre",
                                       "negative space", "asymmetric")):     # before "centered"/"symmetric"
        framing = "off_center"
    elif any(k in framing_text for k in ("symmetric", "symmetrical", "symmetry", "centered", "centred",
                                         "center-framed", "centre-framed")):
        framing = "symmetric"

    return CinematographyIntent(
        target_aspect_ratio=plan.aspect_ratio,
        lighting_mood=mood,  # type: ignore[arg-type]
        color_style=color,  # type: ignore[arg-type]
        camera_motion_intent=motion_intent,  # type: ignore[arg-type]
        allow_dutch_angle=allow_dutch,
        framing_intent=framing,  # type: ignore[arg-type]
    )


def _localize_candidate_asset(candidate: CoreCandidate, workdir: Path) -> tuple[Path, list[ToolCall]]:
    uri = candidate.asset_uri
    tcs: list[ToolCall] = []
    if uri.startswith(("http://", "https://")):
        workdir.mkdir(parents=True, exist_ok=True)
        suffix = Path(uri.split("?", 1)[0]).suffix or (".mp4" if candidate.kind == "video" else ".png")
        local_p = workdir / f"dl-{candidate.candidate_id}{suffix}"
        if not local_p.exists():
            from core.execution import current_deadline
            from core.fetch import fetch, safe_url
            t0 = time.perf_counter()
            fetch(uri, local_p, deadline=current_deadline(), timeout_s=180.0)   # VIS-008: bounded, allowlisted
            tcs.append(
                ToolCall(
                    tool="http.download",
                    arguments={"url": safe_url(uri)},                              # signature never traced
                    result={"path": str(local_p), "bytes": local_p.stat().st_size},
                    duration_ms=int(round((time.perf_counter() - t0) * 1000)),
                    cost_usd=0.0,
                )
            )
        return local_p, tcs
    return Path(uri), tcs


def measure(
    *,
    candidate: CoreCandidate,
    plan: Plan,
    parent: CoreCandidate | None = None,
    workdir: Path,
    **kw: Any,
) -> VisualReport:
    """Core entry point: measure ``candidate`` against ``plan`` and return ``core.schemas.VisualReport``."""
    work = Path(workdir)
    try:
        local_path, dl_calls = _localize_candidate_asset(candidate, work)
    except Exception as exc:
        return VisualReport(
            candidate_id=candidate.candidate_id,
            checks=[
                VisualCheck(
                    name="geometry",
                    score=0.0,
                    severity="fail",
                    confidence=1.0,
                    evidence=f"Asset download failed: {exc}",
                )
            ],
            producer="vision",
        )

    if not local_path.exists():
        return VisualReport(
            candidate_id=candidate.candidate_id,
            checks=[
                VisualCheck(
                    name="geometry",
                    score=0.0,
                    severity="fail",
                    confidence=1.0,
                    evidence=f"Candidate asset missing on disk: {local_path}",
                )
            ],
            tool_calls=dl_calls,
            producer="vision",
        )

    ref_paths: list[str] = []
    if parent is not None and parent.asset_uri and not parent.asset_uri.startswith(("http://", "https://")):
        if Path(parent.asset_uri).exists():
            ref_paths.append(parent.asset_uri)

    intent = _intent_from_plan(plan)
    cand_kind = "image" if candidate.kind == "image" else "video"
    params = candidate.params or {}
    shot_spans = rendered_spans(candidate)          # VIS-017: actual tick boundaries when rendered
    tracking_obs = list(kw.get("tracking_manifest") or params.get("tracking_manifest") or []) + list(
        kw.get("subject_regions") or params.get("subject_regions") or []
    )
    tracking_obs_arg = tracking_obs if tracking_obs else None
    v_cand = CandidateMedia(
        asset_id=candidate.candidate_id,
        kind=cand_kind,
        path=str(local_path),
        iteration=candidate.round,
        reference_paths=ref_paths,
    )
    try:
        rep, raw_tcs = analyze_media(
            v_cand,
            intent=intent,
            options=VisionOptions(apply_corrections=False),
            plan_duration_s=plan.duration_s,
            tracking_observations=tracking_obs_arg,
        )
    except Exception as exc:
        return VisualReport(
            candidate_id=candidate.candidate_id,
            checks=[
                VisualCheck(
                    name="geometry",
                    score=0.0,
                    severity="fail",
                    confidence=1.0,
                    evidence=f"Unreadable/corrupt media ({type(exc).__name__}: {exc})",
                )
            ],
            tool_calls=dl_calls,
            producer="vision",
        )

    m = rep.measurements
    exp = m.exposure_lighting
    geo = m.geometry_physics
    comp = m.composition
    stab = m.stability_motion

    # Track semantic identity-risk rejections from Kristina's manifest if provided
    id_risk_count = 0
    tracked_ok_count = 0
    if tracking_obs_arg:
        _, _, sample_idxs, _ = sample_media_frames(rep.media_info, max_frames=24, analysis_max_dim=160)
        ing = ingest_tracking_manifest(tracking_obs_arg, rep.media_info.width, rep.media_info.height, sample_idxs)
        id_risk_count = ing.rejected_identity_risk
        tracked_ok_count = ing.accepted_tracked

    target_ar = parse_aspect_ratio(plan.aspect_ratio, rep.media_info.aspect_ratio)
    ar_err = abs(rep.media_info.aspect_ratio - target_ar) / max(target_ar, 1e-4)
    framing_score = _clamp01(
        1.0
        - min(0.45, ar_err * 0.8)
        - min(0.35, comp.letterbox_border_ratio * 1.5)
        - min(0.40, comp.subject_edge_cut_ratio * 0.9)
    )

    dur_err = (
        abs(rep.media_info.duration_s - plan.duration_s) / max(plan.duration_s, 1e-3)
        if rep.media_info.kind == "video" and plan.duration_s > 0
        else 0.0
    )
    id_risk_pen = min(0.25, id_risk_count * 0.05) if id_risk_count > 0 else 0.0
    motion_score = _clamp01(
        1.0
        - (min(0.50, max(0.0, stab.frozen_frame_ratio - 0.35) * 0.80) if rep.media_info.kind == "video" else 0.0)
        - min(0.30, stab.jump_cut_spikes * 0.1)
        - (min(0.35, (dur_err - 0.35) * 0.6) if dur_err > 0.35 else 0.0)
        - id_risk_pen
    )

    # Separate pure geometry (horizon/plumb/VP) from physical consistency (reprojection/warp/lighting)
    geom_only_score = _clamp01(
        1.0
        - (
            min(0.40, max(0.0, abs(geo.horizon_tilt_deg) - 1.5) * 0.06 * geo.horizon_confidence)
            if not intent.allow_dutch_angle
            else 0.0
        )
        - min(0.25, max(0.0, geo.vertical_plumb_dev_deg - 4.0) * 0.025)
    )
    physics_only_score = _clamp01(
        0.7 * rep.scores.geometry_physics + 0.3 * rep.scores.lighting
    )
    comp_score_final = rep.scores.composition
    vlm_defect_notes = ""
    vlm_severe_slop = False
    slop_checks: list[VisualCheck] = []
    # Optional hosted 2.5D MoGe-3 escalation & Contact-Sheet VLM slop/typography critic on real candidates
    is_real_cand = not (candidate.producer or "").startswith(("stub", "test"))
    # remote critics only through the run's ProviderGateway (authorization + spending limit enforced there)
    from .fal_geometry import remote_available
    allow_remote = remote_available() and (is_real_cand or bool(kw.get("enable_remote_critics")))
    if allow_remote:
        frames_vlm, ts_vlm, _, _ = sample_media_frames(rep.media_info, max_frames=12, analysis_max_dim=512)
        if 0.30 <= geo.non_rigid_warp_score <= 0.72 and os.environ.get("SLON_VISION_MOGE3", "1") != "0":
            moge_tc = escalate_shot_geometry_moge(frames_vlm, work, tag=candidate.candidate_id[:8])
            if moge_tc is not None:
                raw_tcs.append(moge_tc)
                fov_delta = moge_tc.get("result", {}).get("fov_delta_deg")      # None = < 2 measurements
                if fov_delta is not None and float(fov_delta) > 18.0 and intent.camera_motion_intent != "dynamic":
                    geom_only_score = _clamp01(geom_only_score - 0.15)

        vlm_res = None
        if (
            rep.media_info.kind == "video"
            and plan.shots
            and rep.media_info.duration_s > 0
            and os.environ.get("SLON_VISION_SHOT_SLOP", "1") != "0"
        ):
            # One row per planned shot (2 frames each): lets the critic judge and target shots individually.
            try:
                if shot_spans:
                    by_id = {sp["shot_id"]: (sp["start_s"], sp["end_s"]) for sp in shot_spans}
                    wins = [by_id.get(s.shot_id) for s in plan.shots]
                    win_source = "rendered_timeline"
                else:
                    wins = shot_windows([s.duration_s for s in plan.shots], rep.media_info.duration_s)
                    win_source = "plan_scaled_approximation"
                shot_frames = []
                for s, win in zip(plan.shots, wins):
                    if win is None:                       # shot absent from the delivered cut
                        continue
                    w0, w1 = win
                    span = w1 - w0
                    shot_frames.append(
                        (s.shot_id, sample_frames_at(rep.media_info, [w0 + 0.3 * span, w0 + 0.75 * span], 512))
                    )
                vlm_res = run_vlm_shot_slop_critic(
                    shot_frames,
                    work / f"shotgrid-{candidate.candidate_id[:10]}.jpg",
                    style=plan.style or plan.format,
                )
                shot_windows_map = {s.shot_id: win for s, win in zip(plan.shots, wins) if win is not None}
            except Exception:
                vlm_res = None
        if vlm_res is None:
            vlm_res = run_vlm_contact_sheet_critic(
                frames_rgb=frames_vlm,
                timestamps_s=ts_vlm,
                contact_sheet_path=work / f"contact-{candidate.candidate_id[:10]}.jpg",
                style=plan.style or plan.format,
            )
        if vlm_res is not None:
            raw_tcs.append(vlm_res.tool_call)
            if "error" not in vlm_res.tool_call.get("result", {}):
                # Note: on-screen text OCR of PLANNED captions is owned by Nikolay's textcheck/;
                # vision judges in-scene lettering, anatomy, plastic look and cross-shot consistency.
                # only measured values contribute; a missing VLM field is not a pass (VIS-003/004)
                if vlm_res.physical_plausibility is not None:
                    physics_only_score = _clamp01(0.65 * physics_only_score + 0.35 * vlm_res.physical_plausibility)
                if vlm_res.composition_appeal is not None:
                    comp_score_final = _clamp01(0.70 * comp_score_final + 0.30 * vlm_res.composition_appeal)
                vlm_severe_slop = bool(vlm_res.severe_slop)
                if vlm_res.defects:
                    vlm_defect_notes = " | vlm: " + "; ".join(vlm_res.defects[:3])
                if vlm_res.shots:
                    shot_scores = [s["score"] for s in vlm_res.shots]
                    cc = vlm_res.character_consistency          # None = unknown: no consistency credit
                    agg = (0.6 * (sum(shot_scores) / len(shot_scores)) + 0.4 * min(shot_scores)) * (
                        0.85 + 0.15 * cc if cc is not None else 0.85)
                    agg = _clamp01(agg)
                    worst = min(vlm_res.shots, key=lambda s: s["score"])
                    slop_checks.append(
                        VisualCheck(
                            name="slop",
                            score=agg,
                            severity="warn" if agg < 0.65 else "info",
                            confidence=0.7,
                            evidence=(
                                "per-shot "
                                + ", ".join(f"{s['shot_id']}={s['score']:.2f}" for s in vlm_res.shots)
                                + f"; character_consistency={cc:.2f}; worst {worst['shot_id']}: "
                                + ("; ".join(worst["issues"]) or "n/a")
                            ),
                        )
                    )
                    for s in vlm_res.shots:
                        if s["score"] >= 0.6:
                            continue
                        fix = s["fix"]
                        if any(k in " ".join(s["issues"]).lower() for k in ("letter", "text", "spell", "gibberish", "label")):
                            fix = (
                                "no readable text anywhere in the scene: blank sign, plain unlabeled packaging, "
                                "no logos or lettering. " + fix
                            )
                        win = shot_windows_map.get(s["shot_id"]) if "shot_windows_map" in locals() else None
                        slop_checks.append(
                            VisualCheck(
                                name=f"slop:{s['shot_id']}",
                                score=s["score"],
                                severity="warn",
                                confidence=0.7,
                                evidence=f"{'; '.join(s['issues'])}. FIX: {fix}",
                                region={"t_start_s": round(win[0], 2), "t_end_s": round(win[1], 2),
                                        "localization": win_source} if win else None,
                            )
                        )

    def _sev(score: float, hard_fail: bool = False) -> str:
        if hard_fail:
            return "fail"
        if score < 0.65:
            return "warn"
        return "info"

    is_blank_fail = exp.linear_luma_mean < 0.0012 and exp.dynamic_range_stops < 0.15
    # Reserve nuclear 'fail' gate on physics strictly for VLM-confirmed severe slop + low physical score;
    # deterministic warp alone uses 'warn' so dynamic 3D parallax never zeroes Q on a good commercial.
    is_physics_fail = bool(vlm_severe_slop and physics_only_score < 0.40)

    geom_conf = round(max(0.45, geo.horizon_confidence if abs(geo.horizon_tilt_deg) > 0.5 else 0.85), 4)
    phys_conf = round(float(geo.confidence.combined), 4)
    stab_conf = round(0.9 if rep.media_info.kind == "video" and rep.media_info.sampled_frames >= 4 else 0.75, 4)
    manifest_note = (
        f", tracked_obs={tracked_ok_count}, id_risk_rejected={id_risk_count}"
        if tracking_obs_arg is not None
        else ""
    )

    checks: list[VisualCheck] = [
        VisualCheck(
            name="composition",
            score=comp_score_final,
            severity=_sev(comp_score_final),  # type: ignore[arg-type]
            confidence=0.88,
            evidence=(
                f"advisory (heuristic, uncalibrated): framing_intent={intent.framing_intent}, "
                f"framing_fit={framing_fit(comp, intent):.2f}, "
                f"thirds={comp.rule_of_thirds_score:.2f}, golden={comp.golden_ratio_score:.2f}, "
                f"symmetry={comp.vertical_symmetry_score:.2f}, leading_lines={comp.leading_lines_score:.2f}, "
                f"sharpness={comp.sharpness_laplacian:.1f}{vlm_defect_notes}"
            ),
        ),
        VisualCheck(
            name="exposure",
            score=0.0 if is_blank_fail else rep.scores.exposure,
            severity=_sev(rep.scores.exposure, hard_fail=is_blank_fail),  # type: ignore[arg-type]
            confidence=0.95,
            evidence=(
                f"ev_delta={exp.estimated_exposure_ev_delta:+.2f}, luma_mean={exp.linear_luma_mean:.3f}, "
                f"clip_hi={exp.highlight_clip_ratio * 100:.1f}%, crush_lo={exp.shadow_crush_ratio * 100:.1f}%, "
                f"wb_cast={exp.color_cast_strength:.2f}, flicker={exp.diffuse_temporal_flicker:.3f}"
            ),
        ),
        VisualCheck(
            name="framing",
            score=framing_score,
            severity=_sev(framing_score),  # type: ignore[arg-type]
            confidence=0.94,
            evidence=(
                f"size={rep.media_info.width}x{rep.media_info.height} (ar={rep.media_info.aspect_ratio:.2f} vs "
                f"target={plan.aspect_ratio}), letterbox={comp.letterbox_border_ratio * 100:.1f}%, "
                f"edge_cut={comp.subject_edge_cut_ratio:.2f}"
            ),
            region={"bbox": list(comp.letterbox_active_bbox)} if comp.letterbox_border_ratio > 0.04 else None,
        ),
        VisualCheck(
            name="stability",
            score=rep.scores.stability,
            severity=_sev(rep.scores.stability),  # type: ignore[arg-type]
            confidence=stab_conf,
            evidence=(
                f"shake_rms={stab.camera_shake_rms_px:.2f}px, rot_jitter={stab.camera_rotation_jitter_deg:.2f}deg, "
                f"jerk={stab.camera_jerk_score:.2f}"
            ),
        ),
        VisualCheck(
            name="geometry",
            score=geom_only_score,
            severity=_sev(geom_only_score),  # type: ignore[arg-type]
            confidence=geom_conf,
            evidence=(
                f"horizon_tilt={geo.horizon_tilt_deg:+.2f}deg (conf={geo.horizon_confidence:.2f}), "
                f"vert_plumb_dev={geo.vertical_plumb_dev_deg:.2f}deg, vp_consistency={geo.vanishing_consistency:.2f}"
            ),
        ),
        VisualCheck(
            name="physics",
            score=physics_only_score,
            severity=_sev(physics_only_score, hard_fail=is_physics_fail),  # type: ignore[arg-type]
            confidence=phys_conf,
            evidence=(
                f"status={geo.physical_status} (conf={geo.confidence.combined:.2f}), "
                f"reproj_med={geo.reprojection_median_px:.2f}px, warp={geo.non_rigid_warp_score:.2f}, "
                f"specular_frac={exp.specular_fraction:.2f}{vlm_defect_notes}"
            ),
        ),
        VisualCheck(
            name="motion",
            score=motion_score,
            severity=_sev(motion_score),  # type: ignore[arg-type]
            confidence=0.92,
            evidence=(
                f"duration={rep.media_info.duration_s:.2f}s (target={plan.duration_s:.1f}s), "
                f"shots_detected={stab.shot_count}, frozen_ratio={stab.frozen_frame_ratio:.2f}, "
                f"jump_spikes={stab.jump_cut_spikes}{manifest_note}"
            ),
        ),
    ]
    checks.extend(slop_checks)

    # Build SuggestedEdits ONLY for issues vision.apply can deterministically improve right now
    suggested_edits: list[SuggestedEdit] = []
    if rep.plan is not None and rep.plan.operations:
        ops = rep.plan.operations
        if "deletterbox" in ops or "reframe" in ops:
            suggested_edits.append(
                SuggestedEdit(
                    op="reframe",
                    params={
                        "target_aspect_ratio": plan.aspect_ratio,
                        "target_size": [rep.plan.target_width, rep.plan.target_height],
                        "active_bbox": list(rep.plan.active_source_bbox),
                    },
                    expected_effect=f"Remove dead borders / reframe smoothly to {plan.aspect_ratio} preserving saliency",
                )
            )
        if "exposure" in ops or "white_balance" in ops:
            suggested_edits.append(
                SuggestedEdit(
                    op="regrade",
                    params={
                        "mean_exposure_ev": rep.plan.mean_exposure_ev,
                        "mean_wb_gains": list(rep.plan.mean_wb_gains),
                    },
                    expected_effect="Normalize linear-light exposure and neutral white balance across shots",
                )
            )
        if "horizon" in ops or "stabilize" in ops:
            suggested_edits.append(
                SuggestedEdit(
                    op="stabilize_and_level",
                    params={
                        "horizon_correction_deg": rep.plan.mean_horizon_correction_deg,
                        "stabilize": "stabilize" in ops,
                    },
                    expected_effect="Smooth camera shake trajectory and level tilted horizon",
                )
            )

    # Slop needs regeneration, not a grade: drop deterministic edits so core routes the fix to creative.
    if any(c.name.startswith("slop") and c.severity != "info" for c in checks):
        suggested_edits = []

    core_tcs = dl_calls + [
        ToolCall(
            tool=tc["tool"],
            arguments=tc.get("arguments", {}),
            result=tc.get("result", {}),
            duration_ms=tc.get("duration_ms"),
            cost_usd=0.0,
        )
        for tc in raw_tcs
    ]

    # VIS-013: these confidences are hand-set (no labelled calibration set exists): say so on every check
    checks = [c.model_copy(update={"confidence_basis": "heuristic_uncalibrated"}) for c in checks]
    return VisualReport(
        candidate_id=candidate.candidate_id,
        checks=checks,
        suggested_edits=suggested_edits,
        edited_asset_uri=None,
        tool_calls=core_tcs,
        producer="vision",
        physical_status=rep.physical_status,
        measurements=rep.measurements.model_dump(),
        shot_plan=rep.plan.model_dump() if rep.plan else None,
        intent=intent.model_dump(),
        intent_by_shot=_shot_intents(plan, candidate, rep.media_info.duration_s),
        sampling_coverage=rep.media_info.sampling,       # VIS-016: suspicious frames + what was not looked at
    )


def apply(
    *,
    candidate: CoreCandidate,
    report: VisualReport | None,
    action: NextAction,
    plan: Plan | None = None,
    workdir: Path,
    **kw: Any,
) -> CoreCandidate:
    """Core entry point: deterministically apply ``vision`` post-corrections and return a new ``Candidate``."""
    t0 = time.perf_counter()
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)

    local_path, dl_calls = _localize_candidate_asset(candidate, work)
    cand_kind = "image" if candidate.kind == "image" else "video"
    info = probe_media(local_path, kind=cand_kind)

    # Recover ShotPlan & intent from VisualReport extra fields or Plan
    extra = getattr(report, "model_extra", None) or {}
    plan_dict = extra.get("shot_plan") if isinstance(extra, dict) else None
    intent_dict = extra.get("intent") if isinstance(extra, dict) else None
    intent = (
        CinematographyIntent.model_validate(intent_dict)
        if intent_dict
        else _intent_from_plan(plan)
    )

    if plan_dict:
        shot_plan = ShotPlan.model_validate(plan_dict)
    else:
        fresh_rep, _ = analyze_media(
            CandidateMedia(asset_id=candidate.candidate_id, kind=cand_kind, path=str(local_path)),
            intent=intent,
        )
        if fresh_rep.plan is None:
            raise UnsupportedVisionRepair("vision produced no correction plan for this candidate")
        shot_plan = fresh_rep.plan

    # VIS-002: execute only what the action admitted; every other transform is neutralised
    ops = admitted_ops(action)
    # VIS-010: stabilization is one clip-wide pass; never applied when any shot's own intent is handheld/dynamic
    by_shot = extra.get("intent_by_shot") if isinstance(extra, dict) else None
    shot_moods = {s.get("camera_motion_intent") for s in by_shot or []} | {
        _motion_intent(s.camera) for s in (plan.shots if plan is not None else [])}
    if shot_moods & NO_STABILIZE_INTENTS:
        ops = ops - {"stabilize"}
    shot_plan, scope = restrict_plan(shot_plan, ops, info)

    ext = ".mp4" if info.kind == "video" else (local_path.suffix or ".png")
    next_round = candidate.round + 1
    out_path = work / f"vision-r{next_round}-{candidate.candidate_id[:8]}{ext}"

    render_tc_raw = render_plan(info, shot_plan, out_path)
    post_info = probe_media(out_path, kind=info.kind)

    all_tcs = dl_calls + [
        ToolCall(
            tool=render_tc_raw["tool"],
            arguments=render_tc_raw["arguments"],
            result=render_tc_raw["result"],
            duration_ms=render_tc_raw["duration_ms"],
            cost_usd=0.0,
        )
    ]
    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))

    # VIS-001/006: immutable child keeps lineage/assets/history; geometric ops invalidate spatial evidence
    return derive_child(
        candidate, asset_uri=out_path, operation="vision." + "+".join(shot_plan.operations), producer="vision",
        scope=scope, model="vision/deterministic-cinematography", prompt=action.instructions,
        duration_s=post_info.duration_s if info.kind == "video" else candidate.duration_s,
        latency_ms=elapsed_ms, tool_calls=all_tcs, geometric=scope["geometric"],
        params={"vision_correction": {
            "operations": list(shot_plan.operations),
            "target_size": [shot_plan.target_width, shot_plan.target_height],
            "mean_exposure_ev": shot_plan.mean_exposure_ev,
            "mean_wb_gains": list(shot_plan.mean_wb_gains),
            "mean_horizon_correction_deg": shot_plan.mean_horizon_correction_deg,
            "neutralised": scope["neutralised"]}},
    )
