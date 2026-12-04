"""BUG-09: concurrent requests for one logical ID (or one upload digest) submit once; followers get the
recorded outcome. Local fake transports only, no network."""
import asyncio

from core.providers import ProviderGateway, SpendingPolicy
from tests.test_w1_contracts import AUTH, Paid


class SlowPaid(Paid):
    ups = 0
    async def submit(self, endpoint, arguments):
        await asyncio.sleep(0.05); return await super().submit(endpoint, arguments)
    async def upload(self, path):
        self.ups += 1; await asyncio.sleep(0.05); return 'https://cdn/x'


def test_concurrent_calls_with_one_logical_id_submit_once(tmp_path):
    t = SlowPaid()
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH), journal=tmp_path / 'j.jsonl')
    async def burst():
        return await asyncio.gather(*[gw.call('fal-ai/x', {'p': 1}, operation='op', timeout_s=2,
                                              cost_estimate_usd=0.5, logical_id='L1') for _ in range(4)])
    results = asyncio.run(burst())
    assert t.submits == 1 and all(r.ok for r in results)
    assert {r.output['ok'] for r in results} == {'rid1'} and gw.admitted_requests == 1


def test_concurrent_uploads_of_the_same_bytes_upload_once(tmp_path):
    t = SlowPaid(); f = tmp_path / 'ref.png'; f.write_bytes(b'same bytes')
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=tmp_path / 'j.jsonl')
    async def burst():
        return await asyncio.gather(*[gw.upload(f, operation='up', timeout_s=2) for _ in range(4)])
    results = asyncio.run(burst())
    assert t.ups == 1 and all(r.ok for r in results) and {r.output['url'] for r in results} == {'https://cdn/x'}


# ── BUG-44: a lost paid journal record stops new paid submissions ──
def test_journal_failure_after_submission_blocks_new_paid_work(tmp_path, monkeypatch):
    import asyncio
    from core.providers import ProviderGateway, SpendingPolicy
    from tests.test_w1_contracts import AUTH, Paid
    gw = ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH), journal=tmp_path / "j.jsonl")
    real = gw._journal
    def flaky(att):
        if att.state == "submitted":
            raise OSError("disk full")
        real(att)
    monkeypatch.setattr(gw, "_journal", flaky)
    asyncio.run(gw.call("fal-ai/x", {"a": 1}, operation="op", cost_estimate_usd=.1, logical_id="L1"))
    assert gw.journal_failure and any(a.provider_request_id == "rid1" for a in gw.attempts)   # kept in memory
    assert (tmp_path / "j.jsonl.emergency").read_text().count("rid1")
    r = asyncio.run(gw.call("fal-ai/x", {"a": 2}, operation="op", cost_estimate_usd=.1, logical_id="L2"))
    assert r.status == "skipped_unauthorized" and "PERSISTENCE" in r.error and gw.transport.submits == 1


def test_healthy_journal_keeps_admitting(tmp_path):
    import asyncio
    from core.providers import ProviderGateway, SpendingPolicy
    from tests.test_w1_contracts import AUTH, Paid
    gw = ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH), journal=tmp_path / "j.jsonl")
    for lid in ("L1", "L2"):
        assert asyncio.run(gw.call("fal-ai/x", {"l": lid}, operation="op", cost_estimate_usd=.1, logical_id=lid)).ok
    assert not getattr(gw, "journal_failure", None)


# ── BUG-46: an ambiguous submit failure is unknown, never resubmitted ──
class _Client:
    def __init__(self, exc):
        self.exc, self.remote_submissions = exc, 0
    async def submit_async(self, endpoint, arguments):
        self.remote_submissions += 1
        raise self.exc


def _fal(tmp_path, exc):
    import asyncio
    from core.providers import FalTransport, ProviderGateway, RetryPolicy, SpendingPolicy
    from tests.test_w1_contracts import AUTH
    c = _Client(exc)
    gw = ProviderGateway(FalTransport(client=c), spending=SpendingPolicy(**AUTH), journal=tmp_path / "j.jsonl")
    out = [asyncio.run(gw.call("fal-ai/x", {"a": 1}, operation="op", cost_estimate_usd=.1, logical_id="L",
                                retry=RetryPolicy(max_attempts=1))) for _ in range(2)]
    return c, out


def test_ambiguous_submit_failure_is_unknown_and_not_resubmitted(tmp_path):
    c, (first, second) = _fal(tmp_path, RuntimeError("Unexpected response decoding failure"))
    assert first.status == "unknown" and c.remote_submissions == 1 and not second.ok


def test_demonstrably_rejected_submit_stays_a_definite_failure(tmp_path):
    class Rejected(Exception):
        status_code = 422
    c, (first, _) = _fal(tmp_path, Rejected("invalid arguments"))
    assert first.status == "failed"
