"""Temporal choreography in planning and HAPE: action_stages are validated by the existing pre-production
validator and become the existing TemporalSegment records (no second planner). Deterministic, no provider."""
from copy import deepcopy
from pathlib import Path

import pytest

from agent.planner import fallback_concept, read_brief
from creative.action_stages import segments_for, validate_stages
from creative.planning import compile_instructions, ground_brief, to_plan, validate_concept

ROOT = Path(__file__).resolve().parents[1]
CAPS = {"cap-open": {"state": "VERIFIED", "evidence_ref": "fixture", "modalities": ["generative_motion"],
                     "actions": ["a hand opens the clasp"], "camera_moves": ["slow push in"]}}
STAGES = [
    {"stage_id": "approach", "start_s": 0, "end_s": 1.0, "event": "the camera approaches the closed gold clasp"},
    {"stage_id": "open", "start_s": 1.0, "end_s": 2.0, "event": "a gloved hand lifts and opens the clasp",
     "depends_on": "approach", "end_state": "clasp open"},
    {"stage_id": "reveal", "start_s": 2.0, "end_s": 3.0, "event": "the bag flap swings back and reveals the lining",
     "depends_on": "open"},
]


@pytest.fixture
def inputs():
    brief = read_brief(ROOT / "briefs/hidden/no-slop-allowed.md")
    direction = ground_brief(brief)
    concept = fallback_concept(direction)
    concept["shots"][0].update(modality="generative_motion", subject_actions=["a hand opens the clasp"],
                               camera_movement="slow push in", capability_id="cap-open", permitted_fallback="fail",
                               action_stages=deepcopy(STAGES))
    return brief, direction, concept


def codes(concept, direction):
    return {i["code"] for i in validate_concept(concept, direction, capabilities=CAPS)["issues"]}


def test_three_stages_of_one_action_pass_existing_validation(inputs):
    _, d, c = inputs
    assert validate_concept(c, d, capabilities=CAPS)["state"] == "PASS"


def test_stages_do_not_lift_the_single_action_or_capability_rules(inputs):
    _, d, c = inputs
    c["shots"][0]["subject_actions"] = ["a hand opens the clasp", "the bag spins"]
    assert "COMPLEXITY" in codes(c, d)
    _, d, c2 = inputs
    c2["shots"][0]["action_stages"][1]["event"] = "a hand opens the clasp then the bag transforms into a bird"
    assert "COMPLEXITY" in codes(c2, d)


@pytest.mark.parametrize("mutate,code", [
    (lambda s: s.__setitem__(2, {**s[2], "start_s": 2.6}), None),                        # 0.6 s gap: allowed
    (lambda s: s.__setitem__(2, {**s[2], "start_s": 0.5}), "STAGE_ORDER"),                # overlap
    (lambda s: s.__setitem__(1, {**s[1], "depends_on": "reveal"}), "STAGE_DEPENDENCY"),   # later stage
    (lambda s: s.__setitem__(1, {**s[1], "depends_on": "ghost"}), "STAGE_DEPENDENCY"),    # unknown id
    (lambda s: s.__setitem__(1, {**s[1], "depends_on": "approach &"}), "STAGE_DEPENDENCY"),
    (lambda s: s.__setitem__(1, {**s[1], "stage_id": "approach"}), "STAGE_DEPENDENCY"),    # duplicate id
    (lambda s: s.__setitem__(1, {**s[1], "event": "opening"}), "STAGE_PROGRESSION"),       # label, not visual
    (lambda s: s.__setitem__(2, {**s[2], "event": "a gloved hand lifts and opens the clasp"}), "STAGE_PROGRESSION"),
    (lambda s: s.append({"stage_id": "x", "start_s": 2.9, "end_s": 3, "event": "a b c d"}), "ACTION_STAGES"),
])
def test_stage_validation(inputs, mutate, code):
    _, d, c = inputs
    mutate(c["shots"][0]["action_stages"])
    got = {x[0] for x in validate_stages(c["shots"][0])}
    assert (code in got) if code else not got, got


def test_static_gap_beyond_limit_needs_an_explicit_hold_stage(inputs):
    _, d, c = inputs
    shot = c["shots"][0]
    shot["action_stages"] = [STAGES[0], {**STAGES[2], "start_s": 2.8, "end_s": 3.0, "depends_on": "approach"}]
    assert "STAGE_PROGRESSION" in {x[0] for x in validate_stages(shot)}        # 1.0-2.8 s: 1.8 s of nothing
    shot["action_stages"] = [STAGES[0], {"stage_id": "hold", "start_s": 1.0, "end_s": 2.8,
                                         "event": "the closed clasp rests untouched in silence",
                                         "hold_reason": "anticipation before the reveal"},
                             {**STAGES[2], "start_s": 2.8, "end_s": 3.0, "depends_on": "approach"}]
    assert validate_stages(shot) == []


def test_stages_reach_typed_plan_b_instructions_and_hape_segments(inputs):
    brief, d, c = inputs
    plan = to_plan(brief, c, d, {"selected_index": 0, "concepts": []}, 1, capabilities=CAPS)
    spec = plan.creative_planning["shots"][0]
    assert spec["action_stages"] == STAGES                                          # carried unchanged
    assert "Action stages of the one declared action" in compile_instructions(c, c["shots"][0])["motion"]
    from core.config import ExecutionConfig
    from creative.prompt_engine import extract_atoms
    from creative.prompt_engine.compiler import _sentences  # noqa: F401  (existing temporal compilation)
    from creative.prompt_engine.expand import structure_prompt
    intent = extract_atoms(brief, plan)
    v = structure_prompt(intent=intent, plan=plan, shot=plan.shots[0], stage="motion",
                         config=ExecutionConfig(hape_enabled=True), run_id="r")
    assert [(s.segment_id, s.start_s, s.end_s, s.depends_on) for s in v.temporal_segments] == [
        ("approach", 0, 1.0, ""), ("open", 1.0, 2.0, "approach"), ("reveal", 2.0, 3.0, "open")]
    assert "the bag flap swings back and reveals the lining" in v.text()
    k = structure_prompt(intent=intent, plan=plan, shot=plan.shots[0], stage="keyframe",
                         config=ExecutionConfig(hape_enabled=True), run_id="r")
    assert k.temporal_segments == []                                                # keyframe = start image only


def test_expansion_payload_carries_fixed_stages_and_style_clause_only_when_staged(inputs):
    from creative.prompt_engine.templates import expansion_payload
    from core.schemas import Shot
    shot = Shot(shot_id="s1", duration_s=3, description="bag", modality="generated_video")
    plain = expansion_payload(shot=shot, fixed={}, atoms=[], delegated=False, mode="i2v", max_tokens=10, model="m")
    staged = expansion_payload(shot=shot, fixed={}, atoms=[], delegated=False, mode="i2v", max_tokens=10, model="m",
                               segments=segments_for({"action_stages": STAGES}),
                               art_direction={"identity": "hand-painted watercolour storybook"})
    assert "temporal_stages" not in plain["prompt"] and "Temporal stages" not in plain["system_prompt"]
    assert '"stage_id": "open"' in staged["prompt"]
    assert "never add photographic, realistic or live-action descriptors" in staged["system_prompt"]


def test_tempact_photoreal_rules_are_not_adopted():
    from creative.prompt_engine import temporal_templates as t
    from agent.planner import SYSTEM
    for excluded in (*t.STAGE_WRITING_EXCLUDED, *t.STAGE_EXPANSION_EXCLUDED):
        assert excluded not in SYSTEM
    assert "volumetric lighting" not in SYSTEM and "action_stages" in SYSTEM
    assert t.style_mode({"identity": "surreal paper-cut collage"}) == "non_photographic"
    assert t.style_mode({"identity": "photographic luxury still life"}) == "photographic"


def test_prompt_version_rejects_bad_segment_dependencies():
    from creative.prompt_engine.schemas import PromptVersion
    from tests.hape_fixtures import manifest, plan, version
    p = plan(); v = version(manifest(p=p), p)
    segs = [s.model_copy(update={"depends_on": d}) for s, d in zip(v.temporal_segments, ("t2", "t1"))]
    with pytest.raises(ValueError, match="cycle|do not start earlier"):
        PromptVersion(**{**v.content(), "temporal_segments": [s.model_dump() for s in segs]})
    ok = [v.temporal_segments[0], v.temporal_segments[1].model_copy(update={"depends_on": "t1"})]
    assert PromptVersion(**{**v.content(), "temporal_segments": [s.model_dump() for s in ok]}).temporal_segments[1].depends_on == "t1"
