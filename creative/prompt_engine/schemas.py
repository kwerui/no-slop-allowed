"""`unflat.prompt/1` typed records (HAPE H1, Agent A). Strict, deeply frozen, canonically hashed.

Rules shared by every record: unknown fields are rejected, numbers must be finite and are never booleans, ids are
safe tokens, sizes are bounded and nested containers are read-only (core.schemas.Frozen). Content hashes use
core.lineage.canonical_hash and exclude record timestamps.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BeforeValidator, ConfigDict, Field, model_validator

from core.lineage import canonical_hash
from core.schemas import Frozen, Stage, now_iso

PROMPT_SCHEMA = "unflat.prompt/1"
MAX_TEXT = 4000                     # one component / source span
MAX_SOURCE = 200_000                # one source document
MAX_ITEMS = 512
ID_RE = re.compile(r"[A-Za-z0-9_.:@#/-]{1,128}")
HEX64 = re.compile(r"[0-9a-f]{64}")


def _id(v: str) -> str:
    if not isinstance(v, str) or not ID_RE.fullmatch(v) or ".." in v:
        raise ValueError(f"unsafe id {v!r}")
    return v


def _sha(v: str) -> str:
    if not isinstance(v, str) or not HEX64.fullmatch(v):
        raise ValueError("expected a lowercase sha256 hex digest")
    return v


def _number(v: Any) -> Any:
    if isinstance(v, bool):
        raise ValueError("booleans are not numbers")
    if isinstance(v, (int, float)) and not math.isfinite(v):
        raise ValueError("numbers must be finite")
    return v


Id = Annotated[str, AfterValidator(_id)]
Sha = Annotated[str, AfterValidator(_sha)]
Num = Annotated[float, BeforeValidator(_number)]
Int = Annotated[int, BeforeValidator(_number)]
Text = Annotated[str, Field(max_length=MAX_TEXT)]


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class PromptRecord(Frozen):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    schema_version: Literal["unflat.prompt/1"] = PROMPT_SCHEMA


def _unique(items, key: str, what: str):
    seen = [getattr(i, key) for i in items]
    if len(seen) != len(set(seen)):
        raise ValueError(f"duplicate {what} ids")


# ── intent ───────────────────────────────────────────────────────────────────────────────────────
AtomKind = Literal["entity", "attribute", "quantity", "relation", "action", "event_order", "location", "duration",
                   "camera", "style", "text", "prohibition", "identity", "delivery", "delegation"]
Origin = Literal["user", "approved_reference", "approved_source", "plan", "inferred"]


class SourceDocument(PromptRecord):
    """Exact source bytes (UTF-8). Never normalized: spans index this exact text (HAPE-001)."""
    source_id: Id
    origin: Literal["user", "approved_source", "approved_reference", "plan"]
    text: str = Field(max_length=MAX_SOURCE)
    sha256: Sha

    @model_validator(mode="after")
    def _bytes(self):
        if text_sha256(self.text) != self.sha256:
            raise ValueError(f"source {self.source_id}: sha256 does not match its exact bytes")
        return self


class IntentAtom(PromptRecord):
    atom_id: Id
    kind: AtomKind
    source_id: Id
    source_sha256: Sha
    start_char: Int = Field(ge=0)
    end_char: Int = Field(ge=1)
    source_text: Text
    subject: Text = ""
    relation: Text = ""
    object: Text = ""
    value: Text = ""
    polarity: Literal["affirmative", "negative"] = "affirmative"
    mandatory: bool = True
    shot_ids: list[Id] = Field(default=[], max_length=MAX_ITEMS)   # empty = global scope
    origin: Origin = "user"

    @model_validator(mode="after")
    def _shape(self):
        if self.end_char <= self.start_char or self.end_char - self.start_char != len(self.source_text):
            raise ValueError(f"atom {self.atom_id}: span length does not match source_text")
        if self.origin == "inferred" and self.mandatory:
            raise ValueError(f"atom {self.atom_id}: an inferred atom cannot be a mandatory user requirement")
        if self.kind == "delegation" and self.mandatory:
            raise ValueError("a creative delegation is permission, not a mandatory requirement")
        return self


class ReferenceBinding(PromptRecord):
    reference_id: Id
    sha256: Sha
    kind: Literal["product", "person", "logo", "style", "location", "other"]
    role: Literal["identity", "style", "anchor", "context"]
    allowed_uses: list[Literal["keyframe", "motion", "evaluation"]] = Field(min_length=1)
    shot_ids: list[Id] = []                 # empty = every shot that lists the reference
    approved: Literal[True] = True          # an unapproved reference cannot be bound at all


class IntentConflict(PromptRecord):
    conflict_id: Id
    kind: Literal["contradiction", "ungrounded_fact", "reference_unverified", "reference_conflict",
                  "uncovered_source", "unsupported_requirement"]
    atom_ids: list[Id] = []
    detail: Text
    resolution: Text = ""                   # set only by an explicit authorized resolution


class IntentManifest(PromptRecord):
    brief_sha256: Sha
    plan_sha256: Sha
    sources: list[SourceDocument] = Field(min_length=1, max_length=64)
    atoms: list[IntentAtom] = Field(default=[], max_length=MAX_ITEMS)
    references: list[ReferenceBinding] = []
    conflicts: list[IntentConflict] = []
    coverage_state: Literal["complete", "partial", "unknown"]
    uncovered: list[Text] = []              # source sentences no atom covers
    empty_reason: Text = ""
    extractor_version: str
    evidence: list[Id] = []

    @model_validator(mode="after")
    def _grounded(self):
        _unique(self.atoms, "atom_id", "atom")
        _unique(self.sources, "source_id", "source")
        _unique(self.references, "reference_id", "reference")
        _unique(self.conflicts, "conflict_id", "conflict")
        src = {s.source_id: s for s in self.sources}
        for a in self.atoms:
            s = src.get(a.source_id)
            if s is None or s.sha256 != a.source_sha256:
                raise ValueError(f"atom {a.atom_id}: unknown source or stale source hash")
            if s.text[a.start_char:a.end_char] != a.source_text:
                raise ValueError(f"atom {a.atom_id}: span does not match the exact source text")
        ids = {a.atom_id for a in self.atoms}
        for c in self.conflicts:
            if set(c.atom_ids) - ids:
                raise ValueError(f"conflict {c.conflict_id} names unknown atoms")
        if not self.atoms and not (self.empty_reason and self.coverage_state == "complete"):
            raise ValueError("an empty extraction needs an explicit reason and complete coverage")
        if self.coverage_state == "complete" and self.uncovered:
            raise ValueError("coverage cannot be complete with uncovered source sentences")
        return self

    @property
    def unresolved(self) -> list[IntentConflict]:
        return [c for c in self.conflicts if not c.resolution]

    def content_hash(self) -> str:
        return canonical_hash(self)


# ── prompt versions ──────────────────────────────────────────────────────────────────────────────
ComponentName = Literal["subject", "environment", "composition", "lighting", "camera", "motion", "materials",
                        "style", "palette", "continuity"]
ComponentOrigin = Literal["user", "approved_reference", "planner", "inferred_style", "repair"]
ControlMode = Literal["native", "soft", "segmented", "unsupported"]


class PromptComponent(PromptRecord):
    name: ComponentName
    text: Text = Field(min_length=1)
    atom_ids: list[Id] = []
    origin: ComponentOrigin
    evidence_id: Id | None = None


class TemporalSegment(PromptRecord):
    segment_id: Id
    start_s: Num = Field(ge=0)
    end_s: Num
    event: Text = Field(min_length=1)
    subject_ids: list[Id] = []
    atom_ids: list[Id] = []
    start_state: Text = ""
    end_state: Text = ""
    overlap_reason: Text = ""               # explicit justification for an overlapping segment
    # Progression metadata (temporal choreography): a VGIF-style dependency expression over other segment_ids of
    # the same version (core/temporal_dependency), and the reason a deliberate cinematic hold may exceed the
    # no-progression limit. Both default to "" so earlier versions keep their fields.
    depends_on: Text = ""
    hold_reason: Text = ""

    @model_validator(mode="after")
    def _interval(self):
        if not self.end_s > self.start_s:
            raise ValueError(f"segment {self.segment_id}: half-open interval needs end_s > start_s")
        return self


class SpatialConstraint(PromptRecord):
    constraint_id: Id
    object_ids: list[Id] = Field(min_length=1)
    relation: Text = Field(min_length=1)
    box: tuple[Num, Num, Num, Num] | None = None          # normalized x0,y0,x1,y1
    coordinate_space: Literal["normalized_frame"] = "normalized_frame"
    source_sha256: Sha | None = None                      # measured frame/asset; None = inferred layout
    atom_ids: list[Id] = []
    mandatory: bool = False

    @model_validator(mode="after")
    def _box(self):
        if self.box is not None:
            x0, y0, x1, y1 = self.box
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError(f"constraint {self.constraint_id}: box must be ordered and inside [0,1]")
        return self

    @property
    def basis(self) -> str:
        return "measured" if self.source_sha256 else "inferred"


class PromptVersion(PromptRecord):
    parent_hash: Sha | None = None
    run_id: Id
    plan_id: Id
    plan_sha256: Sha
    shot_id: Id
    stage: Stage
    shot_duration_s: Num = Field(gt=0)
    intent_sha256: Sha
    global_components: list[PromptComponent] = []
    components: list[PromptComponent] = []
    cinematic_components: dict[str, Text] = Field(default_factory=dict, exclude_if=lambda value: not value)
    temporal_segments: list[TemporalSegment] = []
    spatial_constraints: list[SpatialConstraint] = []
    constraints: list[Text] = []            # negative / mandatory constraints in prompt wording
    locked_components: list[ComponentName] = []
    references: list[ReferenceBinding] = []
    temporal_mode: ControlMode = "unsupported"
    spatial_mode: ControlMode = "unsupported"
    template_version: str = Field(min_length=1)
    change_reason: Text = ""
    changed_components: list[str] = []
    evidence_ids: list[Id] = []
    created_at: str = Field(default_factory=now_iso)        # record metadata, never hashed

    @model_validator(mode="after")
    def _consistent(self):
        for group in (self.global_components, self.components):
            if len({c.name for c in group}) != len(group):
                raise ValueError("duplicate component names in one scope")
        _unique(self.temporal_segments, "segment_id", "segment")
        _unique(self.spatial_constraints, "constraint_id", "spatial constraint")
        _unique(self.references, "reference_id", "reference")
        names = {c.name for c in (*self.global_components, *self.components)}
        if set(self.locked_components) - names:
            raise ValueError("locked components must exist")
        segs = sorted(self.temporal_segments, key=lambda s: (s.start_s, s.end_s))
        for s in segs:
            if s.end_s > self.shot_duration_s + 1e-9:
                raise ValueError(f"segment {s.segment_id} ends after the shot")
        for a, b in zip(segs, segs[1:]):
            if b.start_s < a.end_s and not b.overlap_reason:
                raise ValueError(f"segments {a.segment_id}/{b.segment_id} overlap without a stated reason")
        if any(s.depends_on for s in self.temporal_segments):
            from core.temporal_dependency import DependencyError, validate_graph
            try:
                deps = validate_graph([{"id": s.segment_id, "depends_on": s.depends_on} for s in self.temporal_segments])
            except DependencyError as e:
                raise ValueError(f"temporal segment dependencies: {e}") from e
            start = {s.segment_id: s.start_s for s in self.temporal_segments}
            for sid, refs in deps.items():
                late = [r for r in refs if start[r] >= start[sid]]
                if late:
                    raise ValueError(f"segment {sid} depends on {late}, which do not start earlier")
        if self.temporal_segments and self.temporal_mode == "native":
            raise ValueError("native temporal control must be granted by a compiler profile, not a prompt version")
        if self.spatial_mode == "native":
            raise ValueError("native spatial control must be granted by a compiler profile, not a prompt version")
        return self

    def content(self) -> dict:
        return self.model_dump(mode="json", exclude={"created_at"})

    def content_hash(self) -> str:
        return canonical_hash(self.content())

    def component(self, name: str) -> PromptComponent | None:
        return next((c for c in self.components if c.name == name), None) or \
            next((c for c in self.global_components if c.name == name), None)

    def text(self) -> str:
        """All prompt wording a generator could receive (used by verification)."""
        parts = [c.text for c in (*self.global_components, *self.components)]
        parts.extend(self.cinematic_components.values())
        if self.stage == "motion":
            parts += [s.start_state for s in self.temporal_segments if s.start_state]
            parts += [s.event + (" " + s.end_state if s.end_state else "") for s in self.temporal_segments]
        parts += [s.relation for s in self.spatial_constraints]
        return "\n".join([*parts, *self.constraints])


# ── verification / compile ───────────────────────────────────────────────────────────────────────
Verdict = Literal["PRESERVED", "MISSING", "CONTRADICTED", "UNKNOWN"]
Mechanism = Literal["prompt", "overlay", "reference", "control", "none"]


class AtomVerdict(PromptRecord):
    atom_id: Id
    verdict: Verdict
    mechanism: Mechanism = "none"
    evidence: Text = ""                     # exact substring of the checked prompt/overlay when PRESERVED
    reason: Text = ""
    source: Literal["deterministic", "semantic"] = "deterministic"


class DeterministicCheck(PromptRecord):
    check_id: Id
    state: Literal["PASS", "FAIL"]
    detail: Text = ""


class IntentVerification(PromptRecord):
    prompt_hash: Sha
    intent_sha256: Sha
    shot_id: Id
    expected_atom_ids: list[Id]
    verdicts: list[AtomVerdict]
    checks: list[DeterministicCheck] = []
    validator: str
    validator_version: str
    state: Literal["PASS", "FAIL", "UNKNOWN"]

    @model_validator(mode="after")
    def _complete(self):
        ids = [v.atom_id for v in self.verdicts]
        if len(ids) != len(set(ids)) or set(ids) != set(self.expected_atom_ids):
            raise ValueError("verification must hold exactly one verdict per expected atom")
        return self

    def content_hash(self) -> str:
        return canonical_hash(self)


class CompiledPrompt(PromptRecord):
    prompt_text: str = Field(min_length=1, max_length=20_000)
    parameters: dict[str, Any] = {}
    endpoint: str = Field(min_length=1, max_length=200)
    profile_id: Id
    profile_sha256: Sha
    schema_sha256: Sha
    source_prompt_hash: Sha
    verification_hash: Sha | None
    stage: Stage
    temporal_mode: ControlMode
    spatial_mode: ControlMode
    limitations: list[Text] = []
    fingerprint: Sha
    anchor_sha256: Sha | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _no_media(self):
        def walk(v):
            if isinstance(v, str) and re.match(r"(?i)\s*(data:|https?://|file:)", v):
                raise ValueError("compiled parameters may not carry URLs or inline media")
            if isinstance(v, dict):
                for x in v.values():
                    walk(x)
            if isinstance(v, (list, tuple)):
                for x in v:
                    walk(x)
        walk(self.parameters)
        return self


# ── repair / history / preference ────────────────────────────────────────────────────────────────
PATCH_PATH = re.compile(r"(components|global_components)\.([a-z]+)|temporal\.([A-Za-z0-9_.:-]{1,64})\.(event|end_state)")


class PromptPatch(PromptRecord):
    base_hash: Sha
    shot_id: Id
    stage: Stage
    replacements: dict[str, Text] = Field(min_length=1, max_length=12)     # path -> new text
    parameter_changes: dict[str, Any] = {}
    defect_ids: list[Id] = Field(min_length=1)
    evidence_report_sha256: Sha
    invariants: list[Text] = []
    rationale: Text = Field(min_length=1)

    @model_validator(mode="after")
    def _paths(self):
        for path, text in self.replacements.items():
            if not PATCH_PATH.fullmatch(path):
                raise ValueError(f"patch path {path!r} is not an exact component path")
            if not text.strip():
                raise ValueError(f"patch path {path!r}: empty replacement")
        return self

    def content_hash(self) -> str:
        return canonical_hash(self)


class PromptArtifactRef(PromptRecord):
    kind: Literal["intent", "version", "verification", "compiled", "preference", "patch"]
    content_hash: Sha
    relpath: str
    bytes_sha256: Sha


class PreferenceRecord(PromptRecord):
    parent_media_sha256: Sha
    child_media_sha256: Sha
    parent_prompt_hash: Sha
    child_prompt_hash: Sha
    parent_report_sha256: Sha
    child_report_sha256: Sha
    brief_sha256: Sha
    plan_sha256: Sha
    intent_sha256: Sha
    evaluator_version: str = Field(min_length=1)
    profile_id: Id
    seed_supported: bool
    seed: Int | None = None
    experiment_id: Id
    replicate_id: Id
    observed_cost_usd: Num | None = Field(default=None, ge=0)
    observed_latency_ms: Int | None = Field(default=None, ge=0)
    decision: Literal["chosen_child", "chosen_parent", "tie", "incomparable"]   # overall: correctness, then artistic
    reason: Text = Field(min_length=1)
    # Three separate axes (never merged into one score):
    # correctness - Core's winner that strictly dominates on mandatory checks;
    # artistic    - Core's advisory rubric ordering among candidates with identical mandatory outcomes;
    # marketing   - audience/market evidence; no producer exists yet, so it is recorded as not_measured.
    correctness: Literal["chosen_child", "chosen_parent", "tie", "incomparable"] = "tie"
    artistic: Literal["chosen_child", "chosen_parent", "tie", "not_assessed", "incomparable"] = "not_assessed"
    artistic_source: Literal["human_review", "model_prediction"] | None = None
    artistic_dimensions: list[Id] = []
    marketing: Literal["chosen_child", "chosen_parent", "tie", "not_measured"] = "not_measured"
    marketing_evidence_ids: list[Id] = []
    targeted_defect_ids: list[Id] = []
    human_review: Literal["none", "pending", "reviewed"] = "none"
    reviewer_ids: list[Id] = []

    @model_validator(mode="after")
    def _honest(self):
        if self.seed is not None and not self.seed_supported:
            raise ValueError("a seed is recorded only where the endpoint supports it")
        if self.human_review == "reviewed" and not self.reviewer_ids:
            raise ValueError("a reviewed preference names its reviewers")
        if self.human_review != "reviewed" and self.reviewer_ids:
            raise ValueError("reviewer ids without a completed review")
        if len(set(self.reviewer_ids)) != len(self.reviewer_ids):
            raise ValueError("duplicate reviewer ids")
        if self.artistic in ("chosen_child", "chosen_parent", "tie") and (not self.artistic_source or not self.artistic_dimensions):
            raise ValueError("an artistic preference names its source and rubric dimensions")
        if self.artistic in ("chosen_child", "chosen_parent") and self.correctness != "tie":
            raise ValueError("artistic preference only orders candidates with identical mandatory outcomes")
        if self.artistic_source == "human_review" and self.human_review != "reviewed":
            raise ValueError("a human artistic preference requires a completed, attributed review")
        if self.marketing != "not_measured" and not self.marketing_evidence_ids:
            raise ValueError("a marketing preference requires audience/market evidence ids")
        decided = [x for x in (self.correctness, self.artistic) if x in ("chosen_child", "chosen_parent")]
        if self.decision in ("chosen_child", "chosen_parent") and (not decided or self.decision != decided[0]):
            raise ValueError("overall decision must follow correctness, then artistic")
        return self

    @property
    def trainable(self) -> bool:
        """Only a decided, comparable pair is a chosen/rejected example; ties/incomparable never are."""
        return self.decision in ("chosen_child", "chosen_parent")

    def axis_decision(self, axis: str) -> str:
        return {"correctness": self.correctness, "artistic": self.artistic, "marketing": self.marketing}[axis]
