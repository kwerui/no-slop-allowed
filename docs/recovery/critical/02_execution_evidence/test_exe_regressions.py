"""Deterministic regression reproductions for docs/recovery/critical/02_EXECUTION.md.

No network, no fal credit, no production-code changes. Providers, renderers and evaluators are fakes.

Each defect has two tests:
  * test_EXE_xxx_characterise  - PASSES today and proves the defect is present at the baseline SHA.
  * test_EXE_xxx_acceptance    - the behaviour the fix must deliver. Marked xfail(strict=True): it fails
                                 today; once the fix lands it XPASSes, strict mode turns that into a
                                 failure, and the marker must be removed (the test becomes the guard).

Time: core.pipeline is run under a *time-dilated fake clock*. `core.pipeline.time.monotonic` and
`core.pipeline.asyncio.wait_for` are swapped for shims in which 1 virtual second = 1 real millisecond,
so a 1208 s planner stall replays in ~1.2 s while every budget/timeout ratio in the pipeline is kept.

Run from the repository root:
    python -m pytest -p no:cacheprovider -q docs/recovery/critical/02_execution_evidence
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
import sys
import threading
import time
import types
import urllib.request
from pathlib import Path

import pytest

os.environ.pop("FAL_KEY", None)           # never spend credit, never reach fal
os.environ["GX10_URL"] = ""               # textcheck: no OCR backend -> measure() returns []

REPO = Path(__file__).resolve().parents[4]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import core.pipeline as cp                                   # noqa: E402
from core.modules import Modules                             # noqa: E402
from core.policy import Policy                               # noqa: E402
from core.schemas import (Brief, Candidate, Plan, Preservation, SemanticReport, Shot,  # noqa: E402
                          ToolCall, VisualCheck, VisualReport)
from core.trace import Tracer                                # noqa: E402

SCALE = 1000.0          # virtual seconds per real second
SLACK_V = 15.0          # virtual-second tolerance for scheduling jitter (15 ms real)


def test_imports_come_from_this_checkout():
    assert Path(cp.__file__).resolve().is_relative_to(REPO), cp.__file__


# ── fake clock ──────────────────────────────────────────────────────────────────────────────────────
class VClock:
    def __init__(self):
        self.t0 = time.monotonic()

    def monotonic(self) -> float:
        return (time.monotonic() - self.t0) * SCALE


class AsyncioShim:
    """core.pipeline's view of asyncio: wait_for timeouts are virtual seconds."""

    def __init__(self, clock: VClock):
        self.clock = clock
        self.requested: list[tuple[float | None, float]] = []   # (timeout_v, virtual time requested)

    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def wait_for(self, aw, timeout):
        self.requested.append((timeout, self.clock.monotonic()))
        return await asyncio.wait_for(aw, None if timeout is None else timeout / SCALE)


async def vsleep(v: float):
    await asyncio.sleep(v / SCALE)


@pytest.fixture
def vclock(monkeypatch):
    clock = VClock()
    shim = AsyncioShim(clock)
    monkeypatch.setattr(cp, "time", types.SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(cp, "asyncio", shim)
    monkeypatch.setattr(cp, "textcheck", None)
    return clock, shim


# ── fixtures ────────────────────────────────────────────────────────────────────────────────────────
BRIEF = Brief(brief_id="exe", path="briefs/exe.md", title="EXE", text="# EXE\nregression brief")


def make_plan(n_shots: int = 2, must_keep=("product",)) -> Plan:
    return Plan(brief_id="exe", concept="c", format="12s 16:9", aspect_ratio="16:9", duration_s=2.0 * n_shots, must_keep=list(must_keep),
                shots=[Shot(shot_id=f"s{i + 1}", duration_s=2.0, description="d") for i in range(n_shots)], seed=1)


def fast_planner(delay_v: float = 0.0, cost: float | None = None):
    async def plan_fn(*, brief, seed=None, tracer_step=None, **kw):
        if delay_v:
            await vsleep(delay_v)
        if tracer_step and cost is not None:
            tracer_step.tool(ToolCall(tool="fake/llm", arguments={}, result={}, cost_usd=cost))
        return make_plan()
    return plan_fn


def make_render(workdir_root: Path, delay_v: float = 0.0, never: bool = False, cost: float = 0.0):
    async def render(*, plan, brief, feedback=None, parent=None, workdir, **kw):
        if never:
            await asyncio.Event().wait()
        if delay_v:
            await vsleep(delay_v)
        rnd = 0 if parent is None else parent.round + 1
        p = Path(workdir) / f"cut-r{rnd}.mp4"
        p.write_bytes(b"\x00" * 16)
        return Candidate(brief_id=brief.brief_id, plan_id=plan.plan_id, round=rnd, asset_uri=str(p),
                         parent_id=parent.candidate_id if parent else None, cost_usd=cost, producer="fake.render")
    return render


def visual_ok(delay_v: float = 0.0, cost: float | None = None):
    async def measure(*, candidate, **kw):
        if delay_v:
            await vsleep(delay_v)
        tcs = [ToolCall(tool="fake/vlm", arguments={}, result={}, cost_usd=cost)] if cost is not None else []
        return VisualReport(candidate_id=candidate.candidate_id, producer="fake.vision", tool_calls=tcs,
                            checks=[VisualCheck(name="composition", score=0.9)])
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


def modules(render, mv=None, ms=None, repair=None) -> Modules:
    return Modules(render=render, measure_visual=mv or visual_ok(), apply_visual=None,
                   measure_semantic=ms or semantic_report(), sources={}, repair_semantic=repair)


def run(coro, real_cap_s: float):
    """Run with a hard real-time cap so a reproduced hang can never hang the test session."""
    async def capped():
        return await asyncio.wait_for(coro, real_cap_s)
    return asyncio.run(capped())


# ── EXE-001: planner has no deadline ────────────────────────────────────────────────────────────────
# Historical: no-slop-allowed-2 planning took 1208 s against a 720 s budget (traces.json step "plan").
def _exe001(tmp_path, vclock):
    clock, _ = vclock
    mods = modules(make_render(tmp_path, delay_v=10))
    res = run(cp.run_brief(BRIEF, fast_planner(delay_v=1208), mods, tmp_path, Policy(), budget_s=720), 10)
    return res, clock.monotonic()


def test_EXE_001_characterise(tmp_path, vclock):
    res, elapsed_v = _exe001(tmp_path, vclock)
    assert elapsed_v >= 1208, elapsed_v          # the run outlives its 720 s budget by > 8 minutes
    assert res.rounds == 1


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-001: planner is not bounded by the run deadline")
def test_EXE_001_acceptance(tmp_path, vclock):
    _, elapsed_v = _exe001(tmp_path, vclock)
    assert elapsed_v <= 720 + SLACK_V


# ── EXE-002: first render has no deadline (limit=None while lineage is empty) ───────────────────────
def _exe002(tmp_path, vclock):
    clock, shim = vclock
    mods = modules(make_render(tmp_path, delay_v=2000))
    res = run(cp.run_brief(BRIEF, fast_planner(), mods, tmp_path, Policy(), budget_s=720), 10)
    return res, clock.monotonic(), shim.requested


def test_EXE_002_characterise(tmp_path, vclock):
    res, elapsed_v, requested = _exe002(tmp_path, vclock)
    assert requested[0][0] is None                # wait_for(render, None): no timeout at all
    assert elapsed_v >= 2000, elapsed_v


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-002: first render ignores the deadline")
def test_EXE_002_acceptance(tmp_path, vclock):
    res, elapsed_v, _ = _exe002(tmp_path, vclock)
    assert elapsed_v <= 720 + SLACK_V


# ── EXE-003: measurement timeout is a constant, not the remaining budget ───────────────────────────
# Historical: louis-vuitton-1 decide step recorded time_left_s = -528 after a 150 s semantic timeout.
def _exe003(tmp_path, vclock):
    clock, _ = vclock
    mods = modules(make_render(tmp_path, delay_v=280), ms=semantic_report(never=True))
    run(cp.run_brief(BRIEF, fast_planner(), mods, tmp_path, Policy(), budget_s=300), 10)
    return clock.monotonic()


def test_EXE_003_characterise(tmp_path, vclock):
    elapsed_v = _exe003(tmp_path, vclock)
    assert elapsed_v >= 280 + cp.MEASURE_TIMEOUT_S, elapsed_v    # 150 s measure granted with 20 s left


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-003: measure timeout not clipped to remaining time")
def test_EXE_003_acceptance(tmp_path, vclock):
    assert _exe003(tmp_path, vclock) <= 300 + SLACK_V


# ── EXE-004: semantic-repair fallback re-uses a stale limit, so one round can take repair+limit ─────
def _exe004(tmp_path, vclock):
    clock, shim = vclock
    calls = {"render": 0}
    base = make_render(tmp_path, delay_v=10)

    async def render(**kw):
        calls["render"] += 1
        if calls["render"] > 1:                       # the fallback render after the failed repair
            await asyncio.Event().wait()
        return await base(**kw)

    async def repair(**kw):
        await asyncio.Event().wait()                  # repair hangs -> 240 s timeout -> fallback render

    mods = modules(render, ms=semantic_report(status="drifted", score=0.2), repair=repair)
    run(cp.run_brief(BRIEF, fast_planner(), mods, tmp_path, Policy(), budget_s=600), 10)
    return clock.monotonic(), shim.requested


def test_EXE_004_characterise(tmp_path, vclock):
    elapsed_v, requested = _exe004(tmp_path, vclock)
    timeouts = [t for t, _ in requested if t is not None and t not in (cp.MEASURE_TIMEOUT_S,)]
    assert 240.0 in timeouts                                     # repair cap
    assert elapsed_v > 600 + 100, elapsed_v                      # ~10 + 240 + 560 = 810 s on a 600 s budget


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-004: repair + fallback exceed the run deadline")
def test_EXE_004_acceptance(tmp_path, vclock):
    elapsed_v, _ = _exe004(tmp_path, vclock)
    assert elapsed_v <= 600 + SLACK_V


# ── EXE-005: a failure before the first candidate leaves no trace and no failure state ─────────────
def _exe005(tmp_path, vclock):
    async def render(**kw):
        raise RuntimeError("provider unavailable")
    mods = modules(render)
    with pytest.raises(RuntimeError):
        run(cp.run_brief(BRIEF, fast_planner(), mods, tmp_path, Policy(), budget_s=600), 10)
    return tmp_path / "exe" / "traces.json"


def test_EXE_005_characterise(tmp_path, vclock):
    assert not _exe005(tmp_path, vclock).exists()


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-005: no traces.json / explicit failed state before first candidate")
def test_EXE_005_acceptance(tmp_path, vclock):
    assert _exe005(tmp_path, vclock).exists()


# ── EXE-006: local timeout does not cancel the remote fal job, and the call vanishes from telemetry ─
class FakeFal(types.ModuleType):
    """Stand-in for fal_client with a fake remote queue. No network."""

    def __init__(self, hang_apps=(), delay_s: float = 0.0):
        super().__init__("fal_client")
        self.hang_apps, self.delay_s = set(hang_apps), delay_s
        self.remote: dict[str, str] = {}          # request_id -> IN_PROGRESS | COMPLETED | CANCELLED
        self.remote_cancels = 0
        self.inflight = self.max_inflight = 0

    async def subscribe_async(self, app, arguments=None, **kw):
        rid = f"req-{len(self.remote) + 1}"
        self.remote[rid] = "IN_PROGRESS"
        self.inflight += 1
        self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            if app in self.hang_apps:
                await asyncio.Event().wait()
            await asyncio.sleep(self.delay_s)
            self.remote[rid] = "COMPLETED"
            if "audio" in app:
                return {"audio_file": {"url": "http://fake/m.wav"}}
            if "video" in app:
                return {"video": {"url": "http://fake/v.mp4"}}
            return {"images": [{"url": "http://fake/i.jpg"}]}
        finally:
            self.inflight -= 1

    def cancel(self, app, request_id):           # what a correct client would call on timeout
        self.remote_cancels += 1
        self.remote[request_id] = "CANCELLED"


def _exe006(monkeypatch):
    import creative
    fake = FakeFal(hang_apps={"fal-ai/slow-video"})
    monkeypatch.setitem(sys.modules, "fal_client", fake)
    calls: list = []

    async def go():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(creative._fal("fal-ai/slow-video", {"prompt": "x"}, calls, 0.27), 0.05)
    asyncio.run(go())
    return fake, calls


def test_EXE_006_characterise(monkeypatch):
    fake, calls = _exe006(monkeypatch)
    assert list(fake.remote.values()) == ["IN_PROGRESS"] and fake.remote_cancels == 0   # still billed/queued
    assert calls == []                                                                  # and invisible


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-006: timeout must cancel remotely and be recorded")
def test_EXE_006_acceptance(monkeypatch):
    fake, calls = _exe006(monkeypatch)
    assert fake.remote_cancels == 1
    assert len(calls) == 1 and "timeout" in str(calls[0].result).lower()


# ── EXE-007: unbounded provider fan-out per render (8 shots + music submitted at once) ─────────────
def _exe007(monkeypatch, tmp_path):
    import creative
    fake = FakeFal(delay_s=0.02)
    monkeypatch.setitem(sys.modules, "fal_client", fake)

    def fake_get(url, dst):
        Path(dst).write_bytes(b"x")
        return dst, None
    monkeypatch.setattr(urllib.request, "urlretrieve", fake_get)

    class Art:
        def to_dict(self):
            return {"video_path": str(tmp_path / "cut.mp4"), "duration_s": 16.0}
    monkeypatch.setitem(sys.modules, "rendering", types.SimpleNamespace(render_storyboard=lambda **kw: Art()))
    plan = make_plan(n_shots=8)
    asyncio.run(creative._render(plan, BRIEF, None, None, tmp_path))
    return fake


def test_EXE_007_characterise(monkeypatch, tmp_path):
    fake = _exe007(monkeypatch, tmp_path)
    assert fake.max_inflight >= 9, fake.max_inflight      # 8 keyframes + 1 music bed concurrently


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-007: no provider concurrency limit")
def test_EXE_007_acceptance(monkeypatch, tmp_path):
    assert _exe007(monkeypatch, tmp_path).max_inflight <= 4   # proposed default per-process provider limit


# ── EXE-008: synchronous downloads block the shared event loop ─────────────────────────────────────
def _exe008(monkeypatch, tmp_path):
    import creative
    fake = FakeFal()
    monkeypatch.setitem(sys.modules, "fal_client", fake)

    def slow_get(url, dst):
        time.sleep(0.3)                                   # a slow CDN download
        Path(dst).write_bytes(b"x")
        return dst, None
    monkeypatch.setattr(urllib.request, "urlretrieve", slow_get)

    async def go():
        gaps, stop = [], asyncio.Event()

        async def heartbeat():
            last = time.monotonic()
            while not stop.is_set():
                await asyncio.sleep(0.01)
                now = time.monotonic()
                gaps.append(now - last)
                last = now
        hb = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.02)
        await creative._make_shot(make_plan(1), make_plan(1).shots[0], None, tmp_path, 1, [], good=False)
        stop.set()
        await hb
        return max(gaps)
    return asyncio.run(go())


def test_EXE_008_characterise(monkeypatch, tmp_path):
    assert _exe008(monkeypatch, tmp_path) >= 0.25        # every brief's coroutines frozen during the download


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-008: blocking I/O inside async creative code")
def test_EXE_008_acceptance(monkeypatch, tmp_path):
    assert _exe008(monkeypatch, tmp_path) < 0.1


# ── EXE-009: timed-out sync evaluators leave zombie threads that starve later work ─────────────────
def _exe009(monkeypatch):
    monkeypatch.setattr(cp, "MEASURE_TIMEOUT_S", 0.2)
    release = threading.Event()
    started = []

    def hung_measure(*, candidate, **kw):               # e.g. semantic: fal_client.subscribe with no timeout
        started.append("hung")
        release.wait(5)
        return None

    def quick_measure(*, candidate, **kw):
        started.append("quick")
        return VisualReport(candidate_id=candidate.candidate_id, checks=[], producer="quick")

    async def go():
        asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(2))
        tracer = Tracer("exe")
        entries = [cp.Entry(Candidate(brief_id="exe", plan_id="p", asset_uri="x")) for _ in range(3)]
        # round 1: two evaluators hang and time out (both worker threads stay busy)
        await asyncio.gather(*(cp._measure(hung_measure, "semantic", tracer, e, candidate=e.candidate) for e in entries[:2]))
        # round 2: an evaluator that takes ~0 s cannot get a thread and times out too
        rep = await cp._measure(quick_measure, "visual", tracer, entries[2], candidate=entries[2].candidate)
        release.set()
        return rep, entries[2].errors
    try:
        return asyncio.run(go()), started
    finally:
        release.set()


def test_EXE_009_characterise(monkeypatch):
    (rep, errors), started = _exe009(monkeypatch)
    assert rep is None and "TimeoutError" in errors[0]
    assert "quick" not in started[:2]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-009: abandoned worker threads starve the executor")
def test_EXE_009_acceptance(monkeypatch):
    (rep, _), _ = _exe009(monkeypatch)
    assert rep is not None


# ── EXE-010: run cost omits planner and evaluator spend ────────────────────────────────────────────
def _exe010(tmp_path, vclock):
    mods = modules(make_render(tmp_path, cost=0.07), mv=visual_ok(cost=0.01))
    res = run(cp.run_brief(BRIEF, fast_planner(cost=0.05), mods, tmp_path, Policy(max_rounds=0), budget_s=600), 10)
    import json
    return json.loads(res.trace_path.read_text(encoding="utf-8"))["final"]["total_cost_usd"]


def test_EXE_010_characterise(tmp_path, vclock):
    assert _exe010(tmp_path, vclock) == pytest.approx(0.07)      # 0.05 planner + 0.01 vision ignored


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EXE-010: total_cost_usd counts candidates only")
def test_EXE_010_acceptance(tmp_path, vclock):
    assert _exe010(tmp_path, vclock) == pytest.approx(0.13)
