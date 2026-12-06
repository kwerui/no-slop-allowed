"""Staging-only semantic judge: used for a declared same-intent execution staging, never for ordinary
structured preparation; priced into admission; bounded by its admitted input envelope. Fixture gateways only."""
import asyncio
import json

import pytest

from core.config import ExecutionConfig
from core.deadline import Deadline
from core.providers import ProviderResult
from creative.experiments.hape_offline import fixture
from creative.prompt_engine.session import HapeBlocked, HapeSession, prepare
from creative.prompt_engine.verify import JudgeRoute, verify_semantic
from hape_fixtures import manifest, plan as fixture_plan, version

STAGING = JudgeRoute(endpoint="openrouter/router", model="judge-model", cost_estimate_usd=0.13,
                     max_input_bytes=32768)


class RecordingGateway:
    """Answers every judge request PRESERVED with an exact prompt span (fixture, not a model)."""
    def __init__(self):
        self.calls = []

    async def call(self, endpoint, arguments, **kw):
        self.calls.append((endpoint, arguments, kw))
        payload = json.loads(arguments["prompt"])
        span = payload["prompt"][:40]
        return ProviderResult(status="succeeded", output={"verdicts": [
            {"atom_id": r["atom_id"], "verdict": "PRESERVED", "evidence": span, "reason": "fixture"}
            for r in payload["requirements"]]})


ALT = {"id": "alt1", "authorization": "same_intent_staging", "action_execution": "one slow, clear sway of the petals",
       "completion_window": {"start_s": 0, "finish_by_s": 3}, "applicable_defects": ["action"],
       "refresh_anchor": False}


@pytest.fixture(scope="module")
def fx(tmp_path_factory):
    """The offline HAPE fixture (hape_offline.fixture), planned with one canonical same-intent staging declared on
    its generated shot, so the plan's compiled instructions carry it exactly as the planner would."""
    from copy import deepcopy
    from agent.planner import fallback_concept
    from creative.planning import ground_brief, select_concept, to_plan
    out = fixture(tmp_path_factory.mktemp("staging_judge") / "in")
    direction = ground_brief(out["brief"], references=[out["reference"]])
    concept = deepcopy(fallback_concept(direction))
    spec = concept["shots"][0]
    spec.update(modality="generative_motion", reference_ids=["ref-flower"], requires_exact_identity=True,
                capability_id="mock", subject_actions=["petals sway"], permitted_fallback="fail")
    spec["execution_alternatives"] = [dict(ALT, opening=spec["keyframe"])]
    chosen, selected = select_concept([concept], direction, capabilities=out["capabilities"])
    out["plan"] = to_plan(out["brief"], chosen, direction, selected, 4, capabilities=out["capabilities"])
    out["spec"] = spec
    return out


def session(fx, **kw):
    return HapeSession.open(config=ExecutionConfig(hape_enabled=True), brief=fx["brief"], plan=fx["plan"],
                            run_id="sj", **kw)


def canonical(fx):
    from creative.shot_direction import execution_alternative
    return execution_alternative(fx["spec"])


def run_prepare(fx, s, tmp_path, gateway, alt):
    shot = next(x for x in fx["plan"].shots if x.modality == "generated_video")
    return asyncio.run(prepare(s, plan=fx["plan"], shot=shot, stage="motion", route=fx["routes"]["motion"],
                               anchor_sha256="a" * 64, gateway=gateway, deadline=Deadline.after(60),
                               workdir=tmp_path, alternative=alt(fx) if alt else None))


def test_ordinary_structured_prepare_stays_deterministic_with_a_staging_judge(fx, tmp_path):
    s = session(fx, staging_judge_route=STAGING)
    assert s.judge_route is None and s.staging_judge is STAGING
    gw = RecordingGateway()
    prepared = run_prepare(fx, s, tmp_path, gw, None)
    assert gw.calls == [] and prepared.mode == "structured"
    assert "+semantic" not in prepared.verification.validator


def test_declared_staging_uses_exactly_one_staging_judge_call(fx, tmp_path):
    gw = RecordingGateway()
    prepared = run_prepare(fx, session(fx, staging_judge_route=STAGING), tmp_path, gw, canonical)
    assert prepared.mode == "structured_staging" and len(gw.calls) == 1
    endpoint, args, kw = gw.calls[0]
    assert endpoint == "openrouter/router" and args["model"] == "judge-model" and kw["cost_estimate_usd"] == 0.13
    assert "shot-scope" in [r["atom_id"] for r in json.loads(args["prompt"])["requirements"]]
    assert "Stage the original required action this way" in prepared.compiled.prompt_text


def test_staging_without_an_admitted_judge_is_refused_before_any_call(fx, tmp_path):
    gw = RecordingGateway()
    with pytest.raises(HapeBlocked, match="admitted semantic verification"):
        run_prepare(fx, session(fx), tmp_path, gw, canonical)
    assert gw.calls == []


def test_staging_exposure_is_priced_only_when_a_staging_judge_exists(fx):
    pairs = [("s1", "keyframe"), ("s1", "motion")]
    plain = session(fx).exposure(pairs, [("s1", "motion")])
    assert plain["requests_bound"] == 0 and plain["usd_bound"] == 0
    priced = session(fx, staging_judge_route=STAGING).exposure(pairs, [("s1", "motion")])
    assert priced["requests_bound"] == 1 and priced["usd_bound"] == pytest.approx(0.13)
    unpriced = session(fx, staging_judge_route=JudgeRoute("openrouter/router", "m", None)).exposure(
        pairs, [("s1", "motion")])
    assert unpriced["usd_bound"] is None and "evaluation:hape.staging_verify" in unpriced["unknown_price_routes"]


def test_staging_judge_stages_counts_only_refreshable_declared_stagings():
    from types import SimpleNamespace
    from creative.production import staging_judge_stages
    base = {"modality": "generative_motion", "subject_actions": ["a hand turns the clasp"], "keyframe": "open",
            "duration_s": 4}
    alt = {"id": "a", "authorization": "same_intent_staging", "opening": "open", "action_execution": "one turn",
           "completion_window": {"start_s": 0, "finish_by_s": 3}, "applicable_defects": ["action"],
           "refresh_anchor": False}
    shots = [dict(base, shot_id="s1", execution_alternatives=[alt]),
             dict(base, shot_id="s2", execution_alternatives=[dict(alt, refresh_anchor=True, opening="new")]),
             dict(base, shot_id="s3")]
    plan = SimpleNamespace(creative_planning={"selected_concept": {"shots": shots}})
    assert staging_judge_stages(plan, {"s1", "s2", "s3"}) == [("s1", "motion"), ("s2", "keyframe"), ("s2", "motion")]
    assert staging_judge_stages(plan, {"s3"}) == []


def test_judge_request_beyond_the_priced_input_envelope_is_never_sent():
    m, p = manifest(), fixture_plan()
    gw = RecordingGateway()
    tiny = JudgeRoute("openrouter/router", "judge-model", 0.13, max_input_bytes=64)
    r = asyncio.run(verify_semantic(version(m, p), m, plan=p, shot=p.shots[0], gateway=gw, deadline=None,
                                    llm_route=tiny, run_scope="exp"))
    assert gw.calls == [] and r.state == "UNKNOWN"


@pytest.mark.parametrize("entry,expected", [
    (None, None),
    ({"model": "anthropic/claude-sonnet-5.5"}, "ok"),
    ({"model": "other/model"}, None),
    ({"model": "anthropic/claude-sonnet-5.5", "max_input_bytes": 10 ** 9}, None),
    ({"model": "anthropic/claude-sonnet-5.5", "max_output_tokens": 99999}, None),
])
def test_staging_judge_route_requires_an_admitted_bounded_entry(monkeypatch, entry, expected):
    import creative.route_selection as rs
    full = {"endpoint": "openrouter/router", "unit": "request_upper_bound", "usd": 0.13,
            "basis": "conservative_request_upper_bound", "max_output_tokens": 1200, "max_input_bytes": 32768}
    pricing = {} if entry is None else {rs.STAGING_JUDGE_KEY: {**full, **entry}}
    prices = {} if entry is None else {rs.STAGING_JUDGE_KEY: {"endpoint": "openrouter/router",
                                                              "unit": "request_upper_bound", "usd": 0.13}}
    monkeypatch.setattr(rs, "catalog", lambda: ({"pricing": pricing, "_route_admission": {"prices": prices}}, None))
    route = rs.staging_judge_route("anthropic/claude-sonnet-5.5")
    if expected is None:
        assert route is None
    else:
        assert route.cost_estimate_usd == 0.13 and route.max_input_bytes == 32768 and route.max_output_tokens == 1200


def test_judge_request_enables_mandatory_reasoning_within_the_admitted_cap():
    """LV run4: hape.verify got HTTP 422 'Reasoning is mandatory for this endpoint and cannot be disabled'."""
    from creative.prompt_engine.verify import JudgeRoute, judge_request
    from hape_fixtures import manifest, plan, version
    m, p = manifest(), plan()
    route = JudgeRoute("openrouter/router", "anthropic/claude-sonnet-5.5", .13, max_output_tokens=1200)
    args = judge_request(version(m, p), m.atoms[:1], route)
    assert args["reasoning"] is True and args["max_tokens"] == 1200
