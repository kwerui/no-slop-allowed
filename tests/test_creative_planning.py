"""Deterministic pre-production regressions, never live artistic/model validation."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from agent.planner import read_brief,template_plan,plan_sync as plan,fallback_concept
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


def test_cr_016_fact_ids_survive_approved_source_order_changes(inputs):
    from creative.research import source_text_hash
    brief,_,_=inputs
    sources=[{'id':key,'text':text,'sha256':source_text_hash(text),'approval':'approved'}
        for key,text in [('a','An approved first source.'),('b','A second approved source.')]]
    a=ground_brief(brief,approved_sources=sources);b=ground_brief(brief,approved_sources=list(reversed(sources)))
    index=lambda d:{(f['source_id'],f['text']):f['id'] for f in d['facts']}
    assert index(a)==index(b)


def test_cr_016_fact_ids_are_brief_scoped_and_content_stable(inputs):
    from core.schemas import Brief
    brief,d,_=inputs
    revised=brief.model_copy(update={'text':brief.text+'\nA separately supplied final sentence.'})
    extended=ground_brief(revised)
    index=lambda direction:{(f['source_id'],f['text']):f['id'] for f in direction['facts']}
    assert all(index(extended)[key]==value for key,value in index(d).items())
    other=Brief(brief_id='different-campaign',path=brief.path,title=brief.title,text=brief.text)
    assert set(index(d).values()).isdisjoint(index(ground_brief(other)).values())


def test_cr_016_event_fixture_uses_fact_identity_instead_of_array_position(inputs):
    from creative.planning_examples import event_competition
    brief,d,_=inputs;d['facts']=[d['facts'][-1],*d['facts'][:-1]]
    response=event_competition(d)
    assert validate_concept(response['concepts'][0],d)['state']=='PASS'


def test_source_fact_ledger_cannot_override_its_original_span(inputs):
    from creative.research import source_text_hash
    brief,_,_=inputs;text='A separately approved contextual note.'
    d=ground_brief(brief,approved_sources=[{'id':'context','text':text,
        'sha256':source_text_hash(text),'approval':'approved'}]);c=fallback_concept(d)
    next(f for f in d['facts'] if f['source_id']=='context')['text']='Text never supplied in that source.'
    assert validate_concept(c,d)['state']=='FAIL'


def test_approved_discovery_is_bounded_relevant_and_does_not_infer_approval(inputs):
    from creative.research import discover_sources
    brief,_,_=inputs
    catalog=[{'id':str(i),'identities':[brief.title],'approval':'approved','provenance':'Authored catalog fixture'} for i in range(5)]
    catalog += [{'id':'unauthorized','identities':[brief.title],'approval':'unapproved','provenance':'MOCK'},
        {'id':'irrelevant','identities':['A different product'],'approval':'approved','provenance':'MOCK'}]
    selected,record=discover_sources(brief,list(reversed(catalog)))
    assert [s['id'] for s in selected]==['0','1','2'] and record['maximum_sources']==3
    assert discover_sources(brief,catalog,exclude_ids=['0'],limit=1)[1]['selected_ids']==['1']
    with pytest.raises(ValueError,match='64'):
        discover_sources(brief,catalog*10)


def test_research_uses_shared_child_deadline_and_distinguishes_failed_catalog(inputs,monkeypatch):
    import asyncio
    import creative.research as research
    from core.deadline import Deadline
    brief,_,_=inputs;observed=[]
    async def collect(sources,*,deadline):
        observed.append(deadline)
        return [sources[0]],[{'state':'NOT_VERIFIED','source_id':sources[1]['id'],'reason':'MOCK unavailable'}]
    monkeypatch.setattr(research,'collect_sources',collect)
    catalog=[{'id':'catalog','identities':[brief.title],'approval':'approved','provenance':'MOCK'}]
    deadline=Deadline.after(20)
    sources,_,discovery=asyncio.run(research.research_for(brief,sources=[{'id':'supplied','approval':'approved'}],catalog=catalog,deadline=deadline))
    assert sources[0]['id']=='supplied' and discovery['verified_ids']==[] and discovery['state']=='NOT_VERIFIED'
    assert observed[0].end_monotonic<=deadline.end_monotonic and observed[0].budget_s==12


def test_research_never_records_url_credentials_or_signed_queries(inputs):
    import asyncio
    from creative.research import collect_sources,source_text_hash
    from core.deadline import Deadline
    text='Approved inline context.';secret_url='https://user:secret@example.invalid/article?token=private#section'
    sources,_=asyncio.run(collect_sources([{'id':'source','approval':'approved','text':text,
        'sha256':source_text_hash(text),'url':secret_url}],deadline=Deadline.after(2)))
    assert sources[0]['url']=='https://example.invalid/article'
    assert 'secret' not in json.dumps(sources) and 'private' not in json.dumps(sources)


def test_w2_fallback_declares_intentional_silence_and_required_fact_coverage(inputs):
    brief,_,_=inputs
    p=template_plan(brief,seed=1)
    assert all(s.audio_intent=='silence' for s in p.shots)
    carried={fid for s in p.shots for o in s.overlays for fid in o.fact_ids}
    assert {f.fact_id for f in p.facts if f.required and not f.inferred} <= carried


def test_w2_permitted_brand_lettering_and_audio_intent_use_published_fields(inputs):
    from creative.planning import to_plan
    brief,direction,concept=inputs
    concept['shots'][0].update(permitted_text=[brief.title],audio_mode='music',audio_intent='Sparse instrumental music')
    chosen,selection=select_concept([concept],direction)
    p=to_plan(brief,chosen,direction,selection,1)
    assert p.shots[0].permitted_text==[brief.title] and p.shots[0].audio_intent=='music'
    assert p.shots[0].audio=='Sparse instrumental music'
    broken=p.model_copy(update={'shots':[p.shots[0].model_copy(update={'permitted_text':['Unapproved lettering']}),*p.shots[1:]]})
    with pytest.raises(ValueError,match='permitted_text'):
        ensure_generation_ready(broken,executor='modality-aware-v2')


@pytest.mark.parametrize('change',[{'audio_mode':'anything'},{'permitted_text':'Brand'}, {'permitted_text':['']}])
def test_w2_invalid_audio_or_lettering_is_rejected(inputs,change):
    _,direction,concept=inputs;concept['shots'][0].update(change)
    assert validate_concept(concept,direction)['state']=='FAIL'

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


def test_ag_005_worse_but_valid_critic_rewrite_is_retained_as_rejected(inputs):
    brief,_,concept=inputs
    concept['assessment']=dict.fromkeys(concept['assessment'],4)
    rewrite=deepcopy(concept);rewrite['name']='Less coherent revision'
    rewrite['assessment']['message_clarity']=1
    result=plan(brief=brief,planning_request=lambda **kw:{'concepts':[concept]},
        critic_request=lambda **kw:{'concept':rewrite,'reason':'I prefer this rewrite'})
    assert result.concept==concept['name']
    assert result.creative_planning['critique']['state']=='rejected_rewrite'


def test_cr_015_tampered_stored_instructions_cannot_pass_preflight(inputs):
    from core.schemas import thaw
    brief,_,_=inputs
    result=template_plan(brief,1)
    with pytest.raises(TypeError,match='immutable'):
        result.creative_planning['shots'][0]['instructions']['keyframe']='An unrelated unapproved product'
    data=thaw(result.creative_planning)
    data['shots'][0]['instructions']['keyframe']='An unrelated unapproved product'
    result=result.model_copy(update={'creative_planning':data})
    with pytest.raises(ValueError,match='instruction|metadata'):
        ensure_generation_ready(result,executor='modality-aware-v2')


def test_cr_029_inline_approved_source_must_match_approved_bytes(inputs):
    import hashlib
    brief,_,_=inputs
    source={'id':'brand-source','approval':'approved','text':'Altered brand facts',
            'sha256':hashlib.sha256(b'Original approved brand facts').hexdigest()}
    with pytest.raises(ValueError,match='hash|approved'):
        ground_brief(brief,approved_sources=[source])


def test_ag_005_ratings_alone_do_not_support_a_critic_rewrite(inputs):
    brief,_,concept=inputs;rewrite=deepcopy(concept)
    rewrite['name']='Unsupported self-rated improvement';rewrite['assessment']=dict.fromkeys(rewrite['assessment'],5)
    result=plan(brief=brief,planning_request=lambda **kw:{'concepts':[concept]},critic_request=lambda **kw:{'concept':rewrite})
    assert result.concept==concept['name'] and result.creative_planning['critique']['state']=='rejected_rewrite'


def test_ag_005_supported_nonregressing_advisory_rewrite_can_win(inputs):
    brief,_,concept=inputs;rewrite=deepcopy(concept)
    rewrite['name']='Clearer composition';rewrite['assessment']['message_clarity']=3
    before=concept['shots'][0]['composition'];after='Single headline with a generous quiet margin'
    rewrite['shots'][0]['composition']=after
    review={'concept':rewrite,'comparison':{'evidence':[{'dimension':'message_clarity','before':before,'after':after,'reason':'One focused hierarchy replaces competing elements'}]}}
    result=plan(brief=brief,planning_request=lambda **kw:{'concepts':[concept]},critic_request=lambda **kw:review)
    assert result.concept==rewrite['name'] and result.creative_planning['critique']['state']=='validated_rewrite'
    assert 'not_empirical' in result.creative_planning['critique']['quality_status']


def test_cr_029_normalized_source_hash_keeps_unicode_and_line_provenance(inputs):
    from creative.research import source_text_hash
    brief,_,_=inputs;text='Caf\u00e9 source\nExact amount: $4,000'
    source={'id':'source','approval':'approved','text':'Cafe\u0301 source\r\nExact amount: $4,000','sha256':source_text_hash(text)}
    direction=ground_brief(brief,approved_sources=[source])
    assert direction['sources'][-1]['text']==text
    assert any(f['text']=='Exact amount: $4,000' and f['source_id']=='source' for f in direction['facts'])


def test_ag_005_malformed_comparison_cannot_replace_a_valid_draft(inputs):
    brief,_,concept=inputs;rewrite=deepcopy(concept);rewrite['name']='Unverified rewrite'
    result=plan(brief=brief,planning_request=lambda **kw:{'concepts':[concept]},
        critic_request=lambda **kw:{'concept':rewrite,'comparison':['wrong response shape']})
    assert result.concept==concept['name']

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

def test_interchangeable_stock_idea_rejected_without_self_label(inputs):
    _,d,c=inputs;c['central_idea']='Dynamic montage of happy people'
    assert 'GENERIC_CONCEPT' in codes(c,d)

def test_multi_event_string_cannot_evade_action_limit(inputs):
    _,d,c=inputs;c['shots'][0]['subject_actions']=['The parts rise while fabric wraps them']
    assert 'COMPLEXITY' in codes(c,d)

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
    c['art_direction'].update(palette='outdoor finale in a market', materials='future cast-iron sculptures')
    c['shots'][0].update(palette='flat vector magenta',materials='paper cutout',atmosphere='deliberately graphical')
    c['shots'][0]['lighting']='hard studio spotlight'
    instructions=compile_instructions(c,c['shots'][0])
    assert 'hard studio spotlight' in instructions['keyframe'] and 'flat vector magenta' in instructions['keyframe']
    assert all(t not in instructions['keyframe'] for t in ('35mm film','skin texture','soft natural light','no logos','outdoor finale','cast-iron'))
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

def test_published_contracts_are_populated(inputs):
    from core.schemas import BriefFact,OverlaySpec
    brief,_,_=inputs; result=template_plan(brief,1)
    assert not result.is_legacy and all(s.intent_declared for s in result.shots)
    assert all(isinstance(f,BriefFact) for f in result.facts)
    assert any(f.value=='$4,000' and not f.inferred and f.required for f in result.facts)
    assert all(isinstance(o,OverlaySpec) for s in result.shots for o in s.overlays)
    assert result.objective_inferred and result.audience_inferred
    assert result.creative_planning['shared_contract_checkpoint']=='39bfb7517daa902a77f9364ab2ac1aaeaa08dc0b'

def test_shared_deadline_skips_critic_after_slow_concept(inputs):
    from core.deadline import Deadline
    brief,_,c=inputs; now=[0]; calls=[]
    deadline=Deadline.after(1,clock=lambda:now[0])
    def request(**kw):
        assert kw['deadline'] is deadline
        calls.append('concept'); now[0]=2; return {'concepts':[c]}
    result=plan(brief=brief,planning_request=request,critic_request=lambda **kw:calls.append('critic'),deadline=deadline)
    assert calls==['concept'] and result.creative_planning['critique']['state']=='skipped_no_time'

def test_expired_deadline_submits_nothing(inputs):
    from core.deadline import Deadline
    brief,_,_=inputs
    def forbidden(**kw):raise AssertionError('No request can start')
    result=plan(brief=brief,planning_request=forbidden,deadline=Deadline.after(0))
    assert result.planner=='agent-b:grounded_fallback'

def test_authored_event_competition_is_explicit_about_missing_inputs(inputs):
    from creative.planning_examples import event_competition
    brief,d,_=inputs; response=event_competition(d)
    result=plan(brief=brief,planning_request=lambda **kw:response)
    assert result.concept=='The brief is the stage'
    assert result.creative_planning['selection']['concepts'][1]['validation']['state']=='NOT_VERIFIED'
    assert result.creative_planning['selection']['concepts'][2]['validation']['state']=='FAIL'
    assert any(o.text=='$4,000' and o.fact_ids for s in result.shots for o in s.overlays)
    assert all(s.modality=='title_card' and s.motion_requirement=='none' for s in result.shots)

def test_fixture_reference_never_becomes_production_approved():
    from creative.planning_examples import fixture_reference,fixture_concept
    from creative.planning import to_plan
    brief=read_brief(ROOT/'creative/fixtures/planning_product.md'); ref=fixture_reference(ROOT)
    d=ground_brief(brief,references=[ref],duration_s=14)
    c=fixture_concept(d);chosen,selection=select_concept([c],d,purpose='offline_animatic')
    result=to_plan(brief,chosen,d,selection,1,purpose='offline_animatic')
    assert result.references[0].sha256==ref['sha256'] and not result.references[0].approved
    assert all(s.modality=='source_photo' and s.motion_requirement=='none' for s in result.shots)
    with pytest.raises(ValueError):ensure_generation_ready(result)

def test_v2_intent_cannot_bypass_preproduction_with_missing_metadata():
    p=Plan(brief_id='b',concept='c',format='ad',duration_s=2,shots=[Shot(shot_id='s1',duration_s=2,description='product',modality='generated_video',motion_requirement='subject')])
    with pytest.raises(ValueError,match='V2 intent'):ensure_generation_ready(p)

def test_explicit_objective_and_audience_are_supplied_not_inferred():
    from core.schemas import Brief
    brief=Brief(brief_id='b',path='b',title='Example',text='# Example\nA fictional example.\nObjective: Invite visitors\nAudience: Makers\nMessage: A fictional example\nEmotion: Curiosity')
    result=template_plan(brief,1)
    assert result.objective=='Invite visitors' and not result.objective_inferred
    assert result.audience=='Makers' and not result.audience_inferred
    assert result.creative_planning['direction']['desired_emotion']['status']=='SUPPLIED'

def test_source_photography_cannot_claim_readiness_without_source(inputs):
    _,d,c=inputs;c['shots'][0].update(modality='still_photography',use_source_reference=True)
    assert validate_concept(c,d)['state']=='NOT_VERIFIED'

def test_oversized_structured_response_is_bounded(inputs):
    brief,_,c=inputs;c['name']='x'*100_001
    assert plan(brief=brief,planning_request=lambda **kw:{'concepts':[c]}).planner=='agent-b:grounded_fallback'

def test_explicit_mandatory_copy_survives_fallback():
    from core.schemas import Brief
    brief=Brief(brief_id='b',path='b',title='Example',text='# Example\nA fictional object.\nMandatory text: MAKE A CHOICE')
    result=template_plan(brief,1)
    assert 'MAKE A CHOICE' in result.shots[-1].on_screen_text
    assert any(f.value=='MAKE A CHOICE' and f.required for f in result.facts)

def test_explicit_delivery_is_honored_without_extra_kwargs():
    from core.schemas import Brief
    brief=Brief(brief_id='b',path='b',title='Example',text='# Example\nA fictional object.\nDelivery: 15 seconds, 9:16')
    result=template_plan(brief,1)
    assert result.duration_s==15 and result.aspect_ratio=='9:16'

@pytest.mark.parametrize('field',['concept','art_direction','assessment'])
def test_malformed_structured_response_falls_back_once(inputs,field):
    brief,_,c=inputs
    if field=='concept':c='unstructured concept'
    else:c[field]='unstructured'
    calls=[]
    result=plan(brief=brief,planning_request=lambda **kw:(calls.append(1) or {'concepts':[c]}))
    assert calls==[1] and result.planner=='agent-b:grounded_fallback'


def test_cr011_real_selector_rejects_paraphrase_and_keeps_ready_representative(inputs):
    _, d, a = inputs
    b = deepcopy(a)
    b.update(name='Different wording', central_idea='Evidence is presented through a graphic sequence',
             story_logic='Visual panels alternate facts with the advertised identity')
    b['art_direction']['palette'] = 'blue'
    _, review = select_concept([a, b], d)
    assert review['concepts'][1]['validation']['state'] == 'FAIL'
    assert review['concepts'][1]['duplicate_evidence']['source'] == 'ordered_visual_beats'
    bad = deepcopy(a)
    bad['generic'] = True
    selected, _ = select_concept([bad, b], d)
    assert selected['name'] == b['name']


def test_cr011_existing_planner_response_binds_pair_review_to_selected_alternatives(inputs):
    brief, d, a = inputs
    b = deepcopy(a)
    b.update(name='Paraphrased graphic study', central_idea='A series of visual evidence panels',
             story_logic='Alternate the evidence and the identity without a forced ending')
    b['shots'][0]['keyframe'] = 'A graphic canvas with an empty area for deliberate lettering'
    b['shots'][1]['keyframe'] = 'A quiet graphic surface with room for exact deterministic words'
    pair = {'left_index': 0, 'right_index': 1, 'verdict': 'duplicate',
            'left_mechanism': a['story_logic'], 'right_mechanism': b['story_logic'],
            'left_visual': [{'shot_index': i, 'quote': a['shots'][i]['keyframe']} for i in (0, 1)],
            'right_visual': [{'shot_index': i, 'quote': b['shots'][i]['keyframe']} for i in (0, 1)],
            'reason': 'Both use the same alternating factual graphic study.'}
    calls = []
    def request(**kw):
        calls.append(kw)
        return {'concepts': [a, b], 'pair_reviews': [pair]}
    result = plan(brief=brief, planning_request=request)
    assert len(calls) == 1
    selection = result.creative_planning['selection']
    assert selection['concepts'][1]['duplicate_evidence']['source'] == 'planner_semantic_advisory'
    assert b['name'] not in result.alternatives


def test_cr012_actual_selector_can_choose_feasible_original_alternative(inputs):
    _, d, generic = inputs
    original = deepcopy(generic)
    original.update(name='A deliberate alternative', central_idea='An abstract frame changes scale between facts',
                    narrative_device='scale_contrast', story_logic='Alternate large and small factual fields')
    original['shots'][0]['keyframe'] = 'A small paper rectangle surrounded by dark space'
    generic['assessment'].update(brand_specificity=4, originality=1, message_clarity=4,
                                 visual_storytelling=4, emotional_potential=3, technical_feasibility=5)
    original['assessment'].update(brand_specificity=4, originality=5, message_clarity=4,
                                  visual_storytelling=4, emotional_potential=3, technical_feasibility=3)
    assert validate_concept(original, d)['preproduction_ready']
    winner, _ = select_concept([generic, original], d)
    assert winner['name'] == original['name']
    original['shots'][0]['requires_exact_identity'] = True
    winner, _ = select_concept([generic, original], d)
    assert winner['name'] == generic['name']
def test_ag006_planner_price_is_bound_to_exact_model_and_payload(tmp_path,monkeypatch):
    import json
    import pytest
    from agent.planner import _planning_request_cost

    path=tmp_path/'creative.json'
    path.write_text(json.dumps({'pricing':{'planning':{'usd':.03,'source':'OFFLINE TEST',
        'endpoint':'mock/planning','unit':'request_upper_bound','basis':'conservative_request_upper_bound',
        'model':'mock/model','max_output_tokens':9000,'max_input_bytes':12}}}))
    monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(path))
    args={'model':'mock/model','max_tokens':9000,'system_prompt':'fixture','prompt':'é'}
    assert _planning_request_cost(endpoint='mock/planning',arguments=args)==.03
    assert _planning_request_cost(endpoint='mock/planning',arguments={**args,'model':'different'}) is None
    with pytest.raises(ValueError,match='price envelope'):
        _planning_request_cost(endpoint='mock/planning',arguments={**args,'prompt':'é'*4})


def test_year_guard_ignores_digits_inside_identifiers_but_still_rejects_invented_years():
    # Reproduced defect: this brief's grounded fact id is fact_c927...1892...; the guard read the hash as a year
    # and refused every concept that cites the fact.
    from core.schemas import Brief
    path=ROOT/'briefs/hidden/louis-vuitton.md'
    brief=Brief(brief_id='lv',path='briefs/hidden/louis-vuitton.md',title='Louis Vuitton',
                text=path.read_text(encoding='utf-8'))
    d=ground_brief(brief,duration_s=30)
    c=fallback_concept(d)
    assert any('1892' in f['id'] for f in d['facts']) and '1892' not in path.read_text(encoding='utf-8')
    assert 'UNSUPPORTED_FACT' not in codes(c,d)
    assert template_plan(brief,0,duration_s=30).duration_s==30
    c['central_idea']+=' Since 1892.'
    assert 'UNSUPPORTED_FACT' in codes(c,d)


def test_an_approved_score_runs_under_every_shot():
    from agent.planner import score_whole_film
    from creative.planning import ensure_generation_ready, instructions_for
    brief=read_brief(ROOT/'briefs/hidden/louis-vuitton.md')
    p=template_plan(brief,0,duration_s=30)
    assert {s.audio_intent for s in p.shots}=={'silence'}
    scored=score_whole_film(p)
    assert {s.audio_intent for s in scored.shots}=={'music'} and scored.creative_planning['soundtrack']['rule']
    assert [s.shot_id for s in scored.shots]==[s.shot_id for s in p.shots] and scored.duration_s==30
    ensure_generation_ready(scored,executor='modality-aware-v2')
    assert {instructions_for(scored,s)['audio']['mode'] for s in scored.shots}=={'music'}
