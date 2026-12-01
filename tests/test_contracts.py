"""Contract tests for docs/recovery/SHARED_CONTRACTS.md (contract version 2.0). Offline, no providers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.deadline import Deadline, DeadlineExceeded, StageBudgets
from core.schemas import (CONTRACT_VERSION, BriefFact, Candidate, DefectEvidence, MediaAsset, NextAction,
                          OverlaySpec, Plan, ProviderAttempt, ReferenceAsset, RepairTarget, Requirement, Shot,
                          ToolCall)

ROOT = Path(__file__).resolve().parents[1]


class FakeClock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


# ── legacy compatibility ────────────────────────────────────────────────────────────────────────
def _legacy_plans():
    """Every plan embedded in the committed competition traces (written by baseline producers)."""
    for tp in sorted((ROOT / "outputs").glob("*/traces.json")):
        doc = json.loads(tp.read_text(encoding="utf-8"))
        for st in doc.get("steps", []):
            p = (st.get("outputs") or {}).get("plan")
            if isinstance(p, dict) and "shots" in p:
                yield tp.parent.name, p


def test_contract_version():
    assert CONTRACT_VERSION == "2.1"


def test_committed_legacy_plans_still_validate_and_are_marked_legacy():
    plans = list(_legacy_plans())
    assert plans, "expected at least one committed plan fixture"
    for name, raw in plans:
        plan = Plan.model_validate(raw)
        assert plan.is_legacy, name                        # unknown intent is never declared intent
        assert all(s.modality == "unspecified" and not s.intent_declared for s in plan.shots), name


def test_committed_legacy_candidates_still_validate():
    n = 0
    for tp in sorted((ROOT / "outputs").glob("*/traces.json")):
        for entry in json.loads(tp.read_text(encoding="utf-8")).get("lineage", []):
            c = Candidate.model_validate(entry["candidate"])
            assert c.assets == [] and c.degradations() == []
            n += 1
    assert n >= 1


def test_legacy_toolcall_round_trip():
    tc = ToolCall.model_validate({"tool": "fal-ai/x", "arguments": {}, "result": {}, "cost_usd": 0.1})
    assert tc.status is None and tc.request_id is None


# ── plan intent ─────────────────────────────────────────────────────────────────────────────────
def _v2_plan() -> Plan:
    return Plan(brief_id="no-slop-allowed", concept="c", format="15s 16:9", duration_s=2.5,
                facts=[BriefFact(fact_id="fact:prize", value="$4,000 in prizes", source_id="brief:no-slop-allowed")],
                references=[ReferenceAsset(reference_id="ref:logo", uri="refs/logo.png", sha256="ab", kind="logo",
                                           provenance="supplied", approved=True)],
                objective="Get builders to sign up", planner="llm:test",
                shots=[Shot(shot_id="s5", duration_s=2.5, description="Prize card", purpose="payoff",
                            modality="motion_graphic", motion_requirement="graphic", action="amount counts up",
                            end_state="'$4,000 IN PRIZES' legible", reference_ids=["ref:logo"],
                            overlays=[OverlaySpec(overlay_id="o-prize", text="$4,000 IN PRIZES",
                                                  fact_ids=["fact:prize"])],
                            allowed_fallbacks=["title_card"])])


def test_v2_plan_round_trips_exactly():
    p = _v2_plan()
    q = Plan.model_validate_json(p.model_dump_json())
    assert q == p and not q.is_legacy
    assert q.shots[0].overlays[0].text == "$4,000 IN PRIZES"        # exact characters survive
    assert q.facts[0].inferred is False and q.objective_inferred is True


def test_unknown_modality_rejected():
    with pytest.raises(ValidationError):
        Shot(shot_id="s1", duration_s=1, description="d", modality="hologram")


def test_partial_intent_is_not_declared():
    s = Shot(shot_id="s1", duration_s=1, description="d", modality="generated_video")
    assert not s.intent_declared


# ── media assets ────────────────────────────────────────────────────────────────────────────────
def test_still_for_intended_video_is_degraded_even_without_reason():
    a = MediaAsset(shot_id="s2", stage="motion", uri="s2.jpg", intended_media_type="video",
                   actual_media_type="image", requested_model="fal-ai/video")
    assert a.degraded and a.actual_model is None
    c = Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4", assets=[a])
    assert c.degradations() == ["s2:motion:video->image:no reason given"]


def test_matching_asset_is_not_degraded():
    a = MediaAsset(shot_id="s1", stage="motion", uri="s1.mp4", intended_media_type="video",
                   actual_media_type="video", actual_model="fal-ai/video", sha256="cd")
    assert not a.degraded


# ── provider attempts ───────────────────────────────────────────────────────────────────────────
def test_attempt_to_tool_call_keeps_lifecycle():
    a = ProviderAttempt(logical_id="l1", operation="creative.motion:s2", endpoint="fal-ai/video",
                        provider_request_id="req-1", state="unknown", cancel_requested=True,
                        cancel_confirmed=False, cost_estimate_usd=0.2, cost_at_risk_usd=0.2)
    tc = a.to_tool_call()
    assert tc.status == "unknown" and tc.request_id == "req-1" and tc.attempt_id == a.attempt_id
    assert tc.cost_usd == 0.2 and tc.result["cancel_confirmed"] is False


def test_attempt_state_vocabulary_is_closed():
    with pytest.raises(ValidationError):
        ProviderAttempt(logical_id="l", operation="o", endpoint="e", state="done")


# ── reserved evaluation/repair interfaces ──────────────────────────────────────────────────────
def test_repair_target_requires_explicit_scope():
    with pytest.raises(ValidationError):
        RepairTarget(stage="overlay")
    assert RepairTarget(stage="full_cut", full_cut=True).full_cut
    na = NextAction(route_to="creative", instructions="x",
                    repair_targets=[RepairTarget(shot_ids=["s5"], stage="overlay")])
    assert na.repair_targets[0].shot_ids == ["s5"]
    assert NextAction(route_to="creative", instructions="x").repair_targets == []


def test_defect_evidence_defaults_to_not_verified():
    d = DefectEvidence(requirement_ids=["fact:prize"], shot_ids=["s5"], stage="overlay",
                       expected={"text": "$4,000"}, observed={"text": "£4,000"})
    assert d.state == "NOT_VERIFIED"
    assert Requirement(requirement_id="fact:prize", kind="fact").required


# ── deadline ────────────────────────────────────────────────────────────────────────────────────
def test_deadline_clip_and_admit():
    clk = FakeClock()
    d = Deadline.after(100, clock=clk)
    assert d.clip(30) == 30 and d.clip(None, reserve_s=40) == 60
    clk.t += 90
    assert d.clip(30, reserve_s=5) == 5 and d.remaining() == 10
    with pytest.raises(DeadlineExceeded):
        d.admit("render", min_s=60, reserve_s=5)
    clk.t += 20
    assert d.clip(30) == 0 and d.expired()               # never negative, no floor


def test_deadline_child_never_outlives_parent():
    clk = FakeClock()
    d = Deadline.after(50, clock=clk)
    c = d.child(500, reserve_s=10)
    assert c.remaining() == 40


def test_deadline_from_env_earliest_end_wins():
    clk, wall = FakeClock(0.0), FakeClock(1_000_000.0)
    d = Deadline.from_env(900, clock=clk, wall=wall, env={"SLON_DEADLINE_EPOCH": str(1_000_000 + 300)})
    assert d.remaining() == 300
    # CORE-010: a malformed supervisor deadline is rejected before scheduling (it used to be ignored,
    # which silently extended the run past the supervisor's intended end)
    with pytest.raises(ValueError):
        Deadline.from_env(900, clock=clk, wall=wall, env={"SLON_DEADLINE_EPOCH": "garbage"})


def test_stage_budgets_serialise():
    b = StageBudgets().as_dict()
    assert b["repair_caps"]["creative.render"] is None and b["package_reserve"] > 0
    json.dumps(b)
