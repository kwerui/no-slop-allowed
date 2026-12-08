"""fal transport: system-store TLS with verification on, one submission attempt, and the narrow
operator-authorised replacement of a request that provably never reached the provider."""
import asyncio
import json
import ssl

import httpx
import pytest

from core import providers
from core.providers import FalTransport, ProviderGateway, TransientProviderError, fal_queue_client, system_tls_context


def test_system_tls_context_keeps_verification_and_loads_the_platform_store():
    ctx = system_tls_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.get_ca_certs(), 'the platform trust store must provide roots'


def _client(monkeypatch):
    monkeypatch.setenv('FAL_KEY', 'test-id:test-secret')
    return fal_queue_client()


def test_submission_is_one_request_without_backup_replay(monkeypatch):
    from fal_client import client as fc
    tls = system_tls_context()
    monkeypatch.setenv('FAL_KEY', 'test-id:test-secret')
    queue = fal_queue_client(tls)
    sdk = queue.sdk_client

    async def inspect():
        submit_client = await sdk._submit_client
        poll_client = await sdk._client
        return submit_client, poll_client
    submit_client, poll_client = asyncio.run(inspect())
    transport = submit_client._transport
    assert type(transport) is httpx.AsyncHTTPTransport            # no backup-domain replay on submit
    assert transport._pool._retries == 0 and transport._pool._ssl_context is tls
    assert isinstance(poll_client._transport, fc.AsyncBackupDomainTransport)
    assert poll_client._transport._client._transport._pool._ssl_context is tls

    calls = []

    async def refuse(client, method, url, **kw):
        calls.append((method, url))
        raise httpx.ConnectError('[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed')
    monkeypatch.setattr(fc, '_async_request', refuse)
    with pytest.raises(TransientProviderError, match='ConnectError'):
        asyncio.run(FalTransport(client=queue).submit('openrouter/router', {'prompt': 'x'}))
    assert len(calls) == 1 and calls[0][0] == 'POST'


def test_default_transport_uses_the_system_store_client(monkeypatch):
    monkeypatch.setenv('FAL_KEY', 'test-id:test-secret')
    client = FalTransport().client
    assert hasattr(client, 'sdk_client') and callable(client.submit_async)


def _gateway(tmp_path, lines):
    journal = tmp_path / 'journal.jsonl'
    journal.write_text(''.join(json.dumps(row) + '\n' for row in lines), encoding='utf-8')

    class Offline:
        supports_cancel, paid = True, True
        def __init__(self):
            self.submitted = []
        async def submit(self, endpoint, arguments):
            self.submitted.append(arguments)
            return 'req-new'
        async def result(self, endpoint, request_id):
            return providers.TransportResult(output={'output': '{}'}, cost_usd=.5)
        async def status(self, endpoint, request_id):
            return 'completed'
        async def cancel(self, endpoint, request_id):
            return providers.CancelOutcome.REQUESTED
    from core.config import ExecutionConfig
    spending = ExecutionConfig(paid_authorized=True, uploads_authorized=True, max_spend_usd=35, max_requests=100,
                               max_call_usd=1.6, planning_model='m').spending()
    transport = Offline()
    gateway = ProviderGateway(transport, spending=spending, journal=journal, defer_journal=True)
    gateway.load_journal_if_present()
    return gateway, transport


def _attempt(**kw):
    base = {'schema_version': '0.1', 'attempt_id': 'att_a', 'logical_id': None, 'attempt': 1, 'run_id': 'run_x',
            'operation': 'plan.master', 'endpoint': 'openrouter/router', 'endpoint_class': 'llm',
            'requested_model': 'm', 'actual_model': None, 'provider_request_id': None, 'state': 'failed',
            'retryable': True, 'error': 'ConnectError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed',
            'output_refs': [], 'cost_estimate_usd': .7, 'cost_confirmed_usd': None, 'cost_at_risk_usd': None,
            'cancel_requested': False, 'cancel_confirmed': None, 'queued_ms': 0, 'duration_ms': 1,
            'started_at': '2026-12-06T23:29:01Z', 'ended_at': '2026-12-06T23:29:01Z'}
    return {**base, **kw}


ARGS = {'prompt': 'master', 'model': 'm'}


def _call(gateway, arguments):
    from core.execution import RunContext, bind
    from core.deadline import Deadline

    async def go():
        deadline = Deadline.after(600)
        with bind(RunContext('run_x', deadline, gateway, loop=asyncio.get_running_loop())):
            return await gateway.call('openrouter/router', arguments, operation='plan.master', endpoint_class='llm',
                                      cost_estimate_usd=.7, deadline=deadline)
    return asyncio.run(go())


def test_confirmed_pre_submission_failure_gets_exactly_one_replacement_of_the_same_request(tmp_path):
    lid = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', ARGS)
    gateway, transport = _gateway(tmp_path, [_attempt(state='unknown', error='submission in progress',
                                                      cost_at_risk_usd=.7, logical_id=lid),
                                             _attempt(logical_id=lid)])
    assert _call(gateway, ARGS).status == 'skipped_budget' and not transport.submitted   # no silent retry
    grant = gateway.authorize_pre_submission_replacement('run_x', 'plan.master')
    assert grant['logical_id'] == lid and grant['failed_attempts'] == 1
    assert grant['evidence'][0]['request_id'] is None
    assert _call(gateway, ARGS).ok and transport.submitted == [ARGS]
    assert _call(gateway, ARGS).ok and len(transport.submitted) == 1                  # idempotent afterwards
    with pytest.raises(ValueError, match='not a confirmed pre-submission failure'):
        gateway.authorize_pre_submission_replacement('run_x', 'plan.master')


def test_a_changed_request_does_not_use_the_grant(tmp_path):
    lid = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', ARGS)
    gateway, _ = _gateway(tmp_path, [_attempt(logical_id=lid)])
    gateway.authorize_pre_submission_replacement('run_x', 'plan.master')
    changed = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', {**ARGS, 'prompt': 'edited'})
    assert changed != lid and gateway.retry_grants == {lid: 1}


@pytest.mark.parametrize('change', [
    {'provider_request_id': 'req-1'},                                   # reached the provider
    {'state': 'unknown'},                                               # outcome not known
    {'error': 'ReadTimeout: request sent, no answer'},                   # sent before failing
    {'cost_at_risk_usd': .7},
    {'cost_confirmed_usd': .7},
])
def test_replacement_is_refused_unless_the_failure_is_provably_pre_submission(tmp_path, change):
    lid = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', ARGS)
    gateway, _ = _gateway(tmp_path, [_attempt(logical_id=lid, **change)])
    with pytest.raises(ValueError, match='not a confirmed pre-submission failure'):
        gateway.authorize_pre_submission_replacement('run_x', 'plan.master')
    assert not gateway.retry_grants


def test_replacement_is_refused_without_history(tmp_path):
    gateway, _ = _gateway(tmp_path, [])
    with pytest.raises(ValueError, match='no single journaled logical request'):
        gateway.authorize_pre_submission_replacement('run_x', 'plan.master')


def _record(tmp_path, attempt, **kw):
    folder = tmp_path / 'journal.jsonl.responses'
    folder.mkdir(exist_ok=True)
    record = {'version': 1, 'attempt_id': attempt['attempt_id'], 'logical_id': attempt['logical_id'],
              'run_id': attempt['run_id'], 'request_id': None, 'endpoint': attempt['endpoint'],
              'operation': attempt['operation'], 'upload_sha256': None, 'transport_error': 'FalClientHTTPError',
              'http_status': 401, 'body': '{"detail":"invalid key credentials"}', **kw}
    (folder / (attempt['attempt_id'] + '.json')).write_text(json.dumps(record), encoding='utf-8')


def _tls_then_401(lid):
    tls = _attempt(logical_id=lid)
    rejected = _attempt(attempt_id='att_b', attempt=2, logical_id=lid, retryable=False,
                        error='FalClientHTTPError: invalid key [REDACTED]')
    return tls, rejected


def test_tls_failure_and_401_rejection_get_exactly_one_replacement(tmp_path):
    """The live journal shape: a TLS failure, then a 401 with the old key; both never created a job."""
    lid = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', ARGS)
    tls, rejected = _tls_then_401(lid)
    _record(tmp_path, rejected)
    gateway, transport = _gateway(tmp_path, [tls, rejected])
    assert _call(gateway, ARGS).status == 'skipped_budget' and not transport.submitted
    grant = gateway.authorize_pre_submission_replacement('run_x', 'plan.master')
    assert grant['failed_attempts'] == 2
    assert [e['classification'] for e in grant['evidence']] == ['not_sent', 'rejected_at_authentication']
    assert _call(gateway, ARGS).ok and transport.submitted == [ARGS]                   # one replacement
    assert _call(gateway, ARGS).ok and len(transport.submitted) == 1


@pytest.mark.parametrize('change', [
    {'http_status': 500},                    # server error: the job may exist
    {'http_status': 429},
    {'request_id': 'req-1'},                 # record does not match the attempt
    {'transport_error': 'ProviderOutcomeUnknown'},
])
def test_401_evidence_must_be_an_authentication_rejection_without_a_request(tmp_path, change):
    lid = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', ARGS)
    tls, rejected = _tls_then_401(lid)
    _record(tmp_path, rejected, **change)
    gateway, transport = _gateway(tmp_path, [tls, rejected])
    with pytest.raises(ValueError, match='not a confirmed pre-submission failure'):
        gateway.authorize_pre_submission_replacement('run_x', 'plan.master')
    assert not gateway.retry_grants and not transport.submitted


def test_401_without_its_saved_response_record_is_refused(tmp_path):
    lid = providers.default_logical_id('run_x', 'plan.master', 'openrouter/router', ARGS)
    gateway, _ = _gateway(tmp_path, list(_tls_then_401(lid)))
    with pytest.raises(ValueError, match='not a confirmed pre-submission failure'):
        gateway.authorize_pre_submission_replacement('run_x', 'plan.master')
