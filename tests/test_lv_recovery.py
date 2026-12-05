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
    assert len(end_times)==2
