"""Replay of the actual live Louis Vuitton planner answer (fal request 01a23e16, claude-sonnet-5.5, 2026-12-03).

The live answer was rejected by validation while the offline rehearsal substitute passed: the substitute was
hand-written with the validator's exact-match keys, which the planning request never told the model.
"""
import asyncio
import copy
import json
from pathlib import Path

import pytest
from PIL import Image

from agent.planner import SYSTEM, _direction, _parse, plan as async_plan, planning_contract, read_brief
from core.deadline import Deadline
from core.providers import ProviderGateway, TransportResult
from creative.experiments.production_config import ACTIONS, CAMERA_MOVES
from creative.media import digest
from creative.planning import validate_concept

ROOT = Path(__file__).resolve().parents[1]
LIVE = json.loads((ROOT / 'tests/fixtures/lv-live-planner-01a23e16.json').read_text(encoding='utf-8-sig'))
REF_IDS = ('lv-trunk', 'lv-bag', 'lv-leather', 'lv-shoe')
CAPS = {'route-veo31': {'state': 'VERIFIED', 'evidence_ref': 'fixture', 'modalities': ['generative_motion'],
                        'actions': ACTIONS, 'camera_moves': CAMERA_MOVES},
        'graphics-fade-in': {'state': 'VERIFIED', 'evidence_ref': 'fixture', 'modalities': ['deterministic_graphics'],
                             'actions': ['fade_in'], 'camera_moves': ['hold']}}


@pytest.fixture
def lv(tmp_path):
    refs = []
    for i, rid in enumerate(REF_IDS):
        p = tmp_path / f'{rid}.png'; Image.new('RGB', (16, 9), (40 * i, 30, 20)).save(p)
        refs.append({'id': rid, 'path': str(p), 'sha256': digest(p), 'kind': 'other', 'provenance': 'fixture',
                     'approval': 'approved', 'allowed_uses': ['production']})
    brief = read_brief(ROOT / 'briefs/hidden/louis-vuitton.md')
    return brief, refs, _direction(brief, {'references': refs, 'duration_s': 30})


def live_concepts():
    return _parse(LIVE['output'])['concepts']


def with_contract(concept, contract):
    """Only the machine-contract fields the request now states; creative content is untouched."""
    c = copy.deepcopy(concept); ident = contract['identity']; sentence = contract['quantity_statements'][0]
    c['art_direction']['identity'] = ident
    c['message'] = c['message'].replace(
        'Louis Vuitton is a French fashion house founded in Paris in 1854 as a trunk maker, and its',
        sentence[:-1] + '. Its')
    for claim in c['claims']:
        if '1854' in claim['text']: claim['text'] = sentence
    for s in c['shots']:
        s['subject_identity'] = ident
        if s['modality'] == 'generative_motion': s['capability_id'] = 'route-veo31'
        if s['permitted_fallback'] == 'hold_as_designed' and (s['subject_actions'] or s['camera_movement'] != 'hold'):
            s['permitted_fallback'] = 'retry_same_stage'
        for o in s.get('overlays', []):
            if '1854' in o['text']: o['text'] = sentence
    return c


def test_actual_live_answer_fails_only_on_contract_fields_the_request_never_stated(lv):
    _, _, direction = lv
    contract = planning_contract(direction)
    assert contract['identity'] == 'Louis Vuitton'
    assert contract['quantity_statements'] == ['A French fashion house founded in Paris in 1854 as a trunk maker.']
    for concept in live_concepts():
        codes = {i['code'] for i in validate_concept(concept, direction, capabilities=CAPS)['issues']}
        assert codes == {'ART_IDENTITY', 'SHOT_IDENTITY', 'CAPABILITY', 'FALLBACK', 'UNSUPPORTED_FACT', 'OVERLAY_FACT'}
        fixed = validate_concept(with_contract(concept, contract), direction, capabilities=CAPS)
        assert fixed['state'] == 'PASS' and fixed['issues'] == []


def test_system_prompt_states_every_contract_rule_the_live_answer_broke():
    for rule in ('contract.identity', 'subject_identity', 'art_direction.identity', 'capability_id',
                 'hold_as_designed only', 'contract.quantity_statements', '#RRGGBB'):
        assert rule in SYSTEM


class Scripted:
    """Fake fal router: returns the scripted planner answers in order and records each request."""
    paid = False; supports_cancel = True
    def __init__(self, outputs): self.outputs, self.calls = list(outputs), []
    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, arguments)); return str(len(self.calls))
    async def result(self, endpoint, request_id):
        return TransportResult({'output': json.dumps(self.outputs[int(request_id) - 1])}, actual_model='fixture')
    async def cancel(self, endpoint, request_id): return True


def plan_with(lv, outputs, seconds=400):
    brief, refs, _ = lv
    transport = Scripted(outputs)
    p = asyncio.run(async_plan(brief=brief, gateway=ProviderGateway(transport), deadline=Deadline.after(seconds),
                               provider_authorized=True, planning_model='fixture/llm', critique=False,
                               references=refs, capabilities=CAPS, duration_s=30))
    return p, transport


def test_request_carries_exact_contract_and_one_repair_with_validator_issues_yields_a_real_concept(lv):
    _, _, direction = lv
    good = {'concepts': [with_contract(live_concepts()[0], planning_contract(direction))]}
    p, transport = plan_with(lv, [{'concepts': live_concepts()}, good])
    assert [a['prompt'] and json.loads(a['prompt']).get('contract') for _, a in transport.calls] == \
        [planning_contract(direction)] * 2
    repair = json.loads(transport.calls[1][1]['prompt'])
    assert repair['previous_answer']['concepts'][0]['name'] == 'The Same Clasp'
    assert {i['code'] for c in repair['validation_issues'] for i in c['issues']} >= {'SHOT_IDENTITY', 'CAPABILITY'}
    assert p.creative_planning['planner_mode'] == 'bounded_competition'
    assert p.creative_planning['selected_concept']['name'] == 'The Same Clasp'
    assert p.planner == 'gateway:openrouter/router'


def test_repair_is_bounded_to_one_and_rejected_answers_are_kept_whole(lv):
    p, transport = plan_with(lv, [{'concepts': live_concepts()}] * 3)
    assert len(transport.calls) == 2
    failure = p.creative_planning['planner_failure']
    assert p.creative_planning['planner_mode'] == 'grounded_fallback'
    assert [f['attempt'] for f in failure['rejected_responses']] == ['plan.concepts', 'plan.repair']
    first = failure['rejected_responses'][0]
    assert first['response']['concepts'][0]['name'] == 'The Same Clasp'
    assert any(i['code'] == 'ART_IDENTITY' for i in first['issues'][0]['issues'])


def test_no_repair_is_started_without_time_for_it(lv):
    p, transport = plan_with(lv, [{'concepts': live_concepts()}] * 2, seconds=60)
    assert len(transport.calls) == 1
    assert [f['attempt'] for f in p.creative_planning['planner_failure']['rejected_responses']] == ['plan.concepts']
