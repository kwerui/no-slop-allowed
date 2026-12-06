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

from core.schemas import BriefFact, ReferenceAsset, OverlaySpec, Plan, Shot
from core.fileops import sha256_file
from .concept_selection import advisory_rank, diverse_representatives, local_duplicate_basis

SHARED_CHECKPOINT = '39bfb7517daa902a77f9364ab2ac1aaeaa08dc0b'

MODALITIES = {'generative_motion', 'still_photography', 'deterministic_graphics', 'source_footage'}
RATINGS = ('brand_specificity', 'originality', 'message_clarity', 'emotional_potential',
           'visual_storytelling', 'technical_feasibility')
MONEY = re.compile(r'[$£€]\s*\d[\d,]*(?:\.\d+)?')   # $, pound and euro amounts
RISK = re.compile(r'\b(?:award[- ]winning|endorsed by|waterproof|clinically proven|guaranteed|world.s best|number one|\d+\s*(?:%|GB|MP|mAh|watts|hours|years))\b', re.I)


def digest(path):
    return sha256_file(path)


def ground_brief(brief, *, references=(), approved_sources=(), duration_s=None, aspect_ratio=None):
    supplied_duration=re.search(r'\b(?:Delivery|Duration|Delivery duration):\s*(\d+(?:\.\d+)?)\s*(?:seconds?|s)\b',brief.text,re.I)
    supplied_aspect=re.search(r'\b(?:Delivery|Format|Aspect(?: ratio)?):[^\n]*?\b(16:9|9:16|1:1)\b',brief.text,re.I)
    duration_s=duration_s if duration_s is not None else float(supplied_duration.group(1)) if supplied_duration else 12
    aspect_ratio=aspect_ratio or (supplied_aspect.group(1) if supplied_aspect else '16:9')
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
        from .research import approved_source_text
        sources.append({**source,'text':approved_source_text(source)})
    facts = []
    def append_fact(source,value,start):
        # Logical identity survives unrelated edits/order changes; exact source version
        # and character range remain separate evidence, never inferred approval.
        payload=json.dumps([brief.brief_id,source['id'],value],ensure_ascii=False,separators=(',',':'))
        fid='fact_'+hashlib.sha256(payload.encode('utf-8')).hexdigest()[:32]
        if any(f['id']==fid for f in facts):return
        facts.append({'id':fid,'text':value,'source_id':source['id'],'source_sha256':source['sha256'],
            'start':start,'end':start+len(value),'status':'SUPPLIED'})
    for source in sources:
        for match in re.finditer(r'[^\n]+', source['text']):
            value = match.group().strip().lstrip('# ').strip()
            if not value or value.startswith('URL:'):
                continue
            start = source['text'].find(value, match.start(), match.end())
            append_fact(source,value,start)
    if brief.title not in brief.text:
        raise ValueError('Brief title must occur in supplied text')
    mandatory = [brief.title, *dict.fromkeys(MONEY.findall(brief.text))]
    for match in MONEY.finditer(brief.text):
        append_fact(sources[0],match.group(),match.start())
    for match in re.finditer(r'^(?:Mandatory text|Required text|Mandatory branding|Must include):\s*(.+)$',brief.text,re.M|re.I):
        value=match.group(1).strip();start=brief.text.index(value,match.start(1))
        mandatory.append(value)
        append_fact(sources[0],value,start)
    mandatory=list(dict.fromkeys(mandatory))
    body = [f for f in facts if f['text'] != brief.title]
    def field(names, fallback, status):
        match=re.search(r'^(?:'+names+r'):\s*(.+)$',brief.text,re.M|re.I)
        if not match:
            result={'value':fallback,'status':status}
            if status=='SUPPLIED':
                result['fact_ids']=[f['id'] for f in facts if fallback in f['text']]
            return result
        value=match.group(1).strip()
        start=match.start(1)+len(match.group(1))-len(match.group(1).lstrip())
        return {'value':value,'status':'SUPPLIED','source_id':'brief',
                'start':start,'end':start+len(value),
                'fact_ids':[f['id'] for f in facts if f['source_id']=='brief' and value in f['text']]}
    return {'advertised_identity': brief.title, 'what_is_advertised': body[0]['text'] if body else brief.title,
            'campaign_objective': field('Objective|Campaign objective','Make the supplied proposition understandable and memorable','INFERRED'),
            'audience': field('Audience|Intended audience','People interested in the supplied category; demographic unspecified','INFERRED'),
            'central_message': field('Message|Central message',body[0]['text'] if body else brief.title,'SUPPLIED'),
            'desired_emotion': field('Emotion|Desired emotional response','Curiosity','CREATIVE_ASSUMPTION'),
            'sources': sources, 'facts': facts, 'mandatory_copy': mandatory,
            'references': deepcopy(list(references)), 'constraints': ['No unsupported commercial claims', 'Exact factual overlays'],
            'delivery': {'duration_s': duration_s, 'aspect_ratio': aspect_ratio},
            'limitations': ['URL alone is not factual or visual reference evidence; collection state is recorded separately',
                            'Audience, objective and emotion require creative confirmation; no performance claim is inferred']}


def _issue(code, message, state='FAIL', shot_id=None):
    return {'code': code, 'state': state, 'message': message, 'shot_id': shot_id}


def duplicate(a, b):
    """Local structural comparison; optional model review is handled in selection."""
    return local_duplicate_basis(a, b) is not None


def reference_state(ref, *, purpose='production'):
    if ref.get('approval') != 'approved' or purpose not in ref.get('allowed_uses', []):
        return 'NOT_VERIFIED', 'Reference is not explicitly approved for this use'
    path = Path(ref.get('path', ''))
    if not path.is_file() or not ref.get('sha256'):
        return 'NOT_VERIFIED', 'Local reference bytes/hash unavailable; no remote retrieval is implied'
    if digest(path) != ref['sha256']:
        return 'FAIL', 'Reference hash differs from approved bytes'
    return 'PASS', 'Approved reference bytes verified; semantic identity remains a separate check'


def render_canvas(aspect):
    """The delivery canvas the renderer uses ({width, height, fps}): the approved production_output of the creative
    configuration, else the historical default. Planning shows it to the model and validates graphics against it."""
    from .config import read_configuration
    from .routes import delivery_output
    return delivery_output(read_configuration()[0], aspect)


def graphics_feasibility(shot, canvas, *, start_s=0):
    """Planner-Renderer contract for a moving deterministic_graphics shot (to_plan compiles it to a motion_graphic,
    which creative.production._preflight_storyboard and the graphic renderer accept only as explicit, bounded
    fade_in graphics). Returns the problems; [] means executable. Geometry and frame timing are checked by the
    renderer's own rendering.production_intent.graphics on the delivery canvas and frame clock. Nothing is
    inferred, invented or dropped: a missing or invalid primitive stays a validation issue."""
    from rendering.errors import CompileError
    from rendering.production_intent import graphics
    from rendering.rational import frame_span, parse_fps, seconds_to_ticks, to_fraction
    problems = []
    if shot.get('subject_actions') != ['fade_in'] or shot.get('camera_movement') != 'hold':
        problems.append('Moving deterministic graphics support only subject_actions ["fade_in"] with '
                        'camera_movement hold')
    controls = shot.get('rendering') if isinstance(shot.get('rendering'), dict) else {}
    items = controls.get('graphics')
    if not isinstance(items, list) or not items:
        problems.append('Moving deterministic graphics need nonempty rendering.graphics: explicit '
                        'rectangle_fade_in primitives on render_canvas')
        return problems
    fps = parse_fps(canvas['fps'])
    start = to_fraction(start_s)
    # The delivery timeline clock and the standalone graphic render clock (they differ only by rounding).
    for ticks in sorted({frame_span(start, start + to_fraction(shot['duration_s']), fps),
                         seconds_to_ticks(shot['duration_s'], fps)}):
        try:
            graphics({'graphics': items}, {'duration_ticks': ticks, 'timeline_in': 0, 'shot_id': shot.get('shot_id')},
                     canvas['width'], canvas['height'], fps)
        except (CompileError, TypeError, ValueError, ArithmeticError) as exc:
            problems.append(f'Invalid rendering.graphics: {exc}'[:300])
            break
    return problems


def validate_concept(concept, direction, *, capabilities=None, purpose='production'):
    """Return errors/unknowns; unresolved evidence never becomes production readiness."""
    if not isinstance(concept,dict):raise ValueError('Concept must be a structured object')
    issues = []
    canvas = None                     # delivery canvas, read once when a moving graphics shot needs it
    def add(code, message, state='FAIL', sid=None): issues.append(_issue(code,message,state,sid))
    route_overrides={'endpoint','model','model_id','provider','parameters','arguments','model_parameters'}
    if route_overrides.intersection(concept):
        add('PROVIDER_OVERRIDE','Production route controls must come from the approved configuration')
    source_records={s['id']:s for s in direction['sources']}
    if len(source_records)!=len(direction['sources']) or len({f['id'] for f in direction['facts']})!=len(direction['facts']):
        add('FACT_PROVENANCE','Duplicate fact/source identity')
    for fact in direction['facts']:
        source=source_records.get(fact.get('source_id'));start= fact.get('start');end=fact.get('end')
        if (not source or not isinstance(source.get('text'),str) or type(start) is not int or type(end) is not int or
            not 0<=start<end<=len(source['text']) or source['text'][start:end]!=fact.get('text') or
            hashlib.sha256(source['text'].encode('utf-8')).hexdigest()!=source.get('sha256') or
            fact.get('source_sha256',source.get('sha256'))!=source.get('sha256')):
            add('FACT_PROVENANCE','Fact text/span/version does not match the supplied source')
    if concept.get('advertised_identity') != direction['advertised_identity']:
        add('IDENTITY', 'Concept advertises a different entity')
    for key in ('name','central_idea','narrative_device','story_logic','message','emotional_intent'):
        if not isinstance(concept.get(key), str) or not concept[key].strip():
            add('CONCEPT_STRUCTURE', f'Missing {key}')
    if purpose != 'single_pass' and concept.get('generic') is True:
        add('GENERIC_CONCEPT', 'Concept explicitly marked interchangeable')
    if purpose != 'single_pass' and concept.get('central_idea','').strip().casefold() in {'dynamic montage of happy people','unlock your potential','floating product on a gradient'}:
        add('GENERIC_CONCEPT','An interchangeable stock idea needs a brand-specific narrative mechanism')
    if not concept.get('brand_fact_ids') or not set(concept.get('brand_fact_ids', [])) <= {f['id'] for f in direction['facts']}:
        add('BRAND_GROUNDING', 'Concept needs valid brand-specific supplied fact IDs')
    style = concept.get('art_direction', {})
    if not isinstance(style,dict):raise ValueError('Art direction must be a structured object')
    for key in ('identity','palette','materials','lighting','composition','camera_language','typography','continuity','atmosphere'):
        if not style.get(key): add('ART_DIRECTION', f'Missing art direction {key}')
    if style.get('identity') != direction['advertised_identity']:
        add('ART_IDENTITY', 'Art direction must bind the advertised identity')
    from .art_direction import rendering_intent
    try:rendering_intent(style)
    except ValueError as exc:add('ART_RENDERING',str(exc))
    from .shot_direction import film_look
    try:film_look(concept)
    except ValueError as exc:add('FILM_LOOK', str(exc))
    facts = {f['id']: f for f in direction['facts']}
    sources = {s['id']:s['text'] for s in direction['sources']}
    claims=concept.get('claims',[])
    if not isinstance(claims,list) or any(not isinstance(c,dict) for c in claims):raise ValueError('Claims must be structured objects')
    for claim in claims:
        fact = facts.get(claim.get('fact_id'))
        if not fact or not isinstance(claim.get('text'), str) or claim['text'] not in fact['text']:
            add('UNSUPPORTED_FACT', 'Claims must be literal spans of an approved supplied fact')
    # All proposed commercial assertions must be explicit. These lexical guards also catch
    # common risky assertions smuggled into prose; they cannot prove arbitrary entailment.
    prose = json.dumps({k:v for k,v in concept.items() if k not in ('assessment',)}, ensure_ascii=False)
    source_text = '\n'.join(sources.values())
    for token in MONEY.findall(prose):
        if token not in source_text: add('CURRENCY', f'Unsupported monetary claim: {token}')
    # a year is a standalone number: digits inside identifiers (hex fact ids, hashes) are not years
    for token in re.findall(r'(?<![0-9A-Za-z_])(?:18|19|20)\d{2}(?![0-9A-Za-z_])', prose):
        if token not in source_text: add('UNSUPPORTED_FACT', f'Unsupported year: {token}')
    for match in RISK.finditer(prose):
        if match.group().casefold() not in source_text.casefold(): add('UNSUPPORTED_FACT', f'Unsupported assertion: {match.group()}')
    shots = concept.get('shots', [])
    if not isinstance(shots, list) or (purpose != 'single_pass' and not 2 <= len(shots) <= 8):
        add('SHOTS', 'Invalid shot list for the selected production path'); shots=[]
    from .shot_direction import execution_alternative
    for spec in shots:
        if isinstance(spec, dict) and 'execution_alternatives' in spec:
            try:execution_alternative(spec)
            except (KeyError, TypeError, ValueError) as exc:add('EXECUTION_STAGING', str(exc), sid=spec.get('shot_id'))
    ids, durations, overlays = [], [], []
    refs={r.get('id'):r for r in direction['references']}
    for shot in shots:
        if not isinstance(shot,dict):raise ValueError('Shot must be a structured object')
        sid=shot.get('shot_id'); ids.append(sid)
        if route_overrides.intersection(shot):
            add('PROVIDER_OVERRIDE','Production route controls must come from the approved configuration',sid=sid)
        controls=shot.get('rendering',{})
        if not isinstance(controls,dict) or set(controls)-{'transition_in','graphics','protected_regions','protected_regions_required'}:
            add('RENDERING_INTENT','Unsupported explicit shot rendering controls',sid=sid)
        from .continuity import validate_intent
        try:
            validate_intent(shot.get('continuity_from_previous'))
            if len(ids)==1 and shot.get('continuity_from_previous'):raise ValueError('First shot has no previous boundary')
        except ValueError as exc:add('CONTINUITY_INTENT',str(exc),sid=sid)
        if shot.get('depends_on'):
            add('DEPENDENCY','Cross-shot generated-input dependencies require an explicit supported binding','NOT_VERIFIED',sid)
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
        if shot.get('audio_mode','unspecified') not in {'music','voice','sound','silence','unspecified'}:
            add('AUDIO_INTENT','Audio mode must use the published W2 intent values',sid=sid)
        permitted=shot.get('permitted_text',[])
        if not isinstance(permitted,list) or len(permitted)>20 or any(not isinstance(t,str) or not t.strip() or len(t)>300 for t in permitted):
            add('PERMITTED_TEXT','Permitted lettering must be a bounded exact string list',sid=sid)
        if modality not in MODALITIES: add('MODALITY','Unknown intended modality',sid=sid)
        if not isinstance(action,list) or len(action)>1 or not all(isinstance(x,str) and x for x in action):
            add('COMPLEXITY','At most one explicit subject action per shot',sid=sid)
        if isinstance(action,list) and any(re.search(r'\b(?:while|simultaneously|then|transforms? into)\b',a,re.I) for a in action if isinstance(a,str)):
            add('COMPLEXITY','Split multi-event action descriptions into simple shots in Round 1',sid=sid)
        if modality=='still_photography' and (action or shot.get('camera_movement')!='hold'):
            add('MODALITY','A held photograph cannot deliver subject/camera motion',sid=sid)
        if modality=='generative_motion' and not action and shot.get('camera_movement')=='hold':
            add('MODALITY','Use photography when no motion is intended',sid=sid)
        for field in ('setting', 'materials', 'palette', 'atmosphere'):
            if field in shot and (not isinstance(shot[field],str) or not shot[field].strip() or len(shot[field])>600):
                add('SHOT_LOCAL_DIRECTION', f'{field} must be bounded shot-local text', sid=sid)
        if shot.get('image_layout','single_view') != 'single_view':
            add('SHOT_LOCAL_DIRECTION', 'Only a single coherent view is supported', sid=sid)
        if shot.get('requires_generated_text'):
            add('GENERATED_TEXT','Exact copy/interfaces must use deterministic overlays',sid=sid)
        if modality in ('generative_motion','still_photography') and re.search(r'(?:readable|legible|screen|sign|label).{0,60}(?:words|text|code|interface|reads|spells)',shot.get('keyframe',''),re.I):
            add('GENERATED_TEXT','Readable generated interfaces/copy are not a supported production method',sid=sid)
        if shot.get('complexity',1) not in (1,2): add('COMPLEXITY','Complex transformations unsupported in Round 1',sid=sid)
        from .action_stages import validate_stages
        for code,msg,state in validate_stages(shot): add(code,msg,state,sid)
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
        if shot.get('use_source_reference') and not required_refs:
            add('REFERENCE_MISSING','Source photography needs a supplied approved source','NOT_VERIFIED',sid)
        for rid in required_refs:
            state,msg=reference_state(refs[rid],purpose='production' if purpose=='single_pass' else purpose) if rid in refs else ('NOT_VERIFIED','Reference ID unavailable')
            if state!='PASS': add('REFERENCE',msg,state,sid)
        if purpose != 'single_pass' and (modality in ('generative_motion','source_footage') or (modality=='deterministic_graphics' and (action or shot.get('camera_movement')!='hold'))):
            capability=(capabilities or {}).get(shot.get('capability_id'))
            if not capability or capability.get('state')!='VERIFIED' or not capability.get('evidence_ref'):
                add('CAPABILITY','No verified capability evidence for intended action/route','NOT_VERIFIED',sid)
            elif modality not in capability.get('modalities',[]) or not set(action)<=set(capability.get('actions',[])) or shot.get('camera_movement') not in capability.get('camera_moves',[]):
                add('CAPABILITY','Declared operation exceeds supplied capability evidence',sid=sid)
        if modality=='deterministic_graphics' and (action or shot.get('camera_movement')!='hold'):
            # to_plan makes this a motion_graphic: hold the renderer's executable contract before selection.
            if canvas is None:
                try:canvas=render_canvas(direction['delivery']['aspect_ratio'])
                except (OSError,ValueError) as exc:canvas=exc
            if isinstance(canvas,Exception):
                add('RENDERING_INTENT',f'Render canvas unavailable for deterministic graphics: {canvas}'[:300],'NOT_VERIFIED',sid)
            elif isinstance(dur,(int,float)) and not isinstance(dur,bool) and math.isfinite(dur) and .5<=dur<=8:
                for problem in graphics_feasibility(shot,canvas,start_s=sum(durations[:-1])):
                    add('RENDERING_INTENT',problem,sid=sid)
        from .surface_direction import validate_intents
        try:
            surface_intents = validate_intents(shot.get('surface_text', []), dur)
            if surface_intents and modality not in ('generative_motion', 'source_footage'):
                raise ValueError('Environmental text requires a video shot')
            for row in surface_intents:
                if set(row['fact_ids']) - set(facts):
                    raise ValueError('Surface text refers to unknown facts')
                if any(facts[fid]['text'] not in row['text'] for fid in row['fact_ids']):
                    raise ValueError('Surface copy changes a supplied fact')
                if row['text'] not in source_text and not row['fact_ids']:
                    raise ValueError('Surface copy must be supplied or grounded in an exact fact')
            overlays.extend(row['text'] for row in surface_intents)
        except (TypeError, ValueError) as exc:
            add('SURFACE_TEXT', str(exc), sid=sid)
        shot_overlays=shot.get('overlays',[])
        if not isinstance(shot_overlays,list) or any(not isinstance(o,dict) for o in shot_overlays):raise ValueError('Overlays must be structured objects')
        for overlay in shot_overlays:
            if any(isinstance(row,dict) and row.get('text') == overlay.get('text')
                   for row in (shot.get('surface_text') if isinstance(shot.get('surface_text'), list) else [])):
                add('SURFACE_TEXT','Surface copy must not be duplicated as an overlay',sid=sid)
            if not isinstance(overlay.get('text'),str) or not overlay['text']: add('OVERLAY','Exact nonempty overlay required',sid=sid); continue
            overlays.append(overlay['text'])
            text=overlay['text']; fact=facts.get(overlay.get('fact_id'))
            if overlay.get('role')=='factual' and (not fact or text not in fact['text']):
                add('OVERLAY_FACT','Factual copy must be exact supplied text',sid=sid)
            if overlay.get('role') not in ('factual','brand','creative_label'):
                add('OVERLAY','Overlay role must distinguish facts, brand and creative labels',sid=sid)
            if overlay.get('role')=='brand' and text!=direction['advertised_identity']:
                add('OVERLAY','Brand copy must match supplied identity',sid=sid)
            start, end = overlay.get('start_s',0), overlay.get('end_s',dur)
            scale, y = overlay.get('size_scale',1), overlay.get('y_fraction',.5)
            if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in (start,end,scale,y)) or not 0 <= start < end <= dur or not .5 <= scale <= 2 or not .1 <= y <= .9:
                add('OVERLAY','Overlay timing, size and position must be bounded within the shot',sid=sid)
    # Quantitative assertions need entity/relation/unit context, not only a
    # matching number somewhere in the approved source corpus.
    from .claim_context import quantity_claim_issues
    for code,sid in quantity_claim_issues({**concept,'shots':shots,'claims':claims},direction):
        add(code,'Quantitative assertion lacks matching advertised-entity/relation/unit source context',sid=sid)
    if len(ids)!=len(set(ids)) or any(not isinstance(i,str) or not i for i in ids): add('SHOT_IDS','Unique shot IDs required')
    if not math.isclose(sum(durations),direction['delivery']['duration_s'],abs_tol=.001): add('TOTAL_DURATION','Shot durations differ from delivery')
    for required in direction['mandatory_copy']:
        if not any(required==o or required in o for o in overlays): add('MANDATORY_COPY',f'Mandatory exact copy missing: {required}')
    if len(shots)>1 and len({s.get('narrative_purpose') for s in shots})==1:
        add('NARRATIVE','Repeated identical purposes do not establish development')
    if any('camera_dsl' in shot for shot in shots) and not any(i['state']=='FAIL' for i in issues):
        from .camera_direction import camera_sequence
        try:
            camera_sequence(shots, editorial_warnings_are_errors=purpose != "single_pass")
        except ValueError as exc:
            add('CAMERA_DSL', str(exc))
    return {'state':'FAIL' if any(i['state']=='FAIL' for i in issues) else 'NOT_VERIFIED' if issues else 'PASS',
            'preproduction_ready':not issues,'generation_ready':False,
            'execution_status':'NOT_VERIFIED: Round 2 modality-aware executor and admission are required','issues':issues,
            'artistic_quality':'NOT_VERIFIED; deterministic structure checks are not proof of originality or audience response'}


class ConceptSelectionError(ValueError):
    def __init__(self, assessments):
        super().__init__('No valid concept')
        self.assessments = assessments


def select_concept(concepts, direction, *, capabilities=None, purpose='production', pair_reviews=None):
    if not isinstance(concepts,list) or not 1<=len(concepts)<=3:
        raise ValueError('Bounded competition requires 1..3 concepts')
    assessed=[]
    for i,concept in enumerate(concepts):
        if not isinstance(concept,dict):
            concept={}
        try:
            result=validate_concept(concept,direction,capabilities=capabilities,purpose=purpose)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            result={'state':'FAIL','preproduction_ready':False,'generation_ready':False,
                    'issues':[_issue('CONCEPT_SCHEMA',str(error)[:400])]}
        scores=concept.get('assessment',{})
        if not isinstance(scores,dict):
            result['issues'].append(_issue('ASSESSMENT','Assessment must be a structured object'))
            result.update(state='FAIL',preproduction_ready=False,generation_ready=False)
            scores={}
        values=[scores.get(k,0) for k in RATINGS]
        if any(isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) or not 0<=v<=5 for v in values):
            result['issues'].append(_issue('ASSESSMENT','Ratings must be bounded 0..5')); result.update(state='FAIL',preproduction_ready=False,generation_ready=False)
            values=[0]*len(RATINGS)
        assessed.append({'index':i,'name':concept.get('name'),'validation':result,'advisory_ratings':dict(zip(RATINGS,values)),
                         'rating_status':'model_or_fixture_advisory_not_calibrated',
                         'reference_ids':sorted({r for s in (concept.get('shots') or []) if isinstance(s,dict)
                                                for r in (s.get('reference_ids') or []) if isinstance(r,str)})
                         if result['preproduction_ready'] else [],
                         'production_complexity':concept.get('production_complexity','unspecified')})
    # Structural eligibility is checked before deduplication or advisory ranking.
    safe_concepts=[c if isinstance(c,dict) else {} for c in concepts]
    retained, rejected = diverse_representatives(safe_concepts, assessed, pair_reviews)
    if not retained:
        raise ConceptSelectionError(assessed)
    for index, basis in rejected.items():
        item = assessed[index]
        item['duplicate_evidence'] = basis
        item['validation']['issues'].append(_issue(
            'DUPLICATE_CONCEPT', 'Concept duplicates a retained mechanism and visual narrative'))
        item['validation'].update(state='FAIL',preproduction_ready=False,generation_ready=False)
    winner = max((assessed[i] for i in retained), key=advisory_rank)
    return deepcopy(concepts[winner['index']]), {
        'selected_index': winner['index'], 'concepts': assessed,
        'selection_reason': 'Hard validation/readiness first; balanced advisory brand, originality, clarity and craft; feasibility breaks ties',
        'diversity_evidence': 'Structural matches and bounded source-quoted planner comparisons; unresolved pairs are not verified distinct',
        'originality_evidence': 'NOT_VERIFIED; no comparative professional or audience study performed'}


def compile_instructions(concept, shot, *, alternative=None):
    from .shot_direction import ShotDirection, execution_alternative, film_look, staging_cue
    local = ShotDirection.from_spec(shot, film_look(concept))
    appearance = ' '.join(f'{name.title()}: {value}.' for name, value in local.visual_fields().items())
    keyframe = f'{local.opening}. {appearance} Render one coherent opening view, with no panels or scene changes.'
    motion='' if shot['modality'] in ('still_photography','deterministic_graphics') and not shot.get('subject_actions') and shot['camera_movement']=='hold' else (
        f"Start from the approved keyframe: {shot['keyframe']}. Subject action: {'; '.join(shot.get('subject_actions',[])) or 'none'}. Camera: {shot['camera_movement']}. End state: {shot['end_state']}. Duration: {shot['duration_s']:g} seconds. One continuous shot.")
    from .surface_direction import bare_surface_cue
    cue = bare_surface_cue(shot.get('surface_text', []))
    if cue:
        keyframe += ' ' + cue
        if motion:
            motion += ' ' + cue
    if motion and shot.get('action_stages'):
        from .action_stages import stage_text
        motion += ' ' + stage_text(shot)
    if motion and shot.get('requires_exact_identity'):
        motion += ' Preserve the approved subject shape, colour, proportions and materials throughout.'
    if motion:
        motion += f' Maintain the shot-local appearance ({appearance}). No cuts, dissolves, panels or scene replacement.'
    if alternative is not None:
        if alternative != execution_alternative(shot):
            raise ValueError('Execution staging is not canonical for this shot')
        if alternative.refresh_anchor:
            keyframe += ' ' + staging_cue(alternative, 'keyframe')
        motion += ' ' + staging_cue(alternative, 'motion')
    return {'keyframe':keyframe,'motion':motion,'overlays':deepcopy(shot.get('overlays',[])),
            'narrative_purpose':shot['narrative_purpose'],'duration_s':shot['duration_s'],
            'audio':{'mode':shot.get('audio_mode','unspecified'),'intent':shot.get('audio_intent','')},
            'text_policy':'Render required copy deterministically; never ask an image/video model to spell it',
            'reference_ids':list(shot.get('reference_ids',[]))}


def to_plan(brief, concept, direction, selection, seed, *, capabilities=None, purpose='production'):
    validation=validate_concept(concept,direction,capabilities=capabilities,purpose=purpose)
    if validation['state']=='FAIL': raise ValueError('Pre-production validation failed: '+json.dumps(validation))
    shot_specs=[]; shots=[]
    from .art_direction import rendering_intent
    design=rendering_intent(concept['art_direction'])
    for s in concept['shots']:
        compiled=compile_instructions(concept,s)
        shot_specs.append({**deepcopy(s),'instructions':compiled})
        modality={'generative_motion':'generated_video','still_photography':'generated_still',
                  'source_footage':'source_video','deterministic_graphics':'motion_graphic' if s.get('subject_actions') or s['camera_movement']!='hold' else 'title_card'}[s['modality']]
        if s.get('use_source_reference') and s['modality']=='still_photography': modality='source_photo'
        has_action=bool(s.get('subject_actions')); has_camera=s['camera_movement']!='hold'
        motion=('graphic' if modality=='motion_graphic' else 'subject_and_camera' if has_action and has_camera else
                'subject' if has_action else 'camera' if has_camera else 'none')
        overlay_specs=[]
        for i,o in enumerate(s.get('overlays',[])):
            fact_ids=([o['fact_id']] if o.get('fact_id') else [])
            fact_ids+= [f['id'] for f in direction['facts'] if f['text'] in direction['mandatory_copy'] and f['text'] in o['text']]
            overlay_specs.append(OverlaySpec(overlay_id=f"{s['shot_id']}:o{i+1}",text=o['text'],fact_ids=list(dict.fromkeys(fact_ids)),
                                              start_s=o.get('start_s',0),end_s=o.get('end_s',s['duration_s']),position=o.get('position','center'),
                                              size_scale=o.get('size_scale',design.get('overlay_size_scale',1)),
                                              **({'animation':deepcopy(o['animation'])} if o.get('animation') is not None else {}),
                                              y_fraction=o.get('y_fraction',{'top':.18,'center':.5,'bottom':.84}.get(o['position']) if 'position' in o else design.get('overlay_y_fraction',.5))))
        shots.append(Shot(shot_id=s['shot_id'],duration_s=s['duration_s'],description=s['keyframe'],
                          camera=s['camera_movement'],on_screen_text='\n'.join(o['text'] for o in s.get('overlays',[])),
                          audio=s.get('audio_intent',''),audio_intent=s.get('audio_mode','unspecified'),
                          permitted_text=s.get('permitted_text',[]),purpose=s['narrative_purpose'],modality=modality,
                          motion_requirement=motion,action='; '.join(s.get('subject_actions',[])) or (s['camera_movement'] if has_camera else ''),
                          end_state=s['end_state'],reference_ids=s.get('reference_ids',[]),background=s.get('background'),
                          identity_ids=[f"identity:{direction['advertised_identity']}"] if s.get('requires_exact_identity') else [],
                          overlays=overlay_specs,allowed_fallbacks=[],
                          **({'surface_text':deepcopy(s['surface_text'])} if s.get('surface_text') else {}),
                          **({'visual_intent':deepcopy(s['visual_intent'])} if s.get('visual_intent') else {}),
                          **({'rendering':deepcopy(s['rendering'])} if s.get('rendering') else {})))
    return Plan(brief_id=brief.brief_id,concept=concept['name'],format=concept.get('format',f"{direction['delivery']['duration_s']:g}s {direction['delivery']['aspect_ratio']} directed advertisement"),
                aspect_ratio=direction['delivery']['aspect_ratio'],duration_s=sum(s.duration_s for s in shots),
                style=json.dumps(concept['art_direction'],ensure_ascii=False),audience=direction['audience']['value'],
                must_keep=direction['mandatory_copy'],shots=shots,seed=seed,
                objective=direction['campaign_objective']['value'],objective_inferred=direction['campaign_objective']['status']=='INFERRED',
                audience_inferred=direction['audience']['status']=='INFERRED',planner='agent-b:bounded-preproduction',
                facts=[BriefFact(fact_id=f['id'],value=f['text'],source_id=f"{f['source_id']}:{brief.brief_id}#chars={f['start']}:{f['end']}",
                                 inferred=False,required=f['text'] in direction['mandatory_copy'],
                                 **({'source_sha256':f['source_sha256']} if 'source_sha256' in f else {})) for f in direction['facts']],
                references=[ReferenceAsset(reference_id=r['id'],uri=r.get('path',r.get('uri','')),sha256=r.get('sha256'),
                                           kind=r.get('kind','other'),provenance=r.get('provenance','supplied'),
                                           approved=r.get('approval')=='approved' and 'production' in r.get('allowed_uses',[]),
                                           allowed_uses=r.get('allowed_uses',[])) for r in direction['references']],
                alternatives=[x['name'] for x in selection['concepts'] if x['index']!=selection['selected_index'] and x['validation']['state']!='FAIL'],
                creative_planning={'version':'agent-b-preproduction/1','direction':direction,'selected_concept':concept,
                     'selection':selection,'shots':shot_specs,'validation':validation,'purpose':purpose,
                     'capabilities':deepcopy(capabilities or {}),'shared_contract_checkpoint':SHARED_CHECKPOINT},
                **({'production_design':design} if design else {}))


def instructions_for(plan, shot, *, alternative=None):
    data=getattr(plan,'creative_planning',{}) or {}
    stored=next((s.get('instructions') for s in data.get('shots',[]) if s['shot_id']==shot.shot_id),None)
    concept=data.get('selected_concept')
    if concept is None:return stored
    source=next((s for s in concept['shots'] if s['shot_id']==shot.shot_id),None)
    if source is None:raise ValueError('Shot is missing from selected concept metadata')
    compiled=compile_instructions(concept,source)
    if stored!=compiled:raise ValueError('Stored instructions diverged from canonical selected concept')
    return compile_instructions(concept,source,alternative=alternative) if alternative is not None else compiled


def ensure_generation_ready(plan, *, executor=None):
    data=getattr(plan,'creative_planning',None)
    if data is None:
        if not plan.is_legacy: raise ValueError('V2 intent requires validated pre-production metadata and a route-aware executor')
        return  # legacy adapter compatibility; not a new legacy certification
    if data.get('purpose')!='production': raise ValueError('Animatic/fixture plan is not authorized for production generation')
    result=validate_concept(data['selected_concept'],data['direction'],capabilities=data.get('capabilities'))
    if not result['preproduction_ready']: raise ValueError('Pre-production prerequisites unresolved: '+json.dumps(result))
    if executor != 'modality-aware-v2':
        raise ValueError('Plans require the route-aware admitted modality-aware executor')
    if not math.isclose(sum(s.duration_s for s in plan.shots), plan.duration_s, abs_tol=.001):
        raise ValueError('Plan duration differs from shot duration sum')
    if len({s.shot_id for s in plan.shots}) != len(plan.shots):
        raise ValueError('Duplicate shot IDs')
    if len(plan.shots) != len(data['shots']):
        raise ValueError('Typed storyboard length diverged from validated metadata')
    expected = to_plan(type('BriefID', (), {'brief_id': plan.brief_id})(), data['selected_concept'],
                       data['direction'], data['selection'], plan.seed,
                       capabilities=data.get('capabilities'), purpose=data['purpose'])
    design=getattr(expected,'production_design',{})
    if any(getattr(plan,'production_design',{}).get(key)!=value for key,value in design.items()):
        raise ValueError('Selected art direction diverged from deterministic rendering intent')
    if data['shots']!=expected.creative_planning['shots']:
        raise ValueError('Stored production instructions or shot metadata diverged from selected concept')
    for field in ('facts', 'references', 'must_keep', 'aspect_ratio', 'duration_s', 'style', 'concept'):
        if getattr(plan,field) != getattr(expected,field):
            raise ValueError('Grounded facts/reference locks diverged: ' + field)
    # Typed intent must agree with the preflight proposal, including exact overlay copy.
    for shot, spec, typed in zip(plan.shots, data['shots'], expected.shots):
        if shot.shot_id != spec['shot_id'] or shot.duration_s != spec['duration_s']:
            raise ValueError('Typed storyboard diverged from validated planning metadata')
        if [o.text for o in shot.overlays] != [o['text'] for o in spec.get('overlays', [])]:
            raise ValueError('Exact overlays diverged from grounded planning metadata')
        for field in ('description', 'camera', 'on_screen_text', 'modality', 'motion_requirement', 'action', 'end_state', 'reference_ids', 'identity_ids', 'allowed_fallbacks', 'overlays', 'background', 'audio', 'audio_intent', 'permitted_text','rendering','surface_text','visual_intent'):
            if getattr(shot, field, None) != getattr(typed, field, None):
                raise ValueError('Typed production intent diverged: ' + field)
