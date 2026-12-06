"""Stage-event verification with a MOCKED evaluator.

Every semantic answer in this file is scripted. These tests prove the plumbing:
- the request shape
- the interval parsing
- the VGIF dependency logic
- the separate chronology check
- the NOT_VERIFIED handling

They say nothing about whether a live vision model can recognise these events; that is unqualified. Decoded-frame
evidence is in test_progression_decoded.py.
"""
import sys
from pathlib import Path

import pytest

from core.analyzers import Analyzers, GatewayVLM
from core.evaluation import Question
from core.schemas import CheckResult, Plan, Shot
from core.temporal_events import event_questions, stage_checks

sys.path.insert(0, str(Path(__file__).parent))
STAGES = [
    {"stage_id": "approach", "start_s": 0, "end_s": 1.5, "event": "the camera approaches the closed clasp"},
    {"stage_id": "open", "start_s": 1.5, "end_s": 3.0, "event": "a hand opens the clasp", "depends_on": "approach"},
    {"stage_id": "reveal", "start_s": 3.0, "end_s": 4.5, "event": "the bag opens and reveals its interior",
     "depends_on": "open"},
]


def make_plan(stages=STAGES, dur=4.5):
    shot = Shot(shot_id="s1", duration_s=dur, description="closed bag", modality="generated_video",
                action="a hand opens the clasp", motion_requirement="subject_and_camera", camera="slow push in",
                end_state="the interior is revealed")
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=dur, shots=[shot],
                creative_planning={"shots": [{"shot_id": "s1", "duration_s": dur, "action_stages": stages}]}), shot


def ev(stage, state, t=None):
    return CheckResult(check_id=f"event:s1:{stage}", family="action", mandatory=False, state=state, shot_ids=["s1"],
                       time_s=t, evidence=[f"scripted {stage}"],
                       reason="" if state in ("PASS", "FAIL") else "scripted: model could not decide")


def by_id(checks):
    return {c.check_id: c for c in checks}


# ── Case 3: three sequential stages of one action ──────────────────────────────────────────────────────
def test_three_sequential_stages_pass_dependency_and_order():
    plan, shot = make_plan()
    out = by_id(stage_checks(plan, shot, [ev("approach", "PASS", (0.4, 1.3)), ev("open", "PASS", (1.6, 2.9)),
                                          ev("reveal", "PASS", (3.1, 4.4))]))
    assert out["temporal:dependency@s1"].state == "PASS" and out["temporal:order@s1"].state == "PASS"
    assert out["event:s1:open"].observed["observed_interval_s"] == [1.6, 2.9]
    assert out["event:s1:open"].expected["planned_interval_s"] == [1.5, 3.0]
    assert all(c.mandatory for c in out.values())                     # every declared stage is required (50ac608)


# ── Case 4: correct actions in the wrong order ──────────────────────────────────────────────────────────
def test_correct_actions_in_wrong_order_pass_dependency_but_fail_order():
    plan, shot = make_plan()
    out = by_id(stage_checks(plan, shot, [ev("approach", "PASS", (3.1, 4.4)), ev("open", "PASS", (1.6, 2.9)),
                                          ev("reveal", "PASS", (0.2, 1.2))]))
    assert out["temporal:dependency@s1"].state == "PASS"              # every required event occurred ...
    order = out["temporal:order@s1"]
    assert order.state == "FAIL" and "reversed" in order.reason       # ... but not in this order
    assert order.suggestion.operation == "regenerate_motion" and order.suggestion.target.shot_ids == ["s1"]


# ── Case 5: missing intermediate action ─────────────────────────────────────────────────────────────────
def test_missing_intermediate_stage_blocks_dependents():
    plan, shot = make_plan()
    out = by_id(stage_checks(plan, shot, [ev("approach", "PASS", (0.4, 1.3)), ev("open", "FAIL"),
                                          ev("reveal", "PASS", (3.1, 4.4))]))
    dep = out["temporal:dependency@s1"]
    rows = {r["id"]: r for r in dep.observed["rows"]}
    assert dep.state == "FAIL" and rows["reveal"]["observed"] == "PASS" and rows["reveal"]["state"] == "FAIL"
    assert rows["reveal"]["dependency_failed_ids"] == ["open"]
    assert out["temporal:order@s1"].state == "NOT_VERIFIED"           # order cannot be certified without 'open'
    assert out["event:s1:open"].suggestion.operation == "regenerate_motion"


def test_ambiguous_or_unlocated_evidence_is_not_verified():
    plan, shot = make_plan()
    out = by_id(stage_checks(plan, shot, [ev("approach", "PASS", (0.4, 1.3)), ev("open", "PASS", None),
                                          ev("reveal", "NOT_VERIFIED")]))
    assert out["event:s1:open"].state == "NOT_VERIFIED" and "lacks valid localized source evidence" in out["event:s1:open"].reason
    assert out["temporal:dependency@s1"].state == "NOT_VERIFIED"
    assert out["temporal:order@s1"].state == "NOT_VERIFIED"


def test_same_sampled_start_frame_is_not_resolved_as_ordered():
    plan, shot = make_plan()
    out = by_id(stage_checks(plan, shot, [ev("approach", "PASS", (0.4, 1.3)), ev("open", "PASS", (0.4, 2.9)),
                                          ev("reveal", "PASS", (3.1, 4.4))]))
    assert out["temporal:order@s1"].state == "NOT_VERIFIED"


def test_no_stages_no_checks():
    plan, shot = make_plan(stages=[])
    assert stage_checks(plan, shot, []) == [] and event_questions(plan, shot) == []


# ── GatewayVLM parsing of event answers (scripted model output, no gateway) ────────────────────────────
class ScriptedVLM(GatewayVLM):
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def _ask(self, image_paths, statements, context, deadline=None):
        self.calls.append((list(image_paths), statements))
        return self.answers


def test_event_answers_need_frame_range_but_not_subject_motion():
    frames = [(t, f"f{i}.png") for i, t in enumerate((0.4, 1.1, 1.9, 2.6, 3.4, 4.1))]
    qs = [Question("event:s1:a", "action", "x", "s1", False), Question("event:s1:b", "action", "y", "s1", False),
          Question("event:s1:c", "action", "z", "s1", False), Question("action:s1", "action", "w", "s1")]
    vlm = ScriptedVLM({"0": {"holds": True, "evidence": "camera nearer to clasp in frames 0-1", "frame_range": [0, 1]},
                       "1": {"holds": True, "evidence": "hand visible"},                       # no range
                       "2": {"holds": None, "evidence": "lid partly occluded"},
                       "3": {"holds": True, "evidence": "hand moves", "frame_range": [2, 3]}})  # no subject_motion
    got = vlm.inspect_frames(frames, qs)
    assert got["event:s1:a"].state == "PASS" and got["event:s1:a"].time_s == (0.4, 1.1)
    assert got["event:s1:b"].state == "NOT_VERIFIED" and got["event:s1:c"].state == "NOT_VERIFIED"
    assert got["action:s1"].state == "NOT_VERIFIED"                    # action still needs subject_motion:true
    assert len(vlm.calls) == 1 and "frame_range" in vlm.calls[0][1][0][1]


def test_temporal_checks_adds_events_to_the_same_single_frame_request(tmp_path):
    """Real decoded footage, scripted semantics: one inspect_frames call carries action, end state, deformation
    and every stage question; results become event/dependency/order checks."""
    import progression_fixtures as F
    from core.clip_checks import temporal_checks
    path = F.three_stages(tmp_path / "stages.mp4")
    plan, shot = make_plan()
    calls = []

    def inspect(frames, questions, *, deadline=None):
        calls.append([q.question_id for q in questions])
        from core.analyzers import Judgement
        n = len(frames)
        rng = {"event:s1:approach": (0, 1), "event:s1:open": (2, 3), "event:s1:reveal": (4, n - 1)}
        return {q.question_id: Judgement("PASS", 0.9, ("scripted",), time_s=(frames[rng[q.question_id][0]][0],
                                                                           frames[rng[q.question_id][1]][0]))
                if q.question_id in rng else Judgement("PASS", 0.9, ("scripted",), time_s=(frames[0][0], frames[-1][0]))
                for q in questions}

    checks, _, _ = temporal_checks(path, shot, plan, analyzers=Analyzers(inspect_frames=inspect), ref_paths={},
                                   deadline=None, workdir=tmp_path)
    out = by_id(checks)
    assert len(calls) == 1 and {"event:s1:approach", "event:s1:open", "event:s1:reveal"} <= set(calls[0])
    assert out["temporal:order@s1"].state == "PASS" and out["temporal:dependency@s1"].state == "PASS"
    starts = [out[f"event:s1:{s}"].observed["observed_interval_s"][0] for s in ("approach", "open", "reveal")]
    assert starts == sorted(starts)
