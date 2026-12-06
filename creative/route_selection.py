"""Shot-specific selection from approved local qualification, never model-authored claims.

API schemas establish input compatibility only. Empirical action qualification and
worst-case prices must be supplied separately; this module creates neither.
Core admission and the existing Gateway remain authoritative for money/lifecycle.
"""
import math
import hashlib
import json
from pathlib import Path
from .config import read_configuration
from .media import fingerprint


def catalog():
    from core.admission import admit_creative_config,verify_admitted
    import os
    admitted=admit_creative_config(os.environ.get('SLON_CREATIVE_CONFIG'))
    config,base=read_configuration()
    if admitted['path']:verify_admitted(admitted['path'],admitted['sha256'])
    config['_route_admission']=admitted
    entries=config.get('route_qualifications',[])
    if not isinstance(entries,list) or len(entries)>32:
        raise ValueError('Route qualifications must be a bounded list (32 maximum)')
    result=[]
    for entry in entries:
        if not isinstance(entry,dict) or entry.get('approval')!='approved' or not entry.get('provenance'):
            raise ValueError('Route qualification lacks approval/provenance')
        path=Path(entry['path']);path=path if path.is_absolute() else base/path
        try:
            with path.open('rb') as stream:raw=stream.read(128*1024+1)
        except OSError as exc:
            raise ValueError('Route qualification bytes changed or unavailable') from exc
        if len(raw)>128*1024 or hashlib.sha256(raw).hexdigest()!=entry.get('sha256'):
            raise ValueError('Route qualification bytes changed or unavailable')
        record=json.loads(raw)
        if not isinstance(record,dict):raise ValueError('Route qualification must be an object')
        result.append((record,entry['sha256']))
    return config,result


def outgoing_dissolves(plan):
    """Source handles belong to the shot immediately before each declared dissolve."""
    overlaps = {}
    for previous, following in zip(plan.shots, plan.shots[1:]):
        transition = (getattr(following, 'rendering', None) or {}).get('transition_in')
        if isinstance(transition, dict) and transition.get('type') == 'dissolve':
            overlaps[previous.shot_id] = transition['duration_s']
    return overlaps


def compatible(record,route,shot,plan,stage,remaining_s,*,source_duration=None):
    """Exact operation/configuration match; no textual similarity proves action support."""
    if record.get('state')!='VERIFIED' or not record.get('qualification_method'):
        return False
    if record.get('endpoint')!=route.endpoint or record.get('stage')!=stage or record.get('arguments')!=route.arguments or record.get('evidence_url')!=route.evidence_url:
        return False
    if record.get('reference_field')!=route.reference_field or record.get('max_references')!=route.max_references:
        return False
    if shot.modality not in record.get('modalities',[]) or plan.aspect_ratio not in record.get('aspect_ratios',[]):
        return False
    required_refs=len(shot.reference_ids) if stage=='keyframe' else 1
    if required_refs>route.max_references or (required_refs and not route.reference_field):return False
    if shot.identity_ids and not record.get('identity_conditioning_qualified'):return False
    if stage=='motion':
        from .audio import VEO_AUDIO_ENDPOINT, foreground_cue
        wants_audio = foreground_cue(shot) is not None
        if wants_audio:
            if route.endpoint != VEO_AUDIO_ENDPOINT or route.arguments.get('generate_audio') is not True or record.get('diegetic_audio_qualified') is not True:
                return False
        elif route.arguments.get('generate_audio') is True or (
                route.endpoint == VEO_AUDIO_ENDPOINT and route.arguments.get('generate_audio') is not False):
            return False
        if source_duration is None and shot.camera not in record.get('camera_moves',[]):return False
        # Action support is a source-bound qualification, never inferred from API prompt fields.
        specs=plan.creative_planning.get('selected_concept',{}).get('shots',[])
        spec=next((s for s in specs if s['shot_id']==shot.shot_id),{})
        # The typed action also carries camera text on camera-only structured shots.
        actions=spec['subject_actions'] if 'subject_actions' in spec else (
            [shot.action] if shot.action and shot.motion_requirement!='camera' else [])
        if source_duration is None and not set(actions)<=set(record.get('actions',[])):return False
        if type(record.get('max_duration_s')) not in (int,float) or not math.isfinite(record['max_duration_s']):return False
        from .routes import route_duration_s
        try:duration=route_duration_s(route.arguments)
        except (TypeError,ValueError):return False
        delivery = shot.duration_s + outgoing_dissolves(plan).get(shot.shot_id, 0)
        if source_duration is not None and duration != source_duration:return False
        if not delivery<=duration<=record['max_duration_s']:return False
    latency=record.get('max_latency_s')
    return type(latency) in (int,float) and math.isfinite(latency) and 0<latency<=remaining_s


def qualified(route,shot,plan,stage,remaining_s,configuration,records,*,source_duration=None):
    from core.admission import verify_admitted
    if route is None:raise ValueError('Missing explicit model route: '+stage)
    raw_prices=configuration.get('pricing',{})
    if not isinstance(raw_prices,dict):raise ValueError('Route pricing requires named entries')
    admitted=configuration['_route_admission']
    if admitted['path']:verify_admitted(admitted['path'],admitted['sha256'])
    prices=admitted['prices']
    candidates=[]
    for record,sha in records:
        if route.qualification_sha256 and route.qualification_sha256!=sha:continue
        if not compatible(record,route,shot,plan,stage,remaining_s,source_duration=source_duration):continue
        key=record.get('pricing_key');price=prices.get(key);raw=raw_prices.get(key,{})
        # A admits provenance/finite USD. B additionally binds the upper bound to this exact config.
        if not price or price['endpoint']!=route.endpoint or price['unit']!='request_upper_bound':continue
        if raw.get('arguments_sha256')!=fingerprint(route.arguments):continue
        if raw.get('basis')!='conservative_request_upper_bound':continue
        if stage == 'motion' and route.arguments.get('generate_audio') is True:
            from .audio import VEO_AUDIO_USD_PER_SECOND
            from .routes import route_duration_s
            if route.arguments.get('resolution') not in {'720p', '1080p'} or price['usd'] < round(
                    VEO_AUDIO_USD_PER_SECOND * route_duration_s(route.arguments), 2):
                continue
        candidates.append({'qualification_sha256':sha,'endpoint':route.endpoint,'stage':stage,
            'arguments_sha256':fingerprint(route.arguments),'max_latency_s':record['max_latency_s'],
            'price':price,'pricing_key':key,'quality_rank':quality_rank(record)})
    if not candidates:raise ValueError('NOT_VERIFIED: no qualified action/reference/format/time/price route for '+shot.shot_id+':'+stage)
    return min(candidates,key=lambda c:(-c['quality_rank'],c['price']['usd'],c['max_latency_s'],c['qualification_sha256']))


def quality_rank(record):
    """Reviewer-declared visual quality of a qualified route (higher = stronger; default 0). Quality-first:
    the strongest qualified route wins; price and latency only break ties. Never inferred from the model name."""
    rank=record.get('quality_rank',0)
    if type(rank) is not int or not 0<=rank<=100:raise ValueError('quality_rank must be an integer in [0, 100]')
    return rank


def select(plan,deadline,*,source_duration=None):
    """Return exact shot-stage routes from a bounded trusted configuration: the strongest qualified route
    (reviewer `quality_rank`) first; price and latency only break ties (quality-first, not cheapest-first)."""
    from .production import ModelRoute
    from dataclasses import replace
    configuration,records=catalog();selected={}
    for shot in plan.shots:
        if shot.modality not in {'generated_still','generated_video'}:continue
        stages=['keyframe','motion'] if shot.modality=='generated_video' else ['keyframe']
        for stage in stages:
            choices=[]
            for record,_ in records:
                if record.get('stage')!=stage:continue
                route=ModelRoute(record['endpoint'],stage,record.get('evidence_url',''),
                    record.get('reference_field'),record.get('max_references',0),record.get('arguments',{}))
                try:
                    route.validate(stage,shot.reference_ids if stage=='keyframe' else [True])
                    bound=qualified(route,shot,plan,stage,deadline.remaining()/len(stages),configuration,records,
                                    source_duration=source_duration)
                except ValueError:continue
                choices.append((-bound['quality_rank'],bound['price']['usd'],bound['max_latency_s'],route.endpoint,
                                route,bound))
            if not choices:raise ValueError('NOT_VERIFIED: no admitted route for '+shot.shot_id+':'+stage)
            *_,route,bound=min(choices,key=lambda c:c[:4])
            selected[shot.shot_id+':'+stage]=replace(route,cost_estimate_usd=bound['price']['usd'],
                qualification_sha256=bound['qualification_sha256'])
    return selected


def _evaluation_price(configuration,endpoint,fingerprint_):
    """The admitted conservative per-request price of an evaluation route, bound to the current evaluator
    fingerprint; None when there is none (the exposure then stays unknown and blocks)."""
    price=configuration['_route_admission']['prices'].get(endpoint)
    entry=configuration.get('pricing',{}).get(endpoint,{})
    if not (price and price['endpoint']==endpoint and price['unit']=='request_upper_bound'
            and entry.get('basis')=='conservative_request_upper_bound'
            and entry.get('evaluator_fingerprint')==fingerprint_):
        return None
    if endpoint=='upload' and price['usd']!=0:
        raise ValueError('Positive upload pricing requires monetary accounting in the shared Gateway')
    return price


STAGING_JUDGE_KEY = 'hape_staging_judge'


def staging_judge_route(model):
    """The admitted, priced semantic judge used only to verify a declared same-intent execution staging, or None
    (staging then stays unauthorized). Bound to the approved planning model, an output-token cap and an input
    envelope; the per-request price is the configuration's conservative upper bound."""
    from creative.prompt_engine.verify import JudgeRoute
    configuration,_=catalog()
    price=configuration['_route_admission']['prices'].get(STAGING_JUDGE_KEY)
    entry=configuration.get('pricing',{}).get(STAGING_JUDGE_KEY,{})
    if not (model and price and price['endpoint']=='openrouter/router' and price['unit']=='request_upper_bound'
            and entry.get('basis')=='conservative_request_upper_bound' and entry.get('model')==model
            and type(entry.get('max_output_tokens')) is int and 0<entry['max_output_tokens']<=4096
            and type(entry.get('max_input_bytes')) is int and 0<entry['max_input_bytes']<=128*1024):
        return None
    return JudgeRoute(endpoint='openrouter/router',model=model,cost_estimate_usd=price['usd'],
                      max_output_tokens=entry['max_output_tokens'],max_input_bytes=entry['max_input_bytes'])


def admitted_evaluation_prices():
    """(prices, sources) of the evaluation routes (VLM, OCR, upload) from the admitted creative configuration,
    under exactly the rules validate_paid_routes applies. Core's final-cut stage prices its requests from this."""
    from core.admission import evaluator_fingerprint
    from core.analyzers import VLM_ENDPOINT, OCR_ENDPOINT
    configuration,_=catalog()
    fingerprint_=evaluator_fingerprint()['fingerprint']
    prices={};sources={}
    for endpoint in (VLM_ENDPOINT,OCR_ENDPOINT,'upload'):
        price=_evaluation_price(configuration,endpoint,fingerprint_)
        if price is not None:
            prices[endpoint]=price['usd'];sources[endpoint]=price['source']
    return prices,sources


def require_deliverable_ocr(plan):
    """C4: refuse a plan before any media spend when its mandatory final-cut OCR samples (overlay copy, surface
    crops, generative-shot probes) exceed the admitted frame cap: those checks would stay NOT_VERIFIED and the
    paid cut could never be certified. Samples are never silently dropped; the cap is never raised here."""
    try:
        import textcheck
    except ImportError:
        return
    from core.requirements import ocr_sample_plan
    cap = textcheck.max_ocr_frames()
    admitted, refused = ocr_sample_plan(plan, cap, detailed=True)
    if refused:
        raise ValueError(f'Plan needs {len(admitted)+len(refused)} mandatory OCR frames but SLON_MAX_OCR_FRAMES '
                         f'admits {cap}; the cut could not be certified. Reselect a plan with fewer text samples '
                         'or admit more OCR frames before generating')


def validate_paid_routes(plan,routes,generated,deadline,*,repair_shots=(),refresh_shots=(),cached_stages=(),
                         ending_edit_shots=()):
    from core.admission import exposure_bound, evaluator_fingerprint
    from core.analyzers import VLM_ENDPOINT, OCR_ENDPOINT
    from core.clip_checks import IDENTITY_MAX_SAMPLES
    from .experiments.pilot_exposure import asset_items
    require_deliverable_ocr(plan)
    configuration,records=catalog();items=[];bindings=[]
    from .foreground_audio import allowance as foreground_allowance, exposure as foreground_exposure
    foreground = foreground_allowance(configuration, records, plan, deadline)
    foreground_items = foreground_exposure(plan, foreground)
    items.extend(item for item in foreground_items if item['kind'] != 'upload')
    from .surface_direction import localization_allowance
    surface=localization_allowance(configuration,records,plan,deadline)
    if surface:
        items.append({'kind':'evaluation','route':surface['endpoint'],
                      'count':sum(surface['targets'].values())*surface['max_attempts'],'usd_each':surface['usd']})
    for shot in generated:
        for stage in (['keyframe','motion'] if shot.modality=='generated_video' else ['keyframe']):
            route=routes.get(shot.shot_id+':'+stage,routes.get(stage))
            bound=qualified(route,shot,plan,stage,deadline.remaining(),configuration,records)
            from .provider_schema import validate_arguments
            args={**route.arguments,'prompt':'Preflight schema validation only; no request'}
            count=len(shot.reference_ids) if stage=='keyframe' else 1
            if count:
                values=['https://example.invalid/preflight.png']*count
                args[route.reference_field]=values if route.reference_field.endswith('s') else values[0]
            bound['schema_sha256']=validate_arguments(route.endpoint,args,required=True)
            if route.cost_estimate_usd!=bound['price']['usd']:raise ValueError('Route estimate differs from approved upper bound')
            bindings.append({'shot_id':shot.shot_id,**bound})
            if (shot.shot_id,stage) in {tuple(c) for c in cached_stages}:
                continue                                   # verified cached bytes: no generation request (BUG-10)
            # Recovery generations (BUG-02): a repair-eligible stage may use ASSET_RECOVERY_GENERATIONS more
            # (prompt patch + fresh sample); a foreground-cue motion reserves one re-generation for audio that
            # FAILS listening, used only when the visual recovery used none (creative.production).
            from .audio import foreground_cue
            from .production import ANCHOR_REFRESH_GENERATIONS, ASSET_RECOVERY_GENERATIONS
            extra=ASSET_RECOVERY_GENERATIONS if shot.shot_id in repair_shots else 0
            if shot.shot_id in refresh_shots:extra+=ANCHOR_REFRESH_GENERATIONS
            if stage=='motion' and foreground_cue(shot) is not None:extra=max(extra,1)
            items.append({'kind':'generation','route':route.endpoint,
                          'count':1+extra,'usd_each':bound['price']['usd']})
    # Count cold evaluations, including a renewed anchor check before motion
    # and a check on the final source before choosing its usable interval.
    keyframes=[len(s.reference_ids) for s in generated for _ in range(2 if s.modality=='generated_video' else 1)]
    motions=[len(s.reference_ids) for s in plan.shots
             for _ in range(2 if s.modality=='generated_video' else 1)
             if s.modality in {'generated_video','source_video'}]
    from .production import ANCHOR_REFRESH_GENERATIONS as _refresh, ASSET_RECOVERY_GENERATIONS as _recover
    from .audio import foreground_cue as _cue
    from core.requirements import subject_ending
    # each recovery generation is evaluated cold; a recovered keyframe is re-checked once more before motion
    keyframes.extend(len(s.reference_ids) for s in generated if s.shot_id in repair_shots
                     for _ in range(_recover * (2 if s.modality=='generated_video' else 1)))
    motions.extend(len(s.reference_ids) for s in generated if s.modality=='generated_video'
                   for _ in range(_recover if s.shot_id in repair_shots else (1 if _cue(s) else 0)))
    keyframes.extend(len(s.reference_ids) for s in generated if s.shot_id in refresh_shots for _ in range(2*_refresh))
    motions.extend(len(s.reference_ids) for s in generated if s.shot_id in refresh_shots for _ in range(2*_refresh))
    checks=asset_items(keyframes=keyframes,motions=motions,identity_samples=IDENTITY_MAX_SAMPLES,
                       frame_samples=6,vlm_endpoint=VLM_ENDPOINT,ocr_endpoint=OCR_ENDPOINT)
    # Each cold asset evaluation may acquire evidence once more when the
    # first report is inconclusive. Reserve that exposure before generation.
    from .evaluation_adapter import ASSET_MEASUREMENT_ATTEMPTS
    checks=[{**item,'count':item['count']*ASSET_MEASUREMENT_ATTEMPTS} for item in checks]
    ending_checks = sum(2 + max(_recover if s.shot_id in repair_shots else 0, int(bool(_cue(s))))
                        + (_refresh if s.shot_id in refresh_shots else 0)
                        for s in generated if s.modality=='generated_video' and subject_ending(s))
    generated_ids = {s.shot_id for s in generated}
    ending_checks += sum(s.modality=='generated_video' and subject_ending(s)
                         and s.shot_id in ending_edit_shots and s.shot_id not in generated_ids for s in plan.shots)
    if ending_checks:
        checks.extend([{'kind':'upload','route':'upload','count':ending_checks},
                       {'kind':'evaluation','route':VLM_ENDPOINT,'count':ending_checks}])
    if surface:
        checks.append({'kind':'upload','route':'upload','count':len(surface['targets'])})
    from .continuity import required_boundaries
    boundaries=required_boundaries(plan)
    if boundaries:
        checks.extend([{'kind':'upload','route':'upload','count':boundaries},
                       {'kind':'evaluation','route':VLM_ENDPOINT,'count':boundaries}])
    # CR-031: the final cut is evaluated too (Vision, Semantic, OCR, artistic rubric, clip checks). Its first
    # round is reserved in this quote; later rounds are admitted live against what is left (core.final_cut).
    from core.final_cut import items as final_cut_items
    checks.extend(final_cut_items(plan))
    checks.extend(item for item in foreground_items if item['kind'] == 'upload')
    fingerprint_=evaluator_fingerprint()['fingerprint']
    costs={}; price_sources={}
    for item in checks:
        endpoint=item['route']
        price=_evaluation_price(configuration,endpoint,fingerprint_)
        if price is not None:
            costs[endpoint]=price['usd'];price_sources[endpoint]=price['source']
            item['usd_each']=price['usd']
        items.append(item)
    exposure=exposure_bound(items)
    if exposure['usd_bound'] is None:raise ValueError('NOT_VERIFIED: unknown complete production exposure: '+','.join(exposure['unknown_price_routes']))
    return {'bindings':bindings,'exposure':exposure,'cached_stages':[tuple(c) for c in cached_stages],'evaluator_fingerprint':fingerprint_,
            'evaluation_prices':costs,'evaluation_price_sources':price_sources,'request_items':items,
            'surface_localization':surface,'foreground_audio':foreground,'config_sha256':configuration['_route_admission']['sha256']}
