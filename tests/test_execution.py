"""Round 1 execution regressions (docs/recovery/critical/02_EXECUTION.md at 28dd3ed).

The audit's characterise/xfail pairs for EXE-001..005, 009, 010 become expected-behaviour tests here.
EXE-006/007 are covered against core.providers.ProviderGateway (the creative adapter migrates to it in
Round 2; until then its direct fal calls are NOT cancelled by Core: see SHARED_CONTRACTS.md §8).

No network, no provider credit. Pipeline tests use a time-dilated fake clock: core.pipeline.time and
core.pipeline.asyncio are swapped for shims in which 1 virtual second = 1 real millisecond, so a 1,208 s
planner stall replays in ~1.2 s while every budget ratio is kept. Gateway tests use small real timeouts.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import threading
import time
import sys
import types
from pathlib import Path

import pytest

os.environ.pop("FAL_KEY", None)
os.environ["GX10_URL"] = ""

import core.pipeline as cp                                    # noqa: E402
from core import execution                                    # noqa: E402
from core.deadline import Deadline                            # noqa: E402
from core.modules import Modules                              # noqa: E402
from core.policy import Policy                                # noqa: E402
from core.providers import (ProviderGateway, RetryPolicy, TransientProviderError, TransportResult,  # noqa: E402
                            redact)
from core.schemas import (CONTRACT_VERSION, Brief, Candidate, MediaAsset, Plan, Preservation, SemanticReport, Shot,  # noqa: E402
                          ToolCall, VisualCheck, VisualReport)
from core.trace import Tracer                                 # noqa: E402

SCALE = 1000.0
SLACK_V = 25.0          # virtual-second tolerance for scheduling jitter (25 ms real)


# ── fake clock ──────────────────────────────────────────────────────────────────────────────────
class VClock:
    # perf_counter, not time.monotonic: on Windows (CPython 3.11) monotonic() is GetTickCount64 with a 15.625 ms
    # tick, i.e. +-15.6 VIRTUAL seconds per reading at SCALE=1000, so a run that ends at real 0.3125 s reads
    # 328.1 or 312.5 depending on tick phase (A-NEW-009). The harness clock needs sub-ms resolution.
    def __init__(self):
        self.t0 = time.perf_counter()

    def monotonic(self) -> float:
        return (time.perf_counter() - self.t0) * SCALE


class AsyncioShim:
    def __init__(self, clock: VClock):
        self.clock = clock
        self.requested: list[tuple[float | None, float]] = []     # (timeout_v, virtual time granted at)

    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def wait_for(self, aw, timeout):
        self.requested.append((timeout, self.clock.monotonic()))
        return await asyncio.wait_for(aw, None if timeout is None else timeout / SCALE)


async def vsleep(v: float):
    await asyncio.sleep(v / SCALE)


@pytest.fixture
def vclock(monkeypatch):
    # The deadline starts after run_env's one-off git/package probes; warm them first so the virtual
    # clock (budget assertions count from virtual 0) does not absorb ~0.2 s of cold start-up.
    cp.run_env()
    # SLACK_V assumes ~ms scheduling. Windows' default 15.6 ms timer quantum makes each bounded asyncio wait
    # overshoot by up to 15.6 virtual s (asyncio.sleep(0.087) measured 98.6 ms). Request a 1 ms period for
    # this fixture only so the harness assumption holds (A-NEW-006). The asserted bounds are unchanged.
    restore = _timer_period(1)
    clock = VClock()
    shim = AsyncioShim(clock)
    monkeypatch.setattr(cp, "time", types.SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(cp, "asyncio", shim)
    monkeypatch.setattr(cp, "textcheck", None)
    yield clock, shim
    restore()


def _timer_period(ms: int):
    """Raise the Windows timer resolution; returns the undo callable (no-op elsewhere)."""
    if sys.platform != "win32":
        return lambda: None
    import ctypes
    winmm = ctypes.windll.winmm
    if winmm.timeBeginPeriod(ms) != 0:
        return lambda: None
    return lambda: winmm.timeEndPeriod(ms)


def assert_never_granted_past(shim: AsyncioShim, budget_v: float):
    """Every bounded wait the pipeline started ended (at the latest) by the deadline."""
    for timeout, at in shim.requested:
        assert timeout is not None, "an unbounded wait was started"
        assert at + timeout <= budget_v + SLACK_V, (at, timeout)


# ── fixtures ────────────────────────────────────────────────────────────────────────────────────
BRIEF = Brief(brief_id="exe", path="briefs/exe.md", title="EXE", text="# EXE\nregression brief")


def make_plan(n_shots: int = 2, **kw) -> Plan:
    return Plan(brief_id="exe", concept="c", format="12s 16:9", aspect_ratio="16:9", duration_s=2.0 * n_shots,
                must_keep=["product"], seed=1, **kw,
                shots=[Shot(shot_id=f"s{i + 1}", duration_s=2.0, description="d") for i in range(n_shots)])


def fast_planner(delay_v: float = 0.0, cost: float | None = None, plan: Plan | None = None):
    async def plan_fn(*, brief, seed=None, tracer_step=None, **kw):
        if delay_v:
            await vsleep(delay_v)
        if tracer_step and cost is not None:
            tracer_step.tool(ToolCall(tool="fake/llm", arguments={}, result={}, cost_usd=cost))
        return plan or make_plan()
    return plan_fn


async def template_fallback(**kw):
    # async on purpose: under 1000x time dilation a thread's real start-up cost would eat a 15 v-s cap
    return make_plan(planner="template")


def make_render(delay_v: float = 0.0, never: bool = False, cost: float = 0.0, assets=None):
    async def render(*, plan, brief, feedback=None, parent=None, workdir, **kw):
        if never:
            await asyncio.Event().wait()
        if delay_v:
            await vsleep(delay_v)
        rnd = 0 if parent is None else parent.round + 1
        p = Path(workdir) / f"cut-r{rnd}.mp4"
        p.write_bytes(b"\x00" * 16)
        return Candidate(brief_id=brief.brief_id, plan_id=plan.plan_id, round=rnd, asset_uri=str(p),
                         parent_id=parent.candidate_id if parent else None, cost_usd=cost, producer="fake.render",
                         assets=assets or [])
    return render


def visual_ok(delay_v: float = 0.0, cost: float | None = None, score: float = 0.9):
    async def measure(*, candidate, **kw):
        if delay_v:
            await vsleep(delay_v)
        tcs = [ToolCall(tool="fake/vlm", arguments={}, result={}, cost_usd=cost)] if cost is not None else []
        return VisualReport(candidate_id=candidate.candidate_id, producer="fake.vision", tool_calls=tcs,
                            checks=[VisualCheck(name="composition", score=score)])
    return measure


def semantic_report(status="kept", score=0.9, delay_v: float = 0.0, never: bool = False):
    async def measure(*, candidate, **kw):
        if never:
            await asyncio.Event().wait()
        if delay_v:
            await vsleep(delay_v)
        return SemanticReport(candidate_id=candidate.candidate_id, reference_id="exe", brief_coverage=0.9,
                              engagement=0.9, producer="fake.semantic",
                              preservation=[Preservation(element="product", score=score, status=status)])
    return measure


async def eval_pass(*, candidate, **kw):
    """Execution tests are about time and lifecycle: mandatory evaluation is stubbed to PASS here and
    covered for real in test_evaluation_contract.py / test_quality_gates.py."""
    from core.evaluation import EVALUATOR_VERSION, advertisement_inventory, plan_hash, sha256_file
    from core.schemas import CheckResult, EvaluationReport
    plan = kw["plan"]
    inventory = advertisement_inventory(plan)
    # bound like a real report (BUG-20): exact bytes, plan, evaluator and the complete inventory, all PASS
    checks = [CheckResult(check_id=c.split("|")[0], family="technical", mandatory=True, state="PASS")
              for c in inventory]
    return EvaluationReport(kind="advertisement", subject_uri=candidate.asset_uri, candidate_id=candidate.candidate_id,
                            subject_sha256=sha256_file(candidate.asset_uri), plan_id=plan.plan_id,
                            plan_hash=plan_hash(plan), evaluator_version=EVALUATOR_VERSION,
                            expected_checks=inventory, checks=checks)


def modules(render, mv=None, ms=None, repair=None, evaluate=eval_pass) -> Modules:
    return Modules(render=render, measure_visual=mv or visual_ok(), apply_visual=None,
                   measure_semantic=ms or semantic_report(), sources={"test": "fake"}, repair_semantic=repair,
                   evaluate=evaluate)


def run(coro, real_cap_s: float = 10):
    async def capped():
        return await asyncio.wait_for(coro, real_cap_s)
    return asyncio.run(capped())


def trace_of(tmp_path) -> dict:
    return json.loads((tmp_path / "exe" / "traces.json").read_text(encoding="utf-8"))


# ── EXE-001: planner bounded; template fallback ────────────────────────────────────────────────
def test_planner_exceeding_deadline_is_bounded_and_falls_back(tmp_path, vclock):
    clock, shim = vclock
    res = run(cp.run_brief(BRIEF, fast_planner(delay_v=1208), modules(make_render(delay_v=10)), tmp_path, Policy(),
                           budget_s=720, fallback_plan_fn=template_fallback))
    assert clock.monotonic() <= 720 + SLACK_V
    assert_never_granted_past(shim, 720)
    t = trace_of(tmp_path)
    assert {"plan:timeout", "plan:template_fallback"} <= set(t["degraded"])
    plan_step = next(s for s in t["steps"] if s["name"] == "plan")
    assert plan_step["status"] == "timeout" and plan_step["inputs"]["allowance_s"] <= 240
    assert res.rounds == 1 and res.final_video is not None


def test_planner_timeout_without_fallback_reports_deadline_state(tmp_path, vclock):
    clock, _ = vclock
    res = run(cp.run_brief(BRIEF, fast_planner(delay_v=1208), modules(make_render()), tmp_path, Policy(),
                           budget_s=720))
    assert res.state == "DEADLINE_EXCEEDED" and res.final_video is None and not res.success
    t = trace_of(tmp_path)
    assert t["state"] == "DEADLINE_EXCEEDED" and t["failure"]["stage"] == "plan"
    assert clock.monotonic() <= 720 + SLACK_V


def test_blocking_sync_planner_is_recorded_as_unterminated(tmp_path, vclock):
    release = threading.Event()

    def sync_planner(**kw):                          # e.g. fal_client.subscribe in a thread
        release.wait(2)
        return make_plan()
    try:
        res = run(cp.run_brief(BRIEF, sync_planner, modules(make_render()), tmp_path, Policy(), budget_s=720,
                               fallback_plan_fn=template_fallback))
    finally:
        release.set()
    t = trace_of(tmp_path)
    ops = t["resources"]["unterminated_operations"]
    assert ops and "sync_planner" in ops[0]["operation"]     # not claimed as stopped
    assert "unterminated_operations" in res.degraded


# ── EXE-002: first render bounded ──────────────────────────────────────────────────────────────
def test_first_render_exceeding_deadline_is_bounded(tmp_path, vclock):
    clock, shim = vclock
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(make_render(delay_v=2000)), tmp_path, Policy(),
                           budget_s=720))
    assert clock.monotonic() <= 720 + SLACK_V
    assert_never_granted_past(shim, 720)
    assert res.state == "DEADLINE_EXCEEDED" and res.final_video is None
    t = trace_of(tmp_path)
    render = next(s for s in t["steps"] if s["name"] == "render")
    assert render["status"] == "timeout" and t["failure"]["stage"] == "render"


# ── EXE-003: evaluation clipped to the remaining budget ────────────────────────────────────────
def test_evaluation_is_clipped_to_remaining_time(tmp_path, vclock):
    clock, shim = vclock
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(make_render(delay_v=200), ms=semantic_report(never=True)),
                           tmp_path, Policy(), budget_s=300))
    assert clock.monotonic() <= 300 + SLACK_V
    assert_never_granted_past(shim, 300)
    assert res.final_video is not None and res.final_video.exists()
    assert "unmeasured:semantic:r0" in res.degraded and not res.success
    t = trace_of(tmp_path)
    sem = next(s for s in t["steps"] if s["name"] == "measure_semantic")
    assert sem["status"] == "timeout" and sem["inputs"]["allowance_s"] < cp.MEASURE_TIMEOUT_S


def test_expired_packaging_only_reuses_the_publication_it_verified(tmp_path):
    import hashlib
    from core.deadline import DeadlineExceeded

    source = tmp_path / "candidate.mp4"
    source.write_bytes(b"verified fixture bytes")
    entry = cp.Entry(Candidate(brief_id="exe", plan_id="plan", round=0, asset_uri=str(source),
                               sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
    tracer = Tracer("fixture")
    _, _, output = cp._package(tmp_path, tracer, [entry], None)
    expired = Deadline(0, clock=lambda: 1)
    assert cp._package(tmp_path, tracer, [entry], None, step=True, deadline=expired)[2] == output
    replacement = tmp_path / "replacement.mp4"
    replacement.write_bytes(b"changed fixture bytes!")
    os.replace(replacement, output)
    with pytest.raises(DeadlineExceeded):
        cp._package(tmp_path, tracer, [entry], None, step=True, deadline=expired)


# ── EXE-004 / CORE-019: a hung repair gets only the remaining allowance, then the parent is kept ──
def test_failed_repair_is_bounded_and_retains_parent_without_broad_rerender(tmp_path, vclock, monkeypatch):
    clock, shim = vclock
    calls = {"render": 0}
    base = make_render(delay_v=10)

    async def render(**kw):
        calls["render"] += 1
        if calls["render"] > 1:
            await asyncio.Event().wait()             # the fallback render hangs too
        return await base(**kw)

    async def repair(**kw):
        await asyncio.Event().wait()

    # policy no longer routes drift to semantic repair (QUA-006); force the semantic route to exercise the
    # execution fallback this test is about
    from core.schemas import NextAction
    monkeypatch.setattr(cp.pol, "route",
                        lambda *a, **k: NextAction(route_to="semantic", targets=["x"], instructions="repair x"))
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(render, ms=semantic_report(status="drifted", score=0.2),
                                                           repair=repair), tmp_path, Policy(), budget_s=600))
    assert clock.monotonic() <= 600 + SLACK_V
    assert_never_granted_past(shim, 600)
    # CORE-019: the failed local repair never escalates to a fresh render of the whole film
    assert calls["render"] == 1 and res.final_video is not None
    t = trace_of(tmp_path)
    rep = next(s for s in t["steps"] if s["name"] == "repair_semantic")
    assert "repair_failed" in rep["outputs"] and rep["outputs"]["retained_parent"]
    assert any(d.startswith("semantic.repair:failed_parent_retained") for d in t["degraded"])


def test_insufficient_time_prevents_starting_new_work(tmp_path, vclock):
    clock, shim = vclock
    started = []

    async def plan_fn(**kw):
        started.append("plan")
        return make_plan()

    async def render(**kw):
        started.append("render")
        return await make_render()(**kw)
    # a supervisor deadline with only 100 s left for a 900 s-budget run: less than render_min + measure
    # and package reserves (150 s), so neither planning nor rendering may start
    d = Deadline.after(100, clock=clock.monotonic)
    res = run(cp.run_brief(BRIEF, plan_fn, modules(render), tmp_path, Policy(), budget_s=900, deadline=d,
                           fallback_plan_fn=template_fallback))
    assert "plan" not in started and "render" not in started
    t = trace_of(tmp_path)
    assert "plan:skipped_no_time" in t["degraded"]
    # the deterministic fallback plan fits the package reserve, but the render still is not admitted
    assert any(f.startswith("creative.render:not_admitted") for f in t["degraded"])
    assert res.state == "DEADLINE_EXCEEDED" and res.final_video is None
    assert_never_granted_past(shim, 100)


def test_revision_render_not_admitted_below_its_minimum(tmp_path, vclock):
    clock, shim = vclock
    calls = []

    async def render(**kw):
        calls.append(kw.get("parent"))
        return await make_render(delay_v=10)(**kw)
    from core.deadline import StageBudgets
    b = StageBudgets(repair_min={"vision.apply": 20, "semantic.repair": 30, "creative.render": 10_000})
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(render, mv=visual_ok(score=0.3)), tmp_path,
                           Policy(), budget_s=900, budgets=b))
    assert len(calls) == 1 and res.rounds == 1
    assert "creative.render:not_admitted:r1" in res.degraded


# ── EXE-005: failure before the first candidate still produces a trace ─────────────────────────
def test_failure_before_first_candidate_writes_trace(tmp_path, vclock):
    async def render(**kw):
        raise RuntimeError("provider unavailable Key 0123456789abcdef:deadbeefdeadbeefdeadbeef")
    with pytest.raises(RuntimeError):
        run(cp.run_brief(BRIEF, fast_planner(), modules(render), tmp_path, Policy(), budget_s=600))
    t = trace_of(tmp_path)
    assert t["state"] == "FAILED_NO_CANDIDATE" and t["success"] is False
    assert t["failure"]["stage"] == "render"
    assert "deadbeef" not in json.dumps(t)                      # redacted
    assert t["run_env"]["contract_version"] == CONTRACT_VERSION


def test_trace_exists_while_planning(tmp_path, vclock):
    seen = {}

    async def plan_fn(**kw):
        p = tmp_path / "exe" / "traces.json"
        seen["exists"] = p.exists()
        seen["state"] = json.loads(p.read_text(encoding="utf-8"))["state"] if p.exists() else None
        return make_plan()
    run(cp.run_brief(BRIEF, plan_fn, modules(make_render()), tmp_path, Policy(max_rounds=0), budget_s=600))
    assert seen == {"exists": True, "state": "RUNNING"}
    assert not list((tmp_path / "exe").glob(".traces.json.*.part"))   # atomic writes leave no temp files


def test_planner_crash_without_fallback_is_failed_plan(tmp_path, vclock):
    async def plan_fn(**kw):
        raise ValueError("bad json")
    res = run(cp.run_brief(BRIEF, plan_fn, modules(make_render()), tmp_path, Policy(), budget_s=600))
    assert res.state == "FAILED_PLAN" and trace_of(tmp_path)["state"] == "FAILED_PLAN"


# ── states: exported MP4 is not success; degraded media is visible ─────────────────────────────
def test_exported_video_is_not_success_unless_accepted(tmp_path, vclock):
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(make_render(), mv=visual_ok(score=0.3)), tmp_path,
                           Policy(max_rounds=0), budget_s=600))
    assert res.final_video.exists() and res.state == "REJECTED_BEST_AVAILABLE" and res.success is False
    t = trace_of(tmp_path)
    assert t["final"]["state"] == "REJECTED_BEST_AVAILABLE" and t["final"]["success"] is False


def test_accepted_run_is_success(tmp_path, vclock):
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(make_render()), tmp_path, Policy(), budget_s=600))
    assert res.state == "ACCEPTED" and res.success and trace_of(tmp_path)["success"] is True


def test_degraded_media_is_reported(tmp_path, vclock):
    still = MediaAsset(shot_id="s1", stage="motion", uri="s1.jpg", intended_media_type="video",
                       actual_media_type="image", fallback_reason="i2v timeout")
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(make_render(assets=[still])), tmp_path, Policy(),
                           budget_s=600))
    assert any(f.startswith("media:s1:motion:video->image") for f in res.degraded)
    t = trace_of(tmp_path)
    assert any("degraded media" in r for r in t["lineage"][0]["decision"]["reasons"])


def test_legacy_plan_runs_and_is_marked_unknown_intent(tmp_path, vclock):
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(make_render()), tmp_path, Policy(), budget_s=600))
    assert res.final_video is not None
    assert "legacy" in trace_of(tmp_path)["plan_intent"]


# ── EXE-009: abandoned sync evaluators no longer starve later work ─────────────────────────────
def test_timed_out_sync_evaluators_do_not_starve_later_work(monkeypatch):
    monkeypatch.setattr(cp, "MEASURE_TIMEOUT_S", 0.2)
    release = threading.Event()

    def hung_measure(*, candidate, **kw):
        release.wait(5)

    def quick_measure(*, candidate, **kw):
        return VisualReport(candidate_id=candidate.candidate_id, checks=[], producer="quick")

    async def go():
        asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(2))
        tracer = Tracer("exe")
        entries = [cp.Entry(Candidate(brief_id="exe", plan_id="p", asset_uri="x")) for _ in range(3)]
        await asyncio.gather(*(cp._measure(hung_measure, "semantic", tracer, e, candidate=e.candidate)
                               for e in entries[:2]))
        return await cp._measure(quick_measure, "visual", tracer, entries[2], candidate=entries[2].candidate)
    try:
        rep = asyncio.run(go())
    finally:
        release.set()
    assert rep is not None


# ── EXE-010: run cost counts planner and evaluator spend ───────────────────────────────────────
def test_run_cost_includes_planner_and_evaluators(tmp_path, vclock):
    mods = modules(make_render(cost=0.07), mv=visual_ok(cost=0.01))
    res = run(cp.run_brief(BRIEF, fast_planner(cost=0.05), mods, tmp_path, Policy(max_rounds=0), budget_s=600))
    t = json.loads(res.trace_path.read_text(encoding="utf-8"))
    assert t["final"]["total_cost_usd"] == pytest.approx(0.13)
    assert t["costs"]["estimated_usd"] == pytest.approx(0.13)


# ── provider gateway (EXE-006/007/013) ──────────────────────────────────────────────────────────
class FakeTransport:
    paid = False                      # offline fake: no spending authorization needed
    def __init__(self, *, delay: float = 0.0, hang: bool = False, cancel_ok: bool = True, supports_cancel=True,
                 transient_submits: int = 0, submit_delay: float = 0.0, actual_model: str | None = None,
                 cost: float | None = None):
        self.delay, self.hang, self.cancel_ok = delay, hang, cancel_ok
        self.supports_cancel = supports_cancel
        self.transient_submits, self.submit_delay = transient_submits, submit_delay
        self.actual_model, self.cost = actual_model, cost
        self.remote: dict[str, str] = {}
        self.submits = self.cancels = self.inflight = self.max_inflight = 0

    async def submit(self, endpoint, arguments):
        self.submits += 1
        if self.submit_delay:
            await asyncio.sleep(self.submit_delay)
        if self.transient_submits > 0:
            self.transient_submits -= 1
            raise TransientProviderError("503 from https://queue.fal.run/x?signature=SECRETSIG")
        rid = f"req-{self.submits}"
        self.remote[rid] = "IN_PROGRESS"
        return rid

    async def result(self, endpoint, rid):
        self.inflight += 1
        self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            if self.hang:
                await asyncio.Event().wait()
            await asyncio.sleep(self.delay)
            self.remote[rid] = "COMPLETED"
            out = {"video": {"url": "https://cdn.example/v.mp4?token=abc"}}
            if self.actual_model is None and self.cost is None:
                return out
            return TransportResult(output=out, actual_model=self.actual_model, cost_usd=self.cost)
        finally:
            self.inflight -= 1

    async def cancel(self, endpoint, rid):
        self.cancels += 1
        if self.cancel_ok:
            self.remote[rid] = "CANCELLED"
        return self.cancel_ok


def test_gateway_timeout_cancels_remote_and_records(tmp_path):
    fake = FakeTransport(hang=True)
    gw = ProviderGateway(fake)
    res = asyncio.run(gw.call("fal-ai/video", {"p": 1}, operation="creative.motion:s1", timeout_s=0.05,
                              endpoint_class="video", requested_model="fal-ai/video", cost_estimate_usd=0.3))
    assert res.status == "timeout" and not res.ok
    assert fake.cancels == 1 and list(fake.remote.values()) == ["CANCELLED"]
    att = res.attempts[-1]
    assert att.state == "timeout" and att.cancel_confirmed is True and att.cost_at_risk_usd is None
    assert att.provider_request_id == "req-1" and gw.open_requests == {}


def test_gateway_unconfirmed_cancel_is_unknown_and_at_risk():
    for fake in (FakeTransport(hang=True, cancel_ok=False), FakeTransport(hang=True, supports_cancel=False)):
        gw = ProviderGateway(fake)
        res = asyncio.run(gw.call("fal-ai/video", {}, operation="op", timeout_s=0.05, cost_estimate_usd=0.3))
        att = res.attempts[-1]
        assert res.status == "unknown" and att.state == "unknown" and att.cancel_confirmed is False
        assert att.cost_at_risk_usd == 0.3 and att.attempt_id in gw.open_requests
        assert list(fake.remote.values()) == ["IN_PROGRESS"]          # may still run and bill


def test_gateway_concurrency_is_bounded():
    fake = FakeTransport(delay=0.02)
    gw = ProviderGateway(fake, limits={"image": 3})

    async def go():
        return await asyncio.gather(*(gw.call("fal-ai/img", {"i": i}, operation=f"kf:s{i}", endpoint_class="image",
                                              timeout_s=5) for i in range(10)))
    results = asyncio.run(go())
    assert all(r.ok for r in results) and fake.max_inflight <= 3 and gw.max_inflight["image"] <= 3
    assert len(gw.attempts) == 10


def test_gateway_success_records_actual_model_only_from_provider():
    plain = asyncio.run(ProviderGateway(FakeTransport()).call("fal-ai/x", {}, operation="op", timeout_s=1,
                                                              requested_model="fal-ai/x"))
    assert plain.ok and plain.actual_model is None                   # never copied from the request
    assert plain.attempts[0].output_refs == ["https://cdn.example/v.mp4"]
    rich = asyncio.run(ProviderGateway(FakeTransport(actual_model="fal-ai/x/v2", cost=0.04)).call(
        "fal-ai/x", {}, operation="op", timeout_s=1, cost_estimate_usd=0.05))
    assert rich.actual_model == "fal-ai/x/v2" and rich.attempts[0].cost_confirmed_usd == 0.04


def test_gateway_retries_transient_failures_within_allowance():
    fake = FakeTransport(transient_submits=1)
    gw = ProviderGateway(fake, rng=lambda: 0.0)
    res = asyncio.run(gw.call("fal-ai/x", {}, operation="op", timeout_s=1, retry=RetryPolicy(max_attempts=2)))
    assert res.ok and [a.state for a in res.attempts] == ["failed", "succeeded"]
    assert res.attempts[0].retryable and res.attempts[0].logical_id == res.attempts[1].logical_id
    assert "SECRETSIG" not in (res.attempts[0].error or "")


def test_gateway_retry_gets_only_the_remaining_allowance():
    fake = FakeTransport(transient_submits=1, submit_delay=0.15)
    gw = ProviderGateway(fake, rng=lambda: 0.0)
    t0 = time.monotonic()
    fake_hang_after_first = fake

    async def go():
        d = Deadline.after(0.3)
        fake_hang_after_first.hang = True                             # the retry's result never arrives
        return await gw.call("fal-ai/x", {}, operation="op", deadline=d, timeout_s=10,
                             retry=RetryPolicy(max_attempts=3))
    res = asyncio.run(go())
    assert time.monotonic() - t0 < 0.3 + 0.15                         # bounded by the deadline, not by 10 s
    assert res.attempts[0].state == "failed" and res.attempts[0].retryable
    # the retry got only what was left (~0.15 s); its slow submit ran out of it: remote state unknown
    assert len(res.attempts) == 2 and res.attempts[-1].state in ("timeout", "unknown")


def test_gateway_no_retry_when_backoff_does_not_fit():
    fake = FakeTransport(transient_submits=5)
    gw = ProviderGateway(fake, rng=lambda: 1.0)
    t0 = time.monotonic()
    res = asyncio.run(gw.call("fal-ai/x", {}, operation="op", deadline=Deadline.after(0.2), timeout_s=5,
                              retry=RetryPolicy(max_attempts=3, base_backoff_s=10)))
    assert time.monotonic() - t0 < 0.15 and len(res.attempts) == 1 and res.status == "failed"


def test_gateway_does_not_start_without_time():
    fake = FakeTransport()
    gw = ProviderGateway(fake)
    res = asyncio.run(gw.call("fal-ai/x", {}, operation="op", deadline=Deadline.after(0.0), timeout_s=5))
    assert res.status == "skipped_no_time" and fake.submits == 0
    assert res.attempts[0].state == "skipped_no_time"


def test_redaction():
    s = redact("Key 1a2b3c4d-1111-2222-3333-444455556666:0123456789abcdef0123 at https://x.io/a?token=t&sig=s "
               "Authorization: Bearer abcdefghijkl api_key=SECRET123")
    assert "0123456789abcdef0123" not in s and "token=t" not in s and "abcdefghijkl" not in s
    assert "SECRET123" not in s and "https://x.io/a" in s


# ── cancellation through the pipeline: attempts stay visible ───────────────────────────────────
def test_interrupted_run_cancels_open_requests_and_keeps_them_in_trace(tmp_path):
    fake = FakeTransport(hang=True)
    gw = ProviderGateway(fake)
    entered = asyncio.Event()

    async def render(**kw):                           # a migrated adapter: uses the run's gateway
        entered.set()
        res = await execution.current_gateway().call("fal-ai/video", {}, operation="creative.motion:s1",
                                                       endpoint_class="video", cost_estimate_usd=0.3)
        raise AssertionError(f"should have been cancelled, got {res.status}")

    async def go():
        task = asyncio.ensure_future(cp.run_brief(BRIEF, fast_planner(), modules(render), tmp_path, Policy(),
                                                  budget_s=600, gateway=gw))
        await entered.wait()
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    t = trace_of(tmp_path)
    assert t["state"] == "INTERRUPTED" and t["success"] is False
    att = t["attempts"]
    assert len(att) == 1 and att[0]["state"] == "cancelled" and att[0]["cancel_confirmed"] is True
    assert att[0]["run_id"] == t["run_id"] and fake.cancels == 1
    render_step = next(s for s in t["steps"] if s["name"] == "render")
    assert render_step["status"] == "interrupted"


def test_gateway_attempts_inside_a_run_are_traced(tmp_path, vclock):
    clock, _ = vclock
    fake = FakeTransport(hang=True, cancel_ok=False)
    gw = ProviderGateway(fake)
    got = {}

    async def render(**kw):
        got["deadline"] = execution.current_deadline()
        r = await gw.call("fal-ai/x", {}, operation="op", deadline=Deadline.after(0.0))
        got["status"] = r.status
        return await make_render()(**kw)
    res = run(cp.run_brief(BRIEF, fast_planner(), modules(render), tmp_path, Policy(max_rounds=0), budget_s=600,
                           gateway=gw))
    assert got["deadline"] is not None and got["status"] == "skipped_no_time"
    t = trace_of(tmp_path)
    assert t["attempts"][0]["state"] == "skipped_no_time" and res.final_video is not None
