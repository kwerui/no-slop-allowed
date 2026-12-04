"""Grounded bounded creative competition; existing Core Plan, no provider clients.

Agent A's caller owns request admission/deadline/cancellation. Missing execution
contract yields a labelled grounded fallback rather than key-triggered spending.
"""
from __future__ import annotations
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from core.schemas import Brief
from core.deadline import DeadlineExceeded
from creative.planning import ConceptSelectionError, compile_instructions, ground_brief, select_concept, to_plan, validate_concept

SYSTEM = """Return JSON {concepts:[...],pair_reviews:[...]} with 1..3 distinct advertising ideas.
Within this same bounded response, compare each unordered concept pair (at most three):
{left_index,right_index,verdict: duplicate|distinct|uncertain,reason,left_mechanism,right_mechanism,
left_visual:[{shot_index,quote},{shot_index,quote}],right_visual:[{shot_index,quote},{shot_index,quote}]}.
Use zero-based indices. Mechanism quotes must be literal spans of each concept's central_idea,
narrative_device or story_logic. Visual quotes must be literal keyframe spans from two ordered
shots per concept. Quotes 8..400 characters; reason <=500 characters. Compare actual narrative
mechanisms and visual progression, not wording, colour or palette alone. If uncertain, say so.
Never treat these advisory comparisons as measured originality or audience preference.
Use the supplied fact ledger; never invent prices, currency, specifications, awards or endorsements.
Copy direction.advertised_identity verbatim into advertised_identity, art_direction.identity,
and every shot's subject_identity. Describe visual subject variations in subject and keyframe instead.
Each concept: name, advertised_identity, central_idea, narrative_device, story_logic, message,
emotional_intent, brand_fact_ids, claims [{text,fact_id}], production_complexity,
art_direction {identity,palette,materials,lighting,composition,camera_language,typography,continuity,atmosphere},
art_direction may also contain rendering {background,text_color,fit:contain|cover,box_opacity,
caption_max_frac,end_card_max_frac,min_frac,title_safe,max_lines,overlay_size_scale,overlay_y_fraction,font_id}.
Use exact #RRGGBB colors and bounded typography controls when deterministic realization matters.
Omit optional controls unless needed. rendering accepts only the named keys, with fit contain or cover,
title_safe .5..1, box_opacity 0..1, max_lines 1..8 (integer), caption_max_frac and end_card_max_frac .01.. .3,
min_frac .001.. .3 (no greater than either maximum), overlay_size_scale .5..2, and overlay_y_fraction .1.. .9.
Do not put typography prose, alignment, font names, size in pixels or camera parameters in rendering.
Only select a font_id if explicitly supplied as an approved configured option; never invent a font approval or path.
assessment {brand_specificity,originality,message_clarity,emotional_potential,visual_storytelling,technical_feasibility} (0..5 advisory),
shots (2..8). Each shot: shot_id,narrative_purpose,subject,subject_identity,brand_link,fact_ids,
modality (generative_motion|still_photography|deterministic_graphics|source_footage),subject_actions (0..1),
camera_movement,composition,lighting,reference_ids,requires_exact_identity,duration_s,end_state,keyframe,
audio_intent (description),audio_mode (music|voice|sound|silence|unspecified),
permitted_text (exact approved lettering allowed inside generated imagery; otherwise []),
complexity (1..2),permitted_fallback (fail|retry_same_stage|hold_as_designed),
overlays [{text,role: factual|brand|creative_label,fact_id?}]. Sum shot durations to delivery exactly.
Every shot lasts .5 to 8 seconds. Use literal hold for a still or static title card.
Use hold_as_designed only when no subject or camera motion is required.
Every generative_motion shot needs capability_id from the supplied capabilities map. Copy its
supported camera_movement and subject_actions values exactly; describe the specific staging and
visible change in keyframe and end_state. Use only approved reference IDs from direction.references.
For adjoining shots declare continuity_from_previous {mode:same_identity|continuous_action|intentional_discontinuity,
expectation:visible requirement}; omit on the first shot. Intentional montage needs no match-cut.
Optional shot.rendering: transition_in is cut (default) or {type:dissolve,duration_s} (at most 1s).
When render_canvas is supplied, explicit graphics may contain up to eight {type:rectangle_fade_in,
box_xywh:[x,y,width,height],color:#RRGGBB,start_s,end_s,fade_s}; use integer canvas pixels, even positive
width/height and at least two frames per fade. Never force graphics/transitions onto every shot.
Overlay animation may be {type:fade_in,duration_s}, fitting its exact visible interval.
Do not invent protected-region boxes, source hashes or usable video handles. Missing evidence stays unavailable.
Facts and factual overlays must be literal source spans. Keep every mandatory copy item exact.
For dates, prices, quantities and specifications, retain the whole source sentence establishing
the entity, relation and value. Omit optional quantitative copy if that source sentence is unsuitable.
Keyframes describe START images; motion describes change to a visible end state.
Never request generated readable interfaces/text. Required lettering is deterministic.
Reference/capability gaps stay unverified. No forced hook/reveal/CTA or universal photographic style.
Hard feasibility and grounded facts are non-negotiable. Among eligible concepts compare originality, brand specificity, clarity and storytelling; do not always choose the easiest or force novelty. References guide, not copy, ads.
MACHINE CONTRACT (exact-match checks; describe looks and subjects in the other fields, never here):
advertised_identity, art_direction.identity and EVERY shot.subject_identity are the binding key: copy
contract.identity character for character. Every generative_motion or source_footage shot, and any
deterministic_graphics shot that moves, sets capability_id to one key of capabilities whose modalities
contain the shot modality, whose actions contain each subject_actions item verbatim and whose camera_moves
contain camera_movement verbatim; without a fitting key, choose another modality. hold_as_designed only
when subject_actions is [] and camera_movement is hold. Any year, price or quantity, anywhere (message,
claims, overlays, keyframes, prose), must be a whole sentence copied verbatim from contract.quantity_statements
(a claim or factual overlay may instead be the bare number); otherwise leave the number out.
rendering: background/text_color exactly #RRGGBB, fit contain|cover, box_opacity 0..1, title_safe .5..1,
caption_max_frac/end_card_max_frac .01..0.3, min_frac .001..0.3 and not above either max, overlay_size_scale .5..2,
overlay_y_fraction .1..0.9, max_lines integer 1..8; omit rendering keys you do not need.
"""

REPAIR_MIN_S = 90.0   # a live Sonnet planning answer took 95-106 s; do not start a repair that cannot finish
REPAIR = """
Your previous planning answer failed deterministic validation. Return the same JSON shape
{concepts,pair_reviews}, keeping each concept's creative idea, story and shots, and change only what the
listed issues require. Obey the machine contract exactly."""


def planning_contract(direction):
    """Exact values the validator binds to, sent with every planning request (not left for the model to guess)."""
    from creative.claim_context import collect_quantity_evidence
    return {'identity':direction['advertised_identity'],
            'quantity_statements':[e.statement for e in collect_quantity_evidence(direction)],
            'mandatory_copy':list(direction['mandatory_copy'])}


def concept_issues(concepts, direction, *, capabilities=None, purpose='production'):
    """Full validator issues per concept, kept in the trace and fed back to one bounded repair request."""
    if not isinstance(concepts,list):return [{'index':None,'issues':[{'code':'SHAPE','message':'concepts must be a list'}]}]
    out=[]
    for i,c in enumerate(concepts[:3]):
        try:v=validate_concept(c,direction,capabilities=capabilities,purpose=purpose)['issues']
        except (ValueError,TypeError,KeyError,AttributeError) as exc:v=[{'code':'SHAPE','message':str(exc)}]
        out.append({'index':i,'name':c.get('name') if isinstance(c,dict) else None,
                    'issues':[{k:x.get(k) for k in ('code','state','message','shot_id')} for x in v]})
    return out


SLOP = """Review brand specificity, originality, clarity, emotional potential, storytelling,
feasibility, references and complexity. Return JSON {concept: revised_concept,reason: str},
or {reason: str} to retain the draft. Use the draft's structure and source facts. Do not change
mandatory currency/claims or introduce readable generated interfaces or complex transformations.
The machine contract fields (identity keys, capability_id, verbatim quantity sentences) stay exact.
Keep intentional photography/graphics when appropriate. One bounded review, no recursive agents.
For a rewrite also return comparison:{evidence:[{dimension,before,after,reason}]}.
Use the existing six assessment dimensions. Before/after must quote different literal parts of the
original/rewrite that support an improvement. Ratings alone are not evidence. Preserve a draft when
there is no supported improvement or a rubric dimension regresses. These are advisory craft judgments,
never measured audience response or real generation-quality evidence.
"""

def read_brief(path: str | Path) -> Brief:
    p=Path(path); text=p.read_text(encoding='utf-8')
    title=next((s.lstrip('# ').strip() for s in text.splitlines() if s.startswith('#')),p.stem)
    match=re.search(r'URL:\s*(\S+)',text)
    return Brief(brief_id=p.stem,path=str(path),title=title,url=match.group(1) if match else None,text=text.strip())

def _parse(raw):
    if isinstance(raw,dict):
        if len(json.dumps(raw,allow_nan=False))>100_000:raise ValueError('Planning object exceeds bounded size')
        return raw
    if not isinstance(raw,str) or len(raw)>100_000: raise ValueError('Bounded JSON response required')
    text=raw.strip()
    if text.startswith('```'):
        text=re.sub(r'^```(?:json)?\s*','',text); text=re.sub(r'\s*```$','',text)
    value=json.loads(text)
    if not isinstance(value,dict): raise ValueError('Object response required')
    return value

def fallback_concept(direction):
    """Factual card fallback; never disguise generic generation as original art direction."""
    identity=direction['advertised_identity']; facts=direction['facts']
    message=direction['central_message']['value']
    body=[f for f in facts if f['text']!=identity]
    matching=[f for f in body if message in f['text']]
    first=min(matching or body or facts,key=lambda f:(len(f['text']),f['id']))
    phrase=first['text'].split('. ')[0]
    if len(phrase)>105: phrase=phrase[:105].rsplit(' ',1)[0]
    copy=[identity,phrase,'From the supplied brief','\n'.join(direction['mandatory_copy'])]
    roles=['brand','factual','creative_label','creative_label']
    purposes=['Identify advertised entity','Present supplied category fact','Separate evidence from inference','Resolve factual proposition']
    shots=[]
    for i in range(4):
        shots.append({'shot_id':f's{i+1}','narrative_purpose':purposes[i],
            'subject':f'Typographic study of {identity}','subject_identity':identity,'brand_link':first['text'],'fact_ids':[first['id']],
            'modality':'deterministic_graphics','subject_actions':[],'camera_movement':'hold',
            'composition':'Large type, generous negative space','lighting':'Flat graphic treatment',
            'reference_ids':[],'requires_exact_identity':False,'duration_s':direction['delivery']['duration_s']/4,
            'end_state':'Factual card remains readable throughout','keyframe':'Graphic field reserved for deterministic type',
            'audio_intent':'Intentional silence; no sound design supplied','audio_mode':'silence',
            'permitted_text':[],'complexity':1,'permitted_fallback':'hold_as_designed',
            'overlays':[{'text':copy[i],'role':roles[i],**({'fact_id':first['id']} if i==1 else {})}]})
    return {'name':f'{identity} — factual typographic study','advertised_identity':identity,
        'central_idea':f'One supplied fact about {identity} occupies the frame without invented imagery',
        'narrative_device':'typographic_argument','story_logic':'Alternate identity and evidence; no forced CTA',
        'message':direction['central_message']['value'],'emotional_intent':'Clarity',
        'brand_fact_ids':[first['id']],'claims':[{'text':phrase,'fact_id':first['id']}],
        'production_complexity':'low; factual fallback, not a finished creative concept',
        'art_direction':{'identity':identity,'palette':'ink and warm white','materials':'flat graphic fields',
            'lighting':'flat graphic','composition':'large type and negative space','camera_language':'held cards',
            'typography':'clear factual hierarchy','continuity':'one type family and stable margins','atmosphere':'restrained clarity'},
        'assessment':dict.fromkeys(('brand_specificity','originality','message_clarity','emotional_potential','visual_storytelling','technical_feasibility'),2),
        'shots':shots}

def _direction(brief, kw):
    return ground_brief(brief,references=kw.get('references',()),approved_sources=kw.get('approved_sources',()),
        duration_s=kw.get('duration_s'),aspect_ratio=kw.get('aspect_ratio'))

def template_plan(brief: Brief, seed: int, **kw):
    direction=_direction(brief,kw); concept=fallback_concept(direction)
    chosen,selection=select_concept([concept],direction,purpose=kw.get('purpose','production'))
    result=to_plan(brief,chosen,direction,selection,seed,purpose=kw.get('purpose','production'))
    return result.model_copy(update={'planner':'agent-b:grounded_fallback','creative_planning':{**result.creative_planning,'planner_mode':'grounded_fallback',
        'production_status':'DEGRADED_DIAGNOSTIC',
        'limitations':['Factual previsualization only; no artistic originality or live quality claim']}})


def supported_rewrite(original,rewrite,review,direction,**kwargs):
    """Compare through the same bounded rubric, without treating self-ratings as proof."""
    _,before=select_concept([original],direction,**kwargs)
    _,after=select_concept([rewrite],direction,**kwargs)
    old,new=before['concepts'][0],after['concepts'][0]
    old_scores,new_scores=old['advisory_ratings'],new['advisory_ratings']
    if any(new_scores[key]<old_scores[key] for key in old_scores):
        return False,'Rewrite regresses an existing advisory rubric dimension'
    improved={key for key in old_scores if new_scores[key]>old_scores[key]}
    if not old['validation']['preproduction_ready'] and new['validation']['preproduction_ready']:
        improved.add('technical_feasibility')
    comparison=review.get('comparison') or {}
    evidence=comparison.get('evidence',[]) if isinstance(comparison,dict) else []
    relevant=lambda value:{k:value.get(k) for k in ('shots','art_direction','message','story_logic')}
    old_text=json.dumps(relevant(original),ensure_ascii=False)
    new_text=json.dumps(relevant(rewrite),ensure_ascii=False)
    supported=any(isinstance(item,dict) and item.get('dimension') in improved and
        isinstance(item.get('before'),str) and bool(item['before']) and item['before'] in old_text and
        isinstance(item.get('after'),str) and bool(item['after']) and item['after'] in new_text and
        item['before']!=item['after'] and isinstance(item.get('reason'),str) and bool(item['reason'].strip())
        for item in evidence) if isinstance(evidence,list) else False
    return supported,'Source-bound advisory comparison supports improvement' if supported else 'No supported rubric improvement; retained draft'

def plan_sync(*, brief: Brief, seed: int | None=None, tracer_step=None, offline=False,
         planning_request=None, critic_request=None, deadline=None, **kw):
    """One injected concept request and optional one critique, no internal retries.

    Callbacks accept prompt/system and return JSON dict/string. Caller owns execution
    admission and limits; no internal scheduler, blocking timeout thread or fal client.
    """
    seed=0 if seed is None else seed
    if offline or planning_request is None:
        result=template_plan(brief,seed,**kw)
        if tracer_step: tracer_step.set(planner='grounded_fallback',reason='offline' if offline else 'no_admitted_planning_request',plan=result)
        return result
    direction=_direction(brief,kw); capabilities=kw.get('capabilities'); purpose=kw.get('purpose','production')
    request={'direction':direction,'contract':planning_contract(direction),'capabilities':capabilities or {},'variation_seed':seed}
    try:
        if deadline is not None: deadline.admit('plan.concepts',min_s=1)
        response=_parse(planning_request(prompt=json.dumps(request,ensure_ascii=False),system=SYSTEM,deadline=deadline))
        selected,selection=select_concept(response.get('concepts'),direction,capabilities=capabilities,purpose=purpose,pair_reviews=response.get('pair_reviews'))
    except (ValueError,TypeError,KeyError,DeadlineExceeded,TimeoutError) as error:
        if tracer_step: tracer_step.set(planner='grounded_fallback',reason=f'invalid_concept_response: {type(error).__name__}')
        return template_plan(brief,seed,**kw)
    critique={'state':'not_requested'}
    if critic_request is not None and deadline is not None and deadline.expired():
        critique={'state':'skipped_no_time','reason':'Shared deadline expired; retained validated draft'}
    elif critic_request is not None:
        try:
            if deadline is not None: deadline.admit('plan.critique',min_s=1)
            review=_parse(critic_request(prompt=json.dumps({'direction':direction,'contract':planning_contract(direction),'concept':selected},ensure_ascii=False),system=SLOP,deadline=deadline))
            rewrite=review.get('concept')
            if rewrite:
                validation=validate_concept(rewrite,direction,capabilities=capabilities,purpose=purpose)
                old=validate_concept(selected,direction,capabilities=capabilities,purpose=purpose)
                if validation['state']=='FAIL' or (old['preproduction_ready'] and not validation['preproduction_ready']):
                    critique={'state':'rejected_rewrite','issues':validation['issues']}
                else:
                    improved,reason=supported_rewrite(selected,rewrite,review,direction,capabilities=capabilities,purpose=purpose)
                    if improved:
                        selected=deepcopy(rewrite); critique={'state':'validated_rewrite','reason':reason,
                            'quality_status':'advisory_comparison_not_empirical_artistic_quality'}
                    else:
                        critique={'state':'rejected_rewrite','reason':reason}
            else: critique={'state':'retained_draft','reason':review.get('reason','')}
        except (ValueError,TypeError,KeyError,DeadlineExceeded,TimeoutError) as error:
            critique={'state':'retained_draft','reason':f'invalid_critic_response: {type(error).__name__}'}
    result=to_plan(brief,selected,direction,selection,seed,capabilities=capabilities,purpose=purpose)
    result=result.model_copy(update={'creative_planning':{**result.creative_planning,'critique':critique,'planner_mode':'bounded_competition'}})
    if tracer_step: tracer_step.set(planner='bounded_competition',creative_planning=result.creative_planning,plan=result)
    return result


SCORE_RULE = ("One approved, licensed instrumental score runs under the whole film. Set audio_mode music on every "
              "shot and use audio_intent to say how the shot sits in the score (build, pause, swell, resolve); "
              "no voice, sound effects or silence: none can be produced.")


PLANNING_MAX_TOKENS = 16000     # answer + reasoning; the configured planning price must cover it
PLANNING_TIMEOUT_S = 200        # per request, still clipped by the plan stage cap (core.deadline plan_cap, 240 s)


def score_whole_film(plan):
    """When an approved music score is configured it is the only realizable audio: every shot carries it.
    Without this a planner may choose voice/sound/silence, which the renderer cannot produce, or mix them with
    music, which the full-length catalog refuses."""
    shots=[s.model_copy(update={'audio_intent':'music'}) for s in plan.shots]
    cp=dict(plan.creative_planning or {})
    concept=cp.get('selected_concept')
    if isinstance(concept,dict) and isinstance(concept.get('shots'),list):
        scored_shots=[{**shot,'audio_mode':'music'} for shot in concept['shots']]
        concept={**concept,'shots':scored_shots}
        cp['selected_concept']=concept
        cp['shots']=[{**deepcopy(shot),'instructions':compile_instructions(concept,shot)}
                     for shot in scored_shots]
    cp['soundtrack']={'mode':'approved_score_under_whole_film','rule':SCORE_RULE}
    return plan.model_copy(update={'shots':shots,'creative_planning':cp})


def _render_canvas(*,aspect):
    from creative.config import read_configuration
    from creative.routes import delivery_output
    return delivery_output(read_configuration()[0],aspect)


def _planning_request_cost(*,endpoint,arguments):
    """Price only the configured model and bounded UTF-8 input/output envelope."""
    from core.admission import admit_creative_config, verify_admitted
    from creative.config import read_configuration
    admitted=admit_creative_config(os.environ.get('SLON_CREATIVE_CONFIG'))
    if not admitted['path']:return None
    config,_=read_configuration()
    verify_admitted(admitted['path'],admitted['sha256'])
    price=admitted['prices'].get('planning')
    raw=config.get('pricing',{})
    entry=raw.get('planning',{}) if isinstance(raw,dict) else {}
    if (not price or price['endpoint']!=endpoint or price['unit']!='request_upper_bound'
        or entry.get('basis')!='conservative_request_upper_bound' or entry.get('model')!=arguments['model']
        or type(entry.get('max_output_tokens')) is not int
        or entry['max_output_tokens']<arguments['max_tokens']):
        return None
    cap=entry.get('max_input_bytes')
    size=len(arguments['system_prompt'].encode('utf-8'))+len(arguments['prompt'].encode('utf-8'))
    if type(cap) is not int or not 0<size<=cap<=512*1024:
        raise ValueError('Planning input exceeds its approved price envelope')
    return price['usd']


async def plan(*, brief: Brief, seed: int | None = None, tracer_step=None,
               offline=False, gateway=None, deadline=None, provider_authorized=None,
               planning_endpoint='openrouter/router', planning_model=None,
               critique=True, research_sources=(), research_catalog=None, **kw):
    """Core entry point: one admitted proposal and at most one critique.

    Caller authorization and an explicit route are required. Credentials alone
    never authorize spending. Pure callbacks remain in plan_sync for fixtures.
    """
    from core.execution import current_gateway, current_deadline
    from creative.research import research_for
    gateway = gateway or current_gateway()
    deadline = deadline or current_deadline()
    if provider_authorized is None:
        provider_authorized = bool(gateway and gateway.spending.paid_authorized)
    planning_model = planning_model or os.environ.get('SLON_PLANNING_MODEL')
    seed = 0 if seed is None else seed
    if offline or not provider_authorized or gateway is None or deadline is None or not planning_model:
        result = template_plan(brief, seed, **kw)
        if tracer_step:
            tracer_step.set(planner='grounded_fallback', reason='offline_or_no_authorized_route', plan=result)
        return result
    sources,limitations,discovery=await research_for(brief,sources=[*research_sources,*kw.get('approved_sources',())],
        catalog=research_catalog,deadline=deadline)
    kw['approved_sources'] = sources
    research_state='approved_catalog_discovery' if discovery['verified_ids'] else 'supplied_sources_only' if sources else 'NOT_VERIFIED'
    direction = _direction(brief, kw)
    failures = []
    async def request(system, payload, operation):
        from core.providers import default_logical_id
        from core.execution import current
        # reasoning: current router models (e.g. anthropic/claude-sonnet-5.5) refuse reasoning=false with HTTP 422
        # "Reasoning is mandatory for this endpoint"; the answer stays in `output`, reasoning arrives separately.
        # Reasoning tokens count against max_tokens, so the cap leaves room for both.
        arguments = {'model': planning_model, 'system_prompt': system,
                     'prompt': json.dumps(payload, ensure_ascii=False), 'max_tokens': PLANNING_MAX_TOKENS,
                     'enable_web_search': False, 'reasoning': True}
        cost=None
        if gateway.paid:
            from creative.media import offload
            cost=await offload(_planning_request_cost,deadline=deadline,operation='creative.planning.admission',
                               endpoint=planning_endpoint,arguments=arguments)
            if operation=='plan.concepts' and cost is not None:
                # The same admitted upper price covers proposal, at most one repair, and optional critique.
                requests=2+int(critique)
                maximum=cost*requests
                if tracer_step:
                    tracer_step.set(planning_exposure={'requests_bound':requests,'usd_bound':maximum})
                spending=gateway.spending
                if (spending.max_total_usd is not None and gateway.spent_usd()+maximum>spending.max_total_usd+1e-9
                    or spending.max_requests is not None and gateway.admitted_requests+requests>spending.max_requests):
                    raise ValueError('Planning exposure for proposal, bounded repair and critique exceeds run budget')
        result = await gateway.call(planning_endpoint, arguments,
            operation=operation, endpoint_class='llm', requested_model=planning_model,
            cost_estimate_usd=cost,
            deadline=deadline, timeout_s=PLANNING_TIMEOUT_S, logical_id=default_logical_id(
                current().run_id if current() else None,operation,planning_endpoint,arguments))
        if not result.ok:
            raise ValueError('Planning request outcome: ' + result.status)
        output = result.output or {}
        if not isinstance(output,dict) or output.get('partial') or output.get('error'):
            raise ValueError('Provider returned a partial, errored or invalid planning envelope')
        return _parse(output.get('output', output.get('text', output)))
    try:
        from creative.media import offload
        canvas = await offload(_render_canvas, deadline=deadline, operation='creative.config',
                               aspect=direction['delivery']['aspect_ratio'])
        payload = {'direction': direction, 'contract': planning_contract(direction),
                   'capabilities': kw.get('capabilities', {}), 'render_canvas':canvas, 'variation_seed': seed}
        if kw.get('soundtrack'):payload['soundtrack'] = SCORE_RULE
        response = await request(SYSTEM, payload, 'plan.concepts')
        def pick(answer):
            purpose=kw.get('purpose','production')
            concept, selection=select_concept(answer.get('concepts'), direction,
                capabilities=kw.get('capabilities'), purpose=purpose, pair_reviews=answer.get('pair_reviews'))
            if purpose=='production' and not selection['concepts'][selection['selected_index']]['validation']['preproduction_ready']:
                raise ConceptSelectionError(selection['concepts'])
            return concept

        try:
            selected=pick(response)
        except (ValueError, TypeError, KeyError) as first:
            # One bounded repair: the model gets the validator's exact issues; the same validator decides again.
            issues = concept_issues(response.get('concepts'), direction, capabilities=kw.get('capabilities'),
                                    purpose=kw.get('purpose', 'production'))
            failures.append({'attempt':'plan.concepts','response':response,'issues':issues})
            if deadline.remaining() < REPAIR_MIN_S:
                raise first
            response = await request(SYSTEM + REPAIR, {**payload, 'previous_answer': response,
                                     'validation_issues': issues}, 'plan.repair')
            try:
                selected=pick(response)
            except (ValueError, TypeError, KeyError):
                failures.append({'attempt':'plan.repair','response':response,'issues':concept_issues(
                    response.get('concepts'), direction, capabilities=kw.get('capabilities'),
                    purpose=kw.get('purpose', 'production'))})
                raise
    except (ValueError, TypeError, KeyError, DeadlineExceeded, TimeoutError) as exc:
        from core.providers import redact
        fallback=template_plan(brief,seed,**kw)
        assessments=exc.assessments if isinstance(exc,ConceptSelectionError) else []
        return fallback.model_copy(update={'creative_planning':{**fallback.creative_planning,
            'research_limitations':limitations,'research_discovery':discovery,'research_state':research_state,
            'planner_failure':{'state':'NOT_VERIFIED','reason':redact(str(exc),limit=300),
                'rejections':[{'index': row['index'],'issues': row['validation']['issues']} for row in assessments],
                'rejected_responses':failures,
                'attempt_ids':[a.attempt_id for a in gateway.attempts if a.operation.startswith('plan.')]}}})
    review = None
    if critique and deadline.remaining() >= REPAIR_MIN_S:  # optional; never risk the validated concept on the stage cap
        try:
            review = await request(SLOP, {'direction': direction, 'contract': planning_contract(direction),
                                          'concept': selected}, 'plan.critique')
        except (ValueError, TypeError, KeyError, DeadlineExceeded, TimeoutError):
            pass
    result = plan_sync(brief=brief, seed=seed, planning_request=lambda **_: response,
        critic_request=(lambda **_: review) if review else None, **kw)
    result = result.model_copy(update={'planner': 'gateway:' + planning_endpoint,
        'creative_planning': {**result.creative_planning, 'research_limitations': limitations,
                             'research_state':research_state,'research_discovery':discovery,
                             'planning_repairs':[{'attempt':f['attempt'],'issues':f['issues']} for f in failures],
                             'provider_integration': 'shared_gateway'}})
    if tracer_step:
        tracer_step.set(planner=result.planner, plan=result)
    return result
