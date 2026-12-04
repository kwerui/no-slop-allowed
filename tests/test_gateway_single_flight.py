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
