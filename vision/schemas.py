"""Typed contracts for the ``vision/`` Physics & Computational Cinematography module.

Designed as immutable Pydantic v2 data structures that plug cleanly into:
- Nikolay's ``core/`` orchestrator, acceptance gates, and ``traces.json`` provenance log
- Damir's ``creative/`` & ``rendering/`` baseline assets and regeneration feedback
- Kristina's ``semantic/`` subject masks / protected regions
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator


PhysicalStatus = Literal[
    "likely_impossible",
    "inconsistent",
    "ambiguous_or_stylised",
    "consistent_under_model",
    "abstain",
]

IssueSeverity = Literal["info", "warning", "error"]

RecommendedAction = Literal["none", "post_correct", "local_inpaint", "regenerate"]

CorrectionOpName = Literal[
    "exposure",
    "white_balance",
    "reframe",
    "horizon",
    "stabilize",
    "deletterbox",
]


class SubjectRegion(BaseModel):
    """Optional semantic subject bounding box (normalized [0, 1] coordinates)."""

    subject_id: str = "subject-0"
    label: str = "subject"
    frame_index: int | None = None
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)
    x2: float = Field(ge=0.0, le=1.0)
    y2: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    importance: float = Field(default=1.0, ge=0.0, le=5.0)
    protected: bool = True

    @model_validator(mode="after")
    def _ordered(self):                                   # VIS-018: 0 <= x1 < x2 <= 1, same for y
        if not (self.x1 < self.x2 and self.y1 < self.y2):
            raise ValueError(f"empty or inverted box ({self.x1},{self.y1})-({self.x2},{self.y2})")
        return self


class CandidateMedia(BaseModel):
    """Input media candidate supplied by ``rendering/`` or ``core/``."""

    asset_id: str = "asset-0"
    kind: Literal["image", "video"] | None = None
    path: str
    shot_id: str | None = None
    iteration: int = 0
    reference_paths: list[str] = Field(default_factory=list)
    subject_regions: list[SubjectRegion] = Field(default_factory=list)


class CinematographyIntent(BaseModel):
    """Creative/stylistic intent so ``vision/`` respects deliberate directorial choices."""

    target_aspect_ratio: str | None = None  # e.g. "16:9", "9:16", "1:1", "4:5"
    target_resolution: tuple[int, int] | None = None
    lighting_mood: Literal["neutral", "high_key", "low_key", "moody", "stylised"] = "neutral"
    color_style: Literal["natural", "warm", "cool", "monochrome", "stylised"] = "natural"
    camera_motion_intent: Literal["static", "smooth", "handheld", "dynamic", "any"] = "any"
    allow_dutch_angle: bool = False
    # VIS-011: deliberate framing from the plan; grid placement (thirds/golden) is judged against it, not universally
    framing_intent: Literal["any", "symmetric", "off_center"] = "any"
    safe_margins: tuple[float, float] = (0.04, 0.04)


class VisionOptions(BaseModel):
    """Execution controls for diagnostics and deterministic post-correction."""

    apply_corrections: bool = False
    verify_corrections: bool = True
    allowed_corrections: list[CorrectionOpName] = Field(
        default_factory=lambda: [
            "deletterbox",
            "exposure",
            "white_balance",
            "horizon",
            "reframe",
            "stabilize",
        ]
    )
    output_dir: str | None = None
    max_frames: int = Field(default=24, ge=1, le=240)
    analysis_max_dim: int = Field(default=640, ge=160, le=1920)
    max_stabilization_zoom: float = Field(default=1.12, ge=1.0, le=1.35)
    enable_fal_escalation: bool = False


class MediaInfo(BaseModel):
    path: str
    kind: Literal["image", "video"]
    width: int
    height: int
    fps: float
    duration_s: float
    frame_count: int
    sampled_frames: int
    aspect_ratio: float
    codec: str = "unknown"
    has_audio: bool = False
    # VIS-016: how the clip was sampled - suspicious (abrupt-change) frames included, and what was NOT looked at
    sampling: dict[str, Any] = Field(default_factory=dict)


class HierarchicalConfidence(BaseModel):
    """Hierarchical confidence C = C_model * C_support * C_agreement * C_applicability (Doc 5)."""

    model: float = Field(ge=0.0, le=1.0)
    support: float = Field(ge=0.0, le=1.0)
    agreement: float = Field(ge=0.0, le=1.0)
    applicability: float = Field(ge=0.0, le=1.0)
    combined: float = Field(ge=0.0, le=1.0)
    # VIS-013: every factor above is hand-set, not fitted on labelled data with a held-out split. No calibration
    # report exists, so this confidence is an ordering heuristic, never a probability.
    calibration: Literal["heuristic_uncalibrated", "calibrated"] = "heuristic_uncalibrated"


class ConstraintViolation(BaseModel):
    """Structured physical/geometric constraint violation (Doc 5 contract)."""

    type: str
    frame_range: tuple[int, int]
    timestamps_s: tuple[float, float]
    severity: float = Field(ge=0.0, le=1.0)
    confidence: HierarchicalConfidence
    physical_class: Literal["geometric", "perspective", "lighting", "occlusion", "photometric"]
    status: PhysicalStatus
    evidence: dict[str, float | int | str] = Field(default_factory=dict)
    recommended_correction: str = "none"


class ExposureLightingMetrics(BaseModel):
    linear_luma_mean: float
    linear_luma_log_mean: float
    luma_p5: float
    luma_p95: float
    highlight_clip_ratio: float
    shadow_crush_ratio: float
    dynamic_range_stops: float
    estimated_exposure_ev_delta: float
    wb_rg_ratio: float
    wb_bg_ratio: float
    color_cast_strength: float
    specular_fraction: float
    diffuse_temporal_flicker: float
    lighting_dir_deg_mean: float
    lighting_dir_flip_deg_max: float


class GeometryPhysicsMetrics(BaseModel):
    horizon_tilt_deg: float
    horizon_confidence: float
    vertical_plumb_dev_deg: float
    vanishing_consistency: float
    tracked_points_mean: float
    static_inlier_ratio: float | None   # None: no inlier data (VIS-014)
    reprojection_median_px: float
    reprojection_p90_px: float
    non_rigid_warp_score: float
    abrupt_track_drop_ratio: float
    physical_status: PhysicalStatus
    confidence: HierarchicalConfidence


class CompositionMetrics(BaseModel):
    saliency_centroid_x: float
    saliency_centroid_y: float
    rule_of_thirds_score: float
    golden_ratio_score: float
    vertical_symmetry_score: float
    leading_lines_score: float
    subject_coverage_ratio: float
    subject_edge_cut_ratio: float
    headroom_ratio: float
    sharpness_laplacian: float
    letterbox_active_bbox: tuple[int, int, int, int]
    letterbox_border_ratio: float


class StabilityMotionMetrics(BaseModel):
    camera_shake_rms_px: float
    camera_rotation_jitter_deg: float
    camera_jerk_score: float
    frozen_frame_ratio: float
    jump_cut_spikes: int
    shot_count: int


class ContinuityMetrics(BaseModel):
    reference_compared: bool = False
    luma_delta_vs_ref: float = 0.0
    wb_cast_delta_vs_ref: float = 0.0
    sharpness_ratio_vs_ref: float = 1.0


class VisionMeasurements(BaseModel):
    exposure_lighting: ExposureLightingMetrics
    geometry_physics: GeometryPhysicsMetrics
    composition: CompositionMetrics
    stability_motion: StabilityMotionMetrics
    continuity: ContinuityMetrics


class VisionIssue(BaseModel):
    code: str
    severity: IssueSeverity
    category: Literal["exposure", "lighting", "geometry", "physics", "composition", "stability", "continuity"]
    message: str
    metric_value: float
    threshold: float
    timestamps_s: list[float] = Field(default_factory=list)
    fixable_by_vision: bool
    recommended_action: RecommendedAction
    prompt_feedback: str | None = None


class VisionScores(BaseModel):
    """Advisory 0..1 sub-scores; ``core/`` owns final acceptance policy."""

    exposure: float = Field(ge=0.0, le=1.0)
    lighting: float = Field(ge=0.0, le=1.0)
    geometry_physics: float = Field(ge=0.0, le=1.0)
    composition: float = Field(ge=0.0, le=1.0)
    stability: float = Field(ge=0.0, le=1.0)
    continuity: float = Field(ge=0.0, le=1.0)
    overall: float = Field(ge=0.0, le=1.0)


class ShotBoundary(BaseModel):
    shot_index: int
    start_frame: int
    end_frame: int
    start_time_s: float
    end_time_s: float


class VirtualCameraKeyframe(BaseModel):
    """2D virtual camera transform at frame t (Doc 6 sidecar contract)."""

    frame_index: int
    timestamp_s: float
    cx: float
    cy: float
    crop_w: float
    crop_h: float
    rotation_deg: float = 0.0
    tx_norm: float = 0.0
    ty_norm: float = 0.0
    scale: float = 1.0
    confidence: float = 1.0
    saliency_retained: float = 1.0
    cut_penalty: float = 0.0


class ColorGradeKeyframe(BaseModel):
    """Linear-light exposure & von-Kries white-balance grade (Doc 6)."""

    frame_index: int
    timestamp_s: float
    exposure_ev: float = 0.0
    gain_r: float = 1.0
    gain_g: float = 1.0
    gain_b: float = 1.0
    contrast: float = 1.0
    saturation: float = 1.0


class ShotPlan(BaseModel):
    """Planned deterministic cinematography & geometry correction trajectory."""

    operations: list[CorrectionOpName] = Field(default_factory=list)
    target_width: int
    target_height: int
    active_source_bbox: tuple[int, int, int, int]
    shots: list[ShotBoundary] = Field(default_factory=list)
    cameras: list[VirtualCameraKeyframe] = Field(default_factory=list)
    grades: list[ColorGradeKeyframe] = Field(default_factory=list)
    mean_exposure_ev: float = 0.0
    mean_wb_gains: tuple[float, float, float] = (1.0, 1.0, 1.0)
    mean_horizon_correction_deg: float = 0.0


class CorrectionVerification(BaseModel):
    """Mandatory before/after detector re-verification result (Doc 5)."""

    verified: bool
    pre_overall_score: float
    post_overall_score: float
    pre_issue_codes: list[str]
    post_issue_codes: list[str]
    new_high_severity_issues: list[str] = Field(default_factory=list)
    accepted: bool
    reason: str


class CorrectionResult(BaseModel):
    applied: bool
    accepted: bool
    output_path: str | None = None
    effective_path: str
    operations_applied: list[CorrectionOpName] = Field(default_factory=list)
    plan_summary: dict[str, Any] = Field(default_factory=dict)
    verification: CorrectionVerification | None = None


class VisionReport(BaseModel):
    """Complete output contract from ``vision/``."""

    asset_id: str
    shot_id: str | None = None
    media_info: MediaInfo
    physical_status: PhysicalStatus
    measurements: VisionMeasurements
    constraint_violations: list[ConstraintViolation] = Field(default_factory=list)
    issues: list[VisionIssue] = Field(default_factory=list)
    scores: VisionScores
    plan: ShotPlan | None = None
    correction: CorrectionResult | None = None
    duration_ms: int = 0
    trace_step: dict[str, Any] = Field(default_factory=dict)
