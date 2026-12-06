"""LV recovery contracts exercised without provider inference."""
import pytest

from core.evaluation import asset_required_checks, plan_hash
from core.schemas import CheckResult, EvaluationReport, MediaAsset, Plan, Shot, UsableInterval
from creative.production import AssetRejected, _preflight_storyboard, interval_check, validate_report


def shot_plan():
    shot = Shot(shot_id='macro', description='Tight macro of a brass clasp', duration_s=3,
                camera='static', action='The clasp turns', end_state='The clasp is locked',
                modality='generated_video', motion_requirement='subject')
    return shot, Plan(brief_id='b', concept='A local take', format='ad', duration_s=3,
                      aspect_ratio='16:9', shots=[shot])


def test_w2_collage_missing_or_duplicate_evidence_blocks_before_motion():
    shot, plan = shot_plan()
    asset = MediaAsset(shot_id=shot.shot_id, stage='keyframe', uri='fixture.png', sha256='a'*64,
                       actual_media_type='image')
    checks = [CheckResult(check_id=cid, family='composition', mandatory=True, state='PASS', method='fixture')
              for cid in asset_required_checks(plan, shot, 'keyframe')]
    report = EvaluationReport(kind='keyframe', subject_uri=asset.uri, subject_sha256=asset.sha256,
        plan_id=plan.plan_id, plan_hash=plan_hash(plan), shot_ids=[shot.shot_id],
        evaluator_version='offline-fixture', checks=checks)
    assert validate_report(report, asset, shot, plan, version='offline-fixture').eligible
    integrity = next(c for c in checks if c.check_id.startswith('composition:single_frame'))
    other = [c for c in checks if c != integrity]
    for invalid in (other, [*other, integrity.model_copy(update={'state':'FAIL'})]):
        with pytest.raises(AssetRejected, match='single_frame'):
            validate_report(report.model_copy(update={'checks':invalid}), asset, shot, plan, version='offline-fixture')
    with pytest.raises(ValueError, match='duplicate'):
        validate_report(report.model_copy(update={'checks':[*checks, integrity]}), asset, shot, plan, version='offline-fixture')
    with pytest.raises(ValueError, match='canonical plan hash'):
        validate_report(report.model_copy(update={'plan_hash':'old'}), asset, shot, plan, version='offline-fixture')


def test_w5_initial_acceptance_includes_the_incoming_dissolve_window():
    shot, plan = shot_plan()
    report = EvaluationReport(kind='clip', subject_uri='fixture',
        checks=[CheckResult(check_id='action:macro', family='action', mandatory=True, state='PASS',
                            observed={'action_range_s':[.2,2.4]})],
        usable_intervals=[UsableInterval(start_s=0,end_s=4,action_state='PASS',action_evidence='offline')])
    assert interval_check(shot,4,report,fps=30,delivery_ticks=90).eligible
    assert not interval_check(shot,4,report,fps=30,delivery_ticks=90,clear_start_ticks=15).eligible


def test_run4_cached_ending_does_not_shadow_the_selected_source_interval():
    from creative.production import selected_interval_start

    shot, _ = shot_plan()
    report = EvaluationReport(kind='clip', subject_uri='fixture', checks=[
        CheckResult(check_id='action:macro', family='action', mandatory=True, state='PASS',
                    observed={'action_range_s':[.2,2.4]}),
        CheckResult(check_id='end_state:usable_interval@macro', family='action', mandatory=True, state='PASS',
                    observed={'source_tick':89,'source_sha256':'a'*64}),
        CheckResult(check_id='action:usable_interval@macro', family='action', mandatory=True, state='PASS',
                    observed={'source_in_s':0}),
    ], usable_intervals=[UsableInterval(start_s=0,end_s=4,action_state='PASS',action_evidence='offline')])
    refreshed = interval_check(shot,4,report,fps=30,delivery_ticks=90)
    assert [c.check_id for c in refreshed.checks if ':usable_interval@' in c.check_id] == [
        'end_state:usable_interval@macro','action:usable_interval@macro']
    assert selected_interval_start(shot,refreshed) == 0
    with pytest.raises(ValueError,match='accepted source interval is unverified'):
        selected_interval_start(shot,refreshed.model_copy(update={'checks':refreshed.checks[:-1]}))


def test_run4_locked_camera_needs_a_pass_without_a_movement_interval():
    from creative.production import select_interval

    shot, _ = shot_plan()
    shot = shot.model_copy(update={"motion_requirement":"subject_and_camera","camera":"static"})
    checks = [
        CheckResult(check_id="action:macro",family="action",mandatory=True,state="PASS",
                    observed={"action_range_s":[.3,2.5]}),
        CheckResult(check_id="camera:macro",family="camera",mandatory=True,state="PASS"),
    ]
    report = EvaluationReport(kind="clip",subject_uri="fixture",checks=checks,
        usable_intervals=[UsableInterval(start_s=0,end_s=4,action_state="PASS",action_evidence="fixture")])
    assert select_interval(shot,4,report,delivery_ticks=90,fps=30)==0
    report = report.model_copy(update={"checks":[checks[0],checks[1].model_copy(update={"state":"NOT_VERIFIED"})]})
    with pytest.raises(ValueError,match="Locked camera must pass"):
        select_interval(shot,4,report,delivery_ticks=90,fps=30)


def test_edited_clip_uses_exact_ending_and_still_requires_structured_action(monkeypatch):
    from pathlib import Path
    from core.analyzers import GatewayVLM
    from core.evaluation import Question
    from creative.experiments.resume_edited_cut import EditedClipVLM

    exact = Path("exact-frame-119.png")
    answers = {"0":{"holds":True,"confidence":.8,"evidence":"The hand follows the seam."}}
    seen = {}

    def ask(self,paths,statements,context,deadline=None):
        seen.update(paths=paths,context=context)
        return answers

    monkeypatch.setattr(GatewayVLM,"_ask",ask)
    judge = EditedClipVLM(None,ending_frame=(119/30,exact),cost_estimate_usd=.017)
    frames = [(0,Path("first.png")),(3.67,Path("earlier.png"))]
    questions = [Question("action:macro","action","The hand smooths the seam.","macro")]
    result = judge.inspect_frames(frames,questions)["action:macro"]
    assert seen["paths"][-1] == exact
    assert "subject_motion" in seen["context"] and "frame_range" in seen["context"]
    assert result.state == "NOT_VERIFIED"
    answers["0"].update(subject_motion=True,frame_range=[0,1])
    result = judge.inspect_frames(frames,questions)["action:macro"]
    assert result.state == "PASS" and result.time_s == (0,119/30)


@pytest.mark.parametrize("defect,expected", [(False,"PASS"),(True,"FAIL"),(None,"NOT_VERIFIED")])
def test_edited_clip_deformation_question_uses_positive_polarity(monkeypatch,defect,expected):
    from pathlib import Path
    from core.analyzers import GatewayVLM
    from core.evaluation import Question
    from creative.experiments.resume_edited_cut import EditedClipVLM

    def ask(self,paths,statements,context,deadline=None):
        assert statements[0][1].startswith("Is a critical deformation visibly present")
        return {"0":{"holds":defect,"evidence":"Visible evidence."}}

    monkeypatch.setattr(GatewayVLM,"_ask",ask)
    judge = EditedClipVLM(None,ending_frame=(1.,Path("end.png")),cost_estimate_usd=.017)
    q = Question("deformation:macro","deformation","No critical deformation")
    assert judge.inspect_frames([(0.,Path("first.png")),(.5,Path("mid.png"))],[q])[q.question_id].state==expected


def test_edited_clip_same_exact_ending_failure_blocks_repeat(tmp_path):
    from types import SimpleNamespace
    import json
    from core.evaluation import EVALUATOR_VERSION
    from creative.experiments.resume_edited_cut import EditedResume

    _, plan = shot_plan()
    run = EditedResume.__new__(EditedResume)
    run.out = tmp_path/"registration.json"
    motion = SimpleNamespace(sha256="a"*64,shot_id="macro")
    report = {"subject_sha256":motion.sha256,"plan_hash":plan_hash(plan),"evaluator_version":EVALUATOR_VERSION,
        "checks":[{"check_id":"end_state:macro","mandatory":True,"state":"FAIL",
                   "observed":{"last_frame_sha256":"b"*64}}]}
    run.out.with_suffix(".evaluation.json").write_text(json.dumps(report),encoding="utf-8")
    assert run.prior_ending_failure(plan,motion) is not None
    assert run.prior_ending_failure(plan,SimpleNamespace(sha256="c"*64,shot_id="macro")) is None


def test_w5_skeleton_rejects_an_invalid_first_shot_dissolve(tmp_path):
    from rendering.errors import CompileError
    shot, plan = shot_plan()
    shot = shot.model_copy(update={'rendering':{'transition_in':{'type':'dissolve','duration_s':.25}}})
    plan = plan.model_copy(update={'shots':[shot]})
    with pytest.raises(CompileError, match='after the first shot'):
        _preflight_storyboard(plan,{'width':1920,'height':1080,'fps':'30/1'},{},None,tmp_path)


def test_w6_ending_uses_pure_frame_before_dissolve_without_skipping_other_shots(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from core.evaluation import Analyzers, Judgement, delivered_end_states
    from core.schemas import Candidate
    shot, plan = shot_plan()
    other = shot.model_copy(update={'shot_id':'other'})
    plan = plan.model_copy(update={'shots':[shot,other], 'duration_s':6})
    signature = 'a'*64
    end_times = []
    def sampler(path, duration, folder, count, *, times, timeout_s):
        end_times.extend(times)
        return [tmp_path/'already-decoded-fixture.png']
    monkeypatch.setattr('core.clip_checks.sample_frames',sampler)
    def inspect(frames, questions, **kwargs):
        return {q.question_id:Judgement(state='PASS', confidence=.99, evidence=['fixture']) for q in questions}
    candidate = Candidate(brief_id=plan.brief_id,plan_id=plan.plan_id,asset_uri='fixture.mp4',
        params={'render':{'reports':{'timeline':{'fps':'30/1','video_track':[
            {'shot_id':'macro','timeline_in':0,'duration_ticks':105},
            {'shot_id':'other','timeline_in':90,'duration_ticks':90},
        ]}}}})
    results = delivered_end_states(candidate=candidate,plan=plan,path=tmp_path/'fixture.mp4',
        digest=signature,analyzers=Analyzers(inspect_frames=inspect),workdir=tmp_path,deadline=None)
    assert [check.observed['delivered_frame'] for check in results] == [89,179]
    # three closing samples per shot (END_STATE_STRIDE apart), the last one exactly on the cut frame
    assert end_times == [2.766, 2.866, 2.966, 5.766, 5.866, 5.966]


def test_v2_matching_partial_cache_gets_one_fresh_measurement(tmp_path):
    import asyncio
    from core.deadline import Deadline
    from creative.media import digest
    from creative.production import evaluate, evaluation_intent

    shot, plan = shot_plan()
    media = tmp_path / 'frame.png'
    media.write_bytes(b'fixture bytes')
    ids = asset_required_checks(plan,shot,'keyframe')
    full = EvaluationReport(kind='keyframe', subject_uri=str(media), subject_sha256=digest(media),
        plan_id=plan.plan_id, plan_hash=plan_hash(plan), shot_ids=[shot.shot_id], evaluator_version='fixture',
        checks=[CheckResult(check_id=cid, family='composition', state='PASS', mandatory=True) for cid in ids])
    calls = []
    async def evaluator(**_):
        calls.append(1)
        return full
    evaluator.version = 'fixture'
    partial = full.model_copy(update={'checks':full.checks[:-1]})
    asset = MediaAsset(shot_id=shot.shot_id, stage='keyframe', uri=str(media), sha256=digest(media),
        actual_media_type='image', evaluation=partial.model_dump(mode='json'),
        evaluation_intent_hash=evaluation_intent(shot,plan))
    assert asyncio.run(evaluate(asset,shot,plan,evaluator,Deadline.after(5))).eligible
    assert calls == [1]


def test_v2_start_compatible_routes_only_the_keyframe_opening():
    from core.schemas import RepairTarget
    from creative.prompt_engine.repair import bind_target

    shot, _ = shot_plan()
    check = CheckResult(check_id='action:start_compatible@macro', family='action',
        state='FAIL', mandatory=True, shot_ids=[shot.shot_id])
    report = EvaluationReport(kind='keyframe', subject_uri='fixture', subject_sha256='a'*64, checks=[check])
    target = RepairTarget(shot_ids=[shot.shot_id], stage='keyframe')
    assert bind_target(target,report,shot_id=shot.shot_id,stage='keyframe').defect_ids == [check.check_id]


def test_v2_fresh_clip_quote_requires_exact_anchor_and_retains_known_failure(tmp_path):
    from PIL import Image

    from core.evaluation import EVALUATOR_VERSION, clip_report_plan, merge_clip_measurements
    from core.final_cut import _clip_items
    from core.schemas import Candidate
    from creative.media import digest

    shot, plan = shot_plan()
    opening = tmp_path / 'opening.png'
    Image.new('RGB', (16, 16)).save(opening)
    video = tmp_path / 'motion.mp4'
    video.write_bytes(b'fixture for binding only')
    common = dict(plan_id=plan.plan_id, plan_hash=plan_hash(plan),
                  shot_ids=[shot.shot_id], evaluator_version=EVALUATOR_VERSION)
    opening_sha = digest(opening)
    video_sha = digest(video)
    keyframe_report = EvaluationReport(kind='keyframe', subject_uri=str(opening), subject_sha256=opening_sha,
        checks=[CheckResult(check_id=cid, family='composition', mandatory=True, state='PASS')
                for cid in asset_required_checks(plan, shot, 'keyframe')], **common)
    anchor = MediaAsset(stage='keyframe', shot_id=shot.shot_id, uri=str(opening), sha256=opening_sha,
        actual_media_type='image', validation='PASS', evaluation=keyframe_report.model_dump(mode='json'))
    motion = MediaAsset(stage='motion', shot_id=shot.shot_id, uri=str(video), sha256=video_sha,
        actual_media_type='video', source_hashes=[opening_sha], keyframe_asset_id=anchor.asset_id, keyframe_uri=anchor.uri,
        conditioning={'input_hashes':[opening_sha], 'input_ids':['asset:' + anchor.asset_id]})
    provenance = CheckResult(check_id='provenance:keyframe@macro', family='provenance', mandatory=True,
        state='PASS', observed={'keyframe_sha256':opening_sha})
    failed = CheckResult(check_id='action:macro', family='action', mandatory=True, state='FAIL')
    partial = EvaluationReport(kind='clip', subject_uri=str(video), subject_sha256=video_sha,
        checks=[provenance, failed], **common)
    candidate = Candidate(brief_id=plan.brief_id, plan_id=plan.plan_id, asset_uri=str(video),
        assets=[anchor, motion], params={'clip_reports':[partial.model_dump(mode='json')]})
    bound, fresh, reasons = clip_report_plan(candidate, plan)
    assert bound[0].blocking[0].check_id == failed.check_id
    assert fresh == [motion] and reasons and _clip_items(plan,candidate)
    contradictory = partial.model_copy(update={'checks':[provenance, failed.model_copy(update={'state':'PASS'})]})
    assert merge_clip_measurements(partial, contradictory).blocking == [failed]
    wrong = anchor.model_copy(update={'shot_id':'different-shot'})
    cross_shot = candidate.model_copy(update={'assets':[wrong,motion]})
    assert clip_report_plan(cross_shot,plan)[:2] == ([],[])
    assert _clip_items(plan,cross_shot) == []
    opening.write_bytes(b'changed anchor')
    assert clip_report_plan(candidate,plan)[:2] == ([],[])
    assert _clip_items(plan,candidate) == []


def test_v2_film_look_is_shared_but_material_and_locations_are_shot_local():
    from creative.planning import compile_instructions

    common = dict(modality='generative_motion', subject_actions=['turn'], camera_movement='hold',
        end_state='clasp secured', duration_s=3, narrative_purpose='payoff')
    macro = dict(common, shot_id='macro', keyframe='Clasp starts open', setting='workshop',
                 composition='tight macro', lighting='single sidelight')
    wide = dict(common, shot_id='wide', keyframe='Traveller at rest', setting='stone arcade',
                composition='wide view')
    concept = {'shots':[macro,wide], 'film_look':{'palette':['#232023','#FACE92'], 'tone':'warm',
        'texture':'fine_grain','materials':[{'name':'leather','finish':'grained','shot_ids':['macro']}]}}
    first, second = (compile_instructions(concept,s)['keyframe'] for s in (macro,wide))
    assert all('#232023' in prompt and 'fine grain' in prompt for prompt in (first,second))
    assert 'grained leather' in first and 'leather' not in second
    assert 'workshop' not in second and 'arcade' not in first and 'single sidelight' in first


def test_v2_compatible_repair_uses_only_one_executor_and_real_visual_localization():
    from core.policy import safe_route
    from core.requirements import visual_checks
    from core.schemas import Candidate, CorrectionSuggestion, RepairTarget, VisualCheck, VisualReport

    shot, plan = shot_plan()
    tail = shot.model_copy(update={'shot_id':'tail'})
    plan = plan.model_copy(update={'shots':[shot,tail], 'duration_s':6})
    candidate = Candidate(brief_id=plan.brief_id, plan_id=plan.plan_id, asset_uri='fixture.mp4',
        params={'render':{'reports':{'timeline':{'fps':'30/1','video_track':[
            {'shot_id':'macro','timeline_in':0,'duration_ticks':105},
            {'shot_id':'tail','timeline_in':90,'duration_ticks':90},
        ]}}}})
    visual = VisualReport(candidate_id=candidate.candidate_id, checks=[
        VisualCheck(name='geometry', score=.2, severity='fail', evidence='Clasp deforms during the turn',
                    confidence=.95, region={'t_start_s':.5,'t_end_s':1.4}),
        VisualCheck(name='stability', score=.2, severity='fail', evidence='Ambiguous during dissolve',
                    confidence=.95, region={'t_start_s':3.1,'t_end_s':3.2}),
    ])
    measured = visual_checks(visual,candidate.candidate_id,plan=plan,candidate=candidate)
    assert measured[1].shot_ids == ['macro'] and measured[2].suggestion is None
    grade = CheckResult(check_id='grade',family='artifact',state='FAIL',mandatory=True,
        suggestion=CorrectionSuggestion(operation='grade',
            target=RepairTarget(stage='grade',full_cut=True)))
    audio = CheckResult(check_id='music',family='audio',state='FAIL',mandatory=True,
        suggestion=CorrectionSuggestion(operation='remix_audio',target=RepairTarget(stage='audio',full_cut=True)))
    ev = EvaluationReport(kind='advertisement',subject_uri=candidate.asset_uri,checks=[*measured, grade,audio])
    action, deferred = safe_route(plan,ev)
    assert action.route_to == 'creative' and [t.stage for t in action.repair_targets] == ['motion']
    assert action.targets == ['macro'] and any('grade: deferred' in item for item in deferred)


def test_v2_staging_keeps_canonical_action_and_respects_fractional_delivery_clock():
    from creative.planning import compile_instructions
    from creative.shot_direction import delivery_windows, execution_alternative, motion_delivery_cue
    from rendering.rational import parse_fps

    shot, plan = shot_plan()
    tail = shot.model_copy(update={'shot_id':'tail', 'rendering':{'transition_in':{'type':'dissolve','duration_s':.5}}})
    plan = plan.model_copy(update={'shots':[shot,tail], 'duration_s':6})
    fps = parse_fps('30000/1001')
    frames, incoming, outgoing = delivery_windows(plan,fps)['tail']
    assert (frames,incoming,outgoing) == (90,15,0)
    assert 'last clear delivery frame' in motion_delivery_cue(tail,(frames,incoming,outgoing),fps)
    spec = dict(shot_id='tail', modality='generative_motion', keyframe=shot.description,
        subject_actions=[shot.action], end_state=shot.end_state, camera_movement='hold', duration_s=3,
        narrative_purpose='payoff', execution_alternatives=[dict(id='steady-clasp', authorization='same_intent_staging',
        opening=shot.description, action_execution='Use one steady turn', refresh_anchor=False,
        completion_window={'start_s':.6,'finish_by_s':2.8}, applicable_defects=['end_state'])])
    alt = execution_alternative(spec,start_s=float(incoming/fps),finish_by_s=float((frames-1)/fps))
    prompt = compile_instructions({'shots':[spec]},spec,alternative=alt)['motion']
    assert shot.action in prompt and shot.end_state in prompt and 'Use one steady turn' in prompt
    with pytest.raises(ValueError, match='clear delivery window'):
        execution_alternative(spec,start_s=.7,finish_by_s=2.9)


def test_explicit_cut_transition_is_a_cut_on_the_delivery_clock():
    """LV live run3 (run_c580bd36f8cb): the planner wrote the documented default rendering.transition_in "cut" on a
    title card; delivery_windows treated every transition_in as a dict and production stopped before any media."""
    from creative.shot_direction import delivery_windows
    from rendering.rational import parse_fps

    shot, plan = shot_plan()
    card = shot.model_copy(update={'shot_id':'card', 'rendering':{'transition_in':'cut'}})
    bare = shot.model_copy(update={'shot_id':'bare', 'rendering':None})
    plan = plan.model_copy(update={'shots':[shot,card,bare], 'duration_s':9})
    windows = delivery_windows(plan, parse_fps('30/1'))
    assert windows['card'] == windows['bare'] == (90, 0, 0)


def test_v2_selected_ending_uses_the_actual_frame_and_refuses_late_completion(tmp_path):
    import asyncio
    import subprocess

    from PIL import Image
    from core.deadline import Deadline
    from core.evaluation import Judgement
    from creative.media import digest
    from creative.production import verify_interval_ending
    from rendering.rational import parse_fps
    from rendering.tools import require_tool

    shot, _ = shot_plan()
    source = tmp_path/'late.mp4'
    subprocess.run([require_tool('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i',
                    'color=red:size=64x64:rate=30:duration=4','-vf',
                    "drawbox=color=blue:t=fill:enable='gte(t,3.5)'",'-pix_fmt','yuv420p',str(source)],
                   check=True,capture_output=True,timeout=15)
    asset = MediaAsset(shot_id=shot.shot_id,stage='motion',uri=str(source),sha256=digest(source),
                       actual_media_type='video')
    baseline = EvaluationReport(kind='clip',subject_uri=str(source),subject_sha256=asset.sha256)
    observed = []

    def inspect(frames,questions,*,deadline):
        with Image.open(frames[0][1]) as frame:
            r, _, b = frame.convert('RGB').getpixel((10,10))
        observed.append(frames[0][0])
        return {questions[0].question_id:Judgement(state='PASS' if b > r else 'FAIL',confidence=.99,
                    evidence=['Decoded blue end-state marker'] if b > r else ['Decoded initial red marker'])}

    options = dict(asset=asset,shot=shot,ticks=90,fps=parse_fps('30/1'),analyzer=inspect,
                   deadline=Deadline.after(20),root=tmp_path)
    too_early = asyncio.run(verify_interval_ending(report=baseline,start=0,**options))
    visible = asyncio.run(verify_interval_ending(report=baseline,start=1,**options))
    assert too_early.checks[-1].state == 'FAIL' and too_early.checks[-1].observed['source_tick'] == 89
    assert visible.checks[-1].state == 'PASS' and visible.checks[-1].observed['source_tick'] == 119
    assert visible.checks[-1].observed['frame_sha256'] != too_early.checks[-1].observed['frame_sha256']
    asyncio.run(verify_interval_ending(report=visible,start=1,**options))
    assert len(observed) == 2
    # The acceptance path binds the shot options with partial and passes asset/report/start (keyword-only).
    from functools import partial
    import inspect as signature
    from creative import production
    bound = partial(verify_interval_ending, **{k: v for k, v in options.items() if k != 'asset'})
    assert asyncio.run(bound(asset=asset, report=baseline, start=1)).checks[-1].state == 'PASS'
    assert "measure_ending(asset=asset, report=report, start=" in signature.getsource(production._generate)
