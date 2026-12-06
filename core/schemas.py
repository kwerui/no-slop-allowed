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

import copy
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

SCHEMA_VERSION = "0.1"
CONTRACT_VERSION = "2.1"     # docs/recovery/SHARED_CONTRACTS.md; 2.0 execution + 2.1 evaluation, all additive


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_only(self, *a, **k):
    raise TypeError(f"{type(self).__name__} is immutable (a frozen model's nested data); build a new model "
                    "with model_copy(update=...) or derive_child instead (CORE-031)")


class FrozenList(list):
    """A list that refuses mutation. Still a list for equality, isinstance, json and pydantic serialisation."""
    __slots__ = ()
    append = extend = insert = pop = remove = clear = sort = reverse = _read_only
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _read_only

    def __reduce__(self):
        return (type(self), (list(self),))

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return type(self)(freeze(copy.deepcopy(list(self), memo)))


class FrozenDict(dict):
    """A dict that refuses mutation (see FrozenList)."""
    __slots__ = ()
    __setitem__ = __delitem__ = __ior__ = pop = popitem = clear = update = setdefault = _read_only

    def __reduce__(self):
        return (type(self), (dict(self),))

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return type(self)(freeze(copy.deepcopy(dict(self), memo)))


def freeze(value: Any) -> Any:
    """Deep read-only view of nested JSON-like data: lists/dicts become FrozenList/FrozenDict (CORE-031).
    Models are already frozen themselves; anything else is returned as is."""
    if isinstance(value, (FrozenList, FrozenDict)):
        return value
    if isinstance(value, dict):
        return FrozenDict({k: freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return FrozenList(freeze(v) for v in value)
    return value


def thaw(value: Any) -> Any:
    """Plain mutable deep copy of frozen nested data, for callers that want to edit a copy."""
    if isinstance(value, dict):
        return {k: thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)) and not isinstance(value, str):
        return [thaw(v) for v in value] if isinstance(value, list) else tuple(thaw(v) for v in value)
    return copy.deepcopy(value) if isinstance(value, BaseModel) else value


class Frozen(BaseModel):
    """Frozen all the way down (CORE-031): after validation every nested list/dict is a read-only
    FrozenList/FrozenDict, so a child built from a parent (or a caller holding a reference to a field) can never
    change the parent's data or its canonical hash. model_copy(update=...) freezes the updated values too."""
    model_config = ConfigDict(frozen=True, extra="allow")   # extra fields welcome, kept in traces
    schema_version: str = SCHEMA_VERSION

    @model_validator(mode="after")
    def _deep_freeze(self):
        _freeze_fields(self)
        return self

    def model_copy(self, *, update=None, deep: bool = False):
        out = super().model_copy(update=update, deep=deep)
        if update:
            _freeze_fields(out)
        return out


def _freeze_fields(model: BaseModel) -> None:
    for name, v in list(model.__dict__.items()):
        if isinstance(v, (list, dict)) and not isinstance(v, (FrozenList, FrozenDict)):
            object.__setattr__(model, name, freeze(v))
    extra = model.__pydantic_extra__
    if extra:
        for name, v in list(extra.items()):
            if isinstance(v, (list, dict)) and not isinstance(v, (FrozenList, FrozenDict)):
                extra[name] = freeze(v)


class ToolCall(Frozen):
    """One external call (fal model, LLM, ffmpeg...). Goes straight into traces.json."""
    tool: str
    arguments: dict[str, Any] = {}
    result: dict[str, Any] = {}
    duration_ms: int | None = None
    cost_usd: float | None = None
    # 2.0 (optional): lifecycle of the call; None = legacy producer that does not report it
    status: Literal["succeeded", "failed", "timeout", "cancelled", "unknown", "skipped_no_time",
                    "skipped_unauthorized", "skipped_budget"] | None = None
    request_id: str | None = None       # provider request id, when one was obtained
    attempt_id: str | None = None       # ProviderAttempt.attempt_id this call came from


# в”Ђв”Ђ execution (core/) в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
AttemptState = Literal["not_started", "submitted", "succeeded", "failed", "timeout", "cancelled", "unknown",
                       "skipped_no_time", "skipped_unauthorized", "skipped_budget"]


class ProviderAttempt(Frozen):
    """One provider request attempt, recorded whatever its outcome (core.providers.ProviderGateway).

    state: not_started (never submitted), submitted (in flight), succeeded, failed (definite remote
    failure), timeout (local timeout, remote cancel confirmed), cancelled (caller cancelled, remote
    cancel confirmed), unknown (remote outcome not known: cancel unsupported/only requested, or polling
    failed ambiguously), skipped_no_time (not admitted). 2.1: skipped_unauthorized (paid or upload
    operation without explicit authorization), skipped_budget (spending limit would be exceeded).
    Skipped attempts are never submitted.
    """
    attempt_id: str = Field(default_factory=lambda: new_id("att"))
    logical_id: str                    # same for every retry of one logical request
    attempt: int = 1                   # 1-based retry counter within logical_id
    run_id: str | None = None
    operation: str                     # caller's label, e.g. "creative.keyframe:s3"
    endpoint: str                      # provider endpoint / application id
    endpoint_class: str = "default"    # concurrency pool, e.g. llm | image | video | audio | vlm | ocr
    requested_model: str | None = None
    actual_model: str | None = None    # only from the provider's response, never copied from config
    provider_request_id: str | None = None
    state: AttemptState = "not_started"
    retryable: bool = False
    error: str | None = None           # redacted (no keys, tokens or signed URL queries)
    output_refs: list[str] = []        # URLs / paths of produced outputs (query strings stripped)
    cost_estimate_usd: float | None = None
    cost_confirmed_usd: float | None = None
    cost_at_risk_usd: float | None = None   # submitted then abandoned/unknown: billing not known
    cancel_requested: bool = False
    cancel_confirmed: bool | None = None    # True provider confirmed; False refused/failed; None not asked
    queued_ms: int | None = None       # local wait for a concurrency slot
    duration_ms: int | None = None
    started_at: str = Field(default_factory=now_iso)
    ended_at: str | None = None

    def to_tool_call(self) -> "ToolCall":
        """Legacy-compatible view for traces.json steps[].tool_calls."""
        status = "unknown" if self.state in ("submitted", "not_started") else self.state
        return ToolCall(tool=self.endpoint, arguments={"operation": self.operation, "attempt": self.attempt},
                        result={"state": self.state, "outputs": self.output_refs, "error": self.error,
                                "actual_model": self.actual_model, "cancel_confirmed": self.cancel_confirmed},
                        duration_ms=self.duration_ms,
                        cost_usd=self.cost_confirmed_usd if self.cost_confirmed_usd is not None else self.cost_estimate_usd,
                        status=status, request_id=self.provider_request_id, attempt_id=self.attempt_id)


RunState = Literal["RUNNING", "ACCEPTED", "DELIVERED_UNASSESSED", "REJECTED_BEST_AVAILABLE", "ROLLBACK_BEST_MEASURED", "FAILED_PLAN",
                   "FAILED_NO_CANDIDATE", "DEADLINE_EXCEEDED", "INTERRUPTED"]
SUCCESS_STATES = frozenset({"ACCEPTED"})


# в”Ђв”Ђ requirements, evidence, repair targets в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
CheckState = Literal["PASS", "FAIL", "NOT_VERIFIED", "NOT_APPLICABLE"]
Stage = Literal["plan", "keyframe", "motion", "overlay", "audio", "grade", "edit", "full_cut"]


class Requirement(Frozen):
    requirement_id: str                # e.g. "fact:prize", "identity:hero-bag", "overlay:s5:prize"
    kind: Literal["fact", "identity", "overlay", "motion", "technical", "audio", "other"]
    source_ids: list[str] = []         # BriefFact / ReferenceAsset ids it derives from
    shot_ids: list[str] = []
    required: bool = True


class DefectEvidence(Frozen):
    defect_id: str = Field(default_factory=lambda: new_id("def"))
    requirement_ids: list[str] = []
    state: CheckState = "NOT_VERIFIED"
    candidate_id: str | None = None
    candidate_sha256: str | None = None
    shot_ids: list[str] = []
    stage: Stage | None = None
    time_s: tuple[float, float] | None = None
    region: dict[str, Any] | None = None     # e.g. {"bbox": [x, y, w, h]}
    expected: dict[str, Any] = {}
    observed: dict[str, Any] = {}
    evidence_refs: list[str] = []
    confidence: float | None = Field(default=None, ge=0, le=1)
    method: str = ""


class RepairTarget(Frozen):
    shot_ids: list[str] = []           # exact shot ids; empty only together with full_cut=True
    stage: Stage
    defect_ids: list[str] = []
    instructions: str = ""
    full_cut: bool = False             # explicit full reroll; never inferred from an unknown target

    @model_validator(mode="after")
    def _explicit_scope(self):
        if not self.shot_ids and not self.full_cut:
            raise ValueError("RepairTarget needs shot_ids or full_cut=True")
        return self


# в”Ђв”Ђ evaluation (contract 2.1, core/evaluation.py) в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
EvaluationKind = Literal["keyframe", "clip", "advertisement"]
CheckFamily = Literal["technical", "delivery", "fact", "text", "identity", "composition", "artifact", "action",
                      "camera", "temporal", "deformation", "audio", "provenance", "preservation", "intent"]
CorrectionOp = Literal["none", "remeasure", "provide_reference", "rerender_overlay", "regenerate_keyframe",
                       "regenerate_motion", "regenerate_shot", "trim", "grade", "reframe", "remix_audio",
                       "restore_identity"]
ArtisticDimension = Literal["brand_specificity", "originality", "narrative_clarity", "visual_composition",
                            "emotional_impact", "editing_rhythm", "typography", "audiovisual_cohesion"]
ARTISTIC_DIMENSIONS: tuple[str, ...] = ("brand_specificity", "originality", "narrative_clarity",
                                        "visual_composition", "emotional_impact", "editing_rhythm", "typography",
                                        "audiovisual_cohesion")


class CorrectionSuggestion(Frozen):
    """What would fix a failed/unverified check. Advisory only: core.policy decides whether to act."""
    operation: CorrectionOp
    target: RepairTarget | None = None      # exact shot/stage; never an implied full reroll
    instructions: str = ""
    must_remain_unchanged: list[str] = []   # e.g. ["s1", "s3", "audio"]


class CheckResult(Frozen):
    """One requirement-level check on one subject (keyframe, clip or complete advertisement).

    mandatory=True checks are correctness gates; mandatory=False checks are diagnostics and never
    change a verdict. NOT_VERIFIED and NOT_APPLICABLE must say why."""
    check_id: str                           # stable, e.g. "fact:prize@s5", "action:s2", "technical:decode"
    family: CheckFamily
    mandatory: bool
    state: CheckState
    requirement_ids: list[str] = []
    shot_ids: list[str] = []
    time_s: tuple[float, float] | None = None
    region: dict[str, Any] | None = None    # {"bbox": [x, y, w, h]} in subject pixels
    expected: dict[str, Any] = {}
    observed: dict[str, Any] = {}
    defects: list[str] = []
    confidence: float | None = Field(default=None, ge=0, le=1)
    method: str = ""                        # e.g. "ffprobe", "optical_flow:farneback", "vlm:<endpoint>"
    evidence: list[str] = []                # measured values / evidence refs, human readable
    reason: str = ""
    suggestion: CorrectionSuggestion | None = None

    @model_validator(mode="after")
    def _explained(self):
        if self.state in ("NOT_VERIFIED", "NOT_APPLICABLE") and not self.reason:
            raise ValueError(f"{self.check_id}: {self.state} requires a reason")
        return self


class UsableInterval(Frozen):
    """A continuous part of a clip with no detected blocking defect (for Creative's editor)."""
    start_s: float
    end_s: float
    confidence: float | None = Field(default=None, ge=0, le=1)
    defects: list[str] = []                 # non-blocking observations inside the interval
    subject_motion: bool | None = None      # residual (non-camera) motion observed
    camera_motion: str | None = None        # e.g. "push_in", "pan_left", "static"
    action_evidence: str = ""               # what supports (or does not support) the intended action
    action_state: CheckState = "NOT_VERIFIED"
    satisfies_shot_duration: bool | None = None


class ArtisticObservation(Frozen):
    """Subjective craft observation. Never a correctness gate; never a measured human response."""
    dimension: ArtisticDimension
    score: float | None = Field(default=None, ge=1, le=5)   # 1 weak .. 5 exceptional; None = not assessed
    rationale: str = ""
    evidence: list[str] = []
    source: Literal["deterministic_heuristic", "model_prediction", "human_review"]
    confidence: float | None = Field(default=None, ge=0, le=1)
    shot_ids: list[str] = []


def aggregate_state(checks: "list[CheckResult]", expected: "list[str] | tuple" = ()) -> str:
    """FAIL if any mandatory check fails; else NOT_VERIFIED if any mandatory check is unverified, no
    mandatory check passed at all, or an expected mandatory check id is absent (CORE-030: a partial list
    cannot pass a complete inventory); else PASS. Diagnostic checks and artistic observations never count."""
    mandatory = [c for c in checks if c.mandatory]
    passed = {c.check_id for c in mandatory if c.state == "PASS"}

    def satisfies(c) -> bool:
        # BUG-19: an expected requirement is met by PASS, or by NOT_APPLICABLE that names the alternative
        # checks covering it (observed.covered_by), every one of them present and PASS.
        if c.state != "NOT_APPLICABLE":
            return True
        cover = (c.observed or {}).get("covered_by")
        return isinstance(cover, list) and bool(cover) and all(isinstance(i, str) and i in passed for i in cover)
    for e in expected:
        alts = e.split("|")              # "a|b": either id satisfies the requirement
        if not any((c.check_id == a or c.check_id.startswith(a + "@")) and satisfies(c) for a in alts for c in mandatory):
            return "FAIL" if any(c.state == "FAIL" for c in mandatory) else "NOT_VERIFIED"
    if any(c.state == "FAIL" for c in mandatory):
        return "FAIL"
    if any(c.state == "NOT_VERIFIED" for c in mandatory) or not any(c.state == "PASS" for c in mandatory):
        return "NOT_VERIFIED"
    return "PASS"


class EvaluationReport(Frozen):
    report_id: str = Field(default_factory=lambda: new_id("eval"))
    kind: EvaluationKind
    subject_uri: str
    subject_sha256: str | None = None       # hash of the exact bytes evaluated
    plan_hash: str | None = None            # canonical hash of the plan (requirements) evaluated against
    expected_checks: list[str] = []         # mandatory check ids that must be present for a PASS
    candidate_id: str | None = None
    plan_id: str | None = None
    shot_ids: list[str] = []
    reference_hashes: dict[str, str] = {}   # reference_id -> sha256 actually compared against
    checks: list[CheckResult] = []
    usable_intervals: list[UsableInterval] = []
    artistic: list[ArtisticObservation] = []
    evaluator_version: str = ""
    deadline_limited: bool = False          # some checks were skipped for lack of time
    tool_calls: list[ToolCall] = []
    created_at: str = Field(default_factory=now_iso)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def verdict(self) -> CheckState:
        return aggregate_state(self.checks, self.expected_checks)  # type: ignore[return-value]

    @property
    def eligible(self) -> bool:
        return self.verdict == "PASS"

    @property
    def blocking(self) -> "list[CheckResult]":
        return [c for c in self.checks if c.mandatory and c.state in ("FAIL", "NOT_VERIFIED")]

    def suggestions(self) -> "list[CorrectionSuggestion]":
        return [c.suggestion for c in self.blocking if c.suggestion is not None]


class ComparisonResult(Frozen):
    """Eligibility first (mandatory verdict PASS), then artistic preference among eligible candidates."""
    ranking: list[str] = []                 # eligible ids, best first
    winner_id: str | None = None            # None when nothing is eligible
    best_effort_id: str | None = None       # least-bad ineligible candidate; never certified
    ineligible: dict[str, list[str]] = {}   # id -> blocking check ids
    basis: str = ""
    comparable: bool = True                 # False when evaluator versions / check inventories differ
    artistic_basis: dict[str, Any] = {}     # advisory rubric used for ordering: source, dimensions, scores


# в”Ђв”Ђ agent/ в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
class Brief(Frozen):
    brief_id: str                      # file stem, e.g. "02-nike"
    path: str
    title: str
    url: str | None = None
    text: str                          # the whole brief as given


Modality = Literal["unspecified", "generated_video", "generated_still", "source_photo", "source_video",
                   "motion_graphic", "title_card"]
MotionRequirement = Literal["unspecified", "none", "subject", "camera", "subject_and_camera", "graphic"]
MediaType = Literal["video", "image", "audio", "graphic", "unspecified"]


class BriefFact(Frozen):
    """A fact as supplied by the brief (or explicitly marked inferred). Never silently rewritten."""
    fact_id: str                       # e.g. "fact:prize"
    value: str                         # exact supplied wording, e.g. "$4,000 in prizes"
    source_id: str                     # where it came from, e.g. "brief:no-slop-allowed#L7"
    inferred: bool = False             # True = planner inference, not a supplied fact
    required: bool = True              # must be respected (and, if overlaid, rendered exactly)


class ReferenceAsset(Frozen):
    reference_id: str                  # e.g. "ref:hero-bag"
    uri: str
    sha256: str | None = None
    kind: Literal["product", "person", "logo", "style", "location", "other"] = "other"
    provenance: str = ""               # "supplied" | "approved_generated_anchor" | ...
    approved: bool = False             # only approved references may condition generation


class OverlaySpec(Frozen):
    """Exact on-screen text, rendered deterministically (never requested from an image/video model)."""
    overlay_id: str
    text: str                          # exact characters, including currency symbols
    fact_ids: list[str] = []           # BriefFact ids the text asserts
    start_s: float | None = None       # relative to shot start; None = whole shot
    end_s: float | None = None
    position: str = ""                 # renderer-defined hint, e.g. "lower_third"


class Shot(Frozen):
    shot_id: str
    duration_s: float
    description: str                   # what the viewer sees
    camera: str = ""                   # framing / movement
    on_screen_text: str = ""
    audio: str = ""                    # music / sfx / VO cue for this shot
    # explicit audio intent (CORE-012): "silence" is a deliberate choice, never a missing-audio defect;
    # "unspecified" falls back to reading `audio` (empty or a silence cue = no audio required)
    audio_intent: Literal["unspecified", "music", "voice", "sound", "silence"] = "unspecified"
    # 2.0 intent (optional). Defaults mean "not declared" вЂ” never "verified".
    purpose: str = ""                  # hook | evidence | transformation | payoff | end_card | ...
    modality: Modality = "unspecified"
    motion_requirement: MotionRequirement = "unspecified"
    action: str = ""                   # the one observable subject/camera action
    end_state: str = ""                # what must be visible when the shot ends
    reference_ids: list[str] = []      # approved ReferenceAsset ids conditioning this shot
    identity_ids: list[str] = []       # recurring identities (product/person) that must stay consistent
    overlays: list[OverlaySpec] = []
    # TXT-005: text the generated picture may legitimately show (product packaging, signage, brand marks).
    # Anything else read by OCR inside a generative shot is unplanned model-drawn text.
    permitted_text: list[str] = []
    allowed_fallbacks: list[Modality] = []   # empty = no silent substitution allowed

    @property
    def intent_declared(self) -> bool:
        return self.modality != "unspecified" and self.motion_requirement != "unspecified"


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
    # 2.0 (optional)
    objective: str = ""                # what the ad must achieve
    objective_inferred: bool = True    # False only when the brief states the objective
    audience_inferred: bool = True
    facts: list[BriefFact] = []
    references: list[ReferenceAsset] = []
    planner: str = ""                  # provenance, e.g. "llm:<endpoint>" | "template"

    @property
    def is_legacy(self) -> bool:
        """No 2.0 intent declared: consumers must treat intent as unknown, never as satisfied."""
        return not self.facts and not any(s.intent_declared for s in self.shots)


# в”Ђв”Ђ creative/ в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
class MediaAsset(Frozen):
    """One produced or reused asset. Actual values come from the produced media, not configuration."""
    asset_id: str = Field(default_factory=lambda: new_id("asset"))
    shot_id: str | None = None
    stage: Stage
    uri: str
    sha256: str | None = None
    intended_media_type: MediaType = "unspecified"
    actual_media_type: MediaType
    intended_modality: Modality = "unspecified"
    requested_model: str | None = None
    actual_model: str | None = None    # endpoint that really produced it, or "deterministic:<renderer>"
    attempt_ids: list[str] = []        # ProviderAttempt ids that produced it
    source_hashes: list[str] = []      # inputs, e.g. the keyframe sha256 of a motion asset
    reference_hashes: list[str] = []   # approved references used for conditioning
    parent_asset_id: str | None = None # reuse/edit lineage
    validation: CheckState | Literal["not_validated"] = "not_validated"
    fallback_reason: str | None = None # required whenever actual differs from intended

    @property
    def degraded(self) -> bool:
        mismatch = self.intended_media_type not in ("unspecified", self.actual_media_type)
        return mismatch or self.fallback_reason is not None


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
    # 2.0 (optional)
    assets: list[MediaAsset] = []
    degraded: list[str] = []           # explicit degradations, e.g. "s3:still_instead_of_video:timeout"
    attempt_ids: list[str] = []        # ProviderAttempt ids consumed by this candidate
    sha256: str | None = None          # hash of the asset_uri bytes when known

    def degradations(self) -> list[str]:
        """Declared degradations plus any asset whose actual media differs from its intent."""
        out = list(self.degraded)
        for a in self.assets:
            if a.degraded:
                out.append(f"{a.shot_id or '-'}:{a.stage}:{a.intended_media_type}->{a.actual_media_type}:"
                           f"{a.fallback_reason or 'no reason given'}")
        return out


# в”Ђв”Ђ vision/ в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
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


# в”Ђв”Ђ semantic/ в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
class Preservation(Frozen):
    element: str                       # one of plan.must_keep, or anything else checked
    score: float = Field(ge=0, le=1)
    status: Literal["kept", "drifted", "lost"]
    evidence: str = ""
    mask_uri: str | None = None
    # SEM-023: "exact_pixels" (bit-identical) or "codec_tolerance" (re-encoding noise only); None = legacy
    scope: Literal["exact_pixels", "codec_tolerance"] | None = None
    exact_pixels_kept: bool | None = None


class SemanticReport(Frozen):
    candidate_id: str
    reference_id: str                  # brief_id or parent candidate_id
    brief_coverage: float = Field(ge=0, le=1)   # how much of the brief the video actually says
    preservation: list[Preservation] = []
    engagement: float | None = Field(default=None, ge=0, le=1)  # optional: would a viewer keep watching
    notes: str = ""
    local_edit_uri: str | None = None
    essential_visual_sha256: str | None = None
    essential_visual_evidence: dict[str, dict] = {}
    tool_calls: list[ToolCall] = []
    producer: str = "semantic"
    created_at: str = Field(default_factory=now_iso)


# в”Ђв”Ђ core/ в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
class NextAction(Frozen):
    route_to: Literal["creative", "vision", "semantic", "remeasure"]   # 2.1 remeasure: same candidate
    instructions: str
    targets: list[str] = []            # shot ids / check names / elements to fix
    repair_targets: list[RepairTarget] = []   # 2.0: exact shot/stage targets (empty = legacy free text)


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
    # BUG-49: technical acceptance is not commercial approval. "accept" certifies technical/mandatory correctness;
    # commercial publication always needs a human decision (pilot), informed by the artistic evidence status.
    commercial_status: Literal["not_assessed", "weak_artistic_evidence", "pending_human_approval"] = "not_assessed"
    created_at: str = Field(default_factory=now_iso)
