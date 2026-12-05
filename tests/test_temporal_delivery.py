import asyncio
from types import SimpleNamespace

from core.policy import safe_route
from core.requirements import expected_inventory
from core.schemas import CheckResult, EvaluationReport, Plan, Shot
from core.temporal_events import delivered_checks, delivered_timeline, stage_checks
from rendering.timeline import timeline_id


def plan_with_events():
    stages = [
        {"stage_id": "first", "start_s": 0., "end_s": 1., "event": "The flower dips to the left."},
        {"stage_id": "last", "start_s": 1., "end_s": 2., "event": "The stem returns to upright.",
         "depends_on": "first"},
    ]
    shot = Shot(shot_id="s", duration_s=2., description="flower", modality="generated_video",
                motion_requirement="subject", action="petals sway")
    return Plan(brief_id="b", concept="flower", format="2s", duration_s=2., shots=[shot],
                creative_planning={"shots":[{"shot_id":"s","action_stages":stages}]})


def observation(stage, time, state="PASS"):
    return CheckResult(check_id=f"event:s:{stage}",family="action",mandatory=True,
                       state=state,shot_ids=["s"],time_s=time,evidence=["Localized fixture"])


def test_no_event_evidence_never_greenlights_the_required_inventory():
    plan = plan_with_events()
    ids = [c.check_id for c in stage_checks(plan,plan.shots[0],[])]
    assert set(ids) <= set(expected_inventory(plan))
    assert all(c.state=="NOT_VERIFIED" and c.mandatory for c in stage_checks(plan,plan.shots[0],[]))


def test_required_order_needs_distinct_evidence_and_resolves_scoped_failure():
    plan = plan_with_events()
    checks = stage_checks(plan,plan.shots[0],[observation("first",(1.4,1.6)),observation("last",(.4,.6))])
    assert checks[-1].check_id=="temporal:order@s" and checks[-1].state=="FAIL"
    report = EvaluationReport(kind="advertisement",subject_uri="local",checks=checks)
    target = safe_route(plan,report)[0].repair_targets[0]
    assert target.stage=="motion" and target.shot_ids==["s"]
    tied=stage_checks(plan,plan.shots[0],[observation("first",(.4,.8)),observation("last",(.4,1.1))])
    assert tied[-1].state=="NOT_VERIFIED"


def test_verified_source_event_must_survive_trim_and_dissolve():
    plan=plan_with_events()
    shot=plan.shots[0]
    sha="a"*64
    report=EvaluationReport(kind="clip",subject_uri="local",subject_sha256=sha,shot_ids=["s"],
                            checks=[observation("first",(1.25,1.5)),observation("last",(2.,2.2))])
    clip={"shot_id":"s","kind":"video","asset":{"sha256":sha},"timeline_in":48,"source_in_ticks":24,
          "duration_ticks":48,"transition_in":{"duration_ticks":4}}
    timeline={"fps":"24/1","video_track":[clip]}
    timeline["timeline_id"]=timeline_id(timeline)
    cand=SimpleNamespace(sha256=sha,params={"storyboard_snapshot":{
        "render_sha256":sha,"production_timeline":timeline},
        "render":{"sha256":sha,"timeline_id":timeline["timeline_id"]}})
    assert delivered_timeline(cand,sha) == timeline
    checks=delivered_checks(plan,shot,report,timeline)
    assert all(c.state=="PASS" for c in checks)
    assert checks[0].observed["output_frame_interval"]==[54,61]
    clip["transition_in"]["duration_ticks"]=8
    assert delivered_timeline(cand,sha) is None
    checks=delivered_checks(plan,shot,report,timeline)
    assert checks[0].state=="FAIL" and checks[0].suggestion.target.stage=="edit"
    assert all(c.state=="NOT_VERIFIED" for c in delivered_checks(plan,shot,report,None))


def test_offline_production_repairs_only_failed_temporal_motion(tmp_path):
    from creative.experiments.temporal_rehearsal import run
    result=asyncio.run(run(tmp_path / "rehearsal"))
    assert result["stage_states"]==["FAIL","PASS"]
    assert result["delivered_order"]=="PASS"
    assert result["generation_calls"].count(result["motion_endpoint"])==2
    assert result["keyframe_preserved"] and result["spend_usd"]==0


def test_temporal_sampler_records_decoded_timestamp(tmp_path):
    import pytest
    from core.clip_checks import sample_frames
    from creative.experiments.hape_offline import make_clip
    source=make_clip(tmp_path/"source.mp4",1,seconds=1)
    [(actual,frame)]=sample_frames(source,1,tmp_path/"frames",0,timeout_s=10,times=[.417],source_clock=True)
    assert frame.is_file()
    assert actual==pytest.approx(11/24)


def test_gateway_event_accepts_a_localized_single_frame_without_relaxing_complete_action(monkeypatch):
    from core.analyzers import GatewayVLM
    from core.evaluation import Question
    inspector=GatewayVLM(None)
    monkeypatch.setattr(inspector,"_ask",lambda *args:{
        "0":{"holds":True,"evidence":"Sample shows the stage","frame_range":[1,1]},
        "1":{"holds":True,"evidence":"One frame cannot bracket a full action","frame_range":[1,1],
             "subject_motion":True},
    })
    questions=[Question("event:s:first","action","stage","s"),
               Question("action:s","action","whole action","s")]
    judged=inspector.inspect_frames([(0.25,"f0"),(0.5,"f1")],questions)
    assert judged["event:s:first"].time_s==(0.5,0.5)
    assert judged["action:s"].state=="NOT_VERIFIED"
