"""BUG-11, BUG-12, BUG-14: resume recovers the validated plan without resubmitting paid planning, settles
unresolved requests before admission, and survives a second interruption. Local fakes only, $0."""
import asyncio
import json

import pytest

import core.pipeline as pipeline
from core.deadline import Deadline
from core.providers import ProviderGateway, SpendingPolicy
from core.schemas import Brief, ProviderAttempt
from creative.production import admit_paid_execution
from test_planner_live_contract import LIVE, lv, message_edit, plan_with  # noqa: F401  (lv is a fixture)
from tests.test_w1_contracts import AUTH, Paid

BINDING = {'brief': None, 'config': None, 'production_inputs': None}


@pytest.fixture
def valid_plan(lv):
    p, _ = plan_with(lv, [LIVE, message_edit()])
    assert p.creative_planning['planner_mode'] == 'bounded_competition'
    return p


def brief_for(lv):
    b = lv[0]
    BINDING['brief'] = __import__('hashlib').sha256(b.text.encode('utf-8')).hexdigest()
    return b


def resume(monkeypatch, tmp_path, brief, gateway=None):
    """run_brief's resume branch, with the production run itself captured instead of executed."""
    seen = {}
    async def claimed(brief, plan_fn, *a):
        seen['plan'] = await pipeline.call(plan_fn, brief=brief, seed=None, tracer_step=None, deadline=Deadline.after(60))
        seen['scope'] = a[-3]
    monkeypatch.setattr(pipeline, '_run_claimed', claimed)
    monkeypatch.setattr(pipeline, 'run_env', lambda modules: {})
    asyncio.run(pipeline.run_brief(brief, None, None, tmp_path, gateway=gateway, resume=True))
    return seen


def trace(run_id, plan=None):
    steps = [{'name': 'plan', 'outputs': {'plan': plan.model_dump(mode='json')}}] if plan is not None else []
    return {'run_id': run_id, 'state': 'FAILED', 'resume_binding': BINDING, 'steps': steps}


# ── BUG-14 ───────────────────────────────────────────────────────────────────────────────────────
def test_second_interruption_cannot_lose_the_validated_plan(monkeypatch, tmp_path, lv, valid_plan):
    brief = brief_for(lv); work = tmp_path / brief.brief_id; work.mkdir()
    (work / 'traces.json').write_text(json.dumps(trace('run_abc', valid_plan)), encoding='utf-8')
    first = resume(monkeypatch, tmp_path, brief)
    assert first['plan'] == valid_plan and first['scope'] == 'run_abc'
    # interrupted again before the resumed run re-recorded its plan: traces.json now holds no plan
    (work / 'traces.json').write_text(json.dumps(trace('run_abc')), encoding='utf-8')
    second = resume(monkeypatch, tmp_path, brief)
    assert second['plan'] == valid_plan


def test_plan_checkpoint_is_write_once_and_never_holds_the_fallback(tmp_path, valid_plan):
    from core.trace import Tracer
    t = Tracer('b.md', run_id='run_x', path=tmp_path / 'traces.json'); t.note(resume_binding=BINDING)
    fallback = valid_plan.model_copy(update={'creative_planning': {**valid_plan.creative_planning,
                                                                   'planner_mode': 'grounded_fallback'}})
    pipeline._keep_plan_checkpoint(t, fallback)
    assert not (tmp_path / pipeline.PLAN_CHECKPOINT).exists()
    pipeline._keep_plan_checkpoint(t, valid_plan)
    before = (tmp_path / pipeline.PLAN_CHECKPOINT).read_bytes()
    pipeline._keep_plan_checkpoint(t, valid_plan.model_copy(update={'seed': 99}))
    assert (tmp_path / pipeline.PLAN_CHECKPOINT).read_bytes() == before


def test_checkpoint_from_another_run_or_binding_is_ignored(monkeypatch, tmp_path, lv, valid_plan):
    brief = brief_for(lv); work = tmp_path / brief.brief_id; work.mkdir()
    (work / 'traces.json').write_text(json.dumps(trace('run_abc')), encoding='utf-8')
    (work / pipeline.PLAN_CHECKPOINT).write_text(json.dumps({'run_id': 'run_other', 'resume_binding': BINDING,
                                                             'plan': valid_plan.model_dump(mode='json')}))
    with pytest.raises(ValueError, match='No validated creative plan checkpoint'):
        resume(monkeypatch, tmp_path, brief)


# ── BUG-11 ───────────────────────────────────────────────────────────────────────────────────────
class NoNetwork:
    paid = True
    async def submit(self, *a): raise AssertionError('must not resubmit paid planning')
    async def result(self, *a): raise AssertionError('must not poll')


def test_persisted_planner_answer_is_recovered_without_resubmission(monkeypatch, tmp_path, lv):
    brief = brief_for(lv); work = tmp_path / brief.brief_id; work.mkdir()
    (work / 'traces.json').write_text(json.dumps(trace('run_abc')), encoding='utf-8')   # crash before the plan
    path = tmp_path / 'j.jsonl'
    class Once(Paid):
        async def result(self, endpoint, rid): return {'output': '{"concepts": []}'}
    asyncio.run(ProviderGateway(Once(), spending=SpendingPolicy(**AUTH), journal=path).call(
        'openrouter/router', {'prompt': 'p'}, operation='plan.concepts', cost_estimate_usd=.1, logical_id='L'))
    path.write_text(path.read_text().replace('"run_id":null', '"run_id":"run_abc"'))   # the interrupted run
    gw = ProviderGateway(NoNetwork(), spending=SpendingPolicy(**AUTH), journal=path)
    replayed = {}
    async def planner(**kw):
        r = await gw.call('openrouter/router', {'prompt': 'p'}, operation='plan.concepts', logical_id='L',
                          cost_estimate_usd=.1)
        replayed['status'] = r.status
        raise ValueError('planner sees only what the journal holds')
    with pytest.raises(ValueError, match='planner sees only'):
        seen = {}
        async def claimed(brief, plan_fn, *a):
            seen['plan'] = await pipeline.call(plan_fn, brief=brief, seed=None, deadline=Deadline.after(60))
        monkeypatch.setattr(pipeline, '_run_claimed', claimed)
        monkeypatch.setattr(pipeline, 'run_env', lambda modules: {})
        asyncio.run(pipeline.run_brief(brief, planner, None, tmp_path, gateway=gw, resume=True))
    assert gw.replay_only == ('plan.',)
    # a planning request with no persisted answer is refused at $0, never submitted
    spent = gw.spent_usd()
    r = asyncio.run(gw.call('openrouter/router', {'prompt': 'new'}, operation='plan.repair', cost_estimate_usd=.1,
                            logical_id='L2'))
    assert r.status == 'skipped_unauthorized' and 'replay only' in r.error and gw.spent_usd() == spent
    assert replayed['status'] == 'succeeded'            # the persisted answer, replayed without the network


def test_replay_only_serves_the_persisted_answer(tmp_path):
    class Once(Paid):
        async def result(self, endpoint, rid): return {'output': '{"concepts": []}'}
    path = tmp_path / 'j.jsonl'
    first = ProviderGateway(Once(), spending=SpendingPolicy(**AUTH), journal=path)
    out = asyncio.run(first.call('openrouter/router', {'p': 1}, operation='plan.concepts', cost_estimate_usd=.1,
                                 logical_id='L'))
    again = ProviderGateway(NoNetwork(), spending=SpendingPolicy(**AUTH), journal=path)
    again.replay_only = ('plan.',)
    r = asyncio.run(again.call('openrouter/router', {'p': 1}, operation='plan.concepts', cost_estimate_usd=.1,
                               logical_id='L'))
    assert r.ok and r.output == out.output


def test_no_persisted_answer_and_no_plan_still_refuses(monkeypatch, tmp_path, lv):
    brief = brief_for(lv); work = tmp_path / brief.brief_id; work.mkdir()
    (work / 'traces.json').write_text(json.dumps(trace('run_abc')), encoding='utf-8')
    gw = ProviderGateway(NoNetwork(), spending=SpendingPolicy(**AUTH), journal=tmp_path / 'j.jsonl')
    with pytest.raises(ValueError, match='No validated creative plan checkpoint'):
        resume(monkeypatch, tmp_path, brief, gateway=gw)


# ── BUG-12 ───────────────────────────────────────────────────────────────────────────────────────
def unknown_journal(tmp_path):
    path = tmp_path / 'j.jsonl'
    path.write_text(ProviderAttempt(logical_id='L1', operation='creative.keyframe:s1', endpoint='fal-ai/x',
                                    state='unknown', provider_request_id='rid1',
                                    cost_at_risk_usd=.5).model_dump_json() + '\n', encoding='utf-8')
    return path


def admission_error(gw):
    try:
        admit_paid_execution(gw, {'exposure': {'usd_bound': 0.0, 'requests_bound': 0}}, provider_authorized=True,
                             allow_reference_upload=True)
    except (ValueError, KeyError, TypeError) as exc:
        return str(exc)
    return ''


def test_unresolved_request_is_reconciled_before_admission_judges_it(tmp_path):
    class Done(Paid):
        submits = 0
    t = Done(); gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True),
                                     journal=unknown_journal(tmp_path))
    assert 'Reconcile unresolved' in admission_error(gw)          # what production met before BUG-12
    asyncio.run(gw.reconcile_unresolved(Deadline.after(5)))
    assert gw._logical['L1'].state == 'succeeded' and not gw.open_requests and t.submits == 0
    assert 'Reconcile unresolved' not in admission_error(gw)


def test_unsettleable_request_still_blocks_admission_and_is_never_resubmitted(tmp_path):
    class Down(Paid):
        async def status(self, endpoint, rid): raise ConnectionError('provider unreachable')
    t = Down(); gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True),
                                     journal=unknown_journal(tmp_path))
    asyncio.run(gw.reconcile_unresolved(Deadline.after(5)))
    assert gw._logical['L1'].state == 'unknown' and t.submits == 0
    assert 'Reconcile unresolved' in admission_error(gw)
