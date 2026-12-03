"""W1 shared execution contracts: config validation, admission, request caps, stable ids, journal,
bounded processes/downloads, stage deadlines, immutable child candidates, trace hygiene.

Every test is offline: fake transports, local files, local loopback HTTP only."""
from __future__ import annotations

import asyncio
import http.server
import json
import math
import os
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from core import execution
from core.config import ConfigError, ExecutionConfig
from core.deadline import Deadline, DeadlineExceeded
from core.fileops import SourceAliasError, assert_not_alias, publish, sha256_file, temp_beside
from core.lineage import canonical_hash, derive_child
from core.procs import run_bounded
from core.providers import ProviderGateway, SpendingPolicy, TransportResult
from core.schemas import Candidate, MediaAsset
from core.trace import Tracer, scrub


def go(c):
    return asyncio.run(c)


class Paid:
    paid = True
    supports_cancel = True

    def __init__(self, hang=False):
        self.submits, self.hang = 0, hang

    async def submit(self, endpoint, arguments):
        self.submits += 1
        return f"rid{self.submits}"

    async def result(self, endpoint, rid):
        if self.hang:
            await asyncio.sleep(30)
        return TransportResult(output={"ok": rid})

    async def status(self, endpoint, rid):
        return "completed"

    async def cancel(self, endpoint, rid):
        return "requested"

    async def upload(self, path):
        return "https://cdn/x"


AUTH = dict(paid_authorized=True, max_total_usd=5.0)


# ── AG-004 / CORE-010 / CORE-026: strict finite configuration ─────────────────────────────────────
@pytest.mark.parametrize("bad", [dict(budget_s=float("nan")), dict(budget_s=float("inf")), dict(budget_s=-1),
                                 dict(budget_s=0), dict(max_spend_usd=float("nan")), dict(max_spend_usd=-1),
                                 dict(max_call_usd=float("inf")), dict(max_rounds=-1), dict(max_rounds=99),
                                 dict(max_requests=-2), dict(paid_authorized=True, max_spend_usd=0, max_requests=3),
                                 dict(paid_authorized=True, max_spend_usd=3), dict(max_concurrent_runs=0)])
def test_execution_config_rejects_invalid_values(bad):
    with pytest.raises(ConfigError):
        ExecutionConfig.resolve(env={}, **bad)


def test_execution_config_manifest_has_no_secrets_and_maps_to_spending():
    cfg = ExecutionConfig.resolve(env={"FAL_KEY": "sk-secret-canary-123", "SLON_MAX_REQUESTS": "7"},
                                  paid_authorized=True, max_spend_usd=3, planning_model="m")
    m = json.dumps(cfg.manifest())
    assert "sk-secret-canary" not in m and cfg.max_requests == 7
    sp = cfg.spending()
    assert sp.max_requests == 7 and sp.max_total_usd == 3 and sp.paid_authorized and not sp.allow_unpriced


@pytest.mark.parametrize("v", [float("nan"), float("inf"), -0.5])
def test_spending_policy_nonfinite_fails_closed(v):
    with pytest.raises(ValueError):
        SpendingPolicy(paid_authorized=True, max_total_usd=v)
    with pytest.raises(ValueError):
        SpendingPolicy(max_call_usd=v)


def test_deadline_rejects_nonfinite_and_nan_never_grants_time():
    for v in (float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            Deadline.after(v)
    with pytest.raises(ValueError):
        Deadline.from_env(10, env={"SLON_DEADLINE_EPOCH": "nan"})
    d = Deadline.after(10)
    assert d.clip(float("nan")) == 0.0 and d.clip(5, float("nan")) == 0.0


def test_cli_rejects_invalid_limits_before_any_work(capsys):
    from agent.cli import main
    for argv in (["run", "b.md", "--budget-min", "nan"], ["run", "b.md", "--max-spend-usd", "inf"],
                 ["run", "b.md", "--authorize-paid", "--max-spend-usd", "3"],      # no request cap
                 ["run", "b.md", "--max-rounds", "-1"]):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == 2


# ── CORE-023 / CORE-024 / AG-006: admission ──────────────────────────────────────────────────────
def test_unpriced_paid_call_is_refused_before_submission():
    t = Paid()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH))
    r = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1))
    assert r.status == "skipped_budget" and "verified cost" in r.error and t.submits == 0
    assert gw.spend_breakdown()["blocked_requests"] == 1 and gw.spent_usd() == 0


@pytest.mark.parametrize("est", [float("nan"), float("inf"), -0.1])
def test_invalid_cost_estimate_is_refused(est):
    t = Paid()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, allow_unpriced=True, purpose="test"))
    r = go(gw.call("fal-ai/x", {}, operation="op", timeout_s=1, cost_estimate_usd=est))
    assert r.status == "skipped_budget" and t.submits == 0 and math.isfinite(gw.spent_usd())


def test_request_cap_blocks_n_plus_one_including_uploads(tmp_path):
    t = Paid()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True, max_requests=2))
    f = tmp_path / "a.png"
    f.write_bytes(b"x")
    assert go(gw.upload(f, operation="up")).ok
    assert go(gw.call("fal-ai/x", {"a": 1}, operation="a", timeout_s=1, cost_estimate_usd=0.1)).ok
    r = go(gw.call("fal-ai/x", {"a": 2}, operation="b", timeout_s=1, cost_estimate_usd=0.1))
    assert r.status == "skipped_budget" and "request limit" in r.error and t.submits == 1
    g = tmp_path / "b.png"                     # a NEW artifact (an identical one is reused, CORE-002)
    g.write_bytes(b"y")
    assert go(gw.upload(g, operation="up2")).status == "skipped_budget"


# ── CORE-025: stable logical ids and restart journal ─────────────────────────────────────────────
def test_paid_calls_get_stable_ids_and_identical_request_is_not_resubmitted():
    t = Paid()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH))
    a = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1, cost_estimate_usd=0.1))
    b = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1, cost_estimate_usd=0.1))
    assert a.ok and b.ok and t.submits == 1


def test_restart_with_journal_never_duplicates_unknown_or_succeeded_paid_work(tmp_path):
    j = tmp_path / "journal.jsonl"
    t = Paid(hang=True)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH), journal=j)
    # the allowance must cover the durable pending record written before submission (fsync); the transport
    # still hangs for 30 s, so the submitted request times out with an unknown outcome
    r = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1.0, cost_estimate_usd=0.5, logical_id="L1"))
    assert r.status == "unknown" and t.submits == 1
    # process restarts: a fresh gateway with the same journal reconciles instead of resubmitting
    t2 = Paid()
    gw2 = ProviderGateway(t2, spending=SpendingPolicy(**AUTH), journal=j)
    assert gw2.spent_usd() == pytest.approx(0.5) and gw2.admitted_requests == 1
    r2 = go(gw2.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1, cost_estimate_usd=0.5, logical_id="L1"))
    assert r2.ok and t2.submits == 0
    # and a third restart sees the succeeded record: fetch the result, never resubmit
    t3 = Paid()
    gw3 = ProviderGateway(t3, spending=SpendingPolicy(**AUTH), journal=j)
    r3 = go(gw3.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1, cost_estimate_usd=0.5, logical_id="L1"))
    assert r3.ok and t3.submits == 0


# ── CORE-035: separate cost categories ───────────────────────────────────────────────────────────
def test_blocked_calls_cost_zero_in_trace_and_breakdown(tmp_path):
    tr = Tracer("b.md", path=tmp_path / "t.json")
    t = Paid()
    gw = ProviderGateway(t, spending=SpendingPolicy())                       # not authorized

    async def run():
        ctx = execution.RunContext(run_id=tr.run_id, deadline=Deadline.after(10), gateway=gw,
                                   on_attempt=tr.record_attempt)
        with execution.bind(ctx):
            return await gw.call("fal-ai/x", {}, operation="op", timeout_s=1, cost_estimate_usd=2.0)
    assert go(run()).status == "skipped_unauthorized"
    assert tr.costs()["estimated_usd"] == 0 and gw.spend_breakdown()["total_conservative_usd"] == 0


# ── CORE-036 / CORE-037: trace timestamps and redaction ──────────────────────────────────────────
def test_running_checkpoint_has_no_finished_at_and_secrets_are_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setenv("FAL_KEY", "canary-secret-value-999")
    tr = Tracer("b.md", path=tmp_path / "t.json")
    tr.note(debug={"api_key": "abc", "url": "https://x.test/v.mp4?X-Amz-Signature=deadbeef",
                   "msg": "failed with canary-secret-value-999", "authorization": "Bearer zzzzzzzzzz"})
    tr.checkpoint()
    doc = json.loads((tmp_path / "t.json").read_text())
    text = json.dumps(doc)
    assert doc["finished_at"] is None and doc["checkpointed_at"]
    assert "canary-secret" not in text and "deadbeef" not in text and "zzzzzzzzzz" not in text
    assert '"api_key": "[REDACTED]"' in text
    tr.finish("ACCEPTED")
    tr.checkpoint()
    assert json.loads((tmp_path / "t.json").read_text())["finished_at"]


# ── CORE-014: stage deadline reaches nested consumers ────────────────────────────────────────────
def test_nested_consumer_sees_stage_deadline_not_run_deadline():
    from core.modules import call
    seen = {}

    def sync_stage(**kw):
        seen["sync"] = execution.current_deadline().remaining()

    async def async_stage(**kw):
        seen["async"] = execution.current_deadline().remaining()

    async def run():
        ctx = execution.RunContext(run_id="r", deadline=Deadline.after(600))
        with execution.bind(ctx):
            d = ctx.deadline.child(5, name="stage")
            await call(sync_stage, deadline=d)
            await call(async_stage, deadline=d)
            seen["after"] = execution.current_deadline().remaining()
    go(run())
    assert seen["sync"] <= 5 and seen["async"] <= 5 and seen["after"] > 500


# ── CORE-015: live sync threads are bounded ──────────────────────────────────────────────────────
def test_live_sync_threads_are_bounded(monkeypatch):
    import core.modules as m
    monkeypatch.setattr(m, "MAX_LIVE", 2)
    gate = threading.Event()

    async def run():
        t1 = asyncio.ensure_future(m.call(lambda: gate.wait(5)))
        t2 = asyncio.ensure_future(m.call(lambda: gate.wait(5)))
        await asyncio.sleep(0.05)
        with pytest.raises(m.TooManyAbandonedCalls):
            await m.call(lambda: None)
        gate.set()
        await asyncio.gather(t1, t2)
    go(run())


# ── CORE-016 / VIS-009: bounded subprocess ───────────────────────────────────────────────────────
def test_noisy_hanging_child_is_killed_within_bound():
    code = "import sys,time\nfor i in range(10**6):\n    sys.stderr.write('x'*1000)\nsys.stderr.flush()\ntime.sleep(60)"
    t0 = time.monotonic()
    r = run_bounded([sys.executable, "-c", code], timeout_s=1.5, operation="noisy")
    assert r.timed_out and not r.ok and time.monotonic() - t0 < 15


def test_no_time_means_no_process_started():
    d = Deadline.after(0)
    with pytest.raises(DeadlineExceeded):
        run_bounded([sys.executable, "-c", "print(1)"], deadline=d)
    with pytest.raises(ValueError):
        run_bounded([sys.executable, "-c", "print(1)"])                # unbounded refused


# ── SEM-009 / VIS-021: no aliasing of sources ────────────────────────────────────────────────────
def test_output_aliasing_a_source_is_refused(tmp_path):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"source-bytes")
    h = sha256_file(src)
    link = tmp_path / "hard.mp4"
    os.link(src, link)
    with pytest.raises(SourceAliasError):
        assert_not_alias(link, src)
    tmp = temp_beside(src)
    tmp.write_bytes(b"new")
    with pytest.raises(SourceAliasError):
        publish(tmp, src, sources=(src,))
    assert sha256_file(src) == h and not tmp.exists()


# ── SEM-007 / VIS-008: bounded downloads ─────────────────────────────────────────────────────────
class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "5000000")
        self.end_headers()
        try:
            self.wfile.write(b"x" * 5_000_000)
        except OSError:
            pass


def test_download_refuses_http_disallowed_hosts_and_oversize(tmp_path):
    from core.fetch import FetchError, fetch
    with pytest.raises(FetchError):
        fetch("http://example.com/a.mp4", tmp_path / "a.mp4")
    with pytest.raises(FetchError):
        fetch("https://evil.example/a.mp4?sig=SECRET", tmp_path / "a.mp4")
    srv = socketserver.TCPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        import urllib.request
        port = srv.server_address[1]

        class Opener:                  # https URL routed to the local plain-HTTP server (offline)
            def open(self, url, timeout):
                return urllib.request.urlopen(f"http://127.0.0.1:{port}/v.mp4", timeout=timeout)
        with pytest.raises(FetchError) as e:
            fetch("https://fal.media/v.mp4?token=SECRET", tmp_path / "v.mp4", max_bytes=1000, opener=Opener())
        assert "SECRET" not in str(e.value)
        assert not (tmp_path / "v.mp4").exists() and not list(tmp_path.glob(".v.*"))
    finally:
        srv.shutdown()


# ── SEM-003 / VIS-001 / CORE-031: immutable child candidate ──────────────────────────────────────
def test_derive_child_preserves_lineage_and_never_mutates_parent(tmp_path):
    pv, cv = tmp_path / "p.mp4", tmp_path / "c.mp4"
    pv.write_bytes(b"parent")
    cv.write_bytes(b"child")
    a1 = MediaAsset(asset_id="kf1", shot_id="s1", stage="keyframe", uri="k1.png", actual_media_type="image")
    a2 = MediaAsset(asset_id="mo2", shot_id="s2", stage="motion", uri="m2.mp4", actual_media_type="video")
    parent = Candidate(brief_id="b", plan_id="p", asset_uri=str(pv), sha256=sha256_file(pv), assets=[a1, a2],
                       attempt_ids=["att1"], fal_request_ids=["req1"], degraded=["s9:x"], cost_usd=0.4,
                       params={"production": {"shots": ["s1", "s2"]}, "evaluation": {"verdict": "PASS"}})
    before = canonical_hash(parent)
    new2 = MediaAsset(asset_id="mo2b", shot_id="s2", stage="motion", uri="m2b.mp4", actual_media_type="video",
                      parent_asset_id="mo2")
    child = derive_child(parent, asset_uri=cv, operation="regenerate_motion", producer="creative",
                         scope={"shot_id": "s2"}, replaced_assets=[new2], attempt_ids=["att2"], cost_usd=0.2)
    with pytest.raises(TypeError, match="CORE-031"):              # nested data is read-only (CORE-031) ...
        child.params["production"]["shots"].append("MUTATED")
    from core.schemas import thaw
    thaw(child.params)["production"]["shots"].append("MUTATED")    # ... and an editable copy never aliases it
    assert canonical_hash(parent) == before                         # parent untouched
    assert child.params["production"]["shots"] == ["s1", "s2"]
    assert child.parent_id == parent.candidate_id and child.sha256 == sha256_file(cv)
    assert [a.asset_id for a in child.assets] == ["kf1", "mo2b"]
    assert child.attempt_ids == ["att1", "att2"] and child.fal_request_ids == ["req1"]
    assert child.degraded == ["s9:x"] and child.cost_usd == pytest.approx(0.6)
    assert "evaluation" not in child.params                         # stale evidence never inherited
    d = child.params["derivation"]
    assert d["spatial_evidence_stale"] and d["parent_sha256"] == parent.sha256 and not d["no_op"]


def test_derive_child_flags_no_op_and_refuses_aliasing(tmp_path):
    pv = tmp_path / "p.mp4"
    pv.write_bytes(b"same")
    parent = Candidate(brief_id="b", plan_id="p", asset_uri=str(pv), sha256=sha256_file(pv))
    copy = tmp_path / "copy.mp4"
    copy.write_bytes(b"same")
    assert derive_child(parent, asset_uri=copy, operation="grade", producer="vision").params["derivation"]["no_op"]
    with pytest.raises(SourceAliasError):
        derive_child(parent, asset_uri=pv, operation="grade", producer="vision")


# ── CORE-018: concurrent identical briefs do not overwrite each other ────────────────────────────
def test_concurrent_runs_of_same_brief_get_separate_outputs(tmp_path):
    from core.pipeline import _claim_output, _release_output
    a_dir, a_lock = _claim_output(tmp_path / "brief", "run_a")
    b_dir, b_lock = _claim_output(tmp_path / "brief", "run_b")
    assert a_dir == tmp_path / "brief" and a_lock is not None
    assert b_dir == tmp_path / "brief" / "runs" / "run_b" and b_lock is None
    _release_output(a_lock, "run_a")
    c_dir, c_lock = _claim_output(tmp_path / "brief", "run_c")
    assert c_dir == tmp_path / "brief" and c_lock is not None


def test_stale_lock_of_dead_process_is_taken_over(tmp_path):
    from core.pipeline import _claim_output
    d = tmp_path / "brief"
    d.mkdir()
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    (d / ".run.lock").write_text(json.dumps({"run_id": "old", "pid": p.pid}))
    out, lock = _claim_output(d, "new")
    assert out == d and lock is not None


# ── CORE-017 / AG-002: no silent production stub ────────────────────────────────────────────────
def test_production_load_refuses_missing_module(monkeypatch):
    import core.modules as m
    real = m._load
    monkeypatch.setattr(m, "_load", lambda pkg, fn: None if pkg == "vision" else real(pkg, fn))
    with pytest.raises(m.ModuleUnavailable):
        m.load(allow_fallback=False)
    assert m.load().sources["vision.measure"] == "stub.measure"      # diagnostic/test default unchanged


def test_frozen_models_are_immutable_all_the_way_down():
    """CORE-031: mutating nested data of a frozen model (or of a child built from it) is refused, so neither the
    parent's data nor its canonical hash can change behind its back."""
    import copy as _copy
    import json as _json
    import pickle

    import pytest as _pytest

    from core.lineage import canonical_hash
    from core.schemas import Candidate, FrozenDict, FrozenList, thaw
    parent = Candidate(brief_id="b", plan_id="p", kind="video", asset_uri="a.mp4",
                       params={"shots": [{"id": "s1", "tags": ["x"]}], "grade": {"lut": "warm"}})
    h = canonical_hash(parent)
    child = parent.model_copy(update={"params": {**parent.params, "extra": [1]}})
    for mutate in (lambda: child.params["shots"][0]["tags"].append("y"),
                   lambda: child.params["grade"].update(lut="cold"),
                   lambda: child.params.__setitem__("grade", {}),
                   lambda: child.params["extra"].append(2),
                   lambda: parent.degraded.append("x")):
        with _pytest.raises(TypeError, match="CORE-031"):
            mutate()
    assert canonical_hash(parent) == h
    assert isinstance(child.params, FrozenDict) and isinstance(child.params["shots"], FrozenList)
    # still ordinary JSON data for equality, serialisation, deepcopy and pickling
    assert parent.params["shots"] == [{"id": "s1", "tags": ["x"]}]
    assert _json.loads(_json.dumps(parent.params)) == parent.params
    assert _copy.deepcopy(parent) == parent and pickle.loads(pickle.dumps(parent)) == parent
    assert Candidate.model_validate_json(parent.model_dump_json()) == parent
    editable = thaw(parent.params)
    editable["grade"]["lut"] = "cold"
    assert parent.params["grade"]["lut"] == "warm" and type(editable["grade"]) is dict


# ── AG-001 / AG-003: the CLI's planner route and bounded, shared run-level execution ──────────────
class _RecordingLLM:
    paid = False                       # genuinely offline mock: records the request, never reaches a provider
    supports_cancel = False

    def __init__(self):
        self.calls = []

    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, dict(arguments)))
        return str(len(self.calls))

    async def result(self, endpoint, request_id):
        from core.providers import TransportResult
        return TransportResult({"output": "not a plan"}, actual_model="fake/planner")


def _brief():
    from core.schemas import Brief
    return Brief(brief_id="b1", path="b1.md", title="Flower", text="# Flower\nA flower opens.")


def test_planner_receives_the_authorized_live_route_and_offline_never_calls():
    """AG-001: the configured planning model reaches the planner through the shared gateway; the offline
    configuration never calls a provider."""
    from core.entry import prepare
    live = ExecutionConfig.resolve(env={}, paid_authorized=True, max_spend_usd=1, max_requests=3,
                                   planning_model="fake/planner")
    t = _RecordingLLM()
    setup = prepare(live, modules=object(), transport=t)
    go(setup.planner(brief=_brief(), gateway=setup.gateway, deadline=Deadline.after(30)))
    assert t.calls and t.calls[0][1].get("model") == "fake/planner"
    assert any(a.requested_model == "fake/planner" for a in setup.gateway.attempts)
    off = ExecutionConfig.resolve(env={}, offline_planner=True, planning_model="fake/planner")
    t2 = _RecordingLLM()
    setup2 = prepare(off, modules=object(), transport=t2)
    result = go(setup2.planner(brief=_brief(), gateway=setup2.gateway, deadline=Deadline.after(30)))
    assert t2.calls == [] and setup2.gateway.attempts == [] and result.shots


def test_many_briefs_never_exceed_concurrency_and_share_one_setup(tmp_path):
    """AG-003: 9 briefs with max_concurrent_runs=2 never run more than 2 at once, all under one setup
    (one gateway and spending ledger, so one total exposure) and one deadline."""
    from agent.cli import run_briefs
    from core.entry import prepare
    cfg = ExecutionConfig.resolve(env={}, max_concurrent_runs=2, offline_planner=True)
    setup = prepare(cfg, modules=object(), transport=_RecordingLLM())
    seen, state = [], {"now": 0, "max": 0}
    dl = Deadline.after(30)

    async def fake_execute(brief, s, out, *, deadline):
        seen.append((s, deadline))
        state["now"] += 1
        state["max"] = max(state["max"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1
        if brief == "b4":
            raise RuntimeError("one brief fails")
        return brief
    res = go(run_briefs([f"b{i}" for i in range(9)], setup, tmp_path, deadline=dl, reader=lambda b: b,
                        executor=fake_execute))
    assert state["max"] == 2 and len(seen) == 9
    assert all(s is setup and d is dl for s, d in seen)
    assert res[:4] == ["b0", "b1", "b2", "b3"] and isinstance(res[4], RuntimeError) and res[8] == "b8"


# ── CORE-002: an unchanged artifact is not uploaded or analysed twice in one approval scope ─────────
def test_unchanged_artifact_does_not_repeat_billable_operations(tmp_path):
    class Counting(Paid):
        uploads = 0

        async def upload(self, path):
            Counting.uploads += 1
            return f"https://cdn/{Counting.uploads}"
    t = Counting()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True, max_requests=4))
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"same")
    b.write_bytes(b"other")

    def evaluate(path):                          # the GatewayVLM shape: upload, then analyse the URL
        up = go(gw.upload(path, operation="eval.upload"))
        if not up.ok:
            return up
        url = up.output["url"]
        return go(gw.call("fal-ai/vlm", {"image_urls": [url], "prompt": "q"}, operation="eval.vlm",
                          timeout_s=5, cost_estimate_usd=0.01))
    first, again = evaluate(a), evaluate(a)
    assert first.ok and again.ok and again.output == first.output
    assert Counting.uploads == 1 and t.submits == 1 and gw.admitted_requests == 2      # 1 upload + 1 call
    a.write_bytes(b"changed")                    # changed bytes are a new artifact: uploaded and analysed again
    assert evaluate(a).ok and Counting.uploads == 2 and t.submits == 2
    assert gw.admitted_requests == 4
    assert not evaluate(b).ok                    # the 5th billable operation exceeds max_requests=4
    assert Counting.uploads == 2 and t.submits == 2


def test_planning_request_enables_reasoning_within_the_priced_token_envelope():
    """Reproduced live: fal's openrouter/router returned HTTP 422 "Reasoning is mandatory for this endpoint and
    cannot be disabled" for anthropic/claude-sonnet-5.5 because the request left `reasoning` at its false default."""
    from core.entry import prepare
    from agent.planner import PLANNING_MAX_TOKENS
    from creative.experiments.production_config import PLANNING
    live = ExecutionConfig.resolve(env={}, paid_authorized=True, max_spend_usd=1, max_requests=3,
                                   planning_model="fake/planner")
    t = _RecordingLLM()
    setup = prepare(live, modules=object(), transport=t)
    go(setup.planner(brief=_brief(), gateway=setup.gateway, deadline=Deadline.after(30)))
    args = t.calls[0][1]
    assert args["reasoning"] is True and args["max_tokens"] == PLANNING_MAX_TOKENS
    assert PLANNING["max_output_tokens"] >= PLANNING_MAX_TOKENS     # the configured price covers the cap
