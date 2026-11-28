"""``vision`` — Physics, Lighting, 3D/2.5D Geometry & Computational Cinematography.

Owner: Kirill (Person 3).

Core pipeline entry points (loaded automatically by ``core.modules.load()``):
- ``measure(*, candidate, plan, workdir, **kw) -> core.schemas.VisualReport``
- ``apply(*, candidate, report, action, workdir, **kw) -> core.schemas.Candidate``

Standalone API:
- ``analyze_media(candidate, intent=..., options=...) -> (VisionReport, tool_calls)``
- ``evaluate_and_correct(candidate, intent=..., options=...) -> VisionReport``
"""

from __future__ import annotations

from . import cli
from .engine import analyze_media, apply, evaluate_and_correct, measure
from .schemas import (
    CandidateMedia,
    CinematographyIntent,
    ColorGradeKeyframe,
    CompositionMetrics,
    ConstraintViolation,
    ContinuityMetrics,
    CorrectionResult,
    CorrectionVerification,
    ExposureLightingMetrics,
    GeometryPhysicsMetrics,
    HierarchicalConfidence,
    MediaInfo,
    ShotBoundary,
    ShotPlan,
    StabilityMotionMetrics,
    SubjectRegion,
    VirtualCameraKeyframe,
    VisionIssue,
    VisionMeasurements,
    VisionOptions,
    VisionReport,
    VisionScores,
)

__all__ = [
    "measure",
    "apply",
    "analyze_media",
    "evaluate_and_correct",
    "CandidateMedia",
    "CinematographyIntent",
    "ColorGradeKeyframe",
    "CompositionMetrics",
    "ConstraintViolation",
    "ContinuityMetrics",
    "CorrectionResult",
    "CorrectionVerification",
    "ExposureLightingMetrics",
    "GeometryPhysicsMetrics",
    "HierarchicalConfidence",
    "MediaInfo",
    "ShotBoundary",
    "ShotPlan",
    "StabilityMotionMetrics",
    "SubjectRegion",
    "VirtualCameraKeyframe",
    "VisionIssue",
    "VisionMeasurements",
    "VisionOptions",
    "VisionReport",
    "VisionScores",
]
