"""Pure pre-production helpers. Uses existing Core Plan/Shot, no providers or scheduler.

creative_planning is private planner metadata, not a competing Core schema. Shared
contract adaptation belongs at to_plan once Agent A publishes an exact checkpoint.
Validation checks explicit facts and known risks; it is not semantic entailment or
proof of originality, identity, model capability, or advertising effectiveness.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re

from core.schemas import Plan, Shot

MODALITIES = {'generative_motion', 'still_photography', 'deterministic_graphics', 'source_footage'}
RATINGS = ('brand_specificity', 'originality', 'message_clarity', 'emotional_potential',
           'visual_storytelling', 'technical_feasibility')
MONEY = re.compile(r'[$£€]\s*\d[\d,]*(?:\.\d+)?')
RISK = re.compile(r'\b(?:award[- ]winning|endorsed by|waterproof|clinically proven|guaranteed|world.s best|number one|\d+\s*(?:%|GB|MP|mAh|watts|hours|years))\b', re.I)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ground_brief(brief, *, references=(), approved_sources=(), duration_s=12, aspect_ratio='16:9'):
    if not isinstance(duration_s, (int, float)) or isinstance(duration_s, bool) or not 6 <= duration_s <= 30:
        raise ValueError('Planning delivery must be 6..30 seconds')
    if aspect_ratio not in ('16:9', '9:16', '1:1'):
        raise ValueError('Unsupported delivery aspect')
    sources = [{'id': 'brief', 'text': brief.text, 'sha256': hashlib.sha256(brief.text.encode()).hexdigest(),
                'approval': 'supplied_by_user'}]
    for source in approved_sources:
        if source.get('approval') != 'approved' or not source.get('id') or not source.get('text'):
            raise ValueError('Additional factual sources need explicit approval, id and text')
        if source['id'] in {s['id'] for s in sources}:
            raise ValueError('Duplicate factual source ID')
        sources.append({**source, 'sha256': hashlib.sha256(source['text'].encode()).hexdigest()})
    facts = []
    for source in sources:
        for match in re.finditer(r'[^\n]+', source['text']):
            value = match.group().strip().lstrip('# ').strip()
            if not value or value.startswith('URL:'):
                continue
            start = source['text'].find(value, match.start(), match.end())
            facts.append({'id': f'f{len(facts)+1}', 'text': value, 'source_id': source['id'],
                          'start': start, 'end': start+len(value), 'status': 'SUPPLIED'})
    if brief.title not in brief.text:
        raise ValueError('Brief title must occur in supplied text')
    mandatory = [brief.title, *dict.fromkeys(MONEY.findall(brief.text))]
    body = [f for f in facts if f['text'] != brief.title]
    return {'advertised_identity': brief.title, 'what_is_advertised': body[0]['text'] if body else brief.title,
            'campaign_objective': {'value': 'Make the supplied proposition understandable and memorable', 'status': 'INFERRED'},
            'audience': {'value': 'People interested in the supplied category; demographic unspecified', 'status': 'INFERRED'},
            'central_message': {'value': body[0]['text'] if body else brief.title, 'status': 'SUPPLIED',
                                'fact_ids': [body[0]['id']] if body else [facts[0]['id']]},
            'desired_emotion': {'value': 'Curiosity', 'status': 'CREATIVE_ASSUMPTION'},
            'sources': sources, 'facts': facts, 'mandatory_copy': mandatory,
            'references': deepcopy(list(references)), 'constraints': ['No unsupported commercial claims', 'Exact factual overlays'],
            'delivery': {'duration_s': duration_s, 'aspect_ratio': aspect_ratio},
            'limitations': ['No website was fetched; URL alone is not factual or visual reference evidence',
                            'Audience, objective and emotion require creative confirmation; no performance claim is inferred']}


def _issue(code, message, state='FAIL', shot_id=None):
    return {'code': code, 'state': state, 'message': message, 'shot_id': shot_id}


def _words(text):
    stop = {'the','a','an','and','of','in','on','with','red','blue','green','warm','cool','palette','camera','angle'}
    return {w for w in re.findall(r'[a-z0-9]+', text.casefold()) if w not in stop}


def duplicate(a, b):
    x, y = _words(a.get('central_idea', '')), _words(b.get('central_idea', ''))
    return bool(x and y and len(x & y) / len(x | y) >= .8)


def reference_state(ref, *, purpose='production'):
    if ref.get('approval') != 'approved' or purpose not in ref.get('allowed_uses', []):
        return 'NOT_VERIFIED', 'Reference is not explicitly approved for this use'
    path = Path(ref.get('path', ''))
    if not path.is_file() or not ref.get('sha256'):
        return 'NOT_VERIFIED', 'Local reference bytes/hash unavailable; no remote retrieval is implied'
    if digest(path) != ref['sha256']:
        return 'FAIL', 'Reference hash differs from approved bytes'
    return 'PASS', 'Approved reference bytes verified; semantic identity remains a separate check'


def validate_concept(concept, direction, *, capabilities=None, purpose='production'):
    """Return errors/unknowns; unresolved evidence never becomes production readiness."""
    issues = []
    def add(code, message, state='FAIL', sid=None): issues.append(_issue(code,message,state,sid))
    if concept.get('advertised_identity') != direction['advertised_identity']:
        add('IDENTITY', 'Concept advertises a different entity')
    for key in ('name','central_idea','narrative_device','story_logic','message','emotional_intent'):
        if not isinstance(concept.get(key), str) or not concept[key].strip():
            add('CONCEPT_STRUCTURE', f'Missing {key}')
    if concept.get('generic') is True:
        add('GENERIC_CONCEPT', 'Concept explicitly marked interchangeable')
    if not concept.get('brand_fact_ids') or not set(concept.get('brand_fact_ids', [])) <= {f['id'] for f in direction['facts']}:
        add('BRAND_GROUNDING', 'Concept needs valid brand-specific supplied fact IDs')
    style = concept.get('art_direction', {})
    for key in ('identity','palette','materials','lighting','composition','camera_language','typography','continuity','atmosphere'):
        if not style.get(key): add('ART_DIRECTION', f'Missing art direction {key}')
    if style.get('identity') != direction['advertised_identity']:
        add('ART_IDENTITY', 'Art direction must bind the advertised identity')
    facts = {f['id']: f for f in direction['facts']}
    sources = {s['id']:s['text'] for s in direction['sources']}
    for claim in concept.get('claims', []):
        fact = facts.get(claim.get('fact_id'))
        if not fact or not isinstance(claim.get('text'), str) or claim['text'] not in fact['text']:
            add('UNSUPPORTED_FACT', 'Claims must be literal spans of an approved supplied fact')
    # All proposed commercial assertions must be explicit. These lexical guards also catch
    # common risky assertions smuggled into prose; they cannot prove arbitrary entailment.
    prose = json.dumps({k:v for k,v in concept.items() if k not in ('assessment',)}, ensure_ascii=False)
    source_text = '\n'.join(sources.values())
    for token in MONEY.findall(prose):
        if token not in source_text: add('CURRENCY', f'Unsupported monetary claim: {token}')
    for token in re.findall(r'(?<!\d)(?:18|19|20)\d{2}(?!\d)', prose):
        if token not in source_text: add('UNSUPPORTED_FACT', f'Unsupported year: {token}')
    for match in RISK.finditer(prose):
        if match.group().casefold() not in source_text.casefold(): add('UNSUPPORTED_FACT', f'Unsupported assertion: {match.group()}')
    shots = concept.get('shots', [])
    if not isinstance(shots, list) or not 2 <= len(shots) <= 8:
        add('SHOTS', 'Use 2..8 purposeful shots'); shots=[]
    ids, durations, overlays = [], [], []
    refs={r.get('id'):r for r in direction['references']}
    for shot in shots:
        sid=shot.get('shot_id'); ids.append(sid)
        for key in ('narrative_purpose','subject','brand_link','composition','lighting','camera_movement','end_state','keyframe'):
            if not isinstance(shot.get(key), str) or not shot[key].strip(): add('SHOT_STRUCTURE',f'Missing {key}',sid=sid)
        if shot.get('subject_identity')!=direction['advertised_identity']:
            add('SHOT_IDENTITY','Scene must explicitly connect its subject to the advertised entity',sid=sid)
        if not set(shot.get('fact_ids', [])) or not set(shot.get('fact_ids', [])) <= set(facts):
            add('SHOT_GROUNDING','Each scene needs a supplied brand fact connection',sid=sid)
        dur=shot.get('duration_s')
        if isinstance(dur,bool) or not isinstance(dur,(int,float)) or not math.isfinite(dur) or not .5<=dur<=8:
            add('DURATION','Shot duration must be finite, .5..8 seconds',sid=sid)
        else: durations.append(dur)
        modality=shot.get('modality'); action=shot.get('subject_actions', [])
        if modality not in MODALITIES: add('MODALITY','Unknown intended modality',sid=sid)
        if not isinstance(action,list) or len(action)>1 or not all(isinstance(x,str) and x for x in action):
            add('COMPLEXITY','At most one explicit subject action per shot',sid=sid)
        if modality=='still_photography' and (action or shot.get('camera_movement')!='hold'):
            add('MODALITY','A held photograph cannot deliver subject/camera motion',sid=sid)
        if modality=='generative_motion' and not action and shot.get('camera_movement')=='hold':
            add('MODALITY','Use photography when no motion is intended',sid=sid)
        if shot.get('requires_generated_text'):
            add('GENERATED_TEXT','Exact copy/interfaces must use deterministic overlays',sid=sid)
        if modality in ('generative_motion','still_photography') and re.search(r'(?:readable|legible|screen|sign|label).{0,60}(?:words|text|code|interface|reads|spells)',shot.get('keyframe',''),re.I):
            add('GENERATED_TEXT','Readable generated interfaces/copy are not a supported production method',sid=sid)
        if shot.get('complexity',1) not in (1,2): add('COMPLEXITY','Complex transformations unsupported in Round 1',sid=sid)
        fallback=shot.get('permitted_fallback')
        if fallback not in ('fail','retry_same_stage','hold_as_designed'):
            add('FALLBACK','No silent modality substitution allowed',sid=sid)
        if fallback=='hold_as_designed' and (action or shot.get('camera_movement')!='hold'):
            add('FALLBACK','Required motion cannot fall back to a held frame',sid=sid)
        required_refs=shot.get('reference_ids', [])
        if not isinstance(required_refs,list): add('REFERENCE','reference_ids must be a list',sid=sid); required_refs=[]
        if shot.get('requires_exact_identity') and not required_refs:
            add('REFERENCE_MISSING','Exact recurring identity requires an approved reference','NOT_VERIFIED',sid)
        if modality=='source_footage' and not required_refs:
            add('REFERENCE_MISSING','Source footage must be supplied and approved','NOT_VERIFIED',sid)
        for rid in required_refs:
            state,msg=reference_state(refs[rid],purpose=purpose) if rid in refs else ('NOT_VERIFIED','Reference ID unavailable')
            if state!='PASS': add('REFERENCE',msg,state,sid)
        if modality in ('generative_motion','source_footage') or (modality=='deterministic_graphics' and (action or shot.get('camera_movement')!='hold')):
            capability=(capabilities or {}).get(shot.get('capability_id'))
            if not capability or capability.get('state')!='VERIFIED' or not capability.get('evidence_ref'):
                add('CAPABILITY','No verified capability evidence for intended action/route','NOT_VERIFIED',sid)
            elif modality not in capability.get('modalities',[]) or not set(action)<=set(capability.get('actions',[])) or shot.get('camera_movement') not in capability.get('camera_moves',[]):
                add('CAPABILITY','Declared operation exceeds supplied capability evidence',sid=sid)
        for overlay in shot.get('overlays', []):
            if not isinstance(overlay.get('text'),str) or not overlay['text']: add('OVERLAY','Exact nonempty overlay required',sid=sid); continue
            overlays.append(overlay['text'])
            text=overlay['text']; fact=facts.get(overlay.get('fact_id'))
            if overlay.get('role')=='factual' and (not fact or text not in fact['text']):
                add('OVERLAY_FACT','Factual copy must be exact supplied text',sid=sid)
            if overlay.get('role') not in ('factual','brand','creative_label'):
                add('OVERLAY','Overlay role must distinguish facts, brand and creative labels',sid=sid)
            if overlay.get('role')=='brand' and text!=direction['advertised_identity']:
                add('OVERLAY','Brand copy must match supplied identity',sid=sid)
    if len(ids)!=len(set(ids)) or any(not isinstance(i,str) or not i for i in ids): add('SHOT_IDS','Unique shot IDs required')
    if not math.isclose(sum(durations),direction['delivery']['duration_s'],abs_tol=.001): add('TOTAL_DURATION','Shot durations differ from delivery')
    for required in direction['mandatory_copy']:
        if not any(required==o or required in o for o in overlays): add('MANDATORY_COPY',f'Mandatory exact copy missing: {required}')
    if len(shots)>1 and len({s.get('narrative_purpose') for s in shots})==1:
        add('NARRATIVE','Repeated identical purposes do not establish development')
    return {'state':'FAIL' if any(i['state']=='FAIL' for i in issues) else 'NOT_VERIFIED' if issues else 'PASS',
            'generation_ready':not issues,'issues':issues,
            'artistic_quality':'NOT_VERIFIED; deterministic structure checks are not proof of originality or audience response'}


def select_concept(concepts, direction, *, capabilities=None, purpose='production'):
    if not isinstance(concepts,list) or not 1<=len(concepts)<=3:
        raise ValueError('Bounded competition requires 1..3 concepts')
    assessed=[]
    for i,concept in enumerate(concepts):
        result=validate_concept(concept,direction,capabilities=capabilities,purpose=purpose)
        if any(duplicate(concept,old) for old in concepts[:i]):
            result['issues'].append(_issue('DUPLICATE_CONCEPT','Central idea duplicates another direction'))
            result.update(state='FAIL',generation_ready=False)
        scores=concept.get('assessment',{})
        values=[scores.get(k,0) for k in RATINGS]
        if any(isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) or not 0<=v<=5 for v in values):
            result['issues'].append(_issue('ASSESSMENT','Ratings must be bounded 0..5')); result.update(state='FAIL',generation_ready=False)
            values=[0]*len(RATINGS)
        assessed.append({'index':i,'name':concept.get('name'),'validation':result,'advisory_ratings':dict(zip(RATINGS,values)),
                         'rating_status':'model_or_fixture_advisory_not_calibrated','reference_ids':sorted({r for s in concept.get('shots',[]) for r in s.get('reference_ids',[])}),
                         'production_complexity':concept.get('production_complexity','unspecified')})
    candidates=[x for x in assessed if x['validation']['state']!='FAIL']
    if not candidates: raise ValueError('No valid concept: '+json.dumps(assessed))
    # Correctness/readiness precedes balanced brand/clarity/feasibility, then storytelling.
    # Novelty is only a tie-breaker, not a scientifically validated objective function.
    def rank(item):
        s=item['advisory_ratings']
        return (item['validation']['generation_ready'],min(s['brand_specificity'],s['message_clarity'],s['technical_feasibility']),
                s['visual_storytelling'],s['emotional_potential'],s['originality'],-item['index'])
    winner=max(candidates,key=rank)
    return deepcopy(concepts[winner['index']]), {'selected_index':winner['index'],'concepts':assessed,
               'selection_reason':'Hard validation/readiness first; balanced brand, clarity and feasibility before novelty',
               'originality_evidence':'NOT_VERIFIED; no comparative professional or audience study performed'}


def compile_instructions(concept, shot):
    art=concept['art_direction']
    keyframe=f"{shot['keyframe']} Composition: {shot['composition']}. Lighting: {shot['lighting']}. Palette: {art['palette']}. Materials: {art['materials']}. Atmosphere: {art['atmosphere']}."
    motion='' if shot['modality'] in ('still_photography','deterministic_graphics') and not shot.get('subject_actions') and shot['camera_movement']=='hold' else (
        f"Start from the approved keyframe. Subject action: {'; '.join(shot.get('subject_actions',[])) or 'none'}. Camera: {shot['camera_movement']}. End state: {shot['end_state']}.")
    return {'keyframe':keyframe,'motion':motion,'overlays':deepcopy(shot.get('overlays',[])),
            'text_policy':'Render required copy deterministically; never ask an image/video model to spell it',
            'reference_ids':list(shot.get('reference_ids',[]))}


def to_plan(brief, concept, direction, selection, seed, *, capabilities=None, purpose='production'):
    validation=validate_concept(concept,direction,capabilities=capabilities,purpose=purpose)
    if validation['state']=='FAIL': raise ValueError('Pre-production validation failed: '+json.dumps(validation))
    shot_specs=[]; shots=[]
    for s in concept['shots']:
        compiled=compile_instructions(concept,s)
        shot_specs.append({**deepcopy(s),'instructions':compiled})
        shots.append(Shot(shot_id=s['shot_id'],duration_s=s['duration_s'],description=s['keyframe'],
                          camera=s['camera_movement'],on_screen_text='\n'.join(o['text'] for o in s.get('overlays',[])),
                          audio=s.get('audio_intent','')))
    return Plan(brief_id=brief.brief_id,concept=concept['name'],format=concept.get('format','directed advertisement'),
                aspect_ratio=direction['delivery']['aspect_ratio'],duration_s=sum(s.duration_s for s in shots),
                style=json.dumps(concept['art_direction'],ensure_ascii=False),audience=direction['audience']['value'],
                must_keep=direction['mandatory_copy'],shots=shots,seed=seed,
                alternatives=[x['name'] for x in selection['concepts'] if x['index']!=selection['selected_index']],
                creative_planning={'version':'agent-b-preproduction/1','direction':direction,'selected_concept':concept,
                     'selection':selection,'shots':shot_specs,'validation':validation,'purpose':purpose,
                     'capabilities':deepcopy(capabilities or {}),'shared_contract_checkpoint':None})


def instructions_for(plan, shot):
    data=getattr(plan,'creative_planning',{})
    return next((s['instructions'] for s in data.get('shots',[]) if s['shot_id']==shot.shot_id),None)


def ensure_generation_ready(plan):
    data=getattr(plan,'creative_planning',None)
    if data is None: return  # legacy adapter compatibility; not a new legacy certification
    if data.get('purpose')!='production': raise ValueError('Animatic/fixture plan is not authorized for production generation')
    result=validate_concept(data['selected_concept'],data['direction'],capabilities=data.get('capabilities'))
    if not result['generation_ready']: raise ValueError('Pre-production prerequisites unresolved: '+json.dumps(result))
    if any(s['modality']!='generative_motion' for s in data['shots']):
        raise ValueError('Use an explicit modality-aware executor; legacy I2V adapter cannot execute this storyboard')
