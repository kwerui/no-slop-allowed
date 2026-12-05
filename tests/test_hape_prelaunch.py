"""HAPE/production regressions BUG-22..28 on the offline fake transport (paid=False, local bytes, $0)."""
import asyncio
import json

import pytest

from creative.experiments.hape_offline import FakeMediaTransport, FixtureEvaluator
from creative.prompt_engine.expand import ExpandRoute
from test_hape_integration import FLUX, KLING, Env, asset

GOOD = json.dumps({"components": {"environment": "a quiet studio table", "lighting": "soft window light"},
                   "conflicts": []})
BAD = "not json at all"
ROUTE = ExpandRoute(endpoint="fake/llm-expand", model="fake", cost_estimate_usd=0.001)


# ── BUG-22 ───────────────────────────────────────────────────────────────────────────────────────
def test_expansion_retry_is_a_distinct_request_not_a_replay_of_the_invalid_answer(tmp_path):
    e = Env(tmp_path)
    t = FakeMediaTransport(tmp_path / "p", llm_outputs=[BAD, GOOD, GOOD])
    cand, t, gw = e.render(transport=t, hape=e.session(expand_route=ROUTE))
    assert [x for x, _ in t.calls] == ["fake/llm-expand", "fake/llm-expand", FLUX, "fake/llm-expand", KLING]
    ids = [a.logical_id for a in gw.attempts if a.operation == "hape.expand" and a.state == "succeeded"]
    assert len(ids) == len(set(ids)) == 3
    assert asset(cand, "keyframe").prompt_provenance["mode"] == "expanded"


def test_expansion_retry_ids_are_deterministic_so_a_restart_replays_rather_than_resubmits(tmp_path):
    from creative.prompt_engine.expand import expansion_logical_id
    a = expansion_logical_id("scope", "s1", "keyframe", {"x": 1}, 0)
    assert a == expansion_logical_id("scope", "s1", "keyframe", {"x": 1}, 0)
    assert len({expansion_logical_id("scope", "s1", "keyframe", {"x": 1}, n) for n in range(3)}) == 3


def test_expansion_retries_stay_bounded(tmp_path):
    from creative.prompt_engine.session import HapeBlocked
    e = Env(tmp_path)
    t = FakeMediaTransport(tmp_path / "p", llm_outputs=[BAD] * 10)
    with pytest.raises(HapeBlocked, match="expansion failed after"):
        e.render(transport=t, hape=e.session(expand_route=ROUTE))
    from core.config import ExecutionConfig
    assert len([c for c in t.calls if c[0] == "fake/llm-expand"]) == 1 + ExecutionConfig(hape_enabled=True).hape_max_prompt_revisions


# ── BUG-23 ───────────────────────────────────────────────────────────────────────────────────────
from test_hape_integration import motion_fix                                       # noqa: E402


class Interrupted(FakeMediaTransport):
    """The CLI's interruption cancels the in-flight operation at submission."""
    async def submit(self, endpoint, arguments):
        if endpoint == KLING:
            raise asyncio.CancelledError("run interrupted")
        return await super().submit(endpoint, arguments)


def _parent(tmp_path):
    e = Env(tmp_path)
    e.parent, _, _ = e.render()
    return e


def test_resumed_repair_reuses_its_prepared_version_instead_of_calling_it_rejected(tmp_path):
    from creative.prompt_engine import history
    from creative.prompt_engine.session import HISTORY_DIR
    e = _parent(tmp_path)
    report, fb = motion_fix(e)
    with pytest.raises(asyncio.CancelledError):
        e.render(parent=e.parent, feedback=fb, evidence=report, transport=Interrupted(tmp_path / "p1"))
    prepared = {x["content_hash"] for x in history.index(e.work / HISTORY_DIR) if x["kind"] == "version"}
    child, t, _ = e.render(parent=e.parent, feedback=fb, evidence=report)             # resume, same evidence
    prov = asset(child, "motion").prompt_provenance
    assert prov["mode"] == "patched" and prov["prompt"] in prepared and t.generation_calls() == [KLING]


def test_a_version_whose_asset_was_rejected_is_not_offered_again(tmp_path):
    from creative.prompt_engine import history
    from creative.prompt_engine.session import HISTORY_DIR, HapeBlocked
    e = _parent(tmp_path)
    report, fb = motion_fix(e)
    reject = FixtureEvaluator(script={("s1", "motion"): [{"action:s1": "FAIL"}]})
    with pytest.raises(Exception, match="required asset check"):
        e.render(parent=e.parent, feedback=fb, evidence=report, evaluator=reject)
    states = {x["content_hash"]: x.get("state") for x in history.index(e.work / HISTORY_DIR) if x["kind"] == "version"}
    assert "rejected" in states.values() and "prepared" in states.values()
    with pytest.raises(HapeBlocked, match="already rejected"):
        e.render(parent=e.parent, feedback=fb, evidence=report)


# ── BUG-24 ───────────────────────────────────────────────────────────────────────────────────────
def _atom(text, kind="action", polarity="affirmative", value=""):
    from creative.prompt_engine.schemas import IntentAtom
    return IntentAtom(atom_id="atom:x", kind=kind, source_id="src:x", source_sha256="a" * 64, start_char=0,
                      end_char=len(text), source_text=text, value=value, polarity=polarity, shot_ids=["s1"])


def _verdict_for(atom, prompt):
    from creative.prompt_engine.verify import _check_atom
    from core.schemas import Plan, Shot
    shot = Shot(shot_id="s1", duration_s=2, description="bag", modality="generated_video", motion_requirement="subject")
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2, shots=[shot])
    return _check_atom(atom, None, plan, shot, prompt).verdict


@pytest.mark.parametrize("prompt", ["Do not show: the bag opens slowly.", "Avoid the bag opens slowly",
                                    "The bag opens slowly. Never mind, never the bag opens slowly",
                                    "Instead of the bag opens slowly, keep it shut"])
def test_negated_or_contrasted_requirement_is_not_certified(prompt):
    assert _verdict_for(_atom("the bag opens slowly"), prompt) == "CONTRADICTED"


def test_asserted_requirement_is_still_preserved():
    assert _verdict_for(_atom("the bag opens slowly"), "Close-up: the bag opens slowly, warm light.") == "PRESERVED"


def test_prohibition_contradicted_elsewhere_in_the_prompt_is_not_certified():
    rule = _atom("never show the logo upside down", kind="prohibition", polarity="negative",
                 value="show the logo upside down")
    assert _verdict_for(rule, "Studio; never show the logo upside down.") == "PRESERVED"
    assert _verdict_for(rule, "Never show the logo upside down. Finale: show the logo upside down.") == "CONTRADICTED"
    assert _verdict_for(rule, "Do not: never show the logo upside down") == "CONTRADICTED"


def test_unquoted_render_cue_for_exact_copy_is_caught():
    """Found while fixing BUG-24: a literal backspace byte in the committed regex meant an unquoted request to draw
    exact copy ("the sign reads Summer Edition") was never detected."""
    from creative.prompt_engine.verify import _asks_to_render
    assert _asks_to_render("Summer Edition", "A shop window, the sign reads Summer Edition in red")
    assert _asks_to_render("Summer Edition", "Bold headline: Summer Edition")
    assert not _asks_to_render("Summer Edition", "A shop window at dusk for the Summer Edition launch")


# ── BUG-25: inference components never consume a partial or errored provider envelope ─────────────────────────
def _judge_answer():
    from hape_fixtures import manifest, plan, version
    from test_hape_verify import _pending
    m, p = manifest(), plan()
    v = version(m, p)
    pending = _pending(m, p)
    prompt = v.text()
    raw = {"verdicts": [{"atom_id": a.atom_id, "verdict": "PRESERVED", "reason": "stated",
                         "evidence": next(seg for seg in prompt.split("\n") if seg)} for a in pending]}
    return m, p, v, raw


def _judge(m, p, v, output):
    from core.providers import ProviderResult
    from creative.prompt_engine.verify import JudgeRoute, verify_semantic

    class Gw:
        async def call(self, *a, **kw):
            return ProviderResult(status="succeeded", output=output)
    return asyncio.run(verify_semantic(v, m, plan=p, shot=p.shots[0], gateway=Gw(), deadline=None,
                                       llm_route=JudgeRoute("openrouter/router", "judge", 0.002), run_scope="x"))


@pytest.mark.parametrize("envelope", [lambda raw: {"output": json.dumps(raw), "partial": True},
                                      lambda raw: {"output": json.dumps(raw), "error": "upstream timeout"},
                                      lambda raw: {**raw, "error": "content filter"},
                                      lambda raw: {**raw, "partial": True},
                                      lambda raw: {"output": ""},
                                      lambda raw: {"text": json.dumps(raw)}])
def test_semantic_judge_never_certifies_from_a_partial_or_errored_envelope(envelope):
    m, p, v, raw = _judge_answer()
    assert _judge(m, p, v, {"output": json.dumps(raw)}).state == "PASS"        # the complete answer still counts
    r = _judge(m, p, v, envelope(raw))
    assert r.state == "UNKNOWN" and not any(x.source == "semantic" and x.verdict == "PRESERVED" for x in r.verdicts)


@pytest.mark.parametrize("envelope", [{"output": '{"components": {"lighting": "soft light"}}', "partial": True},
                                      {"output": '{"components": {"lighting": "soft light"}}', "error": "upstream"},
                                      {"output": '{"components": {"lighting": "soft light"}}', "error": {"code": 500}}])
def test_expansion_never_consumes_a_partial_or_errored_envelope(envelope):
    from creative.prompt_engine.expand import ExpansionFailed, parse_expansion
    assert parse_expansion({"output": envelope["output"]}) == {"lighting": "soft light"}
    with pytest.raises(ExpansionFailed):
        parse_expansion(envelope)


# ── BUG-27: deterministic shot-stage requirements are preflighted before any generation is submitted ─────────
def _env(tmp_path):
    from test_hape_integration import Env
    return Env(tmp_path)


def _narrow_motion_profile(e, **change):
    from dataclasses import replace
    from creative.prompt_engine.profiles import profile_for
    route = e.routes["motion"]
    p = profile_for(route.endpoint, "motion")
    return {f"{p.endpoint}|motion": replace(p, **change)}


@pytest.mark.parametrize("change", [dict(durations=("10",)),                          # route asks 5 s: unsupported
                                    dict(fixed={"aspect_ratio": "1:1", "mode": "x"})])  # pinned params break schema
def test_motion_compile_blocker_stops_the_run_before_the_keyframe_is_paid_for(tmp_path, change):
    from creative.prompt_engine.session import HapeBlocked
    e = _env(tmp_path)
    hape = e.session(profiles=_narrow_motion_profile(e, **change))
    from creative.experiments.hape_offline import FakeMediaTransport
    t = FakeMediaTransport(tmp_path / "provider")
    with pytest.raises(HapeBlocked, match="preflight"):
        e.render(transport=t, hape=hape)
    assert t.calls == []                                   # nothing submitted, not even the keyframe


def test_preflight_passes_the_unchanged_fixture(tmp_path):
    e = _env(tmp_path)
    cand, t, _ = e.render()
    assert cand is not None and t.calls


# ── BUG-28: a clip with no usable interval is rejected at asset acceptance and enters the bounded local repair ──
def _short_interval_evaluator(bad_attempts):
    from dataclasses import dataclass
    from creative.experiments.hape_offline import FixtureEvaluator
    from core.schemas import UsableInterval

    @dataclass
    class ShortInterval(FixtureEvaluator):
        async def __call__(self, *, asset, shot, plan, **kw):
            r = await super().__call__(asset=asset, shot=shot, plan=plan, **kw)
            attempt = self.seen[(shot.shot_id, asset.stage)][asset.sha256]
            if asset.stage == "motion" and attempt < bad_attempts:
                r = r.model_copy(update={"usable_intervals": [UsableInterval(
                    start_s=0, end_s=0.5, action_state="PASS", confidence=1,
                    action_evidence="FIXTURE localized action range [1,2] s")]})
            return r
    return ShortInterval()


def test_no_usable_interval_is_repaired_locally_not_failed_after_acceptance(tmp_path):
    from creative.experiments.hape_offline import FakeMediaTransport
    from test_local_repair_cache import repairable
    e = repairable(tmp_path)
    t = FakeMediaTransport(tmp_path / "provider")
    cand, _, _ = e.render(transport=t, evaluator=_short_interval_evaluator(1))
    assert len([c for c in t.calls if "image-to-video" in c[0]]) == 2           # parent + one bounded repair
    rejected = list(e.work.rglob("rejected-*.json"))
    assert rejected and "usable_interval" in rejected[0].read_text(encoding="utf-8")
    m = next(a for a in cand.assets if a.shot_id == "s1" and a.stage == "motion")
    assert m.prompt_provenance and m.prompt_provenance.get("mode") == "patched"


def test_no_usable_interval_twice_stops_inside_the_bounded_repair(tmp_path):
    from creative.experiments.hape_offline import FakeMediaTransport
    from creative.production import AssetRejected
    from test_local_repair_cache import repairable
    e = repairable(tmp_path)
    t = FakeMediaTransport(tmp_path / "provider")
    with pytest.raises(AssetRejected, match="usable_interval"):
        e.render(transport=t, evaluator=_short_interval_evaluator(5))
    # BUG-02: one prompt patch plus one fresh sample, never more (creative.production.ASSET_RECOVERY_GENERATIONS)
    from creative.production import ASSET_RECOVERY_GENERATIONS
    assert len([c for c in t.calls if "image-to-video" in c[0]]) == 1 + ASSET_RECOVERY_GENERATIONS == 3


def test_no_usable_interval_without_repair_permission_is_an_acceptance_rejection(tmp_path):
    from creative.experiments.hape_offline import FakeMediaTransport
    from creative.production import AssetRejected
    e = _env(tmp_path)                                    # plan says permitted_fallback="fail"
    t = FakeMediaTransport(tmp_path / "provider")
    with pytest.raises(AssetRejected, match="usable_interval"):
        e.render(transport=t, evaluator=_short_interval_evaluator(1))
    assert len([c for c in t.calls if "image-to-video" in c[0]]) == 1
    assert list(e.work.rglob("rejected-*.json"))           # the rejected clip's evidence is preserved
