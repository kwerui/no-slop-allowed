import asyncio
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest

import textcheck
from core.evaluation import TextRead
from core.final_cut import _ocr_frames
from core.requirements import expected_inventory, fact_coverage_checks, ocr_sample_plan, text_checks
from core.schemas import Brief, BriefFact, Candidate, Plan, Shot
from creative.surface_direction import validate_intents
from rendering.tests.surface_production_demo import COPY, build
from textcheck.surface import SurfaceUnavailable, placement, tracking_receipt


def intent(text="NORTH PIER"):
    return {"surface_id":"face-0","text":text,"target_object":"sign","target_surface":"front",
            "font":"configured","material":"printed","align":"center","color":"#14232a",
            "start_s":0,"end_s":2.5,"fact_ids":["name"]}


def simple_plan():
    shot = Shot(shot_id="hero",duration_s=2.5,description="sign",modality="source_video",
                motion_requirement="none",surface_text=[intent()])
    fact = BriefFact(fact_id="name",value="NORTH PIER",source_id="brief",required=True)
    return Plan(brief_id="surface",concept="Sign",format="wide",duration_s=2.5,shots=[shot],facts=[fact])


def test_mandatory_surface_uses_separate_paid_samples_and_cannot_borrow_whole_frame(monkeypatch):
    plan = simple_plan()
    key = ("hero","face-0")
    checks = expected_inventory(plan)
    assert "text:rendered:surface:face-0@hero" in checks
    assert "fact:coverage:name" in checks and fact_coverage_checks(plan)[0].state == "PASS"
    accepted, refused = ocr_sample_plan(plan,2,detailed=True)
    assert [sample.surface_key for sample in [*accepted,*refused]] == [key]*3
    assert len(accepted)==2 and len(refused)==1
    monkeypatch.setattr(textcheck,"max_ocr_frames",lambda:2)
    assert _ocr_frames(plan)==2
    assert text_checks(plan,None,[TextRead("NORTH PIER",time_s=.5)],None)[1].state=="NOT_VERIFIED"
    correct=TextRead("NORTH PIER",time_s=.5,surface_key=key)
    wrong=TextRead("NORTH PEER",time_s=1.5,surface_key=key)
    assert text_checks(plan,None,[correct],None)[1].state=="PASS"
    assert text_checks(plan,None,[correct,wrong],None)[1].state=="FAIL"


def test_hape_preserves_blank_face_and_keeps_rendered_copy_out_of_constraints():
    from creative.prompt_engine.expand import structure_prompt
    from creative.prompt_engine.session import HapeSession

    plan = simple_plan()
    shot = plan.shots[0].model_copy(update={"modality":"generated_video"})
    plan = plan.model_copy(update={"shots":[shot]})
    config = SimpleNamespace(hape_enabled=True)
    brief = Brief(brief_id=plan.brief_id,path="fixture",title="North Pier",text="NORTH PIER")
    session = HapeSession.open(config=config,brief=brief,plan=plan,run_id="fixture")
    prompt = structure_prompt(intent=session.intent,plan=plan,shot=shot,stage="motion",config=config,run_id="fixture")
    assert any("front of the sign" in line and "free of lettering" in line for line in prompt.constraints)
    assert all("NORTH PIER" not in line for line in prompt.constraints)


def test_surface_intent_never_accepts_planner_coordinates():
    with pytest.raises(ValueError,match="coordinates"):
        validate_intents([{**intent(),"quad":[[0,0],[4,0],[4,4],[0,4]]}],2.5)


def test_three_surfaces_render_and_read_delivered_pixels(tmp_path,monkeypatch):
    output=asyncio.run(build(tmp_path/"release"))
    plan=Plan.model_validate(output["plan"])
    brief=Brief.model_validate(output["brief"])
    candidate=Candidate.model_validate(output["candidate"])
    timeline, rows=tracking_receipt(candidate)
    assert len(rows)==3 and timeline["fps"]=="24/1"
    assert len({tuple(row["frames"]["6"]["quad"][0]) for row in rows})==3
    assert rows[0]["frames"]["14"]["occluded"] is True
    assert rows[2]["frames"]["26"]["state"]=="LOST"
    with pytest.raises(SurfaceUnavailable,match="obstructs"):
        placement(timeline,rows,("hero","face-0"),.5)
    with pytest.raises(SurfaceUnavailable,match="lost"):
        placement(timeline,rows,("hero","face-2"),.9)
    assert placement(timeline,rows,("hero","face-0"),.2)[0] == 12

    received=[]
    monkeypatch.setattr(textcheck,"available",lambda: True)
    def offline_transport(path, deadline=None):
        crop=cv2.imread(str(path))
        assert crop is not None and crop.shape[1]<640 and crop.shape[0]<360
        assert (cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)<85).sum()>100
        ordinal=int(path.stem.rsplit("-",2)[-2])
        received.append(ordinal)
        return COPY[ordinal//3], "test-ocr"
    monkeypatch.setattr(textcheck,"_ocr_cached",offline_transport)
    reads,error=textcheck.read_text(candidate=candidate,plan=plan,workdir=tmp_path)
    assert len(reads)==7 and "obstructs" in error and "lost" in error
    assert len(received)==7 and all(c.state=="PASS" for c in text_checks(plan,brief,reads,error))
    tracking=Path(candidate.params["render"]["reports"]["environmental_tracking"])
    tracking.write_text("[]")
    with pytest.raises(SurfaceUnavailable,match="changed"):
        tracking_receipt(candidate)
