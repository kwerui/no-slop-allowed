"""Deterministic pre-production regressions, never live artistic/model validation."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from agent.planner import read_brief,template_plan,plan,fallback_concept
from creative.planning import ground_brief,validate_concept,select_concept,compile_instructions,reference_state,ensure_generation_ready,digest
from creative import _shot_prompt,_motion_prompt
from core.schemas import Plan,Shot,NextAction

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def inputs():
    brief=read_brief(ROOT/'briefs/hidden/no-slop-allowed.md')
    direction=ground_brief(brief)
    return brief,direction,fallback_concept(direction)

def codes(concept,direction,**kw):
    return {i['code'] for i in validate_concept(concept,direction,**kw)['issues']}

def test_supplied_facts_have_exact_spans_and_assumptions(inputs):
    _,d,_=inputs
    for fact in d['facts']:
        source=next(s['text'] for s in d['sources'] if s['id']==fact['source_id'])
        assert source[fact['start']:fact['end']]==fact['text']
    assert '$4,000' in d['mandatory_copy']
    assert d['audience']['status']=='INFERRED'
    assert d['desired_emotion']['status']=='CREATIVE_ASSUMPTION'

@pytest.mark.parametrize('wrong',['£4,000','$40,000','€4,000'])
def test_wrong_currency_or_price_rejected(inputs,wrong):
    _,d,c=inputs
    c['shots'][-1]['overlays'][0]['text']=wrong
    assert {'CURRENCY','MANDATORY_COPY'}<=codes(c,d)

@pytest.mark.parametrize('text',['Award-winning product','waterproof','endorsed by a celebrity','2027'])
def test_unsupported_facts_rejected(inputs,text):
    _,d,c=inputs
    c['claims']=[{'text':text,'fact_id':d['facts'][0]['id']}]
    assert 'UNSUPPORTED_FACT' in codes(c,d)

def test_critic_cannot_change_prize(inputs):
    brief,_,c=inputs; calls=[]; wrong=deepcopy(c)
    wrong['shots'][-1]['overlays'][0]['text']='£4,000'
    result=plan(brief=brief,planning_request=lambda **kw:(calls.append('concept') or {'concepts':[c]}),
                critic_request=lambda **kw:(calls.append('critic') or {'concept':wrong}))
    assert calls==['concept','critic']
    assert result.creative_planning['critique']['state']=='rejected_rewrite'
    assert '$4,000' in result.shots[-1].on_screen_text

def test_bounded_requests_not_key_triggered(inputs,monkeypatch):
    brief,_,_=inputs
    monkeypatch.setenv('FAL_KEY','not-a-real-key')
    assert plan(brief=brief).creative_planning['planner_mode']=='grounded_fallback'
    def forbidden(**kw): raise AssertionError('No request in offline mode')
    plan(brief=brief,offline=True,planning_request=forbidden)

def test_four_concepts_rejected(inputs):
    _,d,c=inputs
    with pytest.raises(ValueError,match='1..3'):select_concept([c]*4,d)

def test_duplicate_palette_variants_rejected(inputs):
    _,d,c=inputs; alt=deepcopy(c); alt['name']='Blue version'; alt['art_direction']['palette']='blue'
    _,review=select_concept([c,alt],d)
    assert review['concepts'][1]['validation']['state']=='FAIL'
    assert 'DUPLICATE_CONCEPT' in {i['code'] for i in review['concepts'][1]['validation']['issues']}

def test_generic_concept_rejected(inputs):
    _,d,c=inputs;c['generic']=True
    assert 'GENERIC_CONCEPT' in codes(c,d)

def test_feasibility_beats_novelty(inputs):
    _,d,c=inputs; impossible=deepcopy(c)
    impossible['name']='Underwater assembly'; impossible['central_idea']='Assemble a machine under water'
    impossible['assessment']=dict.fromkeys(c['assessment'],5)
    impossible['shots'][0]['subject_actions']=['levitate six parts','assemble machine']
    chosen,_=select_concept([impossible,c],d)
    assert chosen['name']==c['name']

def test_still_cannot_perform_action(inputs):
    _,d,c=inputs; c['shots'][0].update(modality='still_photography',subject_actions=['rotate'])
    assert 'MODALITY' in codes(c,d)

def test_missing_identity_reference_is_unverified(inputs):
    _,d,c=inputs; c['shots'][0]['requires_exact_identity']=True
    v=validate_concept(c,d)
    assert v['state']=='NOT_VERIFIED' and not v['generation_ready']
    assert 'REFERENCE_MISSING' in codes(c,d)

def test_reference_hash_and_permission(tmp_path):
    p=tmp_path/'reference.bin';p.write_bytes(b'fixture')
    r={'path':str(p),'sha256':digest(p),'approval':'approved','allowed_uses':['offline_animatic']}
    assert reference_state(r)[0]=='NOT_VERIFIED'
    assert reference_state(r,purpose='offline_animatic')[0]=='PASS'
    p.write_bytes(b'changed')
    assert reference_state(r,purpose='offline_animatic')[0]=='FAIL'

def test_required_motion_cannot_fallback_to_still(inputs):
    _,d,c=inputs; c['shots'][0].update(modality='generative_motion',subject_actions=['rotate'],permitted_fallback='hold_as_designed')
    assert 'FALLBACK' in codes(c,d)

def test_unknown_model_capability_not_claimed(inputs):
    _,d,c=inputs; c['shots'][0].update(modality='generative_motion',subject_actions=['rotate'],permitted_fallback='fail')
    assert validate_concept(c,d)['state']=='NOT_VERIFIED'

def test_exact_overlay_and_total_duration(inputs):
    _,d,c=inputs
    assert validate_concept(c,d)['state']=='PASS'
    c['shots'][0]['duration_s']=7
    assert 'TOTAL_DURATION' in codes(c,d)

def test_wrong_entity_or_off_category_subject_rejected(inputs):
    _,d,c=inputs;c['shots'][1]['subject_identity']='camera equipment'
    assert 'SHOT_IDENTITY' in codes(c,d)

def test_readable_generated_interface_rejected(inputs):
    _,d,c=inputs;c['shots'][0].update(modality='still_photography',keyframe='Laptop screen shows readable code text')
    assert 'GENERATED_TEXT' in codes(c,d)

def test_prompt_art_direction_not_overridden(inputs):
    _,_,c=inputs
    c['art_direction'].update(palette='flat vector magenta',materials='paper cutout',atmosphere='deliberately graphical')
    c['shots'][0]['lighting']='hard studio spotlight'
    instructions=compile_instructions(c,c['shots'][0])
    assert 'hard studio spotlight' in instructions['keyframe'] and 'flat vector magenta' in instructions['keyframe']
    assert all(t not in instructions['keyframe'] for t in ('35mm film','skin texture','soft natural light','no logos'))
    assert instructions['motion']==''
    assert '$4,000' not in instructions['keyframe']

def test_existing_adapter_separates_feedback_and_motion():
    p=Plan(brief_id='b',concept='c',format='ad',duration_s=2,style='flat vector hard spotlight',shots=[])
    s=Shot(shot_id='s1',duration_s=2,description='product on a plinth',camera='locked')
    action=NextAction(route_to='creative',targets=['s1'],instructions='Keep the product stationary')
    assert 'skin texture' not in _shot_prompt(p,s,None)
    assert 'Keep the product stationary' in _motion_prompt(p,s,action)
    assert 'smooth natural motion' not in _motion_prompt(p,s,action)

def test_no_forced_three_act_or_cta(inputs):
    brief,d,c=inputs;c['shots']=c['shots'][:2]
    for s in c['shots']:s['duration_s']=6
    c['shots'][1]['overlays'].append({'text':'$4,000','role':'factual','fact_id':d['facts'][1]['id']})
    assert validate_concept(c,d)['state']=='PASS'
    assert len(plan(brief=brief,planning_request=lambda **kw:{'concepts':[c]}).shots)==2

def test_legacy_plan_compatibility_all_supplied_briefs():
    for path in [*ROOT.glob('briefs/*.md'),*ROOT.glob('briefs/hidden/*.md')]:
        result=template_plan(read_brief(path),1)
        assert isinstance(result,Plan) and result.duration_s==12
        assert Plan.model_validate(result.model_dump()).shots
        assert sum(s.duration_s for s in result.shots)==12

def test_animatic_not_implicitly_executable(inputs):
    brief,_,_=inputs
    result=template_plan(brief,1,purpose='offline_animatic')
    with pytest.raises(ValueError,match='not authorized'):ensure_generation_ready(result)

def test_invalid_model_output_falls_back_without_retry(inputs):
    brief,_,_=inputs;calls=[]
    result=plan(brief=brief,planning_request=lambda **kw:(calls.append(1) or '{bad json'))
    assert calls==[1] and result.creative_planning['planner_mode']=='grounded_fallback'
