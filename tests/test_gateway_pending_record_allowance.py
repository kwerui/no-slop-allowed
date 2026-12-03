"""CORE-025 with Agent B's durable pending record (4be712c): when writing the pending record consumes the
whole allowance, the request is provably never sent. It must be recorded as a definite skipped_no_time, not
an unreconcilable `unknown` with no request id that would block every later paid request of the run.
Local fake transport (no network); it marks itself paid only so the Gateway journals paid work."""
import asyncio
import time

from core.providers import ProviderGateway, SpendingPolicy
from tests.test_w1_contracts import AUTH, Paid


def go(coro):
    return asyncio.run(coro)


def test_allowance_consumed_by_the_pending_record_is_not_an_unknown_submission(tmp_path, monkeypatch):
    journal = tmp_path / "journal.jsonl"
    t = Paid()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH), journal=journal)
    real = gw._journal

    def slow_durable_write(att):                       # a slow disk: the fsync outlives the allowance
        real(att)
        if att.error == "submission in progress":
            time.sleep(0.1)
    monkeypatch.setattr(gw, "_journal", slow_durable_write)
    r = go(gw.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=0.05, cost_estimate_usd=0.5, logical_id="L1"))
    assert t.submits == 0
    assert r.status == "skipped_no_time" and gw.spent_usd() == 0
    # after a restart the request is not mistaken for unresolved paid work: it is simply sent
    t2 = Paid()
    gw2 = ProviderGateway(t2, spending=SpendingPolicy(**AUTH), journal=journal)
    assert gw2.open_requests == {} and gw2.spent_usd() == 0
    r2 = go(gw2.call("fal-ai/x", {"p": 1}, operation="op", timeout_s=1, cost_estimate_usd=0.5, logical_id="L1"))
    assert r2.ok and t2.submits == 1
