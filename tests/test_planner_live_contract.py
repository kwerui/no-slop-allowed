"""Planner failure paths, reproduced from the actual live Louis Vuitton answer (fal 01a23e16,
claude-sonnet-5.5, 2026-12-03, verbatim in tests/fixtures) rather than hand-built successful fixtures.

Root cause: the validator binds identity keys, capability IDs, fallbacks and quantity sentences by exact
value; the model writes prose there. Code now resolves what is unambiguous (logged), the unchanged validator
decides, and what remains goes to one field-scoped repair of a single concept.
"""
import asyncio
import copy
import json
from pathlib import Path

import pytest
from PIL import Image

import agent.planner as planner
from agent.planner import (SYSTEM, _direction, _parse, apply_edits, parse_planning, plan as async_plan,
                           planning_contract, read_brief, repair_scope, resolve_concept)
from core.deadline import Deadline
from core.providers import ProviderGateway, TransportResult
from creative.experiments.production_config import ACTIONS, CAMERA_MOVES
from creative.media import digest
from creative.planning import ensure_generation_ready, validate_concept

ROOT = Path(__file__).resolve().parents[1]
LIVE = json.loads((ROOT / 'tests/fixtures/lv-live-planner-01a23e16.json').read_text(encoding='utf-8-sig'))
REF_IDS = ('lv-trunk', 'lv-bag', 'lv-leather', 'lv-shoe')
CAPS = {'route-veo31': {'state': 'VERIFIED', 'evidence_ref': 'fixture', 'modalities': ['generative_motion'],
                        'actions': ACTIONS, 'camera_moves': CAMERA_MOVES},
        'graphics-fade-in': {'state': 'VERIFIED', 'evidence_ref': 'fixture', 'modalities': ['deterministic_graphics'],
                             'actions': ['fade_in'], 'camera_moves': ['hold']}}
MESSAGE = ('A French fashion house founded in Paris in 1854 as a trunk maker. Its collections include luggage, '
           'handbags, clothing, shoes and accessories.')
CREATIVE = ('subject', 'keyframe', 'end_state', 'composition', 'lighting', 'narrative_purpose', 'audio_intent',
            'reference_ids', 'duration_s', 'modality')


def refs_in(tmp_path, ids=REF_IDS):
    out = []
    for i, rid in enumerate(ids):
        p = tmp_path / f'{rid}.png'; Image.new('RGB', (16, 9), (40 * i, 30, 20)).save(p)
        out.append({'id': rid, 'path': str(p), 'sha256': digest(p), 'kind': 'other', 'provenance': 'fixture',
                    'approval': 'approved', 'allowed_uses': ['production']})
    return out


@pytest.fixture
def lv(tmp_path):
    brief = read_brief(ROOT / 'briefs/hidden/louis-vuitton.md'); refs = refs_in(tmp_path)
    return brief, refs, _direction(brief, {'references': refs, 'duration_s': 30})


def live():
    return _parse(LIVE['output'])


def message_edit():
    return {'edits': [{'shot_id': None, 'field': 'message', 'value': MESSAGE, 'reason': 'whole source sentence'}]}


# ── reproduction on the real answer ──────────────────────────────────────────────────────────────
def test_real_answer_is_rejected_by_the_unchanged_validator(lv):
    _, _, direction = lv
    for concept in live()['concepts']:
        codes = {i['code'] for i in validate_concept(concept, direction, capabilities=CAPS)['issues']}
        assert codes == {'ART_IDENTITY', 'SHOT_IDENTITY', 'CAPABILITY', 'FALLBACK', 'UNSUPPORTED_FACT', 'OVERLAY_FACT'}


def test_resolution_settles_every_technical_field_and_leaves_only_creative_prose(lv):
    _, _, direction = lv
    for concept in live()['concepts']:
        resolved, changes = resolve_concept(concept, direction, CAPS)
        issues = validate_concept(resolved, direction, capabilities=CAPS)['issues']
        assert [(i['code'], i['shot_id']) for i in issues] == [('UNSUPPORTED_FACT', None)]   # the message paraphrase
        assert {c['rule'] for c in changes} == {'identity_binding_key', 'fitting_verified_capability',
                                                'fallback_consistent_with_motion', 'whole_source_sentence_for_quantity'}
        assert all({'path', 'rule', 'before', 'after'} <= set(c) for c in changes)
        for before, after in zip(concept['shots'], resolved['shots']):
            assert {k: before.get(k) for k in CREATIVE} == {k: after.get(k) for k in CREATIVE}
        for key in ('name', 'central_idea', 'narrative_device', 'story_logic', 'message', 'emotional_intent'):
            assert resolved[key] == concept[key]
        assert {k: v for k, v in resolved['art_direction'].items() if k != 'identity'} == \
            {k: v for k, v in concept['art_direction'].items() if k != 'identity'}


def test_resolution_never_invents_missing_evidence(lv):
    _, _, direction = lv
    c = copy.deepcopy(live()['concepts'][0]); shot = c['shots'][0]
    shot['fact_ids'] = []                                          # no scene-level brand evidence
    shot['subject_actions'] = ['the leather bursts into flames']   # no capability covers it
    other = copy.deepcopy(c); other['advertised_identity'] = 'Hermès'
    resolved, _ = resolve_concept(c, direction, CAPS)
    assert resolved['shots'][0]['subject_identity'] != 'Louis Vuitton'
    assert 'capability_id' not in resolved['shots'][0]
    codes = {i['code'] for i in validate_concept(resolved, direction, capabilities=CAPS)['issues']}
    assert {'SHOT_IDENTITY', 'SHOT_GROUNDING', 'CAPABILITY'} <= codes
    foreign, _ = resolve_concept(other, direction, CAPS)           # a different entity is never re-labelled
    assert foreign['advertised_identity'] == 'Hermès' and foreign['art_direction']['identity'] != 'Louis Vuitton'


@pytest.mark.parametrize('name,identity,overlay', [('drake.md', 'Drake', None),
                                                   ('no-slop-allowed.md', 'No Slop Allowed', '$4,000 in prizes')])
def test_resolution_follows_each_brief_not_louis_vuitton(name, identity, overlay):
    brief = read_brief(ROOT / 'briefs/hidden' / name); direction = _direction(brief, {'duration_s': 30})
    fact = next(f for f in direction['facts'] if f['text'] != identity)
    c = copy.deepcopy(live()['concepts'][0])
    c.update(advertised_identity=identity, brand_fact_ids=[fact['id']], claims=[], message=fact['text'][:40])
    for s in c['shots']:
        s.update(fact_ids=[fact['id']], reference_ids=[], requires_exact_identity=False, overlays=[])
    if overlay:
        c['shots'][0]['overlays'] = [{'text': overlay, 'role': 'factual', 'fact_id': fact['id']}]
    resolved, changes = resolve_concept(c, direction, CAPS)
    assert resolved['art_direction']['identity'] == identity
    assert {s['subject_identity'] for s in resolved['shots']} == {identity}
    if overlay:
        sentence = resolved['shots'][0]['overlays'][0]['text']
        assert overlay in sentence and sentence.startswith('Teams') and sentence in fact['text']
    issues = validate_concept(resolved, direction, capabilities=CAPS)['issues']
    assert not {'ART_IDENTITY', 'SHOT_IDENTITY', 'CAPABILITY', 'FALLBACK', 'OVERLAY_FACT'} & {i['code'] for i in issues}


# ── parsing ──────────────────────────────────────────────────────────────────────────────────────
def test_truncated_answer_keeps_complete_concepts_and_drops_the_unfinished_one():
    text = LIVE['output'].strip().removeprefix('```json').strip()
    cut = text.index('"name": "First Light"') + 30
    value, salvaged = parse_planning(text[:cut], partial=True)
    assert salvaged and [c['name'] for c in value['concepts']] == ['The Same Clasp']
    with pytest.raises(ValueError, match=planner.UNPARSEABLE):
        parse_planning('I cannot comply.')
    with pytest.raises(ValueError, match=planner.UNPARSEABLE):
        parse_planning('{"concepts": [{"name": "unfinished')


# ── scoped edits ─────────────────────────────────────────────────────────────────────────────────
def test_edits_outside_the_issue_scope_are_refused_and_recorded(lv):
    _, _, direction = lv
    resolved, _ = resolve_concept(live()['concepts'][0], direction, CAPS)
    issues = validate_concept(resolved, direction, capabilities=CAPS)['issues']
    scope = repair_scope(issues, resolved)
    assert scope == {'concept_fields': list(planner.CONCEPT_FIELDS), 'shots': {}}
    edits = [{'shot_id': None, 'field': 'message', 'value': MESSAGE},
             {'shot_id': None, 'field': 'name', 'value': 'Renamed'},
             {'shot_id': 'a1', 'field': 'keyframe', 'value': 'rewritten'},
             'not an edit']
    child, applied, refused = apply_edits(resolved, edits, scope)
    assert [a['path'] for a in applied] == ['message'] and applied[0]['before'] == resolved['message']
    assert len(refused) == 3 and child['name'] == resolved['name'] and child['shots'] == resolved['shots']
    assert validate_concept(child, direction, capabilities=CAPS)['state'] == 'PASS'


# ── the async planner path, end to end on a fake router ─────────────────────────────────────────
class Scripted:
    """Fake fal router: scripted answers in order (dicts, raw strings or provider envelopes)."""
    paid = False; supports_cancel = True
    def __init__(self, outputs, delay=0.0): self.outputs, self.calls, self.delay = list(outputs), [], delay
    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, arguments)); return str(len(self.calls))
    async def result(self, endpoint, request_id):
        if self.delay: await asyncio.sleep(self.delay)
        out = self.outputs[int(request_id) - 1]
        if isinstance(out, Exception): raise out
        envelope = out if isinstance(out, dict) and 'output' in out else \
            {'output': out if isinstance(out, str) else json.dumps(out)}
        return TransportResult(envelope, actual_model='fixture')
    async def cancel(self, endpoint, request_id): return True


def plan_with(lv, outputs, seconds=400, delay=0.0, critique=False):
    brief, refs, _ = lv
    transport = Scripted(outputs, delay)
    p = asyncio.run(async_plan(brief=brief, gateway=ProviderGateway(transport), deadline=Deadline.after(seconds),
                               provider_authorized=True, planning_model='fixture/llm', critique=critique,
                               references=refs, capabilities=CAPS, duration_s=30))
    return p, transport


def ops(transport):
    return [json.loads(a['prompt']) for _, a in transport.calls]


def test_real_answer_reaches_the_production_interface_after_one_scoped_repair(lv):
    _, _, direction = lv
    p, transport = plan_with(lv, [LIVE, message_edit()])
    first, repair = ops(transport)
    assert first['contract'] == planning_contract(direction)
    assert repair['editable'] == {'concept_fields': list(planner.CONCEPT_FIELDS), 'shots': {}}
    assert [i['code'] for i in repair['validation_issues']] == ['UNSUPPORTED_FACT']
    cp = p.creative_planning
    assert cp['planner_mode'] == 'bounded_competition' and p.planner == 'gateway:openrouter/router'
    assert cp['selected_concept']['name'] in ('The Same Clasp', 'First Light')
    assert cp['selected_concept']['message'] == MESSAGE
    log = cp['planner_resolution']
    assert log['repair']['state'] == 'applied' and [e['path'] for e in log['repair']['edits']] == ['message']
    assert {t['index'] for t in log['transformations']} == {0, 1}
    assert [r['operation'] for r in log['requests']] == ['plan.concepts', 'plan.repair']
    ensure_generation_ready(p, executor='modality-aware-v2')   # the production admission gate accepts it


def test_unsuccessful_repair_stays_bounded_and_keeps_full_diagnostics(lv):
    bad = {'edits': [{'shot_id': None, 'field': 'name', 'value': 'x'}]}
    p, transport = plan_with(lv, [LIVE, bad, LIVE])
    assert len(transport.calls) == 2
    failure = p.creative_planning['planner_failure']
    assert p.creative_planning['planner_mode'] == 'grounded_fallback'
    assert failure['resolution']['repair']['state'] == 'no_admissible_edits'
    assert failure['resolution']['repair']['refused'][0]['reason'] == 'concept field outside the repair scope'
    assert {i['code'] for r in failure['rejections'] for i in r['issues']} == {'UNSUPPORTED_FACT'}


def test_no_repair_when_it_cannot_finish_inside_the_planning_allowance(lv):
    p, transport = plan_with(lv, [LIVE, message_edit()], seconds=planner.COMPILE_RESERVE_S + 1.2, delay=1.0)
    assert len(transport.calls) == 1
    assert p.creative_planning['planner_failure']['resolution']['repair']['reason'] == 'no time for a bounded repair'


def test_malformed_answer_gets_one_justified_retry_and_no_more(lv):
    _, _, direction = lv
    good = {'concepts': [apply_edits(resolve_concept(live()['concepts'][0], direction, CAPS)[0],
                                     message_edit()['edits'], {'concept_fields': ['message'], 'shots': {}})[0]]}
    p, transport = plan_with(lv, ['Sorry, here is my idea: a trunk.', good])
    assert [r['operation'] for r in p.creative_planning['planner_resolution']['requests']] == ['plan.concepts', 'plan.retry']
    assert p.creative_planning['planner_mode'] == 'bounded_competition'
    p, transport = plan_with(lv, ['not json', 'still not json', good])
    assert len(transport.calls) == 2 and p.creative_planning['planner_mode'] == 'grounded_fallback'


def test_errored_envelope_is_never_parsed_as_an_answer(lv):
    p, transport = plan_with(lv, [{'output': json.dumps(live()), 'error': 'upstream failure'}, LIVE, message_edit()])
    assert [r['operation'] for r in p.creative_planning['planner_resolution']['requests']][:2] == ['plan.concepts', 'plan.retry']


def test_truncated_provider_answer_still_yields_its_complete_concept(lv):
    text = LIVE['output'].strip().removeprefix('```json').strip()
    cut = text.index('"name": "First Light"') + 30
    p, transport = plan_with(lv, [{'output': text[:cut], 'partial': True}, message_edit()])
    log = p.creative_planning['planner_resolution']
    assert log['salvaged'] and p.creative_planning['selected_concept']['name'] == 'The Same Clasp'


def test_one_broken_proposal_does_not_invalidate_a_valid_concept(lv):
    _, _, direction = lv
    valid = apply_edits(resolve_concept(live()['concepts'][1], direction, CAPS)[0], message_edit()['edits'],
                        {'concept_fields': ['message'], 'shots': {}})[0]
    p, transport = plan_with(lv, [{'concepts': ['garbage', {'name': 'no fields'}, valid]}])
    assert len(transport.calls) == 1
    assert p.creative_planning['selected_concept']['name'] == 'First Light'
    assert p.creative_planning['planner_resolution']['independent_selection']['state'] == 'NOT_VERIFIED'


def test_a_concept_that_fails_to_compile_yields_to_the_next_eligible_one(lv, monkeypatch):
    _, _, direction = lv
    fixed = [apply_edits(resolve_concept(c, direction, CAPS)[0], message_edit()['edits'],
                         {'concept_fields': ['message'], 'shots': {}})[0] for c in live()['concepts']]
    real = planner.to_plan
    def to_plan(brief, concept, *a, **k):
        if concept['name'] == 'The Same Clasp':
            raise ValueError('injected compilation failure')
        return real(brief, concept, *a, **k)
    monkeypatch.setattr(planner, 'to_plan', to_plan)
    p, transport = plan_with(lv, [{'concepts': fixed, 'pair_reviews': live().get('pair_reviews', [])}])
    log = p.creative_planning['planner_resolution']
    assert p.creative_planning['selected_concept']['name'] == 'First Light'
    assert log['compile_failures'][0]['error'] == 'injected compilation failure'


@pytest.mark.parametrize('critic', [RuntimeError('critic transport down'), 'not json',
                                    {'concept': {'name': 'broken rewrite'}, 'reason': 'try this'}])
def test_optional_critique_never_costs_the_validated_concept(lv, critic):
    _, _, direction = lv
    valid = apply_edits(resolve_concept(live()['concepts'][0], direction, CAPS)[0], message_edit()['edits'],
                        {'concept_fields': ['message'], 'shots': {}})[0]
    p, transport = plan_with(lv, [{'concepts': [valid]}, critic], critique=True)
    assert p.creative_planning['planner_mode'] == 'bounded_competition'
    assert p.creative_planning['selected_concept']['name'] == 'The Same Clasp'
    ensure_generation_ready(p, executor='modality-aware-v2')


def test_critique_is_skipped_when_it_cannot_finish_in_time(lv):
    _, _, direction = lv
    valid = apply_edits(resolve_concept(live()['concepts'][0], direction, CAPS)[0], message_edit()['edits'],
                        {'concept_fields': ['message'], 'shots': {}})[0]
    p, transport = plan_with(lv, [{'concepts': [valid]}, {'reason': 'fine'}], critique=True,
                             seconds=planner.COMPILE_RESERVE_S + 1.5, delay=1.0)
    assert len(transport.calls) == 1
    assert p.creative_planning['planner_resolution']['critique'].startswith('skipped')


def test_system_prompt_states_the_contract():
    for rule in ('contract.identity', 'subject_identity', 'capability_id', 'contract.quantity_statements'):
        assert rule in SYSTEM


def test_a_malformed_sibling_cannot_abort_resolution_of_a_valid_concept(lv):
    _, _, direction = lv
    valid = apply_edits(resolve_concept(live()['concepts'][0], direction, CAPS)[0], message_edit()['edits'],
                        {'concept_fields': ['message'], 'shots': {}})[0]
    hostile = {'name': 'odd types', 'claims': 5, 'shots': [{'shot_id': 'x', 'modality': 'generative_motion',
               'subject_actions': [{}], 'overlays': 7, 'fact_ids': [{}]}]}
    p, transport = plan_with(lv, [{'concepts': [hostile, valid]}])
    assert p.creative_planning['selected_concept']['name'] == 'The Same Clasp'
    rules = [c['rule'] for t in p.creative_planning['planner_resolution']['transformations'] for c in t['changes']]
    assert 'resolution_skipped_malformed_proposal' in rules


def test_any_critique_exception_retains_the_validated_concept(lv, monkeypatch):
    _, _, direction = lv
    valid = apply_edits(resolve_concept(live()['concepts'][0], direction, CAPS)[0], message_edit()['edits'],
                        {'concept_fields': ['message'], 'shots': {}})[0]
    real = ProviderGateway.call
    async def call(self, endpoint, arguments, *, operation, **kw):
        if operation == 'plan.critique':
            raise RuntimeError('unexpected gateway fault')
        return await real(self, endpoint, arguments, operation=operation, **kw)
    monkeypatch.setattr(ProviderGateway, 'call', call)
    p, _ = plan_with(lv, [{'concepts': [valid]}], critique=True)
    assert p.creative_planning['planner_mode'] == 'bounded_competition'
    assert p.creative_planning['planner_resolution']['critique'] == 'skipped: RuntimeError'


class PaidScripted(Scripted):
    paid = True


@pytest.mark.parametrize("valid", [True, False])
def test_independent_comparison_only_ranks_admissible_blinded_concepts(lv, monkeypatch, valid):
    from core.providers import SpendingPolicy
    brief, refs, direction = lv
    concepts = [apply_edits(resolve_concept(c, direction, CAPS)[0], message_edit()['edits'],
                            {'concept_fields': ['message'], 'shots': {}})[0] for c in live()['concepts']]
    ranking = [{'index': 1, 'reason': 'Clearer product story'}, {'index': 0 if valid else 1,
                                                               'reason': 'Weaker progression'}]
    transport = PaidScripted([{'concepts': concepts}, {'ranking': ranking}])
    gateway = ProviderGateway(transport, spending=SpendingPolicy(paid_authorized=True, max_total_usd=10,
                                                                 max_requests=4))
    monkeypatch.setattr(planner, '_planning_request_cost', lambda **_: 0.64)
    result = asyncio.run(async_plan(brief=brief, gateway=gateway, deadline=Deadline.after(400),
                                    provider_authorized=True, planning_model='fixture/llm', critique=False,
                                    references=refs, capabilities=CAPS, duration_s=30))
    comparison = result.creative_planning['planner_resolution']['independent_selection']
    assert [item['index'] for item in ops(transport)[1]['eligible']] == [0, 1]
    assert all('assessment' not in item['concept'] for item in ops(transport)[1]['eligible'])
    assert comparison['state'] == ('ADVISORY' if valid else 'NOT_VERIFIED')
    if valid:
        assert result.creative_planning['selected_concept']['name'] == concepts[1]['name']


@pytest.mark.parametrize('critique,requests', [(False, 4), (True, 5)])
def test_planning_exposure_counts_retry_repair_and_critique_before_any_spend(lv, monkeypatch, critique, requests):
    """BUG-03: concepts + one retry + one repair (+ critique) can all be sent; all are admitted up front."""
    from core.providers import SpendingPolicy
    brief, refs, _ = lv
    monkeypatch.setattr(planner, '_planning_request_cost', lambda **_: 0.64)
    def run_with(max_requests):
        transport = PaidScripted([LIVE, message_edit(), {'reason': 'keep'}])
        gateway = ProviderGateway(transport, spending=SpendingPolicy(paid_authorized=True, max_total_usd=10,
                                                                    max_requests=max_requests))
        p = asyncio.run(async_plan(brief=brief, gateway=gateway, deadline=Deadline.after(400), provider_authorized=True,
                                   planning_model='fixture/llm', critique=critique, references=refs,
                                   capabilities=CAPS, duration_s=30))
        return p, transport
    p, transport = run_with(requests - 1)
    assert not transport.calls                                   # refused before the first paid request
    assert 'exceeds run budget' in p.creative_planning['planner_failure']['reason']
    p, transport = run_with(requests)
    assert p.creative_planning['planner_mode'] == 'bounded_competition'


def test_repair_scope_is_issue_specific_never_a_wildcard(lv):
    """BUG-04: each validator issue opens only the fields that can resolve it."""
    _, _, direction = lv
    concept = copy.deepcopy(live()['concepts'][0])
    shot = concept['shots'][0]['shot_id']
    scope = repair_scope([{'code': 'CAPABILITY', 'shot_id': shot}, {'code': 'BRAND_GROUNDING', 'shot_id': None}],
                         concept)
    assert '*' not in json.dumps(scope)
    assert set(scope['shots'][shot]) == {'capability_id', 'subject_actions', 'camera_movement', 'modality'}
    assert scope['concept_fields'] == ['brand_fact_ids']
    child, applied, refused = apply_edits(concept, [
        {'shot_id': shot, 'field': 'camera_movement', 'value': 'static'},
        {'shot_id': shot, 'field': 'keyframe', 'value': 'an unrelated new image'},
        {'shot_id': shot, 'field': 'reference_ids', 'value': []},
        {'shot_id': None, 'field': 'message', 'value': 'rewritten'}], scope)
    assert [a['path'] for a in applied] == [f'shots[{shot}].camera_movement']
    assert len(refused) == 3
    # unknown or structural issues open nothing
    assert repair_scope([{'code': 'SOMETHING_NEW', 'shot_id': shot}, {'code': 'SHOTS', 'shot_id': None}],
                        concept) == {'concept_fields': [], 'shots': {}}


def test_no_paid_repair_for_a_concept_whose_issues_no_edit_can_resolve(lv):
    concept = copy.deepcopy(live()['concepts'][0]); concept['shots'][0]['endpoint'] = 'evil/model'
    concept['advertised_identity'] = 'Hermès'
    p, transport = plan_with(lv, [{'concepts': [concept]}, message_edit()])
    assert len(transport.calls) == 1
    assert p.creative_planning['planner_failure']['resolution']['repair']['reason'] == 'no repairable concept'


def _route_cap(seconds, aspects=('9:16', '16:9', '1:1'), max_s=None):
    return {**CAPS['route-veo31'], 'route': {'duration_s': seconds, 'max_duration_s': max_s or seconds,
                                             'aspect_ratios': list(aspects)}}


def test_ambiguous_capability_resolves_by_route_compatibility_not_alphabetical_order(lv):
    """BUG-05: two verified routes fit the vocabulary; only one can deliver the shot's duration and aspect."""
    _, _, direction = lv
    concept = live()['concepts'][0]
    longest = max(s['duration_s'] for s in concept['shots'] if s['modality'] == 'generative_motion')
    caps = {**CAPS, 'route-a-short': _route_cap(longest - 1), 'route-b-wrong-aspect': _route_cap(30, aspects=['4:3']),
            'route-z-fits': _route_cap(30)}
    caps.pop('route-veo31')
    resolved, changes = resolve_concept(concept, direction, caps)
    picked = {c['after'] for c in changes if c['rule'] == 'fitting_verified_capability'}
    assert picked == {'route-z-fits'}
    assert all(c.get('evidence') == ['route-z-fits'] for c in changes if c['rule'] == 'fitting_verified_capability')


def test_capabilities_still_ambiguous_after_route_evidence_stay_unresolved(lv):
    _, _, direction = lv
    concept = live()['concepts'][0]
    caps = {**CAPS, 'route-a': _route_cap(30), 'route-b': _route_cap(30)}
    caps.pop('route-veo31')
    resolved, changes = resolve_concept(concept, direction, caps)
    assert not [c for c in changes if c['rule'] == 'fitting_verified_capability']
    codes = {i['code'] for i in validate_concept(resolved, direction, capabilities=caps)['issues']}
    assert 'CAPABILITY' in codes      # left for the validator and the scoped repair, never guessed


class ReplayingGateway(ProviderGateway):
    """The first answer comes back instantly from the journal, as after a restart; its attempt keeps the
    provider latency recorded when it was really generated."""
    def __init__(self, transport, original_ms):
        super().__init__(transport); self.original_ms = original_ms
    async def call(self, endpoint, arguments, *, operation, **kw):
        if operation == 'plan.concepts':
            from core.providers import ProviderResult
            from core.schemas import ProviderAttempt
            att = ProviderAttempt(logical_id='l', operation=operation, endpoint=endpoint, state='succeeded',
                                  provider_request_id='r0', duration_ms=self.original_ms)
            await asyncio.sleep(0.05)   # reading the saved response: fast, but not zero
            return ProviderResult('succeeded', output=LIVE, request_id='r0', attempts=[att])
        return await super().call(endpoint, arguments, operation=operation, **kw)


@pytest.mark.parametrize('original_ms', [100_000, None])
def test_replayed_answer_is_admitted_on_its_original_provider_latency(lv, original_ms):
    """BUG-06: a cached/replayed first answer takes ~0 s locally; the next request is admitted on what the
    provider really took (or the full planning timeout when that is unknown), not on the replay time."""
    brief, refs, _ = lv
    transport = Scripted([message_edit()])
    p = asyncio.run(async_plan(brief=brief, gateway=ReplayingGateway(transport, original_ms),
                               deadline=Deadline.after(70), provider_authorized=True, planning_model='fixture/llm',
                               references=refs, capabilities=CAPS, duration_s=30))
    assert transport.calls == []        # 0.6 x 100 s (or x the timeout) cannot fit in 70 s - 10 s reserve
    log = p.creative_planning['planner_failure']['resolution']
    assert log['repair']['reason'] == 'no time for a bounded repair'
    expected = planner.PLANNING_TIMEOUT_S if original_ms is None else original_ms / 1000
    assert log['requests'][0]['duration_s'] == expected and log['requests'][0]['latency_source'] in (
        'provider_attempt', 'unknown_replay')


@pytest.mark.parametrize('assessment', ['excellent', {'originality': 9}, {'originality': 'high'}, [5, 5]])
def test_a_rewrite_with_a_malformed_assessment_never_costs_the_validated_concept(lv, assessment):
    """BUG-13: a critique rewrite that passes validate_concept but carries unusable advisory ratings made
    select_concept raise inside the comparison; the planner then treated it as the draft failing to compile."""
    _, _, direction = lv
    valid = apply_edits(resolve_concept(live()['concepts'][0], direction, CAPS)[0], message_edit()['edits'],
                        {'concept_fields': ['message'], 'shots': {}})[0]
    rewrite = {**copy.deepcopy(valid), 'assessment': assessment, 'central_idea': valid['central_idea'] + ' Sharper.'}
    p, _ = plan_with(lv, [{'concepts': [valid]}, {'concept': rewrite, 'comparison': {'evidence': []}}], critique=True)
    cp = p.creative_planning
    assert cp['planner_mode'] == 'bounded_competition' and cp['selected_concept']['name'] == valid['name']
    assert cp['planner_resolution']['compile_failures'] == []
    assert cp['critique']['state'] == 'rejected_rewrite'
