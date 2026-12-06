"""Round 2 execution defects: child deadlines, bounded packaging/downloads, abandoned-thread cap, ambiguous
provider outcomes, requested-not-confirmed cancel, idempotency, spending authorization/limits, uploads,
sync gateway bridge, CLI exit codes. Offline: fake transports and fake clients only."""
from __future__ import annotations

import asyncio
import threading
import time
import types
from pathlib import Path

import pytest

import core.modules as cm
import core.pipeline as cp
from agent import cli
from agent.planner import read_brief, template_plan
from core import execution
from core.deadline import Deadline
from core.modules import Modules, call, stub_measure_semantic, stub_measure_visual, stub_render
from core.providers import (CancelOutcome, FalTransport, ProviderGateway, ProviderJobFailed, RetryPolicy,
                            SpendingPolicy, SyncGateway, TransientProviderError, charged_usd)

BRIEF = read_brief(Path(__file__).parent.parent / "briefs" / "02-nike.md")


class Fake:
    """Programmable transport. paid=True unless stated (like a real provider)."""

    def __init__(self, *, paid=True, result_exc=None, cancel=CancelOutcome.REQUESTED, status=None, hang=False,
                 cost=None):
        self.paid, self.result_exc, self.cancel_outcome, self._status, self.hang = paid, result_exc, cancel, status, hang
        self.cost = cost
        self.supports_cancel = True
        self.submits = self.results = self.cancels = self.uploads = 0

    async def submit(self, endpoint, arguments):
        self.submits += 1
        return f"req-{self.submits}"

    async def result(self, endpoint, rid):
        self.results += 1
        if self.hang:
            await asyncio.Event().wait()
        if self.result_exc is not None:
            exc, self.result_exc = self.result_exc, None
            raise exc
        from core.providers import TransportResult
        return TransportResult(output={"image": {"url": f"https://cdn/x/{rid}.png"}}, cost_usd=self.cost)

    async def cancel(self, endpoint, rid):
        self.cancels += 1
        return self.cancel_outcome

    async def status(self, endpoint, rid):
        return self._status or "running"

    async def upload(self, path):
        self.uploads += 1
        return f"https://cdn/up/{Path(path).name}"


AUTH = SpendingPolicy(paid_authorized=True, uploads_authorized=True, max_total_usd=10.0, allow_unpriced=True,
                      purpose="test")


def go(coro):
    return asyncio.run(coro)


# ── provider outcomes ──────────────────────────────────────────────────────────────────────────
def test_ambiguous_polling_failure_is_unknown_and_stays_open():
    fake = Fake(result_exc=RuntimeError("connection reset while polling"))
    gw = ProviderGateway(fake, spending=AUTH)
    res = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=5, cost_estimate_usd=0.2,
                     retry=RetryPolicy(max_attempts=3)))
    assert res.status == "unknown" and fake.submits == 1                     # never retried
    att = res.attempts[-1]
    assert att.cancel_requested and att.cancel_confirmed is False and att.cost_at_risk_usd == 0.2
    assert att.attempt_id in gw.open_requests


def test_definite_remote_failure_is_failed():
    fake = Fake(result_exc=ProviderJobFailed("HTTP 422: invalid prompt"))
    gw = ProviderGateway(fake, spending=AUTH)
    res = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=5))
    assert res.status == "failed" and not gw.open_requests


def test_requested_cancel_is_not_reported_as_confirmed():
    fake = Fake(hang=True, cancel=CancelOutcome.REQUESTED)
    gw = ProviderGateway(fake, spending=AUTH)
    res = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=0.05, cost_estimate_usd=0.5))
    a = res.attempts[-1]
    assert res.status == "unknown" and a.cancel_requested and a.cancel_confirmed is False
    assert "NOT confirmed" in a.error and a.cost_at_risk_usd == 0.5
    confirmed = ProviderGateway(Fake(hang=True, cancel=CancelOutcome.CONFIRMED), spending=AUTH)
    r2 = go(confirmed.call("fal-ai/x", {}, operation="op", timeout_s=0.05))
    assert r2.status == "timeout" and r2.attempts[-1].cancel_confirmed is True


def test_fal_transport_cancel_is_only_requested():
    class Client:
        async def cancel_async(self, endpoint, rid):
            return None                                   # HTTP 2xx
    assert go(FalTransport(Client()).cancel("fal-ai/x", "r1")) is CancelOutcome.REQUESTED


def test_fal_transport_classifies_errors():
    httpx_mod = types.ModuleType("httpx")
    ConnectError = type("ConnectError", (Exception,), {"__module__": "httpx"})
    ReadTimeout = type("ReadTimeout", (Exception,), {"__module__": "httpx"})
    HTTPErr = type("FalClientHTTPError", (Exception,), {})

    def http(code):
        e = HTTPErr(f"status {code}")
        e.status_code = code
        return e
    c = FalTransport._classify
    assert isinstance(c(ConnectError("x"), phase="submit"), TransientProviderError)
    assert type(c(ReadTimeout("x"), phase="submit")).__name__ == "ProviderOutcomeUnknown"
    assert isinstance(c(http(422), phase="result"), ProviderJobFailed)
    assert type(c(http(500), phase="result")).__name__ == "ProviderOutcomeUnknown"
    assert isinstance(c(http(429), phase="submit"), TransientProviderError)
    del httpx_mod


def test_unknown_logical_request_is_never_resubmitted():
    fake = Fake(hang=True)
    gw = ProviderGateway(fake, spending=AUTH)
    go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=0.05, logical_id="shot-s1-motion"))
    # still running and still not answering: it stays unknown and is not submitted again
    again = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=0.2, logical_id="shot-s1-motion"))
    assert again.status == "unknown" and fake.submits == 1 and "not resubmitting" in again.error
    # LV run4: still running, then it answers: its own result is collected; never a second submission
    fake.hang = False
    late = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1, logical_id="shot-s1-motion"))
    assert late.ok and late.request_id == "req-1" and fake.submits == 1 and fake.cancels == 1


def test_unknown_request_is_reconciled_when_status_reports_completion():
    fake = Fake(hang=True)
    gw = ProviderGateway(fake, spending=AUTH)
    go(gw.call("fal-ai/x", {}, operation="op", timeout_s=0.05, logical_id="L"))
    fake.hang, fake._status = False, "completed"
    res = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=1, logical_id="L"))
    assert res.ok and fake.submits == 1 and not gw.open_requests


def test_succeeded_logical_request_returns_cached_output():
    fake = Fake()
    gw = ProviderGateway(fake, spending=AUTH)
    a = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=1, logical_id="L"))
    b = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=1, logical_id="L"))
    assert a.ok and b.ok and b.output == a.output and fake.submits == 1


# ── spending ───────────────────────────────────────────────────────────────────────────────────
def test_paid_calls_need_explicit_authorization():
    fake = Fake()
    res = go(ProviderGateway(fake).call("fal-ai/x", {}, operation="op", timeout_s=1))
    assert res.status == "skipped_unauthorized" and fake.submits == 0


def test_free_transport_needs_no_authorization():
    fake = Fake(paid=False)
    assert go(ProviderGateway(fake).call("fal-ai/x", {}, operation="op", timeout_s=1)).ok


def test_spending_limit_is_enforced_conservatively():
    fake = Fake(hang=True)
    gw = ProviderGateway(fake, spending=SpendingPolicy(paid_authorized=True, max_total_usd=1.0))
    r1 = go(gw.call("fal-ai/x", {}, operation="a", timeout_s=0.05, cost_estimate_usd=0.6))   # unknown outcome
    assert r1.status == "unknown" and gw.spent_usd() == pytest.approx(0.6)                    # still charged
    fake.hang = False
    r2 = go(gw.call("fal-ai/x", {}, operation="b", timeout_s=1, cost_estimate_usd=0.6))
    assert r2.status == "skipped_budget" and fake.submits == 1
    r3 = go(gw.call("fal-ai/x", {}, operation="c", timeout_s=1))       # no estimate: unknown_cost_usd=1.0
    assert r3.status == "skipped_budget"
    small = go(gw.call("fal-ai/x", {}, operation="d", timeout_s=1, cost_estimate_usd=0.3))
    assert small.ok and gw.spent_usd() == pytest.approx(0.9)


def test_confirmed_cost_replaces_estimate_and_per_call_limit():
    gw = ProviderGateway(Fake(cost=0.01), spending=SpendingPolicy(paid_authorized=True, max_total_usd=5,
                                                                   max_call_usd=1.0))
    assert go(gw.call("fal-ai/x", {}, operation="a", timeout_s=1, cost_estimate_usd=0.9)).ok
    assert gw.spent_usd() == pytest.approx(0.01)
    assert go(gw.call("fal-ai/x", {}, operation="b", timeout_s=1, cost_estimate_usd=2.0)).status == "skipped_budget"


def test_concurrent_admission_cannot_overspend():
    async def run():
        gw = ProviderGateway(Fake(), spending=SpendingPolicy(paid_authorized=True, max_total_usd=1.0))
        rs = await asyncio.gather(*[gw.call("fal-ai/x", {}, operation=f"o{i}", timeout_s=1, cost_estimate_usd=0.4)
                                    for i in range(5)])
        return [r.status for r in rs]
    st = go(run())
    assert st.count("succeeded") == 2 and st.count("skipped_budget") == 3


def test_charged_usd_rules():
    from core.schemas import ProviderAttempt
    base = dict(logical_id="l", operation="o", endpoint="e", cost_estimate_usd=0.5)
    assert charged_usd(ProviderAttempt(**base, state="failed"), 1) == 0            # rejected before submit
    assert charged_usd(ProviderAttempt(**base, state="unknown", provider_request_id="r"), 1) == 0.5
    assert charged_usd(ProviderAttempt(**base, state="timeout", provider_request_id="r", cancel_confirmed=True), 1) == 0


def test_spending_policy_from_env(monkeypatch):
    monkeypatch.setenv("SLON_PAID_AUTHORIZED", "1")
    monkeypatch.setenv("SLON_MAX_SPEND_USD", "12.5")
    sp = SpendingPolicy.from_env()
    assert sp.paid_authorized and sp.max_total_usd == 12.5 and not sp.uploads_authorized
    monkeypatch.delenv("SLON_PAID_AUTHORIZED")
    monkeypatch.delenv("SLON_MAX_SPEND_USD")
    assert SpendingPolicy.from_env().max_total_usd == 0.0


def test_uploads_need_authorization():
    fake = Fake()
    no = go(ProviderGateway(fake).upload(__file__, operation="ref"))
    assert no.status == "skipped_unauthorized" and fake.uploads == 0
    yes = go(ProviderGateway(fake, spending=AUTH).upload(__file__, operation="ref"))
    assert yes.ok and yes.output["url"].endswith("test_execution_r2.py")


# ── sync bridge ────────────────────────────────────────────────────────────────────────────────
def test_sync_gateway_from_worker_thread_uses_run_context():
    seen = []

    def sync_evaluator(**kw):
        gw = SyncGateway.current()
        assert gw is not None and threading.current_thread().name.startswith("slon-call")
        return gw.call("fal-ai/vlm", {}, operation="eval", endpoint_class="vlm", timeout_s=1, cost_estimate_usd=0.01)

    async def run():
        gw = ProviderGateway(Fake(), spending=AUTH)
        ctx = execution.RunContext(run_id="r1", deadline=Deadline.after(30), gateway=gw, loop=asyncio.get_running_loop(),
                                   on_attempt=seen.append)
        with execution.bind(ctx):
            return await call(sync_evaluator)
    res = go(run())
    assert res.ok and any(a.run_id == "r1" and a.state == "succeeded" for a in seen)


# ── pipeline: child deadlines, bounded packaging, abandoned threads ────────────────────────────
def _mods(**over):
    m = dict(render=stub_render, measure_visual=stub_measure_visual, apply_visual=None, repair_semantic=None,
             measure_semantic=stub_measure_semantic, sources={})
    m.update(over)
    return Modules(**m)


def _planner(**kw):
    return template_plan(kw["brief"], seed=1)


def test_modules_receive_a_child_deadline(tmp_path):
    seen = {}

    def render(*, deadline, **kw):
        seen["render"] = deadline.remaining()
        return stub_render(**kw)

    def measure(*, candidate, deadline, **kw):
        seen["measure"] = deadline.remaining()
        return stub_measure_visual(candidate=candidate, **kw)

    from core.deadline import StageBudgets
    go(cp.run_brief(BRIEF, _planner, _mods(render=render, measure_visual=measure), tmp_path, budget_s=600,
                    budgets=StageBudgets(render_cap=40, measure_cap=20), policy=cp.pol.Policy(max_rounds=0)))
    assert seen["render"] <= 40.5 and seen["measure"] <= 20.5


def test_download_is_bounded_by_total_time(tmp_path, monkeypatch):
    t = [0.0]

    class Slow:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            t[0] += 1.0                                    # each chunk takes 1 s
            return b"x" * 10

    monkeypatch.setattr(cp.urllib.request, "urlopen", lambda *a, **k: Slow())
    with pytest.raises(TimeoutError):
        cp._download("https://cdn/x.mp4", tmp_path / "f", 3.0, clock=lambda: t[0])
    with pytest.raises(cp.PackageNotAdmitted):
        cp._download("https://cdn/x.mp4", tmp_path / "f", 0.0)


def test_remote_packaging_uses_remaining_time(tmp_path, monkeypatch):
    got = {}

    def fake_download(src, dst, timeout_s, **kw):
        got["t"] = timeout_s
        Path(dst).write_bytes(b"v")

    monkeypatch.setattr(cp, "_download", fake_download)
    from core.schemas import Candidate
    from core.trace import Tracer
    entry = cp.Entry(Candidate(brief_id="b", plan_id="p", asset_uri="https://cdn/x.mp4"))
    tr = Tracer("b", path=tmp_path / "t.json")
    cp._package(tmp_path, tr, [entry], None, deadline=Deadline.after(7))
    assert got["t"] <= 7.0


def test_abandoned_sync_calls_are_capped(monkeypatch):
    monkeypatch.setattr(cm, "MAX_ABANDONED", 1)
    stop = threading.Event()

    def hang(**kw):
        stop.wait(5)

    async def run():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(call(hang), 0.05)
        with pytest.raises(cm.TooManyAbandonedCalls):
            await call(lambda **kw: 1)
        stop.set()
        for _ in range(100):
            if cm.abandoned_alive() == 0:
                break
            await asyncio.sleep(0.02)
        return await call(lambda **kw: 2)
    assert go(run()) == 2


# ── CLI ────────────────────────────────────────────────────────────────────────────────────────
def _res(state, video=True):
    return cp.RunResult(brief_id="b", final_video=Path("v.mp4") if video else None, trace_path=Path("t"),
                        verdict="", score=None, rounds=1, state=state, success=state == "ACCEPTED")


def test_cli_exit_codes():
    assert cli.exit_code([_res("ACCEPTED")]) == 0
    assert cli.exit_code([_res("ACCEPTED"), _res("REJECTED_BEST_AVAILABLE")]) == 2
    assert cli.exit_code([_res("ROLLBACK_BEST_MEASURED")]) == 2
    assert cli.exit_code([_res("FAILED_NO_CANDIDATE", video=False)]) == 1


def test_cli_reference_manifest_binds_relative_paths_and_refuses_changed_bytes(tmp_path,monkeypatch):
    import json
    from creative.media import digest
    monkeypatch.delenv('SLON_CREATIVE_CONFIG',raising=False)
    source=tmp_path/'ref.png';source.write_bytes(b'approved offline bytes')
    manifest=tmp_path/'references.json'
    manifest.write_text(json.dumps([{'id':'ref','path':source.name,'sha256':digest(source),
        'approval':'approved','allowed_uses':['production'],'provenance':'offline fixture'}]))
    refs,caps=cli.production_inputs(manifest)
    assert refs[0]['path']==str(source) and caps['graphics-fade-in']['state']=='VERIFIED'
    source.write_bytes(b'different bytes')
    with pytest.raises(ValueError,match='hash differs'):
        cli.production_inputs(manifest)


def test_cli_structured_hape_passes_exact_core_evidence(monkeypatch,tmp_path):
    import asyncio
    from types import SimpleNamespace
    from core.execution import RunContext,bind
    from core.deadline import Deadline
    from creative.prompt_engine.session import HapeSession
    calls=[]
    async def render_fixture(**kw):
        calls.append(kw)
        return 'offline fixture'
    monkeypatch.setattr('creative.production.render',render_fixture)
    session=object()
    monkeypatch.setattr(HapeSession,'open',lambda **kw: session if kw['run_id']=='fixture' else None)
    setup=SimpleNamespace(config=SimpleNamespace(hape_enabled=True),
        modules=SimpleNamespace(render=render_fixture,sources={}))
    cli.configure_structured_hape(setup)
    evidence=object()
    with bind(RunContext('fixture',Deadline.after(30))):
        assert asyncio.run(setup.modules.render(plan='plan',brief='brief',workdir=tmp_path,
            feedback='scope',parent='parent',evidence=evidence))=='offline fixture'
    assert calls[0]['hape'] is session and calls[0]['evidence'] is evidence and calls[0]['parent']=='parent'
    assert cli.exit_code([_res("ACCEPTED"), RuntimeError("x")]) == 1


def test_cli_refuses_unbounded_paid_spending(monkeypatch):
    monkeypatch.delenv("SLON_MAX_SPEND_USD", raising=False)
    with pytest.raises(SystemExit) as e:
        cli.main(["run", "briefs/02-nike.md", "--authorize-paid"])
    assert e.value.code == 2
