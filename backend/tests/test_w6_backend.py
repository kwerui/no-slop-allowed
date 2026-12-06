"""W6 Backend recovery: one Core entry (BE-001/002/003), outcome != completion (BE-029), protected launch
(BE-005), race-safe retry (BE-007), approval ledger (BE-008), worker env allowlist (BE-009), bounded kill
(BE-010), manifest validated in-transaction (BE-019), child job gets remaining time (BE-027). Offline only:
no provider is called by any test here."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from backend import adapters
from backend.service import DEFAULTS, Service
from backend.store import APIError, Store
from backend.worker import Context

ROOT = Path(__file__).resolve().parents[2]
PAID = {'allow_paid': True, 'budget_usd': 1.0, 'approval_id': 'approval-test', 'max_requests': 3}


def _store(tmp_path):
    return Store(tmp_path / 'state')


def _job(store, timeout=60, kind='generate', text='brief'):
    project = store.create_project({'text': text})
    return project, store.enqueue(project['id'], {'kind': kind, 'timeout_s': timeout})


# ── BE-001: the Backend config comes from server settings only, always production ─────────────────
def test_execution_config_ignores_server_environment_and_is_production(monkeypatch):
    monkeypatch.setenv('SLON_ALLOW_UNPRICED', '1')
    monkeypatch.setenv('SLON_RUN_PURPOSE', 'diagnostic')
    monkeypatch.setenv('SLON_PAID_AUTHORIZED', '1')
    cfg = adapters.execution_config(DEFAULTS, budget_s=100)
    assert (cfg.purpose, cfg.allow_unpriced, cfg.paid_authorized, cfg.offline_planner) == ('production', False, False, True)
    paid = adapters.execution_config({**DEFAULTS, **PAID, 'planning_model': 'm', 'job_budget_usd': 0.4}, budget_s=100)
    assert paid.paid_authorized and paid.max_spend_usd == 0.4 and paid.max_requests == 3 and paid.planning_model == 'm'
    assert paid.spending().purpose == 'production'


def test_paid_service_requires_a_request_bound(tmp_path):
    with pytest.raises(APIError) as e:
        Service(tmp_path / 's', {'allow_paid': True, 'budget_usd': 1.0, 'approval_id': 'a'})
    assert e.value.code == 'paid_not_authorized'
    Service(tmp_path / 's2', PAID)                      # bounded: accepted


# ── BE-003: Core gets what is left of the job deadline, never a padded minimum ─────────────────────
def test_core_budget_is_remaining_job_time_minus_reserve():
    now = 1000.0
    assert adapters.remaining_budget({'timeout_s': 60, 'started': now}, now=now) == 60 - adapters.FINALIZE_RESERVE_S
    with pytest.raises(APIError) as e:
        adapters.remaining_budget({'timeout_s': 60, 'started': now - 45}, now=now)
    assert e.value.code == 'insufficient_time'
    with pytest.raises(APIError):
        adapters.remaining_budget({'timeout_s': 15, 'started': now}, now=now)   # old code: max(10, 15-5)=10


def _fixture_modules():
    from core.modules import Modules
    from core.schemas import Candidate, SemanticReport, VisualCheck, VisualReport

    def renderer(*, plan, brief, **kw):
        return Candidate(brief_id=brief.brief_id, plan_id=plan.plan_id,
                         asset_uri=str(ROOT / 'outputs/semantic-demo/original.mp4'), producer='fixture.creative')

    def visual(*, candidate, **kw):
        return VisualReport(candidate_id=candidate.candidate_id, producer='fixture.visual',
                            checks=[VisualCheck(name='fixture', score=1)])

    def semantic(*, candidate, brief, **kw):
        return SemanticReport(candidate_id=candidate.candidate_id, reference_id=brief.brief_id,
                              brief_coverage=1, engagement=1, producer='fixture.semantic')
    return Modules(render=renderer, measure_visual=visual, apply_visual=None, measure_semantic=semantic,
                   sources={'creative.render': 'fixture.creative', 'vision.measure': 'fixture.visual',
                            'semantic.measure': 'fixture.semantic'})


def _context(tmp_path, settings, timeout=60):
    store = _store(tmp_path)
    _, job_id = _job(store, timeout)
    lease = store.claim(job_id)
    return store, Context(store.root, job_id, lease, {**DEFAULTS, **settings})


# ── BE-002: paid generation without an authorized planning model is refused, not templated ─────────
def test_paid_generation_without_planning_model_is_refused_before_any_call(tmp_path):
    _, context = _context(tmp_path, PAID)
    rendered = []
    mods = _fixture_modules()
    mods.render = lambda **kw: rendered.append(kw)
    with patch('core.modules.load', return_value=mods):
        with pytest.raises(APIError) as e:
            adapters.core_generation(context=context)
    assert e.value.code == 'planner_unconfigured' and rendered == []


# ── BE-001 / BE-029: the shared entry runs Core; completion and acceptance are reported apart ───────
def test_core_generation_uses_shared_entry_and_forwards_outcome(tmp_path):
    from core.schemas import Plan, Shot
    store, context = _context(tmp_path, {})

    def planner(*, brief, **kw):
        return Plan(brief_id=brief.brief_id, concept='fixture', format='fixture', duration_s=1,
                    shots=[Shot(shot_id='s1', duration_s=1, description='fixture')])
    calls = []
    import core.entry as entry
    real_prepare = entry.prepare

    def spy(cfg, **kw):
        calls.append(cfg)
        return real_prepare(cfg, **kw)
    with patch('core.modules.load', return_value=_fixture_modules()), patch.object(entry, 'prepare', spy), \
            patch('agent.planner.plan', planner), \
            patch('core.pipeline.textcheck', None):
        out = adapters.core_generation(context=context)
    assert len(calls) == 1 and calls[0].purpose == 'production' and not calls[0].paid_authorized
    core = out['core']
    assert {'state', 'success', 'accepted', 'verdict', 'evaluation_verdict', 'estimated_cost_usd'} <= set(core)
    assert core['accepted'] == (core['state'] == 'ACCEPTED' and core['success'])
    assert out['provenance']['core_state'] == core['state'] and 0 < out['provenance']['execution']['budget_s'] <= 50


# ── BE-008: approval-scoped ledger; unknown spend stays charged ────────────────────────────────────
def test_approval_ledger_reserves_settles_and_exhausts(tmp_path):
    store = _store(tmp_path)
    jobs = [_job(store, text=f'b{i}')[1] for i in range(4)]
    spend = ('appr', 1.0, 0.6)
    l1 = store.claim(jobs[0], spend=spend)
    store.claim(jobs[1], spend=spend)
    assert store.reservation(jobs[0])['reserved'] == pytest.approx(0.6)
    assert store.reservation(jobs[1])['reserved'] == pytest.approx(0.4)          # what is left, not the cap
    with pytest.raises(APIError) as e:
        store.claim(jobs[2], spend=spend)
    assert e.value.code == 'budget_exhausted' and store.job(jobs[2])['state'] == 'queued'
    store.finish(jobs[0], l1, state='failed', error={'code': 'x'}, spend_usd=0.1)   # known actual spend
    store.stop(jobs[1], 'failed', 'worker_exited')                                  # unknown: stays charged
    summary = store.spend_summary('appr')
    assert summary['charged_usd'] == pytest.approx(0.5) and summary['unsettled_jobs'] == [jobs[1]]
    l3 = store.claim(jobs[2], spend=spend)
    assert store.reservation(jobs[2])['reserved'] == pytest.approx(0.5)
    with pytest.raises(APIError):
        store.claim(jobs[3], spend=spend)
    with pytest.raises(APIError) as e:
        store.finish(jobs[2], l3, state='failed', spend_usd=float('nan'))
    assert e.value.code == 'invalid_spend'


def test_supervisor_blocks_a_paid_job_when_the_approval_is_spent(tmp_path):
    service = Service(tmp_path / 's', {**PAID, 'max_job_usd': 1.0})
    a = service.store.create_project({'text': 'a'})
    b = service.store.create_project({'text': 'b'})
    first = service.store.enqueue(a['id'], {'kind': 'generate', 'timeout_s': 60})
    second = service.store.enqueue(b['id'], {'kind': 'generate', 'timeout_s': 60})
    with patch('backend.service.subprocess.Popen', side_effect=OSError('no spawn in this test')):
        service._launch(first)                          # reserves the whole approval, then fails to start
        service._launch(second)
    assert service.store.job(first)['error']['code'] == 'worker_start_failed'
    assert service.store.job(second)['state'] == 'blocked'
    assert service.store.job(second)['error']['code'] == 'budget_exhausted'


# ── BE-005: every post-claim launch step is protected ───────────────────────────────────────────────
def test_launch_failure_after_claim_never_leaves_a_running_job(tmp_path):
    service = Service(tmp_path / 's', {'generation_requires_paid': False})
    _, job_id = _job(service.store, kind='generate')
    with patch('backend.service.encode', side_effect=ValueError('settings not serialisable')):
        service._launch(job_id)
    job = service.store.job(job_id)
    assert job['state'] == 'failed' and job['error']['code'] == 'worker_start_failed'
    with service.store.db() as db:
        assert db.execute('SELECT lease FROM jobs WHERE id=?', (job_id,)).fetchone()[0] is None


# ── BE-007: a retry that lost a race re-queues nothing ──────────────────────────────────────────────
def test_retry_is_conditional_on_the_state_it_read(tmp_path):
    service = Service(tmp_path / 's', {'generation_requires_paid': False, 'generation_resume_safe': True})
    _, job_id = _job(service.store)
    service.store.claim(job_id)
    service.store.stop(job_id, 'failed', 'worker_exited')
    stale = service.store.job(job_id)
    assert service.retry(job_id)['state'] == 'queued'
    service.store.claim(job_id)
    service.store.stop(job_id, 'failed', 'worker_exited')                      # attempt moved on
    with patch.object(service.store, 'job', side_effect=[stale, stale]):
        with pytest.raises(APIError) as e:
            service.retry(job_id)
    assert e.value.code == 'retry_conflict' and service.store.job(job_id)['state'] == 'failed'


# ── BE-009: workers get an allowlisted environment ──────────────────────────────────────────────────
def test_worker_environment_is_allowlisted(tmp_path):
    parent = {'PATH': 'p', 'FAL_KEY': 'k', 'SLON_ALLOW_UNPRICED': '1', 'AWS_SECRET_ACCESS_KEY': 's',
              'UNFLAT_BACKEND_TOKEN': 't'}
    unpaid = Service(tmp_path / 'a').worker_env(parent)
    assert unpaid == {'PATH': 'p', 'PYTHONDONTWRITEBYTECODE': '1'}
    paid = Service(tmp_path / 'b', PAID).worker_env(parent)
    assert paid == {'PATH': 'p', 'FAL_KEY': 'k', 'PYTHONDONTWRITEBYTECODE': '1'}


# ── BE-010: killing a worker is bounded even when taskkill hangs ────────────────────────────────────
@pytest.mark.skipif(os.name != 'nt', reason='taskkill path')
def test_kill_is_bounded_when_taskkill_hangs():
    class Proc:
        pid, killed, waits = 4242, False, 0

        def poll(self):
            return None

        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired('w', timeout)
            return 0

        def kill(self):
            self.killed = True
    proc = Proc()
    t0 = time.monotonic()
    with patch('backend.service.subprocess.run', side_effect=subprocess.TimeoutExpired('taskkill', 10)) as run:
        assert Service._kill(proc) is True
    assert run.call_args.kwargs['timeout'] > 0 and proc.killed and proc.waits == 2 and time.monotonic() - t0 < 5


# ── BE-019: a malformed manifest is rejected inside finish(); nothing is committed ──────────────────
def test_invalid_manifest_is_rejected_in_the_finish_transaction(tmp_path):
    store = _store(tmp_path)
    project, job_id = _job(store)
    lease = store.claim(job_id)
    base = store.version(project['id'], store.job(job_id)['base_version'])['manifest']
    for bad in ({'assets': 'x'}, {'assets': [{'uri': 'no-id'}]}, {'source_asset_id': 3}, {'x': float('inf')},
                {'schema': 'other'}):
        with pytest.raises(APIError) as e:
            store.finish(job_id, lease, manifest={**base, **bad}, result={'source_asset_id': 'a'})
        assert e.value.code == 'invalid_manifest'
    assert store.job(job_id)['state'] == 'running' and store.project(project['id'])['current_version'] is not None


# ── BE-027: the follow-up decomposition gets only the workflow's remaining time ─────────────────────
def test_child_decomposition_gets_remaining_time_or_is_skipped(tmp_path):
    store = _store(tmp_path)
    _, job_id = _job(store, timeout=60)
    lease = store.claim(job_id)
    manifest = store.version(store.job(job_id)['project_id'], store.job(job_id)['base_version'])['manifest']
    store.finish(job_id, lease, manifest=manifest, result={'source_asset_id': 'a'})
    child = store.job(store.job(job_id)['result']['decomposition_job_id'])
    assert 0 < child['timeout_s'] < 60

    _, late = _job(store, timeout=60, text='late')
    lease = store.claim(late)
    with store.db(write=True) as db:                                      # the workflow already used 58 s
        db.execute('UPDATE jobs SET started=? WHERE id=?', (time.time() - 58, late))
    manifest = store.version(store.job(late)['project_id'], store.job(late)['base_version'])['manifest']
    store.finish(late, lease, manifest=manifest, result={'source_asset_id': 'a'})
    result = store.job(late)['result']
    assert 'decomposition_job_id' not in result and result['decomposition_skipped']['code'] == 'insufficient_time'


# ── BE-006: one job's supervision failure never skips the others ────────────────────────────────────
def test_one_failing_launch_does_not_block_other_jobs(tmp_path):
    service = Service(tmp_path / 's', {'generation_requires_paid': False, 'max_workers': 2})
    _, bad = _job(service.store, text='bad')
    _, good = _job(service.store, text='good')
    real = service._launch
    launched = []

    def launch(job_id):
        if job_id == bad:
            raise RuntimeError('C:/secret/path FAL_KEY=abc')
        launched.append(job_id)
    with patch.object(service, '_launch', launch):
        service.supervise_once()
    assert launched == [good]
    assert service.store.job(bad)['state'] == 'failed' and service.store.job(bad)['error']['code'] == 'supervisor_error'
    err = service.supervision_errors[-1]
    assert err == {**err, 'job_id': bad, 'phase': 'launch', 'error_type': 'RuntimeError'}
    events = [e for e in service.store.events(bad) if e['stage'] == 'supervisor']
    assert events and 'secret' not in str(events) and 'FAL_KEY' not in str(events)
    assert real is not None


# ── BE-028: restart recovery separates never-started, local and possibly-paid jobs ──────────────────
def test_recovery_distinguishes_queued_local_and_ambiguous_paid(tmp_path):
    service = Service(tmp_path / 's')                          # generation_requires_paid defaults True
    store = service.store
    _, queued = _job(store, text='q')
    _, paid = _job(store, text='p')
    _, local = _job(store, kind='ingest', text='l')
    store.claim(paid)
    store.claim(local)
    assert sorted(store.recover(ambiguous=service._needs_paid)) == sorted([paid, local])
    assert store.job(queued)['state'] == 'queued'
    assert store.job(paid)['error']['code'] == 'reconciliation_required'
    assert store.job(local)['error']['code'] == 'service_restarted'
    with pytest.raises(APIError) as e:
        service.retry(paid)
    assert e.value.code == 'reconciliation_required'
    assert service.retry(local)['state'] == 'queued'


# ── BE-002: a configured live planner route is what Core calls ──────────────────────────────────────
def test_paid_generation_calls_the_configured_planner_route(tmp_path):
    from core.schemas import Plan, Shot
    _, refused = _context(tmp_path / 'no-uploads', {**PAID, 'planning_model': 'vendor/model-x'})
    with pytest.raises(APIError) as error:
        adapters.core_generation(context=refused)
    assert error.value.code == 'uploads_not_authorized'
    _, context = _context(tmp_path, {**PAID, 'uploads_authorized': True, 'max_call_usd': 4.0, 'budget_usd': 60.0, 'max_requests': 40,
                                     'planning_model': 'vendor/model-x', 'planning_endpoint': 'route/y'})
    seen = {}

    def planner(*, brief, **kw):
        seen.update(kw)
        return Plan(brief_id=brief.brief_id, concept='fixture', format='fixture', duration_s=1,
                    shots=[Shot(shot_id='s1', duration_s=1, description='fixture')])
    with patch('core.modules.load', return_value=_fixture_modules()), patch('agent.planner.plan', planner), \
            patch('core.pipeline.textcheck', None):
        # Paid production is single-pass: the configured live planner route is called; its one-shot fixture plan
        # (not a single-pass concept) is then refused before any provider request.
        with pytest.raises(Exception):
            adapters.core_generation(context=context)
    assert (seen['planning_model'], seen['planning_endpoint'], seen['offline']) == ('vendor/model-x', 'route/y', False)


def test_paid_backend_attempt_with_existing_journal_requires_reconciliation(tmp_path):
    _, context = _context(tmp_path, {**PAID, 'planning_model': 'vendor/model-x'})
    journal = adapters.paid_journal_path(context)
    journal.parent.mkdir(parents=True)
    prior = journal.with_name(journal.name + '.emergency')
    prior.write_text('retained provider evidence', encoding='utf-8')
    with patch('core.modules.load', return_value=_fixture_modules()), patch('agent.planner.plan') as planner:
        with pytest.raises(APIError) as error:
            adapters.core_generation(context=context)
    assert error.value.code == 'reconciliation_required'
    planner.assert_not_called()
    assert prior.read_text(encoding='utf-8') == 'retained provider evidence'


# ── BE-032 / BE-024: references are the admitted snapshot, re-verified at use ───────────────────────
def test_references_are_snapshotted_at_enqueue_and_verified(tmp_path):
    store = _store(tmp_path)
    project = store.create_project({'text': 'b'})
    src = tmp_path / 'r.bin'
    src.write_bytes(b'reference-1')
    first = store.register_file(project['id'], src, metadata={'role': 'reference'})
    job_id = store.enqueue(project['id'], {'kind': 'generate', 'timeout_s': 60})
    src.write_bytes(b'reference-2')
    store.register_file(project['id'], src, metadata={'role': 'reference'})      # added after admission
    lease = store.claim(job_id)
    context = Context(store.root, job_id, lease, DEFAULTS)
    assert [r['asset_id'] for r in context.references()] == [first['id']]
    store.asset_path(project['id'], first['id']).write_bytes(b'tampered')
    with pytest.raises(APIError) as e:
        context.references()
    assert e.value.code == 'asset_integrity'


# ── BE-034 / BE-035: decomposition binds to the base source and replaces its layer assets ───────────
def _decompose_setup(tmp_path):
    import shutil
    store = _store(tmp_path)
    project = store.create_project({'text': 'b'})
    video = tmp_path / 'v.mp4'
    shutil.copy(ROOT / 'outputs/semantic-demo/original.mp4', video)
    source = store.register_file(project['id'], video, metadata={'role': 'source'})
    other = tmp_path / 'o.mp4'
    other.write_bytes(video.read_bytes() + b'\0')
    other_asset = store.register_file(project['id'], other, metadata={'role': 'source'})
    base = store.project(project['id'])['current_version']
    manifest = {**store.version(project['id'], base)['manifest'], 'source_asset_id': source['id'],
                'assets': [{'asset_id': source['id'], 'backend_asset_id': source['id'], 'kind': 'video'}]}
    version = store.save(project['id'], base, manifest)
    return store, project, source, other_asset, version['id']


def _run_decompose(store, project, version_id, source_id, monkeypatch, n=1):
    from backend import worker
    info = adapters.media_info(store.asset_path(project['id'], source_id))

    def decompose(*, source_sha256, workdir, **kw):
        mask = Path(workdir) / f'mask-{n}.npy'
        mask.write_bytes(f'mask{n}'.encode())
        return {'manifest': {'source_sha256': source_sha256, 'frame_count': info['nb_frames'], 'fps': info['fps'],
                             'layers': [{'layer_id': f'L{n}'}], 'assets': [{'asset_id': f'm{n}', 'path': str(mask)}]}}
    monkeypatch.setattr(worker, 'invoke', lambda ref, **kw: decompose(**kw))
    job_id = store.enqueue(project['id'], {'kind': 'decompose', 'base_version': version_id,
                                           'source_asset_id': source_id, 'timeout_s': 60})
    lease = store.claim(job_id)
    context = Context(store.root, job_id, lease, {**DEFAULTS, 'decomposition_callable': 'x:y'})
    worker.decomposed(context)
    return store.job(job_id)


def test_decompose_source_must_be_the_base_version_source(tmp_path, monkeypatch):
    store, project, source, other, version_id = _decompose_setup(tmp_path)
    with pytest.raises(APIError) as e:
        _run_decompose(store, project, version_id, other['id'], monkeypatch)
    assert e.value.code == 'source_version_mismatch'


def test_redecomposition_replaces_active_layer_assets(tmp_path, monkeypatch):
    store, project, source, _, version_id = _decompose_setup(tmp_path)
    first = _run_decompose(store, project, version_id, source['id'], monkeypatch, n=1)
    v1 = first['result']['version_id']
    second = _run_decompose(store, project, v1, source['id'], monkeypatch, n=2)
    m1 = store.version(project['id'], v1)['manifest']
    m2 = store.version(project['id'], second['result']['version_id'])['manifest']
    assert [a['asset_id'] for a in m1['assets']] == [source['id'], 'm1']        # history immutable
    assert [a['asset_id'] for a in m2['assets']] == [source['id'], 'm2']        # only current layers active
    assert m2['semantic']['layer_asset_ids'] == ['m2'] and m2['semantic']['source_sha256'] == source['sha256']


# ── BE-038: a worker whose lease was replaced stops; it cannot commit ───────────────────────────────
def test_watchdog_stops_a_worker_whose_lease_was_replaced(tmp_path):
    import threading
    from backend import worker
    store = _store(tmp_path)
    _, job_id = _job(store)
    lease = store.claim(job_id)
    context = Context(store.root, job_id, lease, DEFAULTS)
    beat = store.root / 'owner.heartbeat'
    beat.touch()
    assert worker.should_stop(context, beat) is None
    store.stop(job_id, 'interrupted', 'service_restarted')
    with store.db(write=True) as db:                                   # retried and re-claimed elsewhere
        db.execute("UPDATE jobs SET state='queued' WHERE id=?", (job_id,))
    store.claim(job_id)
    assert worker.should_stop(context, beat) == 'lease_lost'
    stopped = []
    worker.watchdog(context, 'owner', threading.Event(), terminate=lambda: stopped.append(True), interval=0.01)
    assert stopped == [True]
    with pytest.raises(APIError):
        store.finish(job_id, lease, result={'stale': True})


# ── BE-039: worker diagnostics go through the shared Core scrub ─────────────────────────────────────
def test_worker_diagnostic_redacts_secrets_and_signed_urls(monkeypatch):
    from backend.worker import redact_diagnostic
    monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-or-canary-123456')
    monkeypatch.setenv('FAL_KEY', 'fal-canary-abcdef')
    text = redact_diagnostic(RuntimeError('auth sk-or-canary-123456 key fal-canary-abcdef '
                                          'https://v3.fal.media/x.mp4?X-Goog-Signature=SIGCANARY Bearer tok-canary-99'))
    for canary in ('sk-or-canary', 'fal-canary', 'SIGCANARY', 'tok-canary'):
        assert canary not in text, (canary, text)


# ── BE-011: concurrent reservations cannot jointly exceed the quota ─────────────────────────────────
def test_byte_reservations_are_atomic_and_released(tmp_path):
    import threading
    store = _store(tmp_path)
    project = store.create_project({'text': 'q'})
    granted, refused = [], []

    def reserve():
        try:
            granted.append(store.reserve_bytes(project['id'], 40, quota=100))
        except APIError as error:
            refused.append(error.code)
    threads = [threading.Thread(target=reserve) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(granted) == 2 and refused == ['project_quota'] * 4
    store.release(granted[0])
    store.reserve_bytes(project['id'], 40, quota=100)                  # released bytes are usable again


# ── BE-022: every registration (generated, mask, export) shares the project quota ─────────────────────
def test_internal_registration_counts_against_the_quota(tmp_path):
    store = _store(tmp_path)
    project = store.create_project({'text': 'q'})
    store.quota_bytes = 10
    f = tmp_path / 'g.bin'
    f.write_bytes(b'x' * 8)
    store.register_file(project['id'], f, metadata={'role': 'generation_asset'})
    with pytest.raises(APIError) as e:
        store.register_file(project['id'], f, metadata={'role': 'layer_asset'})
    assert e.value.code == 'project_quota'
    assert len(list((store.root / 'projects' / project['id'] / 'assets').iterdir())) == 1   # copy removed


# ── BE-021: a database failure after the copy leaves no orphan file; restart reconciles ─────────────
def test_db_failure_after_copy_removes_the_copy_and_restart_reconciles(tmp_path):
    store = _store(tmp_path)
    project = store.create_project({'text': 'q'})
    f = tmp_path / 'a.bin'
    f.write_bytes(b'data')
    assets = store.root / 'projects' / project['id'] / 'assets'
    real_db = store.db
    calls = {'n': 0}

    def failing_db(*a, **kw):
        if kw.get('write'):
            calls['n'] += 1
            raise RuntimeError('sqlite disk I/O error')
        return real_db(*a, **kw)
    with patch.object(store, 'db', failing_db):
        with pytest.raises(RuntimeError):
            store.register_file(project['id'], f)
    assert calls['n'] == 1 and not any(assets.iterdir())
    (assets / 'a_orphan.bin').write_bytes(b'crash leftover')               # simulated crash between copy and row
    store.reserve_bytes(project['id'], 5, quota=100)
    assert store.reconcile_storage() == ['a_orphan.bin']
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM reservations').fetchone()[0] == 0


# ── BE-023: symbolic links are refused before resolution ────────────────────────────────────────────
def test_symlinked_sources_and_stored_assets_are_refused(tmp_path):
    store = _store(tmp_path)
    project = store.create_project({'text': 's'})
    target = tmp_path / 'secret.txt'
    target.write_text('outside')
    link = tmp_path / 'link.bin'
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip('symbolic links need privileges on this host')
    with pytest.raises(APIError) as e:
        store.register_file(project['id'], link)
    assert e.value.code == 'unsafe_asset'
    real = tmp_path / 'ok.bin'
    real.write_bytes(b'ok')
    asset = store.register_file(project['id'], real)
    stored = store.root / store.asset(project['id'], asset['id'])['path']
    stored.unlink()
    stored.symlink_to(target)
    with pytest.raises(APIError) as e:
        store.asset_path(project['id'], asset['id'])
    assert e.value.code == 'unsafe_asset'


def test_symlink_check_precedes_resolution_without_link_privileges(tmp_path):
    """Same BE-023 contract where creating links needs privileges: a path reported as a link is refused
    before resolve() could follow it."""
    store = _store(tmp_path)
    project = store.create_project({'text': 's'})
    real = tmp_path / 'ok.bin'
    real.write_bytes(b'ok')
    asset = store.register_file(project['id'], real)
    stored = store.root / store.asset(project['id'], asset['id'])['path']
    original = Path.is_symlink
    with patch.object(Path, 'is_symlink', lambda self: self in (real, stored) or original(self)):
        with pytest.raises(APIError) as e:
            store.register_file(project['id'], real)
        assert e.value.code == 'unsafe_asset'
        with pytest.raises(APIError) as e:
            store.asset_path(project['id'], asset['id'])
        assert e.value.code == 'unsafe_asset'


# ── BE-004: adapter contracts are checked, not silently filtered ────────────────────────────────────
def test_adapter_missing_an_essential_argument_is_a_contract_error(tmp_path, monkeypatch):
    import types
    mod = types.ModuleType('w6_fake_adapters')

    def no_hash(*, workdir, metadata):            # would never see source_sha256: cannot bind its masks
        return {}

    def needs_more(*, context, secret_flag):      # requires an argument the backend never supplies
        return {}

    def tolerant(*, source_sha256, workdir, **kw):
        return {'ok': True}
    mod.no_hash, mod.needs_more, mod.tolerant = no_hash, needs_more, tolerant
    monkeypatch.setitem(__import__('sys').modules, 'w6_fake_adapters', mod)
    for ref, kind, kw in (('w6_fake_adapters:no_hash', 'decomposition', {'source_sha256': 'h', 'workdir': '.', 'metadata': {}}),
                          ('w6_fake_adapters:needs_more', 'generation', {'context': None})):
        with pytest.raises(APIError) as e:
            adapters.invoke(ref, kind=kind, **kw)
        assert e.value.code == 'adapter_contract_error'
    assert adapters.invoke('w6_fake_adapters:tolerant', kind='decomposition', source_sha256='h', workdir='.',
                           progress=None) == {'ok': True}


# ── BE-015 / BE-031: capabilities report actual readiness ───────────────────────────────────────────
def test_capabilities_report_readiness_not_configuration(tmp_path):
    import importlib.util
    unpaid = Service(tmp_path / 'a', {'decomposition_callable': 'backend.owner_adapters:decompose_local',
                                      'compositor_callable': 'nope.missing:fn'}).capabilities()
    assert unpaid['generation'] == {'state': 'blocked', 'reason': 'paid_not_authorized'}
    assert unpaid['layer_compositing'] == {'state': 'unavailable', 'reason': 'adapter_import_failed'}
    if importlib.util.find_spec('decompose') is None:
        assert unpaid['decomposition'] == {'state': 'unavailable', 'reason': 'decompose_package_missing'}
    paid = Service(tmp_path / 'b', PAID).capabilities()
    assert paid['generation'] == {'state': 'blocked', 'reason': 'planner_unconfigured'}
    # Local, unpaid decomposition is the default (owner LocalDiscoverer).
    assert paid['decomposition'] == ({'state': 'ready'} if importlib.util.find_spec('decompose') is not None
                                     else {'state': 'unavailable', 'reason': 'decompose_package_missing'})
    assert Service(tmp_path / 'd', {**PAID, 'decomposition_callable': None}).capabilities()['decomposition'] ==         {'state': 'unconfigured'}
    ready = Service(tmp_path / 'c', {**PAID, 'planning_model': 'm'}).capabilities()
    assert ready['generation'] == {'state': 'ready'}


# ── BE-017: Host parsing handles ports and bracketed IPv6 ───────────────────────────────────────────
def test_host_header_parser():
    from backend.http import LOOPBACK_HOSTS, host_name
    assert host_name('127.0.0.1:8080') == '127.0.0.1' and host_name('LOCALHOST') == 'localhost'
    assert host_name('[::1]') == '::1' and host_name('[::1]:4173') == '::1'
    for bad in ('[::1', '[::1]x', '[::1]:', 'evil.example:80', '127.0.0.1:abc', '[2001:db8::1]:80'):
        assert host_name(bad) not in LOOPBACK_HOSTS, bad


# ── BE-013 / BE-018: bounded handlers; unexpected errors are traceable without secrets ──────────────
def test_server_caps_concurrency_and_diagnoses_500s(tmp_path, monkeypatch):
    import http.client
    import json
    import threading
    from backend.http import Server
    service = Service(tmp_path / 's')
    server = Server(('127.0.0.1', 0), service, max_handlers=1)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_port
        monkeypatch.setenv('FAL_KEY', 'fal-canary-0123456789')
        monkeypatch.setattr(service.store, 'projects', lambda **kw: (_ for _ in ()).throw(RuntimeError('boom fal-canary-0123456789')))
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        conn.request('GET', '/api/projects', headers={'Host': f'127.0.0.1:{port}'})
        response = conn.getresponse()
        body = json.loads(response.read())
        assert response.status == 500 and body['error']['request_id'].startswith('req_')
        log = (service.root / 'diagnostics.jsonl').read_text(encoding='utf-8')
        assert body['error']['request_id'] in log and 'RuntimeError' in log and 'fal-canary' not in log
        conn.close()
        assert server.slots.acquire(blocking=False)               # take the only slot
        try:
            import socket                                          # answered at accept, before any request bytes
            with socket.create_connection(('127.0.0.1', port), timeout=10) as raw:
                reply = b''
                while chunk := raw.recv(4096):
                    reply += chunk
            assert reply.startswith(b'HTTP/1.1 503') and b'server_busy' in reply
        finally:
            server.slots.release()
    finally:
        server.shutdown()
        server.server_close()


# ── BE-037: integrity checks stream; no whole-file allocation ───────────────────────────────────────
def test_integrity_hash_streams_large_files(tmp_path):
    import hashlib
    store = _store(tmp_path)
    project = store.create_project({'text': 'big'})
    big = tmp_path / 'big.bin'
    with big.open('wb') as f:
        for i in range(24):
            f.write(bytes([i]) * (1024 * 1024))
    asset = store.register_file(project['id'], big)
    _, job_id = _job(store, text='other')
    context = Context(store.root, job_id, store.claim(job_id), DEFAULTS)
    context.project_id = project['id']
    with patch.object(Path, 'read_bytes', side_effect=AssertionError('whole-file read')):
        found, path = context.verified_path(asset['id'])
    digest = hashlib.sha256()
    with big.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    assert found['sha256'] == digest.hexdigest() and path.stat().st_size == 24 * 1024 * 1024


# ── BE-020: manifest entries are bound to this project's registered assets, unique and hash-exact ───
def test_manifest_relations_are_validated(tmp_path):
    store = _store(tmp_path)
    project = store.create_project({'text': 'm'})
    other = store.create_project({'text': 'o'})
    f = tmp_path / 'x.bin'
    f.write_bytes(b'x')
    mine = store.register_file(project['id'], f)
    theirs = store.register_file(other['id'], f)
    current = store.project(project['id'])['current_version']
    base = store.version(project['id'], current)['manifest']
    entry = {'asset_id': 'e1', 'backend_asset_id': mine['id'], 'sha256': mine['sha256'], 'kind': 'video'}
    store.save(project['id'], current, {**base, 'assets': [entry], 'source_asset_id': mine['id']})
    current = store.project(project['id'])['current_version']
    for bad in ({'assets': [entry, dict(entry)]},                                        # duplicate id
                {'assets': [{**entry, 'sha256': 'f' * 64}]},                              # wrong hash
                {'assets': [{**entry, 'backend_asset_id': theirs['id']}]},                # other project
                {'source_asset_id': theirs['id']},
                {'layers': [{'layer_id': 'L'}, {'layer_id': 'L'}]}):
        with pytest.raises(APIError):
            store.save(project['id'], current, {**base, 'assets': [entry], **bad})


# ── BE-036: external QC certifies only the file it measured ─────────────────────────────────────────
def test_external_qc_must_match_the_delivered_file(tmp_path):
    import shutil
    from rendering.api import ARTIFACT_SCHEMA
    from backend.worker import verify_external_qc
    out = tmp_path / 'final.mp4'
    shutil.copy(ROOT / 'outputs/semantic-demo/original.mp4', out)
    good = {'schema': ARTIFACT_SCHEMA, 'qc': {'technical_pass': True, 'checked_file': 'final.mp4',
                                             'measurements': {'probe': adapters.media_info(out)}}}
    verify_external_qc(good, out)
    stale_probe = {**adapters.media_info(out), 'width': 1920}
    for bad, code in (({**good, 'schema': None}, 'compositor_contract'),
                      ({**good, 'qc': {**good['qc'], 'checked_file': 'other.mp4'}}, 'stale_qc'),
                      ({**good, 'qc': {**good['qc'], 'measurements': {'probe': stale_probe}}}, 'stale_qc'),
                      ({**good, 'qc': {'technical_pass': True, 'checked_file': 'final.mp4'}}, 'compositor_contract')):
        with pytest.raises(APIError) as e:
            verify_external_qc(bad, out)
        assert e.value.code == code


# ── BE-012: declared MIME must match content; images are bounded before decode ──────────────────────
def test_upload_content_must_match_declared_type(tmp_path):
    from PIL import Image
    from backend.sniff import verify_upload
    png = tmp_path / 'ok.png'
    Image.new('RGB', (8, 6)).save(png)
    assert verify_upload(png, 'image/png') == {'width': 8, 'height': 6}
    assert verify_upload(ROOT / 'outputs/semantic-demo/original.mp4', 'video/mp4') == {}
    script = tmp_path / 'x.png'
    script.write_bytes(b'<script>alert(1)</script>')
    huge = tmp_path / 'huge.png'
    Image.new('1', (9000, 9000)).save(huge)                 # 81 MP: tiny file, huge decode
    bad_json = tmp_path / 'b.json'
    bad_json.write_text('{nope')
    for path, mime, code in ((script, 'image/png', 'invalid_media'), (png, 'video/mp4', 'invalid_media'),
                             (huge, 'image/png', 'image_too_large'), (bad_json, 'application/json', 'invalid_media'),
                             (png, 'image/svg+xml', 'unsupported_media')):
        with pytest.raises(APIError) as e:
            verify_upload(path, mime)
        assert e.value.code == code, (path.name, mime)


# ── BE-033: a cut without a creative storyboard is labelled flattened ───────────────────────────────
def test_missing_storyboard_is_labelled_flattened(tmp_path, monkeypatch):
    import shutil
    from backend import worker
    store, context = _context(tmp_path, {'generation_requires_paid': False})
    video = context.workdir / 'cut.mp4'
    shutil.copy(ROOT / 'outputs/semantic-demo/original.mp4', video)
    monkeypatch.setattr(worker, 'invoke', lambda ref, **kw: {'video_path': str(video), 'provenance': {}})
    worker.generated(context)
    job = store.job(context.job_id)
    manifest = store.version(context.project_id, job['result']['version_id'])['manifest']
    assert manifest['provenance']['storyboard_source'] == 'flattened_generated_cut'
    assert [s['shot_id'] for s in manifest['storyboard']['shots']] == ['generated-cut']


# ── BE-026: list queries are bounded: one query per page, not one per row ───────────────────────────
def test_list_queries_do_not_scale_with_rows(tmp_path):
    store = _store(tmp_path)
    project = store.create_project({'text': 'many'})
    f = tmp_path / 'a.bin'
    for i in range(25):
        f.write_bytes(b'%d' % i)
        store.register_file(project['id'], f)
    for i in range(7):
        store.create_project({'text': f'p{i}'})
    opened = []
    real = store.db

    def counting(*a, **kw):
        opened.append(kw.get('write', False))
        return real(*a, **kw)
    with patch.object(store, 'db', counting):
        assets = store.assets(project['id'])
        page = store.projects(limit=3, offset=2)
    assert len(assets) == 25 and len(opened) == 3 and len(page) == 3        # project check + assets + projects
    assert [p['id'] for p in store.projects(limit=500)][2:5] == [p['id'] for p in page]


# ── BE-025: orphan records cannot be inserted; an existing database is migrated on open ─────────────
def test_referential_integrity_on_new_and_migrated_databases(tmp_path):
    import sqlite3
    old = tmp_path / 'old'
    old.mkdir()
    with sqlite3.connect(old / 'state.sqlite3') as db:              # pre-W6 schema: no triggers, no indices
        db.executescript("""CREATE TABLE projects(id TEXT PRIMARY KEY,brief TEXT NOT NULL,current_version TEXT,
 created REAL NOT NULL,updated REAL NOT NULL);
CREATE TABLE versions(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,parent_id TEXT,
 revision INTEGER NOT NULL,manifest TEXT NOT NULL,reason TEXT NOT NULL,created REAL NOT NULL,
 UNIQUE(project_id,revision));
INSERT INTO projects VALUES('p_old','{"text":"legacy"}',NULL,0,0);""")
    for root in (tmp_path / 'new', old):
        store = Store(root)
        with pytest.raises(sqlite3.IntegrityError, match='foreign key'):
            with store.db(write=True) as db:
                db.execute("INSERT INTO assets VALUES('a1','missing','p','n','m','h',1,'{}',0)")
        with pytest.raises(sqlite3.IntegrityError, match='foreign key'):
            with store.db(write=True) as db:
                db.execute("INSERT INTO events(job_id,at,stage,state,data) VALUES('nojob',0,'s','x','{}')")
    store = Store(old)
    assert store.project('p_old')['brief'] == {'text': 'legacy'}
    project = store.create_project({'text': 'new'})
    with pytest.raises(sqlite3.IntegrityError, match='restricted'):
        with store.db(write=True) as db:
            db.execute('DELETE FROM projects WHERE id=?', (project['id'],))


# ── BE-014: paid mode is never served without a bearer token; local unpaid mode stays explicit ──────
def test_paid_server_requires_a_strong_token(tmp_path):
    from backend.http import Server
    paid = Service(tmp_path / 'p', PAID)
    for token in (None, '', 'short'):
        with pytest.raises(APIError) as e:
            Server(('127.0.0.1', 0), paid, token=token)
        assert e.value.code == 'auth_required'
    ok = Server(('127.0.0.1', 0), paid, token='t' * 32)
    ok.server_close()
    local = Server(('127.0.0.1', 0), Service(tmp_path / 'l'))            # unpaid local mode: token optional
    local.server_close()


# ── BE-016: the server mirrors the editor's own validation plus registered-asset and graph links ────
def test_editor_project_validation_mirrors_frontend_and_checks_relations():
    from backend.editor_schema import validate_editor_project
    flags = {'visible': True, 'locked': False}
    clip = {'id': 'c1', 'type': 'video', 'assetId': 'a1', 'start': 0, 'in': 0, 'duration': 30, 'volume': 1, **flags,
            'transform': {'x': 640, 'y': 360, 'width': 1280, 'height': 720, 'rotation': 0}}
    text = {'id': 't1', 'type': 'text', 'start': 0, 'in': 0, 'duration': 10, 'volume': 1, 'color': '#ffffff', **flags,
            'text': 'Hi', 'fontSize': 48, 'transform': {'x': 1, 'y': 1, 'width': 10, 'height': 10, 'rotation': 0}}
    mask = {'id': 'm1', 'type': 'mask', 'assetId': 'a1', 'parentClipId': 'c1', 'maskId': 'k1', **flags,
            'start': 0, 'in': 0, 'duration': 1,
            'volume': 1, 'transform': {'x': 1, 'y': 1, 'width': 1, 'height': 1, 'rotation': 0}}
    good = {'schema': 'unflat.editor/1', 'id': 'p1', 'width': 1280, 'height': 720, 'fps': 30,
            'layers': [clip, text, mask]}
    assets = {'a1': {'id': 'a1', 'kind': 'video', 'duration': 10, 'hasAudio': False}}   # server-measured view
    assert validate_editor_project(good, assets)
    bad = [
        {**good, 'schema': 'x'}, {**good, 'width': 4000}, {**good, 'fps': float('nan')},
        {**good, 'layers': [clip, dict(clip)]},                                                  # duplicate id
        {**good, 'layers': [{**clip, 'assetId': 'not-registered'}]},                             # asset relation
        {**good, 'layers': [{**clip, 'transform': {**clip['transform'], 'x': float('inf')}}]},   # coordinates
        {**good, 'layers': [{**clip, 'transform': {**clip['transform'], 'width': 0}}]},
        {**good, 'layers': [clip, {**mask, 'parentClipId': 'ghost'}]},                           # graph link
        {**good, 'layers': [{**text, 'color': 'red'}]}, {**good, 'layers': [{**text, 'fontSize': 2}]},
        {**good, 'layers': [{**clip, 'duration': 30 * 121}]},                                    # > 2 minutes
        {**good, 'ducking': {'duckDb': 5, 'ramp': 1}},
    ]
    for project in bad:
        with pytest.raises(APIError) as e:
            validate_editor_project(project, assets)
        assert e.value.code == 'editor_schema'
