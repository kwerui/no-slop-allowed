"""Shared contracts between agent/, creative/, vision/, semantic/ and core/.

Every payload is immutable once produced. A revision is a new object with `parent_id` set, never an
in-place edit. Assets travel as paths or URLs, never as blobs inside JSON.

Owners:
  Brief, Plan, Shot          agent/    (Nikolay)
  Candidate                  creative/ (Damir)   creative.render(plan, feedback) -> Candidate
  VisualReport               vision/   (Kirill)  vision.measure(candidate, plan) -> VisualReport
  SemanticReport             semantic/ (Kristina) semantic.measure(candidate, plan) -> SemanticReport
  Decision, SubmissionPackage core/    (Nikolay) the only place acceptance happens

Measurement modules return scores and evidence, never verdicts.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "0.1"


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")   # extra fields welcome, kept in traces
    schema_version: str = SCHEMA_VERSION


class ToolCall(Frozen):
    """One external call (fal model, LLM, ffmpeg...). Goes straight into traces.json."""
    tool: str
    arguments: dict[str, Any] = {}
    result: dict[str, Any] = {}
    duration_ms: int | None = None
    cost_usd: float | None = None


# ── agent/ ────────────────────────────────────────────────────────────────────────────────────
class Brief(Frozen):
    brief_id: str                      # file stem, e.g. "02-nike"
    path: str
    title: str
    url: str | None = None
    text: str                          # the whole brief as given


class Shot(Frozen):
    shot_id: str
    duration_s: float
    description: str                   # what the viewer sees
    camera: str = ""                   # framing / movement
    on_screen_text: str = ""
    audio: str = ""                    # music / sfx / VO cue for this shot


class Plan(Frozen):
    plan_id: str = Field(default_factory=lambda: new_id("plan"))
    brief_id: str
    concept: str                       # one-line idea
    format: str                        # e.g. "15s vertical product spot"
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "16:9"
    duration_s: float
    style: str = ""
    audience: str = ""
    must_keep: list[str] = []          # elements semantic/ must check are preserved (logo, product...)
    shots: list[Shot]
    alternatives: list[str] = []       # other concepts considered (diversity evidence for judges)
    seed: int = 0


# ── creative/ ─────────────────────────────────────────────────────────────────────────────────
class Candidate(Frozen):
    candidate_id: str = Field(default_factory=lambda: new_id("cand"))
    brief_id: str
    plan_id: str
    parent_id: str | None = None       # set on every revision
    round: int = 0
    kind: Literal["video", "image", "audio"] = "video"
    asset_uri: str                     # local path or https URL of the finished cut
    duration_s: float | None = None
    model: str | None = None
    prompt: str | None = None
    seed: int | None = None
    params: dict[str, Any] = {}
    fal_request_ids: list[str] = []
    cost_usd: float = 0.0
    latency_ms: int | None = None
    tool_calls: list[ToolCall] = []
    producer: str = "creative"
    created_at: str = Field(default_factory=now_iso)


# ── vision/ ───────────────────────────────────────────────────────────────────────────────────
VisualCheckName = Literal["composition", "exposure", "framing", "stability", "geometry", "physics", "motion"]


class VisualCheck(Frozen):
    name: VisualCheckName | str
    score: float = Field(ge=0, le=1)
    severity: Literal["info", "warn", "fail"] = "info"
    evidence: str = ""
    region: dict[str, Any] | None = None    # {t_start_s, t_end_s, bbox:[x,y,w,h]} optional
    confidence: float | None = Field(default=None, ge=0, le=1)   # how sure the evaluator is


class SuggestedEdit(Frozen):
    op: str                            # e.g. "reframe", "regrade", "regenerate_shot"
    params: dict[str, Any] = {}
    expected_effect: str = ""


class VisualReport(Frozen):
    candidate_id: str
    checks: list[VisualCheck]
    suggested_edits: list[SuggestedEdit] = []
    edited_asset_uri: str | None = None
    tool_calls: list[ToolCall] = []
    producer: str = "vision"
    created_at: str = Field(default_factory=now_iso)


# ── semantic/ ─────────────────────────────────────────────────────────────────────────────────
class Preservation(Frozen):
    element: str                       # one of plan.must_keep, or anything else checked
    score: float = Field(ge=0, le=1)
    status: Literal["kept", "drifted", "lost"]
    evidence: str = ""
    mask_uri: str | None = None


class SemanticReport(Frozen):
    candidate_id: str
    reference_id: str                  # brief_id or parent candidate_id
    brief_coverage: float = Field(ge=0, le=1)   # how much of the brief the video actually says
    preservation: list[Preservation] = []
    engagement: float | None = Field(default=None, ge=0, le=1)  # optional: would a viewer keep watching
    notes: str = ""
    local_edit_uri: str | None = None
    tool_calls: list[ToolCall] = []
    producer: str = "semantic"
    created_at: str = Field(default_factory=now_iso)


# ── core/ ─────────────────────────────────────────────────────────────────────────────────────
class NextAction(Frozen):
    route_to: Literal["creative", "vision", "semantic"]
    instructions: str
    targets: list[str] = []            # shot ids / check names / elements to fix


class Decision(Frozen):
    decision_id: str = Field(default_factory=lambda: new_id("dec"))
    candidate_id: str
    verdict: Literal["accept", "revise", "reject"]
    score: float                       # hard-gated weighted geometric quality Q
    gates: dict[str, bool]
    dimensions: dict[str, float]       # the per-dimension scores Q was built from
    reasons: list[str]
    next_action: NextAction | None = None
    policy_version: str
    created_at: str = Field(default_factory=now_iso)
