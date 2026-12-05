"""Enumerate the matched pilot, or exercise production with explicit LOCAL FAKE providers.

No live mode, remote transport, inference submission or upload implementation exists here.
Offline video uses filmed CC0 fixture bytes, never newly generated or quality-certified media.
"""
import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path

from core.config import ExecutionConfig
from core.execution import RunContext,bind
from core.providers import ProviderGateway,TransportResult
from core.schemas import Brief,CheckResult,EvaluationReport,UsableInterval
from creative.media import digest,offload,write_json
from creative.planning import ground_brief,select_concept,to_plan
from creative.production import ModelRoute,render
from creative.provider_schema import validate_arguments

REPO=Path(__file__).resolve().parents[2]
DEFAULT_SPEC=Path(__file__).with_name('round2-flower-pilot.json')


def load_spec(path=DEFAULT_SPEC):
    path=Path(path).resolve();spec=json.loads(path.read_text(encoding='utf-8'))
    if hashlib.sha256(spec['brief'].encode('utf-8')).hexdigest()!=spec['brief_sha256']:
        raise ValueError('Pilot brief hash mismatch')
    base={'repository_root':REPO,'spec_directory':path.parent}.get(spec.get('reference_path_base'))
    if base is None or spec.get('source_path_base')!='repository_root':raise ValueError('Explicit pilot path bases required')
    refs={}
    for item in spec['references']:
        rid=item['reference_id']
        if rid in refs:raise ValueError('Duplicate pilot reference')
        ref=(base/item['uri']).resolve();source=(REPO/item['source_uri']).resolve()
        if not ref.is_relative_to(base) or not source.is_relative_to(REPO):raise ValueError('Pilot path escapes its declared base')
        if not ref.is_file() or digest(ref)!=item['sha256']:raise ValueError('Pilot reference missing or hash mismatch')
        if not source.is_file() or digest(source)!=item['source_sha256']:raise ValueError('Pilot source missing or hash mismatch')
        refs[rid]={**item,'local_path':str(ref),'local_source':str(source)}
    if len(spec['shots'])!=2 or len({s['shot_id'] for s in spec['shots']})!=2:raise ValueError('Pilot must compare exactly two shots')
    if any(s['reference_id'] not in refs for s in spec['shots']):raise ValueError('Shot reference unavailable')
    return spec,refs


def dry_run(path=DEFAULT_SPEC):
    spec,refs=load_spec(path);requests=[]
    for shot in spec['shots']:
        route=spec['keyframe_route'];rid=shot['reference_id']
        args={**route['arguments'],'prompt':shot['keyframe'],route['reference_field']:[f"LOCAL_REFERENCE_NOT_TRANSFERRED:{refs[rid]['sha256']}"]}
        schema_hash=validate_arguments(route['endpoint'],args)
        requests.append({'id':'keyframe:'+shot['shot_id'],'stage':'keyframe','shot_id':shot['shot_id'],
            'endpoint':route['endpoint'],'arguments':args,'reference_sha256':refs[rid]['sha256'],
            'schema_sha256':schema_hash,'cost_bound_usd':route['cost_estimate_usd']})
    for label,route in spec['motion_routes'].items():
        for shot in spec['shots']:
            args={**route['arguments'],'prompt':shot['motion'],route['reference_field']:'PENDING_ACCEPTED_KEYFRAME:'+shot['shot_id']}
            requests.append({'id':label+':'+shot['shot_id'],'stage':'motion','shot_id':shot['shot_id'],
                'endpoint':route['endpoint'],'arguments':args,'depends_on':'keyframe:'+shot['shot_id'],
                'schema_sha256':validate_arguments(route['endpoint'],args),'cost_bound_usd':route['cost_estimate_usd']})
    if len(requests)!=6:raise ValueError('Pilot generation request count changed')
    from core.admission import exposure_bound
    from core.analyzers import VLM_ENDPOINT, OCR_ENDPOINT
    from core.clip_checks import IDENTITY_MAX_SAMPLES
    from .pilot_exposure import pilot_subgraph_items
    # Default temporal_checks samples six frames for its batched inspection.
    # One invocation per unique asset, with no assumed upload-cache savings.
    # This is deliberately not a whole-run authorization bound.
    subgraph=exposure_bound(pilot_subgraph_items(requests,
        identity_samples=IDENTITY_MAX_SAMPLES,frame_samples=6,
        vlm_endpoint=VLM_ENDPOINT,ocr_endpoint=OCR_ENDPOINT))

    return {'status':'DRY_RUN_NO_PROVIDER_CALLS','live_state':'BLOCKED','requests':requests,
        'input_validation':'Public snapshot input types only; placeholder reference/keyframe strings are not transferable URLs.',
        'reserved_evaluation_request_slots':spec['maximum_requests']['evaluation_provider_requests'],
        'maximum_provider_requests':spec['maximum_requests']['total_provider_requests'],
        'maximum_provider_requests_scope':'legacy offline fixture only; NOT a live admission limit',
        'live_maximum_provider_requests':None,
        'live_asset_subgraph_exposure':subgraph,
        'live_asset_subgraph_scope':'one evaluation per unique generated asset; no upload reuse; excludes repeated evaluation, final cut, critics and HAPE',

        'inline_reference_transfers_requiring_approval':6,'external_upload_api_requests':0,
        'destinations_requiring_approval':sorted({r['endpoint'] for r in requests}),
        'authorized_spend_usd':0,'verified_total_cost_bound_usd':None,'live_blockers':[*spec['live_blockers'],
            'Whole-run evaluator/transfer topology, migrated VLM live qualification and price bounds unresolved'],
        'stopping_conditions':spec['stop_conditions'],'mandatory_evaluation':spec['mandatory_evaluation']}


class LocalFakeTransport:
    """Finite deterministic fixture transport, with no network/import of fal_client."""
    paid=False
    supports_cancel=True
    def __init__(self,refs):self.refs=refs;self.submissions={}
    async def submit(self,endpoint,arguments):
        validate_arguments(endpoint,arguments)
        rid='MOCK_LOCAL_'+str(len(self.submissions)+1)
        value=arguments.get('image_urls',[arguments.get('image_url')])[0]
        sha=hashlib.sha256(base64.b64decode(value.split(',',1)[1],validate=True)).hexdigest()
        ref=next((r for r in self.refs.values() if r['sha256']==sha),None)
        if ref is None:raise ValueError('MOCK received an unexpected conditioning image')
        self.submissions[rid]=(endpoint,ref)
        return rid
    async def result(self,endpoint,request_id):
        actual,ref=self.submissions[request_id]
        if actual!=endpoint:raise ValueError('MOCK request endpoint mismatch')
        output={'images':[{'url':ref['local_path']}]} if endpoint=='fal-ai/flux-2/edit' else {'video':{'url':ref['local_source']}}
        return TransportResult(output,actual_model='MOCK_LOCAL_CC0_FIXTURE_NOT_GENERATED',cost_usd=0)
    async def cancel(self,*args):return True


async def mock_evaluator(*,asset,shot,plan,**kw):
    """Control-flow double; identity/action judgements are invented test values, never quality evidence."""
    families=[('technical:decode','technical'),('identity@'+shot.shot_id,'identity'),
              ('action:'+shot.shot_id,'action'),('camera:'+shot.shot_id,'camera')]
    if asset.stage!='motion':   # the real keyframe evaluator always asks these Vision questions (BUG-18)
        families+=[('composition:subject_visible@'+shot.shot_id,'composition'),('artifact:severe@'+shot.shot_id,'artifact')]
    from core.evaluation import plan_hash
    from core.requirements import keyframe_art_direction, subject_ending
    if asset.stage=='motion' and subject_ending(shot):
        families.append(('end_state:'+shot.shot_id,'action'))
    if asset.stage!='motion' and keyframe_art_direction(plan,shot):
        families.append(('composition:art_direction@'+shot.shot_id,'composition'))
    # the complete mandatory inventory the production gate now requires; every entry is an explicit mock state
    from core.evaluation import asset_required_checks
    known={cid for cid,_ in families}
    families+=[(cid,'action' if cid.startswith('event:') else cid.split(':')[0].split('@')[0])
               for cid in asset_required_checks(plan,shot,asset.stage) if cid not in known]
    checks=[CheckResult(check_id=cid,family=family,mandatory=True,state='PASS',shot_ids=[shot.shot_id],
        method='MOCK_NOT_MEASURED',evidence=['Explicit offline control-flow fixture'],
        observed=({'keyframe_sha256':asset.source_hashes[0]} if cid.startswith('provenance:keyframe@')
                  else {'action_range_s':[0,4]} if family in {'action','camera'} else {})) for cid,family in families]
    return EvaluationReport(kind='clip' if asset.stage=='motion' else 'keyframe',subject_uri=asset.uri,
        subject_sha256=asset.sha256,plan_id=plan.plan_id,plan_hash=plan_hash(plan),shot_ids=[shot.shot_id],checks=checks,
        reference_hashes={r.reference_id:r.sha256 for r in plan.references if r.reference_id in shot.reference_ids},
        evaluator_version='MOCK_FLOW_ONLY_W2',usable_intervals=[UsableInterval(start_s=0,end_s=4,
            action_state='PASS',action_evidence='MOCK complete interval; not empirical action evidence')])


mock_evaluator.version='MOCK_FLOW_ONLY_W2'


async def offline(out,path=DEFAULT_SPEC):
    spec,refs=load_spec(path);dry=dry_run(path)
    out=Path(out).resolve()
    if out.exists() and any(out.iterdir()):raise ValueError('Use a new output directory; existing work is preserved')
    out.mkdir(parents=True,exist_ok=True)
    cfg=ExecutionConfig.resolve(env={},purpose='test',budget_s=180,paid_authorized=False,
        uploads_authorized=True,max_spend_usd=0,max_requests=dry['maximum_provider_requests'])
    deadline=cfg.deadline();transport=LocalFakeTransport(refs)
    gateway=ProviderGateway(transport,spending=cfg.spending(),limits=cfg.provider_limits,journal=out/'MOCK-attempts.jsonl')
    with bind(RunContext(run_id='MOCK_FLOW_ONLY',deadline=deadline,gateway=gateway,loop=asyncio.get_running_loop())):
        from creative.reference_edit import concepts,compose_audio
        references=[{'id':rid,'path':r['local_path'],'sha256':r['sha256'],'kind':'product',
            'approval':'approved','allowed_uses':['production'],
            'provenance':'Local-only MDN CC0 derivative; external transfer is not authorized'} for rid,r in refs.items()]
        brief=Brief(brief_id='flower-pilot-offline',path=str(Path(path).resolve()),title='MDN Flower',text=spec['brief'])
        direction=ground_brief(brief,references=references);proposals=concepts(direction)
        slots={s['shot_id']:s for s in spec['shots']}
        for concept in proposals:
            for shot in concept['shots']:
                if shot['shot_id']=='s1' and shot['modality']=='still_photography':shot['reference_ids']=['flower-start']
                if shot['shot_id'] in slots:
                    own=slots[shot['shot_id']]
                    shot.update(modality='generative_motion',reference_ids=[own['reference_id']],
                        keyframe=own['keyframe'],capability_id='mock-fixture-only',permitted_fallback='fail')
        caps={'mock-fixture-only':{'state':'VERIFIED','evidence_ref':'MOCK_FLOW_ONLY_NOT_MODEL_CAPABILITY',
            'modalities':['generative_motion'],'actions':['Petals open gently'],'camera_moves':['hold']}}
        chosen,selection=select_concept(proposals,direction,capabilities=caps)
        plan=to_plan(brief,chosen,direction,selection,7,capabilities=caps)
        audio=out/'authored-score.wav'
        await offload(compose_audio,deadline=deadline,operation='pilot.local_audio',path=audio,max_s=20)
        plan=plan.model_copy(update={'production_audio':{'path':str(audio),'sha256':digest(audio),'approval':'approved'},
            'production_output':{'width':640,'height':360,'fps':'24/1'}})
        write_json(out/'plan.json',plan.model_dump(mode='json'))
        cuts={}
        for label,motion in spec['motion_routes'].items():
            candidate=await render(plan=plan,brief=brief,workdir=out/'production',deadline=deadline,gateway=gateway,
                provider_authorized=True,allow_reference_upload=True,evaluate_asset=mock_evaluator,
                local_result_roots=(REPO,Path(path).resolve().parent),
                routes={'keyframe':ModelRoute(**spec['keyframe_route']),'motion':ModelRoute(**motion)})
            # Preserve both real local edits; the executor shares exact keyframe cache entries.
            from creative.media import copy_local
            cut=out/(label+'-MOCK-NOT-AI.mp4')
            await offload(copy_local,deadline=deadline,operation='pilot.preserve_cut',source=candidate.asset_uri,
                destination=cut,expected_sha256=candidate.sha256,pass_deadline=True)
            cuts[label]={'path':str(cut),'sha256':digest(cut),'render':candidate.params['render'],
                'asset_hashes':{a.shot_id+':'+a.stage:a.sha256 for a in candidate.assets if a.shot_id},
                'actual_models':sorted({a.actual_model for a in candidate.assets if a.actual_model}),
                'quality_state':'NOT_VERIFIED_MOCK_PERCEPTION','final_acceptance':'NOT_EVALUATED_NOT_ACCEPTED'}
        report={'status':'OFFLINE_FAKE_PROVIDERS_REAL_LOCAL_RENDER','config':cfg.manifest(),'dry_run':dry,
            'authorization_scope':'LOCAL_FAKE_TRANSPORT_ONLY; no real spending or external transfer authorized',
            'submitted_fake_requests':len(transport.submissions),'real_provider_requests':0,'external_transfers':0,
            'spend':gateway.spend_breakdown(),'cuts':cuts,'selection':selection,
            'limitations':['Both model labels use the same CC0 fixture video; this is not a model-quality comparison.',
                'Mock identity/action gates only exercise control flow and caching; no model capability or preference measured.',
                'The separate filmed reference edit is available through python -m creative.reference_edit.']}
        if len(transport.submissions)!=6:raise ValueError('Offline matched-request graph changed; investigate cache reuse')
        write_json(out/'pilot-report.json',report)
        return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True);mode.add_argument('--dry-run',action='store_true');mode.add_argument('--offline',action='store_true')
    parser.add_argument('--spec',type=Path,default=DEFAULT_SPEC);parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    if args.offline:
        if args.out is None:parser.error('--offline requires a new --out directory')
        report=asyncio.run(offline(args.out,args.spec));print(json.dumps({'status':report['status'],'report':str(args.out/'pilot-report.json')}))
    else:
        report=dry_run(args.spec)
        if args.out:write_json(args.out,report)
        else:print(json.dumps(report,indent=2))


if __name__=='__main__':main()
