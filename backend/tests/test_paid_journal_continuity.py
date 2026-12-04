"""CR-022 (Agent A part): every attempt of one paid Backend job hands Core the SAME durable Gateway journal, so a
retried or resumed attempt sees the previous attempt's submissions and reconciles them instead of resubmitting.
No provider, no network: Core's `prepare` is intercepted before anything is created, and the journal behaviour is
exercised on the real ProviderGateway with an explicit paid=False fake transport."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from backend import adapters
from backend.service import Service
from backend.store import APIError, Store

PAID = {'allow_paid': True, 'generation_requires_paid': True, 'budget_usd': 5.0, 'approval_id': 'fixture-approval',
        'max_call_usd': 1.0, 'max_requests': 4, 'planning_model': 'fixture/planner'}


class Stop(Exception):
    pass


class WorkerKilled(BaseException):
    """Stands in for the worker process being killed (timeout, crash): nothing after submission runs."""


def journals(tmp_path, monkeypatch, attempts):
    store = Store(tmp_path / 'root')
    project = store.create_project({'text': 'journal continuity'})
    job_id = store.enqueue(project['id'], {'kind': 'generate', 'base_version': project['current_version'],
                                           'timeout_s': 300})
    captured = []

    def prepare(cfg, **kw):
        assert cfg.paid_authorized is True
        captured.append(kw.get('journal'))
        raise Stop
    import core.entry
    import core.modules
    monkeypatch.setattr(core.entry, 'prepare', prepare)
    monkeypatch.setattr(core.modules, 'load', lambda **kw: SimpleNamespace(sources={'creative.render': 'creative'}))
    for attempt in attempts:
        job = {**store.job(job_id), 'attempt': attempt, 'started': time.time()}
        context = SimpleNamespace(store=store, job=job, job_id=job_id, project_id=project['id'], settings=PAID,
                                  workdir=store.root / 'jobs' / job_id / f'attempt-{attempt}', references=lambda: [])
        context.workdir.mkdir(parents=True, exist_ok=True)
        with pytest.raises(Stop):
            adapters.core_generation(context=context)
    return captured, store.root / 'jobs' / job_id


def test_every_attempt_of_a_paid_job_uses_one_job_scoped_journal(tmp_path, monkeypatch):
    (first, second, third), job_dir = journals(tmp_path, monkeypatch, attempts=(1, 2, 3))
    assert first == second == third
    assert first.is_relative_to(job_dir) and not any(part.startswith('attempt-') for part in first.relative_to(job_dir).parts)


def test_retried_attempt_reconciles_instead_of_resubmitting(tmp_path):
    """The shared journal is what makes resumption safe: attempt 2's Gateway restores attempt 1's unknown
    submission and asks the provider for its outcome; it never sends the request again."""
    from core.providers import ProviderGateway, SpendingPolicy, TransportResult

    class Transport:
        paid, supports_cancel, label = False, True, 'fixture paid=False'

        def __init__(self, crash=False):
            self.crash, self.submits, self.reconciled = crash, [], []

        async def submit(self, endpoint, arguments):
            self.submits.append(endpoint)
            if self.crash:
                return 'req-1'
            return 'req-new'

        async def status(self, endpoint, request_id):
            self.reconciled.append(request_id)
            return 'completed'

        async def result(self, endpoint, request_id):
            if self.crash:
                raise WorkerKilled                                   # the process dies after submission
            return TransportResult({'images': [{'url': 'file:///fixture.png'}]}, actual_model='fixture')

        async def cancel(self, endpoint, request_id):
            return True

    journal = tmp_path / 'job' / 'core' / '.provider-journal.jsonl'
    policy = SpendingPolicy(paid_authorized=True, max_total_usd=5.0, max_call_usd=1.0, max_requests=4)

    async def run(transport):
        gateway = ProviderGateway(transport, spending=policy, journal=journal)
        try:
            return await gateway.call('fal-ai/flux-2/edit', {'prompt': 'fixture'}, operation='keyframe',
                                      cost_estimate_usd=0.1, timeout_s=5, logical_id='keyframe:s1')
        finally:
            pass
    first = Transport(crash=True)
    with pytest.raises(WorkerKilled):
        asyncio.run(run(first))
    assert first.submits == ['fal-ai/flux-2/edit'] and journal.is_file()
    second = Transport()
    asyncio.run(run(second))
    assert second.submits == [], 'a resumed attempt resubmitted a request whose outcome was unknown'
    assert second.reconciled == ['req-1']


def test_paid_retry_stays_operator_gated(tmp_path):
    service = Service(tmp_path / 'root', PAID)
    try:
        assert service.settings['generation_resume_safe'] is False        # automatic paid restart stays off
    finally:
        service.close()


def test_resume_setting_cannot_requeue_started_paid_core_job(tmp_path):
    service = Service(tmp_path / 'root', {**PAID, 'generation_resume_safe': True})
    try:
        store = service.store
        project = store.create_project({'text': 'Paid Core pilot'})
        job_id = store.enqueue(project['id'], {'kind': 'generate', 'base_version': project['current_version'],
                                               'timeout_s': 60})
        store.claim(job_id, spend=(PAID['approval_id'], 5, 1))
        store.stop(job_id, 'failed', 'reconciliation_required')
        before = store.spend_summary(PAID['approval_id'])
        with pytest.raises(APIError) as refused:
            service.retry(job_id)
        assert refused.value.code == 'reconciliation_required'
        assert store.job(job_id)['state'] == 'failed'
        assert store.spend_summary(PAID['approval_id']) == before
    finally:
        service.close()
