"""LV live run (louis-vuitton-v3/run2): Florence OCR took ~60 s on fal; two requests hit the 60 s VLM timeout, their
cancels were not confirmed (HTTP 400), their paid outcome became unknown and the evaluator refused the rest of the
run. OCR now has its own bound, and an unknown outcome is first settled by the Gateway's own reconciliation
(saved response or provider status/result, never a resubmission); what stays unknown still stops the run."""
import asyncio
from types import SimpleNamespace

import pytest

import core.analyzers as analyzers
from core.deadline import Deadline
from core.providers import ProviderGateway, SpendingPolicy
from core.schemas import ProviderAttempt
from creative.evaluation_adapter import require_known_outcomes, settle_unknown
from tests.test_w1_contracts import AUTH, Paid


class RecordingGateway:
    def __init__(self):
        self.calls = []

    def upload(self, path, **kw):
        self.calls.append(("upload", kw["timeout_s"]))
        return SimpleNamespace(ok=True, output={"url": "https://v3b.fal.media/x.png"})

    def call(self, endpoint, arguments, **kw):
        self.calls.append((kw["operation"], kw["timeout_s"]))
        output = {"results": ""} if endpoint == analyzers.OCR_ENDPOINT else {"output": '{"answers": []}'}
        return SimpleNamespace(ok=True, output=output)


def test_ocr_wait_is_bounded_separately_from_the_vlm(monkeypatch):
    monkeypatch.setattr(analyzers, "require_transfer_preflight", lambda *a, **kw: None)
    gw = RecordingGateway()
    vlm = analyzers.GatewayVLM(gw, cost_estimate_usd=.017, ocr_cost_estimate_usd=.005)
    vlm.ocr("frame.png")
    assert ("eval.ocr", analyzers.OCR_TIMEOUT_S) in gw.calls and analyzers.OCR_TIMEOUT_S >= 150
    assert vlm.timeout_s == 60.0                      # VLM and upload bound unchanged


def attempts(*states):
    return [ProviderAttempt(logical_id=f"L{i}", operation="eval.ocr", endpoint=analyzers.OCR_ENDPOINT, state=s,
                            provider_request_id=f"rid{i}") for i, s in enumerate(states)]


def test_settled_unknown_outcome_lets_the_run_continue():
    gw = SimpleNamespace(attempts=attempts("unknown"))

    def settle():
        gw.attempts = [a.model_copy(update={"state": "succeeded"}) for a in gw.attempts]
    require_known_outcomes(gw, settle=settle)


def test_unsettled_unknown_outcome_still_stops_the_run():
    gw = SimpleNamespace(attempts=attempts("unknown"))
    with pytest.raises(ValueError, match="Reconcile unresolved"):
        require_known_outcomes(gw, settle=lambda: None)
    with pytest.raises(ValueError, match="Reconcile unresolved"):
        require_known_outcomes(gw)


def journal(tmp_path, *states):
    path = tmp_path / "j.jsonl"
    path.write_text("".join(a.model_dump_json() + "\n" for a in attempts(*states)), encoding="utf-8")
    return path


def test_gateway_settles_only_unknown_never_in_flight_and_never_resubmits(tmp_path):
    class Done(Paid):
        statuses = []

        async def status(self, endpoint, rid):
            self.statuses.append(rid)
            return "completed"
    t = Done()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True),
                         journal=journal(tmp_path, "unknown", "submitted"))
    asyncio.run(settle_unknown(gw, Deadline.after(5)))
    assert t.statuses == ["rid0"] and t.submits == 0                       # the in-flight request is untouched
    assert gw._logical["L0"].state == "succeeded" and gw._logical["L1"].state == "submitted"
    require_known_outcomes(gw)                                            # no unknown outcome remains


def test_unreachable_provider_keeps_the_outcome_unknown_and_the_guard_closed(tmp_path):
    class Down(Paid):
        async def status(self, endpoint, rid):
            raise ConnectionError("provider unreachable")
    t = Down()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True),
                         journal=journal(tmp_path, "unknown"))
    asyncio.run(settle_unknown(gw, Deadline.after(5)))
    assert gw._logical["L0"].state == "unknown" and t.submits == 0
    with pytest.raises(ValueError, match="Reconcile unresolved"):
        require_known_outcomes(gw)


VEO = "fal-ai/veo3.1/image-to-video"


class Recorder(Paid):
    """Records every provider operation; settling may only read status/result."""
    def __init__(self, status_delay=0.0):
        super().__init__()
        self.ops, self.status_delay = [], status_delay

    async def submit(self, endpoint, arguments):
        self.ops.append(("submit", endpoint))
        return await super().submit(endpoint, arguments)

    async def status(self, endpoint, rid):
        self.ops.append(("status", endpoint))
        await asyncio.sleep(self.status_delay)
        return "completed"

    async def result(self, endpoint, rid):
        self.ops.append(("result", endpoint))
        return await super().result(endpoint, rid)

    async def cancel(self, endpoint, rid):
        self.ops.append(("cancel", endpoint))
        return True


def mixed_journal(tmp_path):
    rows = [ProviderAttempt(logical_id="OCR", operation="eval.ocr", endpoint=analyzers.OCR_ENDPOINT, state="unknown",
                            provider_request_id="rid-ocr", cancel_requested=True, cancel_confirmed=False),
            ProviderAttempt(logical_id="VEO", operation="creative.motion:b2", endpoint=VEO, state="submitted",
                            provider_request_id="rid-veo", cost_estimate_usd=.8)]
    path = tmp_path / "j.jsonl"
    path.write_text("".join(a.model_dump_json() + "\n" for a in rows), encoding="utf-8")
    return path


def test_settling_never_submits_never_cancels_and_never_touches_an_active_veo_job(tmp_path):
    t = Recorder()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=mixed_journal(tmp_path))
    veo_before = gw._logical["VEO"]
    asyncio.run(settle_unknown(gw, Deadline.after(30)))
    assert t.ops == [("status", analyzers.OCR_ENDPOINT), ("result", analyzers.OCR_ENDPOINT)]
    assert gw._logical["OCR"].state == "succeeded" and gw._logical["VEO"] is veo_before
    asyncio.run(settle_unknown(gw, Deadline.after(30)))           # already settled: nothing more is asked
    assert len(t.ops) == 2


def test_settling_makes_no_provider_call_once_the_deadline_is_spent(tmp_path):
    t = Recorder()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=mixed_journal(tmp_path))
    asyncio.run(settle_unknown(gw, Deadline.after(0)))
    assert t.ops == [] and gw._logical["OCR"].state == "unknown"
    with pytest.raises(ValueError, match="Reconcile unresolved"):
        require_known_outcomes(gw)


def test_a_slow_provider_cannot_hold_settling_past_the_deadline(tmp_path):
    import time
    t = Recorder(status_delay=30)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=mixed_journal(tmp_path))
    start = time.monotonic()
    asyncio.run(settle_unknown(gw, Deadline.after(1.0)))
    assert time.monotonic() - start < 3.0
    assert gw._logical["OCR"].state == "unknown" and ("submit", analyzers.OCR_ENDPOINT) not in t.ops


def vlm_journal(tmp_path):
    """LV live run4 (run_5386dcc290e7): eval.vlm timed out at 60 s, its cancel was not confirmed."""
    row = ProviderAttempt(logical_id="VLM", operation="eval.vlm", endpoint="openrouter/router/vision",
                          endpoint_class="vlm", state="unknown", provider_request_id="rid-vlm", cost_estimate_usd=.017,
                          cost_at_risk_usd=.017, cancel_requested=True, cancel_confirmed=False,
                          error="timed out; remote cancel requested, NOT confirmed: request may still run")
    path = tmp_path / "j.jsonl"
    path.write_text(row.model_dump_json() + "\n", encoding="utf-8")
    return path


class RefusedResult(Recorder):
    """fal reports the job COMPLETED but its result endpoint answers HTTP 499 (the cancel took effect)."""
    def __init__(self, error):
        super().__init__()
        self.error = error

    async def result(self, endpoint, rid):
        self.ops.append(("result", endpoint))
        raise self.error


def test_provider_refused_result_settles_as_failed_without_resubmitting_or_cancelling(tmp_path):
    from core.providers import ProviderJobFailed
    t = RefusedResult(ProviderJobFailed("HTTP 499: request cancelled"))
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=vlm_journal(tmp_path))
    asyncio.run(settle_unknown(gw, Deadline.after(30)))
    att = gw._logical["VLM"]
    assert t.ops == [("status", "openrouter/router/vision"), ("result", "openrouter/router/vision")]
    assert att.state == "failed" and att.cost_at_risk_usd == .017 and "HTTP 499" in att.error
    require_known_outcomes(gw)                              # the run may continue; the spend stays counted
    reopened = ProviderGateway(Recorder(), spending=SpendingPolicy(**AUTH, uploads_authorized=True),
                               journal=tmp_path / "j.jsonl")
    assert reopened._logical["VLM"].state == "failed"       # the settlement is durable in the journal


def test_ambiguous_result_failure_still_keeps_the_outcome_unknown(tmp_path):
    from core.providers import ProviderOutcomeUnknown
    t = RefusedResult(ProviderOutcomeUnknown("HTTP 503: upstream"))
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=vlm_journal(tmp_path))
    asyncio.run(settle_unknown(gw, Deadline.after(30)))
    assert gw._logical["VLM"].state == "unknown" and ("submit", "openrouter/router/vision") not in t.ops
    with pytest.raises(ValueError, match="Reconcile unresolved"):
        require_known_outcomes(gw)


class StillRunning(Recorder):
    """LV live run4 a_s2: the timed-out VLM request is still running on fal when settling asks, and finishes soon."""
    def __init__(self, finish_after):
        super().__init__()
        self.finish_after = finish_after

    async def status(self, endpoint, rid):
        self.ops.append(("status", endpoint))
        return "running"

    async def result(self, endpoint, rid):
        self.ops.append(("result", endpoint))
        await asyncio.sleep(self.finish_after)            # fal's result call waits for completion
        return {"output": '{"answers": []}'}


def test_unknown_request_still_running_is_awaited_and_settled_not_refused(tmp_path):
    t = StillRunning(finish_after=0.2)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=vlm_journal(tmp_path))
    asyncio.run(settle_unknown(gw, Deadline.after(30)))
    assert gw._logical["VLM"].state == "succeeded"
    assert ("submit", "openrouter/router/vision") not in t.ops and ("cancel", "openrouter/router/vision") not in t.ops
    require_known_outcomes(gw)


def test_waiting_for_a_running_request_never_passes_the_deadline(tmp_path):
    import time
    t = StillRunning(finish_after=30)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=vlm_journal(tmp_path))
    start = time.monotonic()
    asyncio.run(settle_unknown(gw, Deadline.after(1.0)))
    assert time.monotonic() - start < 3.0 and gw._logical["VLM"].state == "unknown"
    with pytest.raises(ValueError, match="Reconcile unresolved"):
        require_known_outcomes(gw)


def test_in_flight_submitted_request_is_still_never_awaited_by_settling(tmp_path):
    t = StillRunning(finish_after=30)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=mixed_journal(tmp_path))
    veo = gw._logical["VEO"]
    asyncio.run(settle_unknown(gw, Deadline.after(5)))
    assert gw._logical["VEO"] is veo and ("status", VEO) not in t.ops
