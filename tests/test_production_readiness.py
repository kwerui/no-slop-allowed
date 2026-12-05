from types import SimpleNamespace

import pytest

from core.requirements import production_edit_checks
from core.schemas import Plan, Shot
from creative.production import select_interval
from rendering.assets import sha256_file
from rendering.timeline import timeline_id


def test_outgoing_handle_is_reserved_inside_measured_source():
    shot = Shot(shot_id="out", duration_s=4, description="Trunk", motion_requirement="camera")
    check = SimpleNamespace(family="camera", state="PASS", check_id="camera:out",
                            observed={"action_range_s": [1, 4]})
    interval = SimpleNamespace(start_s=0, end_s=4, action_state="PASS",
                               action_evidence="measured", defects=[], confidence=1)
    report = SimpleNamespace(checks=[check], usable_intervals=[interval])

    assert select_interval(shot, 4, report) == 0
    with pytest.raises(ValueError, match="continuous usable interval"):
        select_interval(shot, 6, report, outgoing_ticks=6)
    interval.end_s = 6
    assert select_interval(shot, 6, report, outgoing_ticks=6) == 0
    trimmed = select_interval(shot, 6, report, outgoing_ticks=6, avoid_start=0)
    assert trimmed >= .5 and trimmed <= 1 and trimmed+4.25 <= 6


def test_continuity_defect_routes_only_right_shot_and_rejects_stale_boundary():
    from core.evaluation import plan_hash
    from core.schemas import Candidate
    left = Shot(shot_id="a", duration_s=4, description="Close-up", modality="generated_video")
    right = Shot(shot_id="b", duration_s=4, description="Wide", modality="generated_video")
    plan = Plan(brief_id="test", concept="test", format="test", duration_s=8, shots=[left, right],
                creative_planning={"selected_concept":{"shots":[{"shot_id":"b",
                    "continuity_from_previous":{"mode":"same_identity", "expectation":"Keep the same object"}}]}})
    sha = "a"*64
    hashes = {"a":"b"*64, "b":"c"*64}
    timeline = {"fps":"24/1", "video_track":[
        {"shot_id":"a", "source_in_ticks":4, "duration_ticks":102, "asset":{"sha256":hashes["a"]}},
        {"shot_id":"b", "source_in_ticks":0, "duration_ticks":96, "asset":{"sha256":hashes["b"]},
         "transition_in":{"duration_ticks":6}}]}
    timeline["timeline_id"] = timeline_id(timeline)
    observed = {"source_hashes":hashes, "plan_hash":plan_hash(plan), "mode":"same_identity",
                "transition_overlap_ticks":6,"media_clock":"24",
                "frames":[{"source_tick":99},{"source_tick":105},{"source_tick":0},{"source_tick":5}]}
    row={"check_id":"continuity:a:b","family":"identity","state":"FAIL","shot_ids":["a","b"],
         "evidence":["Observed identity discontinuity"],"observed":observed}
    params={"continuity_checks":[row], "storyboard_snapshot": {"production_timeline":timeline,"render_sha256":sha},
            "render":{"sha256":sha,"timeline_id":timeline["timeline_id"]}}
    candidate=Candidate(brief_id="test", producer="test", plan_id=plan.plan_id, asset_uri="local.mp4", sha256=sha,
                        duration_s=8, params=params)
    [check]=production_edit_checks(plan,candidate,sha)
    assert check.mandatory and check.state == "FAIL"
    assert check.suggestion.target.shot_ids == ["b"] and check.suggestion.target.stage == "keyframe"
    altered={**params, "continuity_checks":[{**row, "observed":{**observed,"transition_overlap_ticks":5}}]}
    [stale]=production_edit_checks(plan,candidate.model_copy(update={"params":altered}),sha)
    assert stale.state == "NOT_VERIFIED" and stale.suggestion.target is None


def test_progression_requires_report_bound_to_delivered_bytes(tmp_path):
    import json

    shot = Shot(shot_id="motion", duration_s=4, description="Close-up", modality="generated_video",
                motion_requirement="camera")
    plan = Plan(brief_id="test", concept="test", format="test", duration_s=4, shots=[shot])
    timeline={"fps":"24/1","visual_rhythm":{"style":"cinematic"},"video_track":[{"shot_id":"motion"}]}
    timeline["timeline_id"] = timeline_id(timeline)
    digest = "a"*64
    path = tmp_path/"progression.json"
    path.write_text(json.dumps({"source_sha256":digest,"timeline_id":timeline["timeline_id"],
        "schema":"unflat.visual_progression/1","physical_status":"FAIL","semantic_status":"NOT_VERIFIED",
        "recommended_corrections":[{"stage":"edit","kind":"footage","shot_ids":["motion"]}]}), encoding="utf-8")
    render={"sha256":digest,"timeline_id":timeline["timeline_id"],"reports":{
        "visual_progression":str(path),"visual_progression_sha256":sha256_file(path)}}
    candidate=SimpleNamespace(sha256=digest, assets=[SimpleNamespace(shot_id="motion",stage="keyframe",validation="PASS")],
        params={"render":render,
        "storyboard_snapshot":{"render_sha256":digest, "production_timeline":timeline}})
    [check]=production_edit_checks(plan,candidate,digest)
    assert check.state == "FAIL" and check.suggestion.target.shot_ids == ["motion"]
    assert check.suggestion.target.stage == "motion"
    assert check.observed["semantic_status"] == "NOT_VERIFIED"
    proof = json.loads(path.read_text(encoding="utf-8"))
    proof["recommended_corrections"][0]["kind"] = "treatment"
    path.write_text(json.dumps(proof), encoding="utf-8")
    render["reports"]["visual_progression_sha256"] = sha256_file(path)
    [treatment] = production_edit_checks(plan,candidate,digest)
    assert treatment.state == "FAIL" and treatment.suggestion is None
    path.write_text("{}", encoding="utf-8")
    [stale]=production_edit_checks(plan,candidate,digest)
    assert stale.state == "NOT_VERIFIED"
    from core.policy import safe_route
    action, reasons = safe_route(plan, SimpleNamespace(blocking=[stale]))
    assert action is None
    assert "different measurement strategy" in reasons[0]

def test_shot_failure_does_not_cancel_admitted_sibling_or_start_queued_work():
    import asyncio
    from core.deadline import Deadline
    from creative.production import _collect_shots, _ShotNotStarted

    async def run():
        entered = asyncio.Event()
        started, completed = [], []
        async def produce(shot):
            started.append(shot.shot_id)
            if shot.shot_id == "bad":
                await entered.wait()
                raise ValueError("invalid motion")
            if shot.shot_id == "healthy":
                entered.set()
                await asyncio.sleep(.01)
                completed.append(shot.shot_id)
                return "verified cached asset"
            pytest.fail("queued shot must not start after a fatal error")
        shots = [SimpleNamespace(shot_id=s) for s in ("bad","healthy","queued")]
        results = await _collect_shots(shots,produce,deadline=Deadline.after(5),max_parallel_shots=2)
        assert isinstance(results[0],ValueError)
        assert results[1] == "verified cached asset"
        assert isinstance(results[2],_ShotNotStarted)
        assert started == ["bad","healthy"]
        assert completed == ["healthy"]
    asyncio.run(run())


def test_shot_collection_propagates_external_cancellation():
    import asyncio
    from core.deadline import Deadline
    from creative.production import _collect_shots

    async def run():
        entered = asyncio.Event()
        cancelled = asyncio.Event()
        async def produce(shot):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        task = asyncio.create_task(_collect_shots([SimpleNamespace(shot_id="a")],
            produce,deadline=Deadline.after(5),max_parallel_shots=1))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cancelled.is_set()
    asyncio.run(run())


def test_bounded_classifies_child_deadline_as_deadline():
    import asyncio
    from core.deadline import Deadline, DeadlineExceeded
    from core.pipeline import _bounded, _Outcome

    async def run():
        class Trace:
            def set(self, **kw):
                pass
            def fail(self, reason, state=None):
                self.failure = (reason,state)
            def degrade(self, reason):
                pass
        trace = Trace()
        async def render(*,deadline):
            raise DeadlineExceeded("motion",3,0)
        outcome = _Outcome()
        result = await _bounded(trace,trace,outcome,"creative.render",0,render,2,.1,Deadline.after(3))
        assert result == (None,"deadline")
        assert trace.failure[1] == "timeout"
        assert outcome.exc is None
    asyncio.run(run())
