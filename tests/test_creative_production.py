"""Offline production contracts. Fake provider/evaluator results never prove creative quality."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from PIL import Image
from agent.planner import plan as async_plan, fallback_concept
from core.deadline import Deadline
from core.providers import ProviderGateway, TransportResult, SpendingPolicy
from core.schemas import Brief, EvaluationReport, CheckResult, UsableInterval, NextAction, RepairTarget
from creative.media import digest, inspect_media
from creative.planning import ground_brief, select_concept, to_plan
from creative.production import ModelRoute, render, revision_scope, select_interval


def run(coro):
    return asyncio.run(coro)


class FakeTransport:
    paid = False
    supports_cancel = True
    def __init__(self, image, video, response=None, fail=False, actual_model='provider-reported-model'):
        self.image, self.video, self.response = image, video, response
        self.calls = []; self.fail = fail; self.actual_model = actual_model
    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, arguments))
        return str(len(self.calls))
    async def result(self, endpoint, request_id):
        if self.fail:
            raise ValueError('MOCK provider rejected request')
        output = self.response if self.response is not None else (
            {'video': {'url': str(self.video)}} if endpoint == 'mock/motion' else {'images': [{'url': str(self.image)}]})
        return TransportResult(output, actual_model=self.actual_model)
    async def cancel(self, endpoint, request_id):
        return True


async def fake_evaluator(*, asset, shot, plan, **kw):
    from core.requirements import keyframe_art_direction, subject_ending
    extras = []
    if asset.stage == 'motion' and subject_ending(shot):
        extras.append(('end_state:'+shot.shot_id, 'action'))
    if asset.stage != 'motion' and keyframe_art_direction(plan,shot):
        extras.append(('composition:art_direction@'+shot.shot_id, 'composition'))
    checks=[CheckResult(check_id=cid,family=family,mandatory=True,state='PASS',shot_ids=[shot.shot_id],
        confidence=1,evidence=['mock:not-real-quality'],method='MOCK',
        time_s=(1,2) if family=='action' else None,
        observed={'action_range_s':[1,2]} if family in {'action','camera'} else {})
        for cid,family in [('technical:decode','technical'),('identity@'+shot.shot_id,'identity'),
                           ('action:'+shot.shot_id,'action'),('camera:'+shot.shot_id,'camera'),
                           # the real keyframe evaluator always asks these Vision questions (BUG-18)
                           *extras, *([] if asset.stage=='motion' else [('composition:subject_visible@'+shot.shot_id,'composition'),
                                                               ('artifact:severe@'+shot.shot_id,'artifact')])]]
    from core.evaluation import asset_required_checks, plan_hash
    families = {'delivery':'delivery', 'provenance':'provenance', 'temporal':'temporal',
                'composition':'composition', 'action':'action'}
    measured = {c.check_id for c in checks}
    checks += [CheckResult(check_id=cid, family=families[cid.split(':')[0]], mandatory=True, state='PASS',
                shot_ids=[shot.shot_id], method='MOCK', evidence=['mock:not-real-quality'],
                observed={'keyframe_sha256':asset.source_hashes[0]} if cid.startswith('provenance:keyframe@') else {})
               for cid in asset_required_checks(plan, shot, asset.stage) if cid not in measured]
    return EvaluationReport(kind='clip' if asset.stage=='motion' else 'keyframe',subject_uri=asset.uri,
        subject_sha256=asset.sha256,plan_id=plan.plan_id,plan_hash=plan_hash(plan),shot_ids=[shot.shot_id],
        reference_hashes={r.reference_id:r.sha256 for r in plan.references if r.reference_id in shot.reference_ids},
        checks=checks,usable_intervals=[UsableInterval(start_s=0,end_s=5,action_state='PASS',
            action_evidence='MOCK localized action',confidence=1)],evaluator_version='MOCK_A2')


fake_evaluator.version='MOCK_A2'


def test_w2_cache_binding_includes_complete_requirements(setup):
    from creative.production import evaluation_intent
    s=setup; p=s.make(); shot=p.shots[0]
    changed=p.model_copy(update={'must_keep':[ *p.must_keep, 'New mandatory identity constraint']})
    assert evaluation_intent(shot,p) != evaluation_intent(shot,changed)


def test_w2_generated_still_evidence_is_preserved_for_final_evaluation(setup):
    s=setup; c=run(s.execute(s.make('generated_still')))
    report=c.params['clip_reports'][0]
    assert report['kind']=='keyframe' and report['plan_id']==c.plan_id
    assert report['subject_sha256']==c.assets[0].sha256


def test_cr_complete_action_cannot_be_inferred_from_sampled_time_range(setup):
    s=setup; shot=s.make().shots[0]
    report=EvaluationReport(kind='clip',subject_uri='MOCK',checks=[
        CheckResult(check_id='action:s1',family='action',state='PASS',mandatory=True,time_s=(1,2))],
        usable_intervals=[UsableInterval(start_s=0,end_s=5,action_state='PASS',
            action_evidence='MOCK action observed in sampled frames')])
    with pytest.raises(ValueError,match='No continuous usable'):
        select_interval(shot,5,report)


def test_complete_action_range_consumes_published_core_003_007_contract(setup):
    from core.clip_checks import localize_action,PROXY_FPS
    s=setup;shot=s.make().shots[0]
    localized=localize_action(CheckResult(check_id='action:s1',family='action',state='PASS',mandatory=True),
        {'moving_idx':[int(4*PROXY_FPS),int(4.5*PROXY_FPS)]})
    report=EvaluationReport(kind='clip',subject_uri='MOCK_LOCALIZATION_ONLY',checks=[localized],
        usable_intervals=[UsableInterval(start_s=0,end_s=5,action_state='PASS',
            action_evidence='Synthetic Core localization; no real generation evidence')])
    start=select_interval(shot,5,report)
    assert start<=localized.observed['action_range_s'][0]
    assert start+shot.duration_s>=localized.observed['action_range_s'][1]
    assert start>0  # a naive first-three-seconds trim would omit the measured synthetic action


def test_complete_action_must_fit_the_actual_delivery_frames(setup):
    shot=setup.make().shots[0].model_copy(update={'duration_s':.21})
    report=EvaluationReport(kind='clip',subject_uri='MOCK',checks=[
        CheckResult(check_id='action:s1',family='action',state='PASS',mandatory=True,
                    observed={'action_range_s':[.02,.20]})],
        usable_intervals=[UsableInterval(start_s=0,end_s=1,action_state='PASS',action_evidence='offline interval')])
    assert select_interval(shot,1,report,fps=12)==0
    with pytest.raises(ValueError,match='No continuous usable interval'):
        select_interval(shot,1,report,fps=12,delivery_ticks=2)


def test_w1_repair_child_preserves_lineage_and_invalidates_old_measurements(setup):
    s=setup; p=s.make(); parent=run(s.execute(p))
    parent=parent.model_copy(update={'cost_usd':1.25,'degraded':['prior:diagnostic'],
        'attempt_ids':['historic-attempt',*parent.attempt_ids],
        'fal_request_ids':['historic-request',*parent.fal_request_ids],
        'params':{**parent.params,'evaluation':{'stale':True}}})
    snapshot=parent.model_dump(mode='json')
    feedback=NextAction(route_to='creative',instructions='Exact overlay only',
        repair_targets=[RepairTarget(shot_ids=['s1'],stage='overlay')])
    child=run(s.execute(p,parent=parent,feedback=feedback))
    assert child.cost_usd==1.25 and 'historic-attempt' in child.attempt_ids
    assert 'historic-request' in child.fal_request_ids and 'prior:diagnostic' in child.degraded
    assert 'evaluation' not in child.params and child.params['derivation']['changed_asset_ids']==[]
    assert child.params['derivation']['spatial_evidence_stale'] is False
    assert parent.model_dump(mode='json')==snapshot


def test_cr_001_stage_feedback_does_not_leak_other_target_instructions():
    from creative.production import stage_feedback
    feedback=NextAction(route_to='creative',instructions='Global mixed-stage summary',repair_targets=[
        RepairTarget(shot_ids=['s1'],stage='motion',instructions=''),
        RepairTarget(shot_ids=['s2'],stage='keyframe',instructions='Replace the entire background')])
    assert stage_feedback(feedback,'s1','motion').instructions==''


def test_cr_026_full_cut_flag_cannot_expand_an_overlay_target(setup):
    s=setup;p=s.make();parent=run(s.execute(p))
    feedback=NextAction(route_to='creative',instructions='Fix one caption',
        repair_targets=[RepairTarget(shot_ids=['s1'],stage='overlay',full_cut=True)])
    with pytest.raises(ValueError,match='full_cut flag'):
        revision_scope(p,feedback,parent)


def test_overlay_repair_retains_accepted_source_in_when_new_evidence_prefers_another_trim(setup):
    s=setup;p=s.make()
    async def late_action(**kw):
        report=await fake_evaluator(**kw)
        return report.model_copy(update={'evaluator_version':late_action.version,
            'checks':[c.model_copy(update={'observed':{'action_range_s':[2,3.75]}})
            if c.family in {'action','camera'} else c for c in report.checks]})
    late_action.version='MOCK_LATE_ACTION'
    parent=run(s.execute(p,evaluate_asset=late_action))
    prior=parent.params['storyboard_snapshot']['shots'][0]['source_in_s']
    assert prior>0
    async def earlier_action(**kw):
        report=await fake_evaluator(**kw)
        center=prior+p.shots[0].duration_s/2
        return report.model_copy(update={'evaluator_version':earlier_action.version,
            'checks':[c.model_copy(update={'observed':{'action_range_s':[center-.05,center+.05]}})
            if c.family in {'action','camera'} else c for c in report.checks]})
    earlier_action.version='MOCK_EARLIER_ACTION'
    calls=len(s.transport.calls)
    feedback=NextAction(route_to='creative',instructions='Correct one caption',
        repair_targets=[RepairTarget(shot_ids=['s1'],stage='overlay')])
    child=run(s.execute(p,parent=parent,feedback=feedback,evaluate_asset=earlier_action))
    assert child.params['storyboard_snapshot']['shots'][0]['source_in_s']==prior
    assert child.assets[1].sha256==parent.assets[1].sha256
    assert len(s.transport.calls)==calls


def test_overlay_repair_cannot_reclassify_a_continuity_boundary(setup):
    from creative.production import verify_preservation
    from core.schemas import thaw
    s=setup;p=s.make();parent=run(s.execute(p))
    planning=thaw(p.creative_planning)
    planning['selected_concept']['shots'][1]['continuity_from_previous']={'mode':'intentional_discontinuity'}
    changed=p.model_copy(update={'creative_planning':planning})
    with pytest.raises(ValueError,match='boundary continuity requirements'):
        verify_preservation(changed,parent,{'s1':{'overlay'}})


def test_ag_007_diagnostic_planning_fallback_cannot_masquerade_as_finished_ad(setup):
    from agent.planner import template_plan
    from core.requirements import provenance
    s=setup;p=template_plan(s.brief,seed=1);candidate=run(s.execute(p))
    assert candidate.degraded==['plan:diagnostic_grounded_fallback']
    checks=provenance(candidate,p,candidate.sha256)
    assert any(c.mandatory and c.state=='FAIL' for c in checks)
    assert not s.transport.calls


def test_ag_006_unpriced_production_planner_is_blocked_and_failure_is_retained(setup):
    s=setup;s.transport.paid=True  # explicit fake transport, no network implementation
    gateway=ProviderGateway(s.transport,spending=SpendingPolicy(paid_authorized=True,
        max_total_usd=1,max_requests=2))
    p=run(async_plan(brief=s.brief,gateway=gateway,deadline=Deadline.after(15),
        planning_model='mock/unpriced-llm',critique=False))
    assert not s.transport.calls and gateway.spent_usd()==0
    assert p.creative_planning['production_status']=='DEGRADED_DIAGNOSTIC'
    assert p.creative_planning['planner_failure']['state']=='NOT_VERIFIED'
    assert 'skipped_budget' in p.creative_planning['planner_failure']['reason']
    assert p.creative_planning['planner_failure']['attempt_ids']==[gateway.attempts[0].attempt_id]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    image = tmp_path/'reference.png'; Image.new('RGB', (32,32), '#AA3311').save(image)
    video = tmp_path/'motion.mp4'; video.write_bytes(b'MOCK_VIDEO_ONLY')
    audio = tmp_path/'music.wav'; audio.write_bytes(b'MOCK_AUDIO_ONLY')
    brief = Brief(brief_id='b', path='fixture', title='Flower', text='# Flower\nPromote this red flower film.\nDelivery: 12 seconds, 16:9.')
    ref = {'id': 'ref-flower', 'path': str(image), 'sha256': digest(image), 'kind': 'product',
           'provenance': 'AUTHORED MOCK', 'approval': 'approved', 'allowed_uses': ['production']}
    direction = ground_brief(brief, references=[ref]); concept = fallback_concept(direction)
    caps = {'mock': {'state': 'VERIFIED', 'evidence_ref': 'mock:fixture-only',
        'modalities': ['generative_motion', 'source_footage', 'deterministic_graphics'],
        'actions': ['petals sway', 'fade_in'], 'camera_moves': ['hold']}}
    async def inspect(path, kind, **kw):
        data = Path(path).read_bytes()
        if not data or data.startswith(b'CORRUPT'):
            raise ValueError('MOCK invalid media')
        return {'sha256': digest(path), 'duration_s': 12 if kind=='audio' else 5 if kind != 'image' else None,
                'width': 32, 'height': 32, 'fps': '24/1'}
    monkeypatch.setattr('creative.production.inspect_media', inspect)
    boards = []
    def renderer(**kw):
        boards.append(kw)
        target = Path(kw['out_dir']); target.mkdir(parents=True, exist_ok=True)
        final = target/'final.mp4'; final.write_bytes(b'MOCK_RENDER_ONLY')
        return SimpleNamespace(to_dict=lambda: {'video_path': str(final), 'sha256': digest(final),
            'duration_s': 12, 'qc': {'technical_pass': True}})
    def make(modality='generated_video', identity=True, music=False, motion_shots=1, foreground=False):
        c = deepcopy(concept); s = c['shots'][0]
        if music:
            for shot in c['shots']:shot.update(audio_mode='music',audio_intent='quiet flower study')
        s.update(modality={'generated_video':'generative_motion', 'generated_still':'still_photography',
            'source_photo':'still_photography', 'source_video':'source_footage', 'motion_graphic':'deterministic_graphics',
            'title_card':'deterministic_graphics'}[modality],
            reference_ids=['ref-flower'] if identity else [], requires_exact_identity=identity,
            capability_id='mock', subject_actions=['fade_in'] if modality == 'motion_graphic' else
                ['petals sway'] if modality in {'generated_video','source_video'} else [],
            permitted_fallback='fail' if modality in {'generated_video','source_video','motion_graphic'} else 'hold_as_designed')
        if foreground:
            s.update(audio_mode='sound', audio_intent='A petal brushes cardboard')
        if modality == 'source_photo': s['use_source_reference'] = True
        if modality == 'motion_graphic':s['rendering']={'graphics':[{'type':'rectangle_fade_in',
            'box_xywh':[48,160,544,4],'color':'#C8DEAC','fade_s':.5}]}
        for index in range(1,motion_shots):
            original=c['shots'][index]
            c['shots'][index]={**deepcopy(s),'shot_id':original['shot_id'],
                'narrative_purpose':original['narrative_purpose'],'overlays':original['overlays']}
        chosen, selected = select_concept([c], direction, capabilities=caps)
        return to_plan(brief, chosen, direction, selected, 4, capabilities=caps)
    transport = FakeTransport(image, video)
    routes = {'keyframe': ModelRoute('mock/image', 'keyframe', 'mock:API-schema', 'image_urls', 4),
              'motion': ModelRoute('mock/motion', 'motion', 'mock:API-schema', 'image_url', 1,arguments={'duration':5})}
    async def execute(p, **kwargs):
        return await render(plan=p, brief=brief, workdir=tmp_path/'work', deadline=Deadline.after(60),
            gateway=ProviderGateway(transport,spending=SpendingPolicy(uploads_authorized=True)), routes=routes, render_fn=renderer, local_result_roots=(tmp_path,),
            evaluate_asset=kwargs.pop('evaluate_asset', fake_evaluator),
            provider_authorized=kwargs.pop('provider_authorized', True),
            allow_reference_upload=kwargs.pop('allow_reference_upload', True), **kwargs)
    return SimpleNamespace(**locals())


def test_v2_renewed_anchor_rejection_refreshes_only_one_shot(setup, monkeypatch):
    from core.schemas import thaw
    from creative import production

    s = setup
    base = s.make(motion_shots=2)
    concept = thaw(base.creative_planning['selected_concept'])
    concept['shots'][0]['permitted_fallback'] = 'retry_same_stage'
    plan = to_plan(s.brief, concept, s.direction, base.creative_planning['selection'], 4,
                   capabilities=s.caps)
    shot_id, sibling = [shot.shot_id for shot in plan.shots[:2]]
    replacement = s.tmp_path/'replacement.png'
    Image.new('RGB', (32,32), '#CC4422').save(replacement)
    real_evaluate = production.evaluate
    real_transport_result = s.transport.result
    rejected = []

    async def evaluate(asset, shot, plan, evaluator, deadline, **kw):
        report = await real_evaluate(asset,shot,plan,evaluator,deadline,**kw)
        if (asset.stage == 'keyframe' and shot.shot_id == shot_id and getattr(asset,'evaluation',None) and not rejected):
            rejected.append(asset.sha256)
            changed = [c.model_copy(update={'state':'FAIL'}) if c.check_id.startswith('action:start_compatible@')
                       else c for c in report.checks]
            raise production.AssetRejected(asset, report.model_copy(update={'checks':changed}))
        return report

    async def transport_result(endpoint, request_id):
        if endpoint == 'mock/image' and rejected and not used_replacement:
            used_replacement.append(request_id)
            return TransportResult({'images':[{'url':str(replacement)}]})
        return await real_transport_result(endpoint,request_id)

    used_replacement = []
    monkeypatch.setattr(production,'evaluate',evaluate)
    monkeypatch.setattr(s.transport,'result',transport_result)
    result = run(s.execute(plan,max_parallel_shots=1))
    assets = {(a.shot_id,a.stage):a for a in result.assets}
    assert rejected == [digest(s.image)]
    assert assets[shot_id,'keyframe'].sha256 == digest(replacement)
    assert assets[shot_id,'motion'].source_hashes == [digest(replacement)]
    assert assets[shot_id,'motion'].keyframe_asset_id == assets[shot_id,'keyframe'].asset_id
    assert assets[sibling,'keyframe'].sha256 == digest(s.image)
    assert sum(route == 'mock/image' for route,_ in s.transport.calls) == 3
    assert sum(route == 'mock/motion' for route,_ in s.transport.calls) == 2
    resumed = run(s.execute(plan,max_parallel_shots=1))
    assert {(a.shot_id,a.stage):a.sha256 for a in resumed.assets} == {k:a.sha256 for k,a in assets.items()}
    assert len(s.transport.calls) == 5


def test_real_async_planner_uses_shared_gateway(setup):
    s=setup; response={'concepts':[s.concept]}
    transport=FakeTransport(s.image,s.video,response=response)
    p=run(async_plan(brief=s.brief,gateway=ProviderGateway(transport),deadline=Deadline.after(30),
        provider_authorized=True,planning_model='mock/llm',critique=False))
    assert len(transport.calls)==1 and p.planner=='gateway:openrouter/router'
    assert transport.calls[0][1]['enable_web_search'] is False
    assert p.creative_planning['provider_integration']=='shared_gateway'


def test_cr_020_independent_shots_overlap_but_motion_waits_for_its_keyframe(setup,monkeypatch):
    s=setup
    import creative.production as production
    original=production._generate;approved=set()
    async def generate(**kw):
        if kw['stage']=='motion':
            assert kw['shot'].shot_id in approved and kw['source'].shot_id==kw['shot'].shot_id
        return await original(**kw)
    monkeypatch.setattr(production,'_generate',generate)
    class ConcurrentFixture(FakeTransport):
        async def submit(self,endpoint,arguments):
            rid=await super().submit(endpoint,arguments)
            if endpoint=='mock/image':
                self.images+=1
                if self.images==2:self.ready.set()
            else:
                assert self.evaluated>=1,'Motion must follow accepted keyframe evaluation'
            return rid
        async def result(self,endpoint,request_id):
            if endpoint=='mock/image':await asyncio.wait_for(self.ready.wait(),5)
            return await super().result(endpoint,request_id)
    async def execute():
        transport=ConcurrentFixture(s.image,s.video);transport.images=0;transport.evaluated=0;transport.ready=asyncio.Event()
        gateway=ProviderGateway(transport,limits={'image':2,'video':1},spending=SpendingPolicy(uploads_authorized=True))
        async def evaluator(**kw):
            if kw['asset'].stage=='keyframe':
                transport.evaluated+=1;approved.add(kw['shot'].shot_id)
            return await fake_evaluator(**kw)
        evaluator.version = fake_evaluator.version
        candidate=await render(plan=s.make(motion_shots=2),brief=s.brief,workdir=s.tmp_path/'parallel',
            deadline=Deadline.after(30),gateway=gateway,routes=s.routes,render_fn=s.renderer,
            local_result_roots=(s.tmp_path,),provider_authorized=True,allow_reference_upload=True,evaluate_asset=evaluator)
        return candidate,gateway,transport
    candidate,gateway,transport=run(execute())
    assert gateway.max_inflight['image']==2 and gateway.max_inflight['video']==1
    assert len(transport.calls)==4 and [a.shot_id for a in candidate.assets]==['s1','s1','s2','s2']
    cached=json.loads((Path(candidate.params['creative_dir'])/'production.json').read_text(encoding='utf-8'))
    assert len(cached['assets'])==4
    (s.tmp_path/'parallel-proof.json').write_text(json.dumps({'kind':'OFFLINE_FAKE_PROVIDER_AND_RENDERER',
        'max_inflight':gateway.max_inflight,'configured_parallel_shots':candidate.params['configured_parallel_shots'],
        'cached_asset_count':len(cached['assets']),'attempts':[
            {'operation':a.operation,'state':a.state,'logical_id':a.logical_id} for a in gateway.attempts],
        'spend':gateway.spend_breakdown(),'limitations':['Control-flow only; no real model action/identity or rendered-media quality evidence']},indent=2),encoding='utf-8')


def test_cr_020_failure_cancels_and_awaits_sibling_gateway_requests(setup):
    s=setup
    class FailingFixture(FakeTransport):
        async def result(self,endpoint,request_id):
            if endpoint!='mock/motion':return await super().result(endpoint,request_id)
            self.motions+=1;order=self.motions
            if order==2:self.ready.set()
            await asyncio.wait_for(self.ready.wait(),5)
            if order==1:raise ValueError('MOCK deliberate rejected motion')
            await asyncio.Event().wait()
        async def cancel(self,endpoint,request_id):
            self.cancellations.append(request_id);return True
    async def execute():
        transport=FailingFixture(s.image,s.video);transport.motions=0;transport.ready=asyncio.Event();transport.cancellations=[]
        gateway=ProviderGateway(transport,limits={'video':2},spending=SpendingPolicy(uploads_authorized=True))
        with pytest.raises(ValueError,match='no automatic retry'):
            await render(plan=s.make(motion_shots=2),brief=s.brief,workdir=s.tmp_path/'failed-parallel',
                deadline=Deadline.after(20),gateway=gateway,routes=s.routes,render_fn=s.renderer,
                local_result_roots=(s.tmp_path,),provider_authorized=True,allow_reference_upload=True,evaluate_asset=fake_evaluator)
        assert transport.cancellations and len(transport.calls)==4 and not s.boards
        assert not gateway.open_requests and all(count==0 for count in gateway.inflight.values())
    run(execute())


@pytest.mark.parametrize('limit',[0,True,5,float('nan')])
def test_cr_020_invalid_parallelism_blocks_before_provider(setup,limit):
    s=setup
    with pytest.raises(ValueError,match='max_parallel_shots'):
        run(s.execute(s.make(),max_parallel_shots=limit))
    assert not s.transport.calls


def test_cr_020_cross_shot_input_dependencies_are_not_silently_ignored(setup):
    from creative.planning import validate_concept
    s=setup;concept=deepcopy(s.concept);concept['shots'][1]['depends_on']=['s1']
    assert any(issue['code']=='DEPENDENCY' for issue in validate_concept(concept,s.direction)['issues'])
    plan=s.make();plan=plan.model_copy(update={'shots':[plan.shots[0].model_copy(update={'depends_on':['s2']}),*plan.shots[1:]]})
    with pytest.raises(ValueError,match='dependencies'):
        run(s.execute(plan))
    assert not s.transport.calls


def test_b1_required_continuity_keeps_failed_candidate_for_core_repair(setup):
    from core.evaluation import Analyzers,Judgement
    s=setup;p=s.make('source_photo',motion_shots=2)
    concept=p.model_dump(mode='json')['creative_planning']['selected_concept']
    concept['shots'][1]['continuity_from_previous']={'mode':'same_identity','expectation':'The same red flower identity is preserved'}
    chosen,selection=select_concept([concept],s.direction,capabilities=s.caps)
    p=to_plan(s.brief,chosen,s.direction,selection,4,capabilities=s.caps)
    with pytest.raises(ValueError,match='admitted evaluator'):
        run(s.execute(p))
    assert not s.transport.calls and not s.boards
    def reject(path,questions,**kw):
        return {questions[0].question_id:Judgement(state='FAIL',evidence=('MOCK deliberate continuity defect',),method='MOCK_ONLY')}
    candidate = run(s.execute(p,analyzers=Analyzers(inspect_image=reject)))
    assert len(s.boards) == 1 and not s.transport.calls
    report=json.loads(next((s.tmp_path/'work').glob('creative-*/continuity.json')).read_text(encoding='utf-8'))
    assert report[0]['state']=='FAIL' and report[0]['mandatory']
    assert candidate.params['continuity_checks'] == report
    from core.requirements import expected_inventory
    assert report[0]['check_id'] in expected_inventory(p)


def test_b1_missing_approved_font_cannot_silently_use_default_or_spend(setup):
    s=setup;p=s.make()
    concept=p.model_dump(mode='json')['creative_planning']['selected_concept'];concept['art_direction']['rendering']={'font_id':'unavailable'}
    chosen,selection=select_concept([concept],s.direction,capabilities=s.caps)
    p=to_plan(s.brief,chosen,s.direction,selection,4,capabilities=s.caps)
    with pytest.raises(ValueError,match='font.*unavailable'):
        run(s.execute(p))
    assert not s.transport.calls


def test_ag_008_planner_discovers_only_matching_approved_source_catalog(setup,monkeypatch):
    from creative.research import source_text_hash
    s=setup;text='Flower study source: the petals are red.'
    config=s.tmp_path/'creative.json'
    config.write_text(json.dumps({'approved_source_catalog':[{'id':'flower-study',
        'identities':['Flower'],'approval':'approved','text':text,'sha256':source_text_hash(text),
        'provenance':'Authored product fixture, not live research'}]}),encoding='utf-8')
    monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(config))
    transport=FakeTransport(s.image,s.video,response={'concepts':[s.concept]})
    p=run(async_plan(brief=s.brief,gateway=ProviderGateway(transport),deadline=Deadline.after(30),
        provider_authorized=True,planning_model='mock/llm',critique=False))
    assert any(f.value==text and f.source_id.startswith('flower-study:') for f in p.facts)
    assert p.creative_planning['research_discovery']['state']=='PASS'
    assert p.creative_planning['research_discovery']['selected_ids']==['flower-study']
    assert p.creative_planning['research_state']=='approved_catalog_discovery'


@pytest.mark.parametrize('matching',[False,True])
def test_ag_008_unknown_or_unavailable_research_is_explicit(setup,matching,monkeypatch):
    s=setup;catalog=[{'id':'not-evidence','identities':['Flower' if matching else 'Unrelated brand'],
        'approval':'approved','provenance':'MOCK approved source entry','text':'Tampered snapshot',
        'sha256':'0'*64}]
    async def forbidden(*args,**kw):raise AssertionError('No remote discovery or provider upload permitted')
    monkeypatch.setattr('creative.research.fetch_bytes',forbidden)
    transport=FakeTransport(s.image,s.video,response={'concepts':[s.concept]})
    p=run(async_plan(brief=s.brief,gateway=ProviderGateway(transport),deadline=Deadline.after(30),
        provider_authorized=True,planning_model='mock/llm',critique=False,research_catalog=catalog))
    assert p.creative_planning['research_state']=='NOT_VERIFIED'
    assert p.creative_planning['research_limitations']
    assert not any(f.source_id.startswith('not-evidence:') for f in p.facts)


def test_planner_does_not_spend_from_credentials_or_missing_authorization(setup, monkeypatch):
    s=setup;monkeypatch.setenv('FAL_KEY','MOCK_NOT_A_CREDENTIAL')
    p=run(async_plan(brief=s.brief,gateway=ProviderGateway(s.transport),deadline=Deadline.after(30),planning_model='mock/llm'))
    assert not s.transport.calls and p.planner=='agent-b:grounded_fallback'


@pytest.mark.parametrize('authorized,transfer', [(False, True), (True, False)])
def test_no_provider_submission_without_authorization(setup, authorized, transfer):
    s=setup
    with pytest.raises(ValueError,match='authoriz'):
        run(s.execute(s.make(),provider_authorized=authorized,allow_reference_upload=transfer))
    assert not s.transport.calls


@pytest.mark.parametrize('failure', ['approval','hash','missing'])
def test_reference_prerequisites(setup, failure):
    s=setup;p=s.make();r=p.references[0]
    if failure=='approval':p=p.model_copy(update={'references':[r.model_copy(update={'approved':False})]})
    elif failure=='hash':s.image.write_bytes(b'changed')
    else:p=p.model_copy(update={'references':[]})
    with pytest.raises(ValueError):run(s.execute(p))
    assert not s.transport.calls


def test_keyframe_evaluation_blocks_animation(setup):
    s=setup
    async def reject(**kw):
        report=await fake_evaluator(**kw)
        return report.model_copy(update={'checks':[CheckResult(check_id='technical:decode',family='technical',mandatory=True,state='FAIL')]})
    reject.version = fake_evaluator.version
    with pytest.raises(ValueError,match='required asset check'):
        run(s.execute(s.make(),evaluate_asset=reject))
    assert [x[0] for x in s.transport.calls]==['mock/image']


def test_missing_evaluator_is_not_success(setup):
    s=setup
    with pytest.raises(ValueError,match='A2'):run(s.execute(s.make(),evaluate_asset=None))
    assert not s.transport.calls


def test_corrupt_keyframe_stops_before_motion(setup):
    s=setup;bad=s.tmp_path/'bad.png';bad.write_bytes(b'CORRUPT')
    s.transport.image=bad
    with pytest.raises(ValueError,match='invalid media'):run(s.execute(s.make()))
    assert len(s.transport.calls)==1


def test_invalid_video_fails_explicitly(setup):
    s=setup;s.video.write_bytes(b'CORRUPT')
    with pytest.raises(ValueError,match='invalid media'):run(s.execute(s.make()))
    assert len(s.transport.calls)==2 and not s.boards


def test_failed_motion_never_becomes_still_and_never_retries(setup):
    s=setup; original=s.transport.result
    async def result(endpoint,rid):
        if endpoint=='mock/motion':raise ValueError('MOCK failure')
        return await original(endpoint,rid)
    s.transport.result=result
    with pytest.raises(ValueError,match='no automatic retry or still substitution'):run(s.execute(s.make()))
    assert len(s.transport.calls)==2 and not s.boards


@pytest.mark.parametrize('mode,requests', [('generated_video',2),('generated_still',1),('source_photo',0),('source_video',0),('title_card',0),('motion_graphic',0)])
def test_modalities_use_only_required_provider_stages(setup, mode, requests):
    s=setup;p=s.make(mode, identity=mode not in {'title_card','motion_graphic'})
    c=run(s.execute(p))
    assert len(s.transport.calls)==requests and c.asset_uri
    if requests:
        assert all(a.actual_model=='provider-reported-model' and a.attempt_ids for a in c.assets)
        assert c.assets[0].reference_hashes==[digest(s.image)]
    if mode=='generated_video':
        assert c.assets[1].source_hashes==[c.assets[0].sha256]
        assert c.assets[1].conditioning['input_hashes']==[c.assets[0].sha256]
        assert c.assets[0].conditioning['input_ids']==['ref-flower']
        assert 'image_url' in s.transport.calls[1][1]
        assert s.boards[0]['storyboard']['shots'][0]['source_in_s']==0


def test_unknown_actual_model_stays_unknown(setup):
    s=setup;s.transport.actual_model=None
    c=run(s.execute(s.make('generated_still')))
    assert c.assets[0].actual_model is None and c.assets[0].requested_model=='mock/image'


def test_route_rejects_reference_incompatibility(setup):
    s=setup;s.routes['keyframe']=ModelRoute('mock/image','keyframe','mock:API')
    with pytest.raises(ValueError,match='cannot condition'):run(s.execute(s.make()))
    assert not s.transport.calls


def test_exact_overlay_and_audio_normalization_settings(setup):
    s=setup;p=s.make('source_photo')
    p=p.model_copy(update={'production_audio':{'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved'}})
    c=run(s.execute(p));board=s.boards[0]['storyboard']
    assert board['shots'][0]['on_screen_text']==p.shots[0].overlays[0].text
    assert s.boards[0]['loudness']=={'target_lufs':-16,'true_peak_dbtp':-1.5}
    assert sum(x['duration_s'] for x in board['shots'])==p.duration_s


def test_cr_017_required_music_uses_approved_catalog_and_visual_repair_preserves_it(setup):
    s=setup;p=s.make(music=True)
    catalog=[{'id':'quiet-score','path':str(s.audio),'sha256':digest(s.audio),'kind':'music',
        'approval':'approved','allowed_uses':['production'],'provenance':'Authored MOCK fixture',
        'license':'Test-only authored fixture','tags':['quiet','flower'] }]
    from core.evaluation import plan_hash
    async def bound_evaluator(**kwargs):
        report = await fake_evaluator(**kwargs)
        return report.model_copy(update={'plan_hash': plan_hash(kwargs['plan'])})
    bound_evaluator.version = fake_evaluator.version

    parent=run(s.execute(p,approved_audio_sources=catalog,evaluate_asset=bound_evaluator))
    reports = parent.params['clip_reports']
    assert reports and all(report['plan_hash']==plan_hash(p) for report in reports)
    assert parent.params['plan_snapshot']['production_audio'] is not None
    assert any(a.stage=='audio' for a in parent.assets)
    assert parent.params['audio_selection']['id']=='quiet-score'
    assert parent.params['audio_selection']['artistic_suitability']=='NOT_VERIFIED'
    assert s.boards[0]['storyboard']['audio']['music']
    child=run(s.execute(p,parent=parent,feedback=NextAction(route_to='creative',instructions='Only copy',
        repair_targets=[RepairTarget(stage='overlay',shot_ids=['s3'])])))
    assert next(a for a in parent.assets if a.stage=='audio')==next(a for a in child.assets if a.stage=='audio')
    assert child.params['audio_selection']==parent.params['audio_selection']


@pytest.mark.parametrize('change',[None,{'approval':'unapproved'},{'allowed_uses':['preview']},{'sha256':'0'*64}])
def test_cr_017_missing_or_unauthorized_music_blocks_before_generation(setup,change):
    s=setup;p=s.make(music=True)
    catalog=[] if change is None else [{'id':'score','kind':'music','path':str(s.audio),'sha256':digest(s.audio),
        'approval':'approved','allowed_uses':['production'],'provenance':'MOCK','license':'Authored',**change}]
    with pytest.raises(ValueError,match='music'):
        run(s.execute(p,approved_audio_sources=catalog))
    assert not s.transport.calls


def test_cr_017_catalog_does_not_override_intentional_silence(setup):
    s=setup;p=s.make('source_photo');assert all(x.audio_intent=='silence' for x in p.shots)
    c=run(s.execute(p,approved_audio_sources=[{'invalid':'must not be consulted'}]))
    assert not any(a.stage=='audio' for a in c.assets) and c.params['audio_selection'] is None


def test_cr_017_catalog_matches_declared_tags_with_stable_tie_break(setup):
    from creative.audio import select_music
    s=setup;p=s.make(music=True)
    base={'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved','kind':'music',
        'allowed_uses':['production'],'provenance':'MOCK','license':'Authored test fixture'}
    tracks=[{**base,'id':'a-unrelated','tags':['aggressive','fast']},
        {**base,'id':'z-quiet','tags':['quiet','flower']},{**base,'id':'b-quiet','tags':['quiet','flower']}]
    assert select_music(p,tracks)[1]['id']==select_music(p,list(reversed(tracks)))[1]['id']=='b-quiet'


def test_cr_017_short_catalog_music_cannot_be_silently_padded(setup,monkeypatch):
    s=setup
    async def short(*args,**kw):return {'duration_s':1}
    monkeypatch.setattr('creative.production.inspect_media',short)
    catalog=[{'id':'short','path':str(s.audio),'sha256':digest(s.audio),'kind':'music',
        'approval':'approved','allowed_uses':['production'],'provenance':'MOCK','license':'Authored'}]
    with pytest.raises(ValueError,match='too short'):
        run(s.execute(s.make(music=True),approved_audio_sources=catalog))
    assert not s.transport.calls


def test_targeted_motion_repair_preserves_anchor_and_audio(setup):
    s=setup;p=s.make().model_copy(update={'production_audio':{'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved'}})
    parent=run(s.execute(p));before=len(s.transport.calls)
    f=NextAction(route_to='creative',instructions='Resolve petal continuity',repair_targets=[RepairTarget(shot_ids=['s1'],stage='motion')])
    child=run(s.execute(p,parent=parent,feedback=f))
    assert len(s.transport.calls)==before+1 and s.transport.calls[-1][0]=='mock/motion'
    for stage in ['keyframe','audio']:
        a=next(a for a in parent.assets if a.stage==stage);b=next(a for a in child.assets if a.stage==stage)
        assert a.sha256==b.sha256 and b.asset_id==a.asset_id


def test_overlay_repair_does_not_generate_media(setup):
    s=setup;p=s.make();parent=run(s.execute(p));before=len(s.transport.calls)
    f=NextAction(route_to='creative',instructions='Use unchanged exact copy',repair_targets=[RepairTarget(shot_ids=['s1'],stage='overlay')])
    child=run(s.execute(p,parent=parent,feedback=f))
    assert len(s.transport.calls)==before
    assert [a.sha256 for a in parent.assets]==[a.sha256 for a in child.assets]


def test_ambiguous_regeneration_does_not_reroll(setup):
    s=setup;p=s.make();parent=run(s.execute(p))
    with pytest.raises(ValueError,match='Ambiguous'):
        revision_scope(p,NextAction(route_to='creative',targets=['slop:unrelated'],instructions='fix'),parent)


def test_cache_integrity_and_verified_reuse(setup):
    s=setup;p=s.make();c=run(s.execute(p));count=len(s.transport.calls)
    current=run(s.execute(p));assert len(s.transport.calls)==count
    Path(current.assets[0].uri).write_bytes(b'CORRUPT')
    with pytest.raises(ValueError,match='integrity'):run(s.execute(p))
    assert len(s.transport.calls)==count


def test_interval_must_contain_action_and_fit_duration(setup):
    s=setup;shot=s.make().shots[0]
    def report(intervals):
        interval=intervals[0]
        return EvaluationReport(kind='clip',subject_uri='mock',
            checks=[CheckResult(check_id='action:s1',family='action',mandatory=True,state='PASS',
                observed={'action_range_s':interval.get('action_range_s')})],
            usable_intervals=[UsableInterval(start_s=interval['start_s'],end_s=interval['end_s'],
                action_state='PASS',action_evidence='MOCK fixture')])
    assert select_interval(shot,8,report([{'start_s':2,'end_s':7,'action_range_s':[4,5],'quality':1}]))==2
    for interval in [{'start_s':0,'end_s':2,'action_range_s':[0,1]},
                     {'start_s':0,'end_s':5,'action_range_s':[0,5]},
                     {'start_s':0,'end_s':9,'action_range_s':[0,1]},
                     {'start_s':0,'end_s':5}]:
        with pytest.raises(ValueError,match='No continuous usable'):select_interval(shot,8,report([interval]))


def test_hash_mismatched_evaluation_is_rejected(setup):
    s=setup
    async def stale(**kwargs):
        report=await fake_evaluator(**kwargs)
        return report.model_copy(update={'subject_sha256':'wrong'})
    with pytest.raises(ValueError,match='binding mismatch'):run(s.execute(s.make(),evaluate_asset=stale))


def test_final_technical_qc_failure_is_not_a_candidate(setup):
    s=setup
    def failed(**kw):return SimpleNamespace(to_dict=lambda:{'qc':{'technical_pass':False}})
    with pytest.raises(ValueError,match='technical QC'):
        run(render(plan=s.make('title_card',False),brief=s.brief,workdir=s.tmp_path/'qc',deadline=Deadline.after(30),render_fn=failed))


@pytest.mark.parametrize('kind,suffix', [('image','.png'),('video','.mp4')])
def test_actual_media_inspector_rejects_corrupt_bytes(tmp_path,kind,suffix):
    path=tmp_path/('bad'+suffix);path.write_bytes(b'not valid media')
    with pytest.raises(ValueError):run(inspect_media(path,kind,deadline=Deadline.after(10)))


def test_actual_media_inspector_rejects_image_as_motion(tmp_path):
    path=tmp_path/'still.png';Image.new('RGB',(32,32)).save(path)
    with pytest.raises(ValueError,match='received still'):run(inspect_media(path,'video',deadline=Deadline.after(10)))


def test_research_unavailable_is_explicit_and_no_open_search():
    from creative.research import collect_sources
    sources,limitations=run(collect_sources([{'id':'brand','approval':'approved','url':'http://unapproved.invalid'}],deadline=Deadline.after(5)))
    assert not sources and limitations[0]['state']=='NOT_VERIFIED'


def test_core_runs_async_planner_and_production_with_one_gateway(setup,monkeypatch):
    from functools import partial
    import core.pipeline as pipeline
    from core.modules import Modules
    from core.policy import Policy
    from core.execution import current_gateway, current_deadline
    s=setup;monkeypatch.setattr(pipeline,'textcheck',None)
    transport=s.transport;original=transport.result
    proposal=s.make().creative_planning['selected_concept']
    async def response(endpoint,rid):
        if endpoint=='openrouter/router':
            return TransportResult({'concepts':[proposal]},actual_model='mock/llm')
        return await original(endpoint,rid)
    transport.result=response;gateway=ProviderGateway(transport,spending=SpendingPolicy(uploads_authorized=True))
    planner=partial(async_plan,provider_authorized=True,planning_model='mock/llm',critique=False,
                    references=[s.ref],capabilities=s.caps)
    async def production(**kw):
        assert current_gateway() is gateway and kw['deadline'].end_monotonic<=current_deadline().end_monotonic
        return await render(**kw,routes=s.routes,provider_authorized=True,allow_reference_upload=True,
                            evaluate_asset=fake_evaluator,render_fn=s.renderer,local_result_roots=(s.tmp_path,))
    modules=Modules(render=production,measure_visual=None,apply_visual=None,measure_semantic=None,sources={})
    result=run(pipeline.run_brief(s.brief,planner,modules,s.tmp_path/'core',Policy(max_rounds=0),
                                 budget_s=120,gateway=gateway))
    trace=json.loads(result.trace_path.read_text())
    assert [e for e,_ in transport.calls]==['openrouter/router','mock/image','mock/motion']
    assert len(trace['attempts'])==3 and result.final_video.exists()
    assert not result.success  # mocked asset gates do not certify final-cut advertising quality


def test_missing_anchor_does_not_broaden_motion_repair(setup):
    s=setup;p=s.make();parent=run(s.execute(p))
    parent=parent.model_copy(update={'assets':[a for a in parent.assets if a.stage!='keyframe']})
    before=len(s.transport.calls)
    f=NextAction(route_to='creative',instructions='',repair_targets=[RepairTarget(shot_ids=['s1'],stage='motion')])
    with pytest.raises(ValueError,match='cannot broaden'):run(s.execute(p,parent=parent,feedback=f))
    assert len(s.transport.calls)==before


def test_stage_specific_instructions_reach_only_motion(setup):
    s=setup;p=s.make();parent=run(s.execute(p))
    f=NextAction(route_to='creative',instructions='',repair_targets=[RepairTarget(shot_ids=['s1'],stage='motion',instructions='Keep the original petal boundary')])
    run(s.execute(p,parent=parent,feedback=f))
    assert 'Keep the original petal boundary' in s.transport.calls[-1][1]['prompt']


def test_reference_lock_cannot_be_rewritten_in_typed_plan_only(setup):
    s=setup;p=s.make();r=p.references[0]
    p=p.model_copy(update={'references':[r.model_copy(update={'sha256':'fake'})]})
    with pytest.raises(ValueError,match='reference locks'):run(s.execute(p))
    assert not s.transport.calls


def test_unchanged_graphic_asset_is_preserved(setup):
    s=setup;p=s.make('motion_graphic',False);parent=run(s.execute(p))
    f=NextAction(route_to='creative',instructions='',repair_targets=[RepairTarget(shot_ids=['s2'],stage='overlay')])
    child=run(s.execute(p,parent=parent,feedback=f))
    assert child.assets[0].sha256==parent.assets[0].sha256
    assert child.assets[0].asset_id==parent.assets[0].asset_id


def test_published_a2_evaluator_adapter_uses_real_local_keyframe_checks(setup):
    from core.evaluation import Analyzers, Judgement
    from core.schemas import MediaAsset
    from creative.evaluation_adapter import asset_evaluator
    from creative.production import evaluate
    s=setup;p=s.make();shot=p.shots[0]
    image=Path(__file__).resolve().parents[1]/'creative/fixtures/flower-reference-start.jpg'
    asset=MediaAsset(shot_id=shot.shot_id,stage='keyframe',uri=str(image),sha256=digest(image),
        intended_media_type='image',actual_media_type='image')
    def judge(*args,**kw):
        return Judgement('PASS',confidence=1,evidence=('MOCK perception only',),method='MOCK')
    analyzers=Analyzers(ocr=lambda *a,**k:[],identity=judge,
        inspect_image=lambda path,questions,**kw:{q.question_id:judge() for q in questions})
    report=run(evaluate(asset,shot,p,asset_evaluator(analyzers),Deadline.after(30)))
    from core.evaluation import EVALUATOR_VERSION
    assert report.eligible and report.evaluator_version==EVALUATOR_VERSION
    assert any(c.check_id=='technical:decode' and c.method!='MOCK' for c in report.checks)
    with pytest.raises(ValueError,match='required asset check'):
        run(evaluate(asset,shot,p,asset_evaluator(Analyzers()),Deadline.after(30)))


def test_route_requires_real_reference_and_sufficient_duration(setup):
    from creative.routes import reference_keyframe_route
    s=setup
    with pytest.raises(ValueError,match='requires reference'):
        reference_keyframe_route().validate('keyframe',[])
    s.routes['motion']=ModelRoute('mock/motion','motion','mock:API','image_url',1,arguments={'duration':2})
    with pytest.raises(ValueError,match='duration is insufficient'):run(s.execute(s.make()))
    assert not s.transport.calls


def test_inline_references_cannot_override_shared_upload_denial(setup):
    s=setup
    with pytest.raises(ValueError,match='transfer not authorized'):
        run(render(plan=s.make(),brief=s.brief,workdir=s.tmp_path/'denied',deadline=Deadline.after(30),
            gateway=ProviderGateway(s.transport),routes=s.routes,provider_authorized=True,
            allow_reference_upload=True,evaluate_asset=fake_evaluator,render_fn=s.renderer,local_result_roots=(s.tmp_path,)))
    assert not s.transport.calls


@pytest.mark.parametrize('authorized,maximum,expected',[(False,1,'skipped_unauthorized'),(True,.1,'skipped_budget')])
def test_production_cannot_override_shared_spending_policy(setup,authorized,maximum,expected):
    from dataclasses import replace
    s=setup;s.transport.paid=True
    s.routes['keyframe']=replace(s.routes['keyframe'],endpoint='fal-ai/flux-2/edit')
    gateway=ProviderGateway(s.transport,spending=SpendingPolicy(paid_authorized=authorized,
        uploads_authorized=True,max_total_usd=maximum,unknown_cost_usd=.5))
    with pytest.raises(ValueError,match=expected):
        run(direct_keyframe_policy_fixture(s,gateway,s.routes['keyframe']))
    assert not s.transport.calls and gateway.attempts[-1].state==expected


def test_default_flags_consume_shared_authorization_policy(setup):
    s=setup;gateway=ProviderGateway(s.transport,spending=SpendingPolicy(paid_authorized=True,
        uploads_authorized=True,max_total_usd=1))
    result=run(render(plan=s.make(),brief=s.brief,workdir=s.tmp_path/'inferred',deadline=Deadline.after(30),
        gateway=gateway,routes=s.routes,evaluate_asset=fake_evaluator,render_fn=s.renderer,local_result_roots=(s.tmp_path,)))
    assert result.asset_uri and len(s.transport.calls)==2
    assert [r['kind'] for r in result.params['clip_reports']]==['keyframe','clip']


def test_cr_009_paid_provider_cannot_enable_local_fixture_results(setup):
    from dataclasses import replace
    s=setup
    s.transport.paid=True  # fake transport is deliberately classified paid for this policy regression
    gateway=ProviderGateway(s.transport,spending=SpendingPolicy(paid_authorized=True,
        uploads_authorized=True,max_total_usd=1,max_requests=2))
    routes={key:replace(route,cost_estimate_usd=.1) for key,route in s.routes.items()}
    routes['keyframe']=replace(routes['keyframe'],endpoint='fal-ai/flux-2/edit')
    with pytest.raises(ValueError,match='Unapproved local'):
        run(direct_keyframe_policy_fixture(s,gateway,routes['keyframe']))
    assert [endpoint for endpoint,_ in s.transport.calls]==['fal-ai/flux-2/edit']


async def direct_keyframe_policy_fixture(s,gateway,route):
    # Isolate the existing submission/download security boundary: whole-plan
    # admission now rejects these deliberately unqualified mock plans earlier.
    # No guard is patched or bypassed inside the production stage under test.
    from creative.production import _generate,locked_references
    p=s.make();shot=p.shots[0]
    return await _generate(shot=shot,stage='keyframe',prompt=shot.description,route=route,
        refs=locked_references(p,shot),source=None,root=s.tmp_path,gateway=gateway,
        deadline=Deadline.after(30),provider_authorized=True,allow_reference_upload=True,
        download_hosts=(),evaluate_asset=fake_evaluator,plan=p,local_result_roots=(s.tmp_path,))


def test_unknown_motion_submission_is_not_resubmitted_on_resume(setup):
    from core.providers import CancelOutcome
    s=setup;original=s.transport.result
    async def outcome(endpoint,rid):
        if endpoint=='mock/motion':raise OSError('MOCK ambiguous polling failure')
        return await original(endpoint,rid)
    async def cancel(*a,**kw):return CancelOutcome.REQUESTED
    s.transport.result=outcome;s.transport.cancel=cancel
    gateway=ProviderGateway(s.transport,spending=SpendingPolicy(uploads_authorized=True))
    p=s.make()
    async def attempt():
        return await render(plan=p,brief=s.brief,workdir=s.tmp_path/'resume',deadline=Deadline.after(30),
            gateway=gateway,routes=s.routes,provider_authorized=True,allow_reference_upload=True,
            evaluate_asset=fake_evaluator,render_fn=s.renderer,local_result_roots=(s.tmp_path,))
    for _ in range(2):
        with pytest.raises(ValueError,match='unknown'):run(attempt())
    assert [e for e,_ in s.transport.calls]==['mock/image','mock/motion']


@pytest.mark.parametrize('aspect,size',[('16:9',(1280,720)),('9:16',(720,1280)),('1:1',(1024,1024))])
def test_configured_routes_preserve_delivery_aspect(setup,aspect,size,monkeypatch):
    from creative.routes import configured_routes
    s=setup;monkeypatch.delenv('SLON_MOTION_ROUTE',raising=False)
    p=s.make().model_copy(update={'aspect_ratio':aspect})
    config=configured_routes(p)
    assert config['s1:keyframe'].arguments['image_size']==dict(zip(('width','height'),size))
    assert 'motion' not in config  # expensive motion route is never chosen by shot position or default


def test_unchanged_keyframe_and_clip_reports_are_reused(setup):
    s=setup;calls=[]
    async def evaluator(**kw):
        calls.append(kw['asset'].stage)
        return await fake_evaluator(**kw)
    evaluator.version='MOCK_A2'
    p=s.make();run(s.execute(p,evaluate_asset=evaluator));run(s.execute(p,evaluate_asset=evaluator))
    assert calls==['keyframe','motion']


def test_visual_repair_cannot_add_unrequested_audio(setup):
    s=setup;p=s.make();parent=run(s.execute(p));before=len(s.transport.calls)
    p=p.model_copy(update={'production_audio':{'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved'}})
    feedback=NextAction(route_to='creative',instructions='motion only',repair_targets=[RepairTarget(shot_ids=['s1'],stage='motion')])
    with pytest.raises(ValueError,match='unaffected audio'):run(s.execute(p,parent=parent,feedback=feedback))
    assert len(s.transport.calls)==before


def test_cr_025_global_audio_change_requires_exact_audio_scope(setup):
    from creative.production import verify_preservation
    s=setup;p=s.make();parent=run(s.execute(p))
    changed=p.model_copy(update={'production_audio':{'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved'}})
    with pytest.raises(ValueError,match='unaffected audio'):
        verify_preservation(changed,parent,{'s1':{'audio'}})
    verify_preservation(changed,parent,{shot.shot_id:{'audio'} for shot in p.shots})


def test_cr_026_full_cut_requires_scope_reason_and_protected_facts(setup):
    from creative.production import verify_preservation
    s=setup;p=s.make();parent=run(s.execute(p))
    with pytest.raises(ValueError,match='explicit full_cut'):
        revision_scope(p,NextAction(route_to='creative',instructions='reason',
            repair_targets=[RepairTarget(stage='full_cut',shot_ids=['s1'])]),parent)
    with pytest.raises(ValueError,match='reason'):
        revision_scope(p,NextAction(route_to='creative',instructions='',
            repair_targets=[RepairTarget(stage='full_cut',full_cut=True)]),parent)
    scope=revision_scope(p,NextAction(route_to='creative',instructions='Explicit complete visual recut',
        repair_targets=[RepairTarget(stage='full_cut',full_cut=True)]),parent)
    assert set(scope)=={shot.shot_id for shot in p.shots}
    bad=p.model_copy(update={'must_keep':['Different offer']})
    with pytest.raises(ValueError,match='protected brief'):
        verify_preservation(bad,parent,scope,allow_full_cut=True)


def test_delivery_aspect_cannot_diverge_from_grounded_plan(setup):
    s=setup;p=s.make().model_copy(update={'aspect_ratio':'9:16'})
    with pytest.raises(ValueError,match='aspect_ratio'):run(s.execute(p))
    assert not s.transport.calls


def test_cr_029_collector_excludes_tampered_and_hashless_inline_sources():
    from creative.research import collect_sources,source_text_hash
    original={'id':'approved','approval':'approved','text':'Approved source text',
              'sha256':source_text_hash('Approved source text')}
    sources,limits=run(collect_sources([original],deadline=Deadline.after(5)))
    assert sources[0]['text']==original['text'] and not limits
    for invalid in [{**original,'text':'Tampered source text'},{**original,'sha256':None}]:
        sources,limits=run(collect_sources([invalid],deadline=Deadline.after(5)))
        assert not sources and limits[0]['state']=='NOT_VERIFIED'

def route_catalog_fixture(s,monkeypatch,records):
    """Explicitly synthetic qualification/pricing data; no real model qualification."""
    from creative.media import fingerprint
    entries=[];prices={}
    for index,(route,changes,usd) in enumerate(records):
        record={'state':'VERIFIED','qualification_method':'MOCK_STRUCTURAL_CONFORMANCE_NOT_REAL_MODEL',
            'endpoint':route.endpoint,'stage':route.stage,'evidence_url':route.evidence_url,
            'arguments':route.arguments,'reference_field':route.reference_field,'max_references':route.max_references,
            'modalities':['generated_video','generated_still'],'aspect_ratios':['16:9'],
            'actions':['petals sway'],'camera_moves':['hold'],'identity_conditioning_qualified':True,
            'max_duration_s':5,'max_latency_s':2,'pricing_key':str(index),**changes}
        path=s.tmp_path/f'qualification-{index}.json';path.write_text(json.dumps(record),encoding='utf-8')
        entries.append({'path':str(path),'sha256':digest(path),'approval':'approved','provenance':'SYNTHETIC TEST ONLY'})
        prices[str(index)]={'endpoint':route.endpoint,'unit':'request_upper_bound','source':'MOCK NEVER LIVE PRICE',
            'usd':usd,'basis':'conservative_request_upper_bound','arguments_sha256':fingerprint(route.arguments)}
    config=s.tmp_path/'routes.json';config.write_text(json.dumps({'route_qualifications':entries,'pricing':prices}),encoding='utf-8')
    monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(config));return config


def test_b2_route_selection_is_action_reference_format_time_and_cost_bound(setup,monkeypatch):
    from creative.route_selection import select
    from dataclasses import replace
    s=setup;image=s.routes['keyframe'];motion=s.routes['motion']
    expensive=replace(motion,endpoint='mock/expensive')
    route_catalog_fixture(s,monkeypatch,[(image,{},.02),(motion,{'actions':[]},.01),
        (motion,{'max_latency_s':1000},.01),(expensive,{},.2),(motion,{},.1)])
    selected=select(s.make(),Deadline.after(30))
    assert selected['s1:motion'].endpoint=='mock/motion' and selected['s1:motion'].cost_estimate_usd==.1
    assert selected['s1:motion'].qualification_sha256==digest(s.tmp_path/'qualification-4.json')
    assert selected['s1:keyframe'].cost_estimate_usd==.02
    p=s.make().model_copy(update={'aspect_ratio':'9:16'})
    with pytest.raises(ValueError,match='no admitted route'):select(p,Deadline.after(30))


def test_camera_only_motion_does_not_require_a_subject_action_route(setup,monkeypatch):
    from creative.route_selection import select
    s=setup
    p=s.make()
    concept=p.model_dump(mode='json')['creative_planning']['selected_concept']
    concept['shots'][0].update(subject_actions=[],camera_movement='slow push in')
    caps=deepcopy(s.caps)
    caps['mock']['camera_moves']=['slow push in']
    chosen,selection=select_concept([concept],s.direction,capabilities=caps)
    p=to_plan(s.brief,chosen,s.direction,selection,p.seed,capabilities=caps)
    assert p.shots[0].motion_requirement=='camera' and p.shots[0].action=='slow push in'
    route_catalog_fixture(s,monkeypatch,[(s.routes['keyframe'],{},.02),
        (s.routes['motion'],{'actions':[],'camera_moves':['slow push in']},.1)])
    assert select(p,Deadline.after(30))['s1:motion'].endpoint=='mock/motion'


def test_b2_route_qualification_tampering_and_price_config_drift_block(setup,monkeypatch):
    from creative.route_selection import select
    s=setup;config=route_catalog_fixture(s,monkeypatch,[(s.routes['keyframe'],{},.02),(s.routes['motion'],{},.1)])
    data=json.loads(config.read_text());data['pricing']['1']['arguments_sha256']='changed'
    config.write_text(json.dumps(data),encoding='utf-8')
    with pytest.raises(ValueError,match='no admitted route'):select(s.make(),Deadline.after(30))
    proof=s.tmp_path/'qualification-0.json';proof.write_bytes(b'changed')
    with pytest.raises(ValueError,match='qualification bytes changed'):select(s.make(),Deadline.after(30))


def test_b2_declared_plan_capability_cannot_authorize_an_unqualified_route(setup):
    s=setup;s.transport.paid=True
    gateway=ProviderGateway(s.transport,spending=SpendingPolicy(paid_authorized=True,uploads_authorized=True,
        max_total_usd=1,max_requests=8))
    with pytest.raises(ValueError,match='no qualified'):
        run(render(plan=s.make(),brief=s.brief,workdir=s.tmp_path/'unqualified',deadline=Deadline.after(30),
            gateway=gateway,routes=s.routes,evaluate_asset=fake_evaluator,provider_authorized=True,allow_reference_upload=True))
    assert not s.transport.calls and not gateway.attempts


def test_b2_api_schema_support_does_not_fill_unknown_evaluator_exposure(setup,monkeypatch):
    from creative.route_selection import select,validate_paid_routes
    from dataclasses import replace
    s=setup
    image=replace(s.routes['keyframe'],endpoint='fal-ai/flux-2/edit')
    motion=replace(s.routes['motion'],endpoint='fal-ai/kling-video/v2.5-turbo/pro/image-to-video',arguments={'duration':'5'})
    route_catalog_fixture(s,monkeypatch,[(image,{},.02),(motion,{},.1)])
    p=s.make();routes=select(p,Deadline.after(30))
    with pytest.raises(ValueError,match='unknown complete production exposure: .*openrouter/router/vision'):
        validate_paid_routes(p,routes,[p.shots[0]],Deadline.after(30))
    assert not s.transport.calls


def test_production_admission_prices_bounded_evaluator_and_rejects_consumed_budget(setup,monkeypatch):
    from core.admission import evaluator_fingerprint
    from core.analyzers import OCR_ENDPOINT,VLM_ENDPOINT
    from creative.production import admit_paid_execution
    from creative.route_selection import select,validate_paid_routes
    from dataclasses import replace
    s=setup
    image=replace(s.routes['keyframe'],endpoint='fal-ai/flux-2/edit')
    motion=replace(s.routes['motion'],endpoint='fal-ai/kling-video/v2.5-turbo/pro/image-to-video',arguments={'duration':'5'})
    config=route_catalog_fixture(s,monkeypatch,[(image,{},.02),(motion,{},.1)])
    data=json.loads(config.read_text())
    for endpoint,usd in [(VLM_ENDPOINT,.01),(OCR_ENDPOINT,.002),('upload',0)]:
        data['pricing'][endpoint]={'endpoint':endpoint,'unit':'request_upper_bound','source':'OFFLINE TEST',
            'usd':usd,'basis':'conservative_request_upper_bound','evaluator_fingerprint':evaluator_fingerprint()['fingerprint']}
    config.write_text(json.dumps(data),encoding='utf-8')
    p=s.make();routes=select(p,Deadline.after(30))
    admission=validate_paid_routes(p,routes,[p.shots[0]],Deadline.after(30))
    assert admission['evaluation_prices']=={VLM_ENDPOINT:.01,OCR_ENDPOINT:.002,'upload':0}
    # Asset evaluation reserves one bounded remeasurement (76 VLM, 4 OCR,
    # 168 uploads plus 2 generation requests). Final-cut exposure is separate.
    from core.final_cut import items as final_cut_items
    counts={};final={}
    for item in admission['request_items']:
        bucket=final if item.get('scope')=='final_cut' else counts
        bucket[item['route']]=bucket.get(item['route'],0)+item['count']
    # One source-ending check and one possibly different final trim each reserve an evaluation and upload.
    assert (counts[VLM_ENDPOINT],counts[OCR_ENDPOINT],counts['upload'])==(78,4,170)
    expected={}
    for item in final_cut_items(p):expected[item['route']]=expected.get(item['route'],0)+item['count']
    assert final==expected and final[VLM_ENDPOINT]>=3 and final['upload']>0
    final_usd=sum(n*{VLM_ENDPOINT:.01,OCR_ENDPOINT:.002,'upload':0}[r] for r,n in final.items())
    total=254+sum(final.values())
    assert admission['exposure']['requests_bound']==total
    assert admission['exposure']['usd_bound']==pytest.approx(.908+final_usd)
    s.transport.paid=True
    gateway=ProviderGateway(s.transport,journal=s.tmp_path/'journal.jsonl',
        spending=SpendingPolicy(paid_authorized=True,uploads_authorized=True,max_total_usd=2,max_requests=total))
    admit_paid_execution(gateway,admission,provider_authorized=True,allow_reference_upload=True)
    gateway.admitted_requests=1
    with pytest.raises(ValueError,match='request bound'):
        admit_paid_execution(gateway,admission,provider_authorized=True,allow_reference_upload=True)
    data['pricing'][VLM_ENDPOINT]['evaluator_fingerprint']='stale'
    config.write_text(json.dumps(data),encoding='utf-8')
    with pytest.raises(ValueError,match='unknown complete production exposure'):
        validate_paid_routes(p,routes,[p.shots[0]],Deadline.after(30))
    assert not s.transport.calls


def test_b2_authoritative_evaluator_fingerprint_invalidates_cached_decision(setup,monkeypatch):
    from core.admission import evaluator_fingerprint
    from creative.production import evaluate
    s=setup;p=s.make();candidate=run(s.execute(p));asset=candidate.assets[0];calls=[]
    async def counted(**kw):calls.append(kw['asset'].sha256);return await fake_evaluator(**kw)
    counted.version=fake_evaluator.version
    run(evaluate(asset,p.shots[0],p,counted,Deadline.after(10)));assert not calls
    old=evaluator_fingerprint()
    monkeypatch.setattr('core.admission.evaluator_fingerprint',lambda:{**old,'fingerprint':'different-authoritative-policy'})
    run(evaluate(asset,p.shots[0],p,counted,Deadline.after(10)));assert calls==[asset.sha256]

def test_b2_concurrent_reuse_of_identical_source_bytes_has_stage_owned_paths(setup):
    from creative.production import _copy_verified
    from core.schemas import MediaAsset
    from creative.media import offload
    s=setup
    async def execute():
        return await asyncio.gather(*[offload(_copy_verified,deadline=Deadline.after(10),operation='test.copy',
            asset=MediaAsset(shot_id=sid,stage='keyframe',uri=str(s.image),sha256=digest(s.image),actual_media_type='image'),
            root=s.tmp_path,pass_deadline=True) for sid in ('s1','s2')])
    a,b=run(execute())
    assert a.uri!=b.uri and a.sha256==b.sha256==digest(s.image)
    assert digest(a.uri)==digest(b.uri)==digest(s.image)


def test_b2_scalar_route_cannot_silently_drop_required_references():
    route=ModelRoute('mock/scalar','keyframe','mock:API','image_url',4)
    with pytest.raises(ValueError,match='all required references'):route.validate('keyframe',['one','two'])

def test_b3_gateway_planner_emits_controls_consumed_by_existing_graphic_renderer(setup):
    s=setup;fixture=s.make('motion_graphic',False)
    concept=fixture.model_dump(mode='json')['creative_planning']['selected_concept']
    concept['shots'][0]['overlays'][0]['animation']={'type':'fade_in','duration_s':.25}
    transport=FakeTransport(s.image,s.video,response={'concepts':[concept]})
    p=run(async_plan(brief=s.brief,gateway=ProviderGateway(transport),deadline=Deadline.after(20),
        provider_authorized=True,planning_model='mock/planner',critique=False,
        capabilities=s.caps,references=[s.ref]))
    request=json.loads(transport.calls[0][1]['prompt'])
    assert request['render_canvas']=={'width':1280,'height':720,'fps':'24/1'}
    assert p.shots[0].modality=='motion_graphic'
    result=run(s.execute(p))
    assert result.assets[0].actual_model=='deterministic:existing-renderer-graphics-v1'
    assert result.assets[0].metadata['sha256']==result.assets[0].sha256
    assert not s.transport.calls
    assert s.boards[0]['storyboard']['shots'][0]['text_layers'][0]['animation']=={'type':'fade_in','duration_s':.25}


def test_quality_first_the_strongest_qualified_route_wins_over_the_cheapest(setup,monkeypatch):
    from creative.route_selection import select
    from dataclasses import replace
    s=setup;image=s.routes['keyframe'];motion=s.routes['motion']
    strong=replace(motion,endpoint='mock/strong-motion')
    route_catalog_fixture(s,monkeypatch,[(image,{},.02),(motion,{'quality_rank':1},.1),(strong,{'quality_rank':9},.9)])
    selected=select(s.make(),Deadline.after(30))
    assert selected['s1:motion'].endpoint=='mock/strong-motion' and selected['s1:motion'].cost_estimate_usd==.9
    route_catalog_fixture(s,monkeypatch,[(image,{},.02),(motion,{'quality_rank':'best'},.1)])
    with pytest.raises(ValueError):select(s.make(),Deadline.after(30))


def test_delivery_canvas_comes_from_the_approved_configuration():
    from creative.routes import delivery_output
    assert delivery_output({},'16:9')=={'width':1280,'height':720,'fps':'24/1'}
    full_hd={'width':1920,'height':1080,'fps':'30/1'}
    assert delivery_output({'production_output':full_hd},'16:9')==full_hd
    for bad in ({'width':1920,'height':1080,'fps':'90/1'},{'width':1080,'height':1920,'fps':'30/1'},
                {'width':1921,'height':1080,'fps':'30/1'},{'width':1920,'height':1080}):
        with pytest.raises(ValueError):delivery_output({'production_output':bad},'16:9')


def test_resume_admission_quotes_only_generation_that_is_not_already_verified(setup,monkeypatch,tmp_path):
    """BUG-10: a resumed production does not re-quote stages whose validated bytes are cached; their
    evaluation stays quoted (cached assets are re-evaluated). Tampered or re-referenced bytes are not cached."""
    from core.admission import evaluator_fingerprint
    from core.analyzers import OCR_ENDPOINT,VLM_ENDPOINT
    from creative.production import _cached_stages
    from creative.route_selection import select,validate_paid_routes
    from creative.media import digest
    from dataclasses import replace
    s=setup
    image=replace(s.routes['keyframe'],endpoint='fal-ai/flux-2/edit')
    motion=replace(s.routes['motion'],endpoint='fal-ai/kling-video/v2.5-turbo/pro/image-to-video',arguments={'duration':'5'})
    config=route_catalog_fixture(s,monkeypatch,[(image,{},.02),(motion,{},.1)])
    data=json.loads(config.read_text())
    for endpoint,usd in [(VLM_ENDPOINT,.01),(OCR_ENDPOINT,.002),('upload',0)]:
        data['pricing'][endpoint]={'endpoint':endpoint,'unit':'request_upper_bound','source':'OFFLINE TEST',
            'usd':usd,'basis':'conservative_request_upper_bound','evaluator_fingerprint':evaluator_fingerprint()['fingerprint']}
    config.write_text(json.dumps(data),encoding='utf-8')
    p=s.make();routes=select(p,Deadline.after(30));shot=p.shots[0]
    full=validate_paid_routes(p,routes,[shot],Deadline.after(30))
    # a workspace with the keyframe's verified bytes cached
    from creative.production import locked_references
    refs=[r.sha256 for r in locked_references(plan=p,shot=shot)]
    work=tmp_path/'resume';root=work/'creative-x';root.mkdir(parents=True)
    media=root/'k.png';media.write_bytes(b'verified keyframe bytes')
    entry={'shot_id':shot.shot_id,'stage':'keyframe','uri':str(media),'sha256':digest(media),'validation':'PASS',
           'cache_key':'k1','reference_hashes':refs}
    cache_path=root/'production.json'
    cache_path.write_text(json.dumps({'assets':[entry]}),encoding='utf-8')
    cache_inputs=dict(generated=[shot],refs_by_shot={shot.shot_id:locked_references(plan=p,shot=shot)})
    cached=_cached_stages(cache_path=cache_path,**cache_inputs)
    assert cached==[(shot.shot_id,'keyframe')]
    assert _cached_stages(cache_path=work/'creative-child'/'production.json',**cache_inputs)==[]
    resumed=validate_paid_routes(p,routes,[shot],Deadline.after(30),cached_stages=cached)
    gen=lambda a:[i for i in a['request_items'] if i['kind']=='generation']
    assert [i['route'] for i in gen(resumed)]==[motion.endpoint] and len(gen(full))==2
    assert [i for i in resumed['request_items'] if i['kind']!='generation']==[i for i in full['request_items'] if i['kind']!='generation']
    assert resumed['exposure']['usd_bound']==pytest.approx(full['exposure']['usd_bound']-.02*(1+0))
    # tampered bytes or a different reference lock are never treated as cached
    media.write_bytes(b'tampered')
    assert _cached_stages(cache_path=cache_path,**cache_inputs)==[]
    media.write_bytes(b'verified keyframe bytes');entry['reference_hashes']=['other']
    (root/'production.json').write_text(json.dumps({'assets':[entry]}),encoding='utf-8')
    assert _cached_stages(cache_path=cache_path,**cache_inputs)==[]


@pytest.mark.parametrize('duration',[1.0,float('nan'),None])
def test_bug31_explicit_short_music_refused_before_generation(setup,monkeypatch,duration):
    import creative.production as production
    s=setup
    p=s.make(music=True).model_copy(update={'production_audio':{
        'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved'}})
    original=production.inspect_media
    async def inspect(path,kind,**kw):
        if kind=='audio':
            return {'sha256':digest(path),'duration_s':duration}
        return await original(path,kind,**kw)
    monkeypatch.setattr(production,'inspect_media',inspect)
    with pytest.raises(ValueError,match='too short'):
        run(s.execute(p))
    assert not s.transport.calls and not s.boards


def test_bug31_full_length_explicit_music_still_accepted(setup):
    s=setup
    p=s.make(music=True).model_copy(update={'production_audio':{
        'path':str(s.audio),'sha256':digest(s.audio),'approval':'approved'}})
    result=run(s.execute(p))
    assert result.asset_uri and any(a.stage=='audio' for a in result.assets)


@pytest.mark.parametrize('target',['s1','s2'])
def test_bug41_overlay_cannot_change_canonical_composition(setup,target):
    from creative.production import verify_preservation
    from core.schemas import thaw
    s=setup;p=s.make()
    parent=SimpleNamespace(params={'plan_snapshot':p.model_dump(mode='json')})
    data=thaw(p.creative_planning)
    concept=data['selected_concept']
    original=concept['shots'][0]['composition']
    concept['shots'][0]['composition']=original+'; different framing and negative space'
    changed=to_plan(s.brief,concept,data['direction'],data['selection'],p.seed,
                    capabilities=data['capabilities'])
    with pytest.raises(ValueError,match='canonical shot intent'):
        verify_preservation(changed,parent,{target:{'overlay'}})


def test_bug41_scoped_keyframe_composition_is_allowed(setup):
    from creative.production import verify_preservation
    from core.schemas import thaw
    s=setup;p=s.make()
    parent=SimpleNamespace(params={'plan_snapshot':p.model_dump(mode='json')})
    data=thaw(p.creative_planning)
    concept=data['selected_concept']
    concept['shots'][0]['composition']+='; more negative space'
    changed=to_plan(s.brief,concept,data['direction'],data['selection'],p.seed,
                    capabilities=data['capabilities'])
    verify_preservation(changed,parent,{'s1':{'keyframe'}})
    parent = SimpleNamespace(params={'plan_snapshot': changed.model_dump(mode='json'),
                                     'origin_plan_snapshot': p.model_dump(mode='json')})
    concept['shots'][0]['composition'] += '; remove all remaining product context'
    drifted = to_plan(s.brief, concept, data['direction'], data['selection'], p.seed,
                      capabilities=data['capabilities'])
    with pytest.raises(ValueError, match='original canonical shot intent'):
        verify_preservation(drifted, parent, {'s1': {'keyframe'}})
    verify_preservation(p, parent, {'s1': {'keyframe'}})


def test_bug62_contact_sheet_preserves_native_detail_and_does_not_upscale(tmp_path):
    from creative.continuity import contact_sheet
    # Adjacent single-pixel stripes disappear when 640x360 is reduced to 320x180.
    from PIL import ImageDraw
    detailed=Image.new('RGB',(640,360),'black')
    draw=ImageDraw.Draw(detailed)
    for x in range(0,640,2):
        draw.line((x,0,x,359),fill='white')
    path=tmp_path/'detail.png'
    detailed.save(path)
    small=tmp_path/'small.png'
    Image.new('RGB',(32,32),'red').save(small)
    dest=contact_sheet([(0,path),(1,small),(2,path),(3,path)],tmp_path/'sheet.png')
    with Image.open(dest) as sheet:
        assert sheet.size==(1280,776)
        assert sheet.getpixel((0,28))==(255,255,255)
        assert sheet.getpixel((1,28))==(0,0,0)
        red=sum(1 for pixel in sheet.crop((640,28,1280,388)).getdata() if pixel==(255,0,0))
        assert red==32*32

@pytest.mark.parametrize("stage", ["keyframe", "motion"])
def test_inconclusive_asset_remeasured_without_regeneration(setup, stage):
    s=setup
    seen=[]
    async def uncertain_once(**kw):
        asset=kw["asset"]
        report=await fake_evaluator(**kw)
        if asset.stage == stage:
            seen.append(asset.sha256)
            if len(seen) == 1:
                target = 'composition:subject_visible@' if stage == 'keyframe' else 'action:'
                return report.model_copy(update={"checks":[
                    c.model_copy(update={"state":"NOT_VERIFIED","evidence":[]})
                    if c.check_id.startswith(target) else c for c in report.checks]})
        return report
    uncertain_once.version = fake_evaluator.version
    candidate=run(s.execute(s.make(),evaluate_asset=uncertain_once))
    assert candidate.assets
    assert len(seen)>=2 and len(set(seen))==1
    assert [x[0] for x in s.transport.calls]==["mock/image","mock/motion"]
    assert list(s.tmp_path.rglob("remeasure-*.json"))


def test_unresolved_asset_measurement_stops_after_one_retry(setup):
    s=setup
    seen=[]
    async def uncertain(**kw):
        seen.append(kw["asset"].sha256)
        report=await fake_evaluator(**kw)
        return report.model_copy(update={"checks":[
            c.model_copy(update={"state":"NOT_VERIFIED","evidence":[]})
            if c.check_id.startswith("composition:subject_visible@") else c
            for c in report.checks]})
    uncertain.version = fake_evaluator.version
    with pytest.raises(ValueError,match="required asset check"):
        run(s.execute(s.make(),evaluate_asset=uncertain))
    assert len(seen)==2 and seen[0]==seen[1]
    assert [x[0] for x in s.transport.calls]==["mock/image"]


def test_confirmed_asset_failure_is_not_remeasured_until_pass(setup):
    s=setup
    seen=[]
    async def failed(**kw):
        seen.append(kw["asset"].sha256)
        report=await fake_evaluator(**kw)
        return report.model_copy(update={"checks":[
            c.model_copy(update={"state":"FAIL"})
            if c.check_id.startswith("composition:subject_visible@") else c
            for c in report.checks]})
    failed.version = fake_evaluator.version
    with pytest.raises(ValueError,match="required asset check"):
        run(s.execute(s.make(),evaluate_asset=failed))
    assert len(seen)==1
    assert [x[0] for x in s.transport.calls]==["mock/image"]


def test_veo_audio_routes_require_exact_qualification_and_audio_inclusive_price(setup, monkeypatch):
    from dataclasses import replace
    from creative.route_selection import select
    from creative.prompt_engine.compiler import request_parameters, _prompt_text, I2V_ORDER
    from creative.prompt_engine.profiles import PROFILES

    s = setup
    plan = s.make()
    shot = plan.shots[0].model_copy(update={'audio_intent': 'sound', 'audio': 'Petals brush the paper'})
    sounded = plan.model_copy(update={'shots': [shot, *plan.shots[1:]]})
    silent_route = replace(s.routes['motion'], endpoint='fal-ai/veo3.1/image-to-video',
        arguments={'duration': '4s', 'resolution': '1080p', 'generate_audio': False})
    sound_route = replace(silent_route, arguments={**silent_route.arguments, 'generate_audio': True})
    base = [(s.routes['keyframe'], {}, .02), (silent_route, {}, .8)]
    route_catalog_fixture(s, monkeypatch, [*base, (sound_route, {'diegetic_audio_qualified': True}, .8)])
    assert select(plan, Deadline.after(60))['s1:motion'].arguments['generate_audio'] is False
    with pytest.raises(ValueError, match='no admitted route for s1:motion'):
        select(sounded, Deadline.after(60))
    route_catalog_fixture(s, monkeypatch, [*base, (sound_route, {}, 1.6)])
    with pytest.raises(ValueError, match='no admitted route for s1:motion'):
        select(sounded, Deadline.after(60))
    route_catalog_fixture(s, monkeypatch, [*base, (sound_route, {'diegetic_audio_qualified': True}, 1.6)])
    selected = select(sounded, Deadline.after(60))['s1:motion']
    assert selected.arguments['generate_audio'] is True and selected.cost_estimate_usd == 1.6
    profile = next(p for p in PROFILES.values() if p.endpoint == sound_route.endpoint)
    assert request_parameters(profile, shot, 4)['generate_audio'] is True
    assert request_parameters(profile, plan.shots[0], 4)['generate_audio'] is False
    wire = _prompt_text(SimpleNamespace(global_components=[], components=[], temporal_segments=[],
        spatial_constraints=[], constraints=[], stage='motion'), I2V_ORDER, shot)
    assert 'Petals brush the paper' in wire and 'No score, music' in wire


@pytest.mark.parametrize('outcome', ['clean', 'isolated', 'residual_music', 'malformed', 'missing_route', 'retry'])
def test_automatic_foreground_assessment_and_scoped_repair(setup, monkeypatch, outcome):
    from dataclasses import replace
    from agent.planner import score_whole_film
    from creative.foreground_audio import LISTEN, SEPARATE
    from core.admission import evaluator_fingerprint
    from rendering.tools import require_tool, run as run_process

    s = setup
    def ffmpeg(*args):
        result = run_process([require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y', *map(str,args)], timeout=15)
        assert result.returncode == 0, result.stderr
    ffmpeg('-f','lavfi','-i','color=red:s=32x32:r=24:d=5',
        '-f','lavfi','-i','sine=f=719:r=24000:d=5',
        '-c:v','libx264','-threads','1','-c:a','aac',s.video)
    resampled = s.tmp_path/'motion-2.mp4'            # a fresh Veo sample: different bytes, same cue
    ffmpeg('-f','lavfi','-i','color=red:s=32x32:r=24:d=5',
        '-f','lavfi','-i','sine=f=719:r=24000:d=5',
        '-c:v','libx264','-threads','1','-crf','30','-c:a','aac',resampled)
    target = s.tmp_path/'isolated.wav'
    # Fallback concept gives s1 three seconds. This fixture has the same
    # timestamped event as the first assessment, in a different audio stem.
    plan = s.make(foreground=True)
    ffmpeg('-f','lavfi','-i',f'sine=f=719:r=24000:d={plan.shots[0].duration_s}', target)

    def answer(music=False):
        return {'output': json.dumps(dict(cue='PRESENT', music='PRESENT' if music else 'ABSENT',
            interference='ABSENT', intelligible='N/A', confidence=.96, reason='Fixture tone localized in the decoded excerpt',
            cue_s=[.25, .75]))}
    calls = []
    async def fake_result(self, endpoint, request_id):
        calls.append(endpoint)
        if endpoint == LISTEN:
            if outcome == 'malformed':
                return TransportResult({'output':'{"cue":'}, actual_model='test/audio')
            first = calls.count(LISTEN) == 1
            if outcome == 'retry' and first:          # first clip: the required sound is missing -> FAIL
                return TransportResult({'output': json.dumps(dict(cue='ABSENT', music='ABSENT', interference='ABSENT',
                    intelligible='N/A', confidence=.95, reason='Fixture: no cue heard', cue_s=None))},
                    actual_model='test/audio')
            return TransportResult(answer(outcome in {'isolated','residual_music'} and
                (first or outcome == 'residual_music')), actual_model='test/audio')
        if endpoint == SEPARATE:
            return TransportResult({'target': {'url': str(target)}}, actual_model=SEPARATE)
        if endpoint == 'fal-ai/veo3.1/image-to-video':
            second = calls.count(endpoint) == 2
            return TransportResult({'video': {'url': str(resampled if second else s.video)}}, actual_model=endpoint)
        return TransportResult({'images': [{'url': str(s.image)}]}, actual_model=endpoint)
    async def upload(self, path):
        assert Path(path).is_file()
        return 'https://example.invalid/' + digest(path)
    monkeypatch.setattr(FakeTransport, 'result', fake_result)
    monkeypatch.setattr(FakeTransport, 'upload', upload, raising=False)
    assert score_whole_film(plan).shots[0].audio_intent == 'sound'
    s.routes['motion'] = replace(s.routes['motion'], endpoint='fal-ai/veo3.1/image-to-video',
        arguments={'duration': '6s', 'resolution': '1080p', 'generate_audio': True}, cost_estimate_usd=2.4)
    cfg = {'pricing': {}, 'route_qualifications': []}
    if outcome != 'missing_route':
        for endpoint, stage, model in [(LISTEN,'foreground_evaluation','test/audio'),
                                       (SEPARATE,'foreground_separation',SEPARATE)]:
            qual = s.tmp_path/(stage+'.json')
            qual.write_text(json.dumps(dict(stage=stage, endpoint=endpoint, model=model, state='VERIFIED',
                qualification_method='offline fixture', max_duration_s=8, max_latency_s=5)), encoding='utf-8')
            cfg['route_qualifications'].append(dict(approval='approved', path=str(qual), sha256=digest(qual),
                                                  provenance='test only'))
            cfg['pricing'][endpoint] = dict(endpoint=endpoint, source='test', usd=.1, model=model,
                unit='request_upper_bound', basis='conservative_request_upper_bound',
                evaluator_fingerprint=evaluator_fingerprint()['fingerprint'])
    path = s.tmp_path/'audio-config.json'
    path.write_text(json.dumps(cfg),encoding='utf-8')
    monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(path))
    if outcome == 'missing_route':
        with pytest.raises(ValueError, match='missing audio qualification'):
            run(s.execute(plan))
        assert not s.transport.calls
        return
    if outcome in {'malformed','residual_music'}:
        with pytest.raises(ValueError):
            run(s.execute(plan))
        proof = json.loads(next((s.tmp_path/'work').rglob('production-blocked.json')).read_text())
        motion = next(asset for asset in proof['completed_assets'] if asset['stage'] == 'motion')
        assert not s.boards
        if outcome == 'residual_music':     # FAIL: one bounded re-sample, isolated and re-heard, then blocked
            assert digest(motion['uri']) == digest(resampled)
            assert calls.count('fal-ai/veo3.1/image-to-video') == 2 and calls.count(SEPARATE) == 2
            assert next((s.tmp_path/'work').rglob('foreground-retry-*.json'))
        else:                               # NOT_VERIFIED evaluator output: never re-generated
            assert digest(motion['uri']) == digest(s.video)
            assert calls.count('fal-ai/veo3.1/image-to-video') == 1 and calls.count(SEPARATE) == 0
        return
    candidate = run(s.execute(plan))
    if outcome == 'retry':
        # One bounded re-generation of the motion clip only (keyframe reused), then a clean listen.
        assert calls.count('fal-ai/veo3.1/image-to-video') == 2 and calls.count(LISTEN) == 2
        assert calls.count(SEPARATE) == 0
        receipt = json.loads(next((s.tmp_path/'work').rglob('foreground-retry-*.json')).read_text())
        clips = {digest(s.video), digest(resampled)}
        assert receipt['reason'].startswith('FAIL:') and receipt['source_sha256'] in clips
        shot = candidate.params['storyboard_snapshot']['shots'][0]
        assert shot['foreground_audio']['evidence']['status'] == 'PASS'
        assert shot['foreground_audio']['source_sha256'] in clips - {receipt['source_sha256']}   # the new sample
        keyframes = [a for a in candidate.assets if a.stage == 'keyframe']
        assert len(keyframes) == 1                                   # the accepted keyframe was not re-generated
        return
    assert calls.count('fal-ai/veo3.1/image-to-video') == 1
    assert calls.count(SEPARATE) == int(outcome == 'isolated')
    assert calls.count(LISTEN) == 1+int(outcome == 'isolated')
    shot = candidate.params['storyboard_snapshot']['shots'][0]
    assert shot['foreground_audio']['evidence']['status'] == 'PASS'
    assert bool(shot['foreground_audio'].get('audio_asset_id')) == (outcome == 'isolated')
    assert next(a.sha256 for a in candidate.assets if a.stage == 'motion') == digest(s.video)
    # The approved excerpt is kept and bound by hash; the decoded-mix PASS is in rendering/tests/test_foreground_audio.py.
    from creative.foreground_audio import cut_checks
    evidence = shot['foreground_audio']['evidence']
    assert digest(evidence['excerpt_uri']) == evidence['excerpt_sha256']
    final = candidate.asset_uri.removeprefix('file://')
    [unbound] = cut_checks(plan, candidate, digest(final))          # no decoded mix: never a silent PASS
    assert unbound.state == 'NOT_VERIFIED'
