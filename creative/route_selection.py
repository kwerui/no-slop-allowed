"""Shot-specific selection from approved local qualification, never model-authored claims.

API schemas establish input compatibility only. Empirical action qualification and
worst-case prices must be supplied separately; this module creates neither.
Core admission and the existing Gateway remain authoritative for money/lifecycle.
"""
import math
from pathlib import Path
from .config import read_configuration
from .media import fingerprint,read_json,digest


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
        if not entry.get('sha256') or digest(path)!=entry['sha256']:
            raise ValueError('Route qualification bytes changed or unavailable')
        record=read_json(path,max_bytes=128*1024)
        if digest(path)!=entry['sha256']:raise ValueError('Route qualification bytes changed while reading')
        if not isinstance(record,dict):raise ValueError('Route qualification must be an object')
        result.append((record,entry['sha256']))
    return config,result


def compatible(record,route,shot,plan,stage,remaining_s):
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
        if shot.camera not in record.get('camera_moves',[]):return False
        # Action support is a source-bound qualification, never inferred from API prompt fields.
        specs=plan.creative_planning.get('selected_concept',{}).get('shots',[])
        spec=next((s for s in specs if s['shot_id']==shot.shot_id),{})
        if not set(spec.get('subject_actions',[]))<=set(record.get('actions',[])):return False
        if type(record.get('max_duration_s')) not in (int,float) or not math.isfinite(record['max_duration_s']):return False
        if not shot.duration_s<=float(route.arguments.get('duration',0))<=record['max_duration_s']:return False
    latency=record.get('max_latency_s')
    return type(latency) in (int,float) and math.isfinite(latency) and 0<latency<=remaining_s


def qualified(route,shot,plan,stage,remaining_s,configuration,records):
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
        if not compatible(record,route,shot,plan,stage,remaining_s):continue
        key=record.get('pricing_key');price=prices.get(key);raw=raw_prices.get(key,{})
        # A admits provenance/finite USD. B additionally binds the upper bound to this exact config.
        if not price or price['endpoint']!=route.endpoint or price['unit']!='request_upper_bound':continue
        if raw.get('arguments_sha256')!=fingerprint(route.arguments):continue
        if raw.get('basis')!='conservative_request_upper_bound':continue
        candidates.append({'qualification_sha256':sha,'endpoint':route.endpoint,'stage':stage,
            'arguments_sha256':fingerprint(route.arguments),'max_latency_s':record['max_latency_s'],
            'price':price,'pricing_key':key})
    if not candidates:raise ValueError('NOT_VERIFIED: no qualified action/reference/format/time/price route for '+shot.shot_id+':'+stage)
    return min(candidates,key=lambda c:(c['price']['usd'],c['max_latency_s'],c['qualification_sha256']))


def select(plan,deadline):
    """Return exact shot-stage routes from a bounded trusted configuration, cheapest feasible first."""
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
                    bound=qualified(route,shot,plan,stage,deadline.remaining()/len(stages),configuration,records)
                except ValueError:continue
                choices.append((bound['price']['usd'],bound['max_latency_s'],route.endpoint,route,bound))
            if not choices:raise ValueError('NOT_VERIFIED: no admitted route for '+shot.shot_id+':'+stage)
            *_,route,bound=min(choices,key=lambda c:c[:3])
            selected[shot.shot_id+':'+stage]=replace(route,cost_estimate_usd=bound['price']['usd'],
                qualification_sha256=bound['qualification_sha256'])
    return selected


def validate_paid_routes(plan,routes,generated,deadline):
    from core.admission import exposure_bound
    configuration,records=catalog();items=[];bindings=[]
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
            items.append({'kind':'generation','route':route.endpoint,'count':1,'usd_each':bound['price']['usd']})
    # Core has not published a per-asset analyzer request topology/maximum. Do not substitute a guessed score cost.
    if generated:items.append({'kind':'evaluation','route':'asset-evaluator:unbounded-topology','count':len(bindings)})
    exposure=exposure_bound(items)
    if exposure['usd_bound'] is None:raise ValueError('NOT_VERIFIED: unknown complete production exposure: '+','.join(exposure['unknown_price_routes']))
    return {'bindings':bindings,'exposure':exposure}
