"""Paid-classified local transports. No network or financial authorization."""
import asyncio
import json

import pytest

from core.deadline import Deadline
from core.execution import RunContext, bind
from core.providers import ProviderGateway, ProviderOutcomeUnknown, SpendingPolicy
from creative.evaluation_adapter import admitted_analyzers, require_known_outcomes


def policy():
    return SpendingPolicy(paid_authorized=True, uploads_authorized=True, max_total_usd=1,max_requests=10)


def test_raw_planner_output_survives_restart_before_application_parsing(tmp_path):
    class Transport:
        paid=True

        async def submit(self, endpoint, arguments):
            return 'prior-request'

        async def result(self, endpoint, request_id):
            return {'output':'{"concepts":[truncated', 'partial': True, 'reasoning': 'kept locally'}

    class NoNetwork:
        paid=True
        async def submit(self, *args):
            raise AssertionError('must not resubmit')
        async def result(self, *args):
            raise AssertionError('must not poll')

    async def run():
        path=tmp_path/'paid.jsonl'
        kwargs={'logical_id':'same','operation':'plan.concepts','cost_estimate_usd':.1}
        first=ProviderGateway(Transport(),journal=path,spending=policy())
        result=await first.call('openrouter/router',{'prompt':'same'},**kwargs)
        capture=next((tmp_path/'paid.jsonl.responses').glob('*.json'))
        assert json.loads(capture.read_text())['output']==result.output
        lines=path.read_text().splitlines()
        path.write_text('\n'.join(lines[:-1])+'\n')  # interrupted between response and terminal journal write
        restarted=ProviderGateway(NoNetwork(),journal=path,spending=policy())
        require_known_outcomes(restarted)
        replay=await restarted.call('openrouter/router',{'prompt':'same'},**kwargs)
        assert replay.output==result.output and restarted.admitted_requests==1
    asyncio.run(run())


def test_provider_http_rejection_body_is_retained(tmp_path):
    import httpx
    from core.providers import ProviderJobFailed

    class Transport:
        paid=True
        async def submit(self, endpoint, arguments):
            return 'prior-request'
        async def result(self, endpoint, request_id):
            response=httpx.Response(422,text='{"detail":[{"msg":"unsupported model parameter"}]}')
            class WireError(Exception):
                pass
            wire=WireError()
            wire.response=response
            raise ProviderJobFailed('HTTP 422') from wire

    gateway=ProviderGateway(Transport(),journal=tmp_path/'paid.jsonl',spending=policy())
    result=asyncio.run(gateway.call('openrouter/router',{},operation='plan.concepts',cost_estimate_usd=.1))
    assert result.status=='failed'
    record=json.loads(next((tmp_path/'paid.jsonl.responses').glob('*.json')).read_text())
    assert record['http_status']==422 and 'unsupported model parameter' in record['body']


def test_submit_is_durable_before_provider_returns_id_and_restart_will_not_resubmit(tmp_path):
    journal=tmp_path/'provider.jsonl'
    requests=[]

    class Transport:
        paid=True

        async def submit(self, endpoint, arguments):
            requests.append(endpoint)
            restored=ProviderGateway(self,spending=policy(),journal=journal)
            assert restored.attempts[0].state=='unknown'
            assert restored.attempts[0].cost_at_risk_usd==.1
            # The in-flight snapshot is what a hard process exit would leave.
            (tmp_path/'crash.jsonl').write_bytes(journal.read_bytes())
            raise ProviderOutcomeUnknown('OFFLINE fixture has no provider ID')

    transport=Transport()
    async def run():
        kwargs=dict(operation='test.production',logical_id='stable-request',cost_estimate_usd=.1)
        first=ProviderGateway(transport,spending=policy(),journal=journal)
        assert (await first.call('mock/submit',{},**kwargs)).status=='unknown'
        restarted=ProviderGateway(transport,spending=policy(),journal=tmp_path/'crash.jsonl')
        with pytest.raises(ValueError,match='Reconcile'):
            require_known_outcomes(restarted)
        assert (await restarted.call('mock/submit',{},**kwargs)).status=='unknown'
        assert restarted.admitted_requests==1
    asyncio.run(run())
    assert requests==['mock/submit']


def test_admitted_analyzers_charge_vlm_and_ocr_on_the_bound_gateway(tmp_path):
    from core.analyzers import OCR_ENDPOINT,VLM_ENDPOINT
    from core.evaluation import Question

    class Transport:
        paid=True

        async def upload(self, path):
            return 'https://example.invalid/fixture.png'

        async def submit(self, endpoint, arguments):
            return endpoint

        async def result(self, endpoint, request_id):
            return ({'results':'Fixture'} if endpoint==OCR_ENDPOINT else
                    {'output':'{"0":{"state":"PASS","evidence":"offline fixture"}}'})

    path=tmp_path/'fixture.png';path.write_bytes(b'LOCAL_FAKE_IMAGE')
    gateway=ProviderGateway(Transport(),spending=policy(),journal=tmp_path/'journal.jsonl')
    async def run():
        deadline=Deadline.after(10)
        with bind(RunContext('offline',deadline,gateway,loop=asyncio.get_running_loop())):
            analyzers=admitted_analyzers(gateway,{'evaluation_prices':{VLM_ENDPOINT:.07,OCR_ENDPOINT:.02}})
            await asyncio.to_thread(analyzers.inspect_image,path,[Question('q','identity','Does the item match?')],deadline=deadline)
            await asyncio.to_thread(analyzers.ocr,path,deadline=deadline)
    asyncio.run(run())
    assert [(a.endpoint,a.cost_estimate_usd) for a in gateway.attempts if a.endpoint_class!='upload']==[
        (VLM_ENDPOINT,.07),(OCR_ENDPOINT,.02)]
    assert gateway.spent_usd()==pytest.approx(.09)


def test_upload_records_uncertainty_before_transfer_and_keeps_network_failure_unknown(tmp_path):
    journal=tmp_path/'upload.jsonl'
    path=tmp_path/'fixture';path.write_bytes(b'LOCAL_FAKE_REFERENCE')

    class Transport:
        paid=True

        async def upload(self, path):
            snapshot=ProviderGateway(self,spending=policy(),journal=journal)
            assert [(a.endpoint_class,a.state) for a in snapshot.attempts]==[('upload','unknown')]
            raise ConnectionError('OFFLINE lost upload response')

    gateway=ProviderGateway(Transport(),spending=policy(),journal=journal)
    result=asyncio.run(gateway.upload(path,operation='test.upload'))
    assert result.status=='unknown'
    restored=ProviderGateway(gateway.transport,spending=policy(),journal=journal)
    assert restored.admitted_requests==1
    with pytest.raises(ValueError,match='Reconcile'):
        require_known_outcomes(restored)
