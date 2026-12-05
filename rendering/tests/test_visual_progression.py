import asyncio
import json
from pathlib import Path

import pytest

from core.schemas import CheckResult, Shot
from creative import _font
from creative.production import select_interval
from rendering import render_storyboard
from rendering.rhythm.progression import event_intervals
from rendering.rhythm.trajectory import shot_trajectory
from rendering.tests.rhythm_rehearsal import asset, evidence_for, product_media, soundtrack


def render(tmp_path, shots, assets, *, style="luxury", clips=(), music=False):
    manifest=list(assets)
    if music:
        manifest.append(asset("score",soundtrack(tmp_path/"score.wav",6),"audio"))
    result=render_storyboard(
        storyboard={"shots":shots,"output":{"width":480,"height":270,"fps":"24/1"},
                    "visual_rhythm":{"style":style,"approved_motif_references":["dial"]},
                    "audio":{"music":{"asset_id":"score"}} if music else {"on_missing":"none"}},
        assets={"assets":manifest},assets_base_dir=tmp_path,out_dir=tmp_path/"render",
        typography={"font_file":_font()},progression_evidence=clips,timeout_s=55)
    return json.loads(Path(result.reports["visual_progression"]).read_text(encoding="utf-8"))


@pytest.mark.parametrize("mode,defect",[("static",None),("flicker","flicker"),("shake","shake"),("zoom","repetitive_zoom")])
def test_distraction_and_audio_only_are_not_progression(tmp_path,mode,defect):
    source=asset("product",product_media(tmp_path/"source.mp4",mode,seconds=3),"video")
    report=render(tmp_path,[{"shot_id":"s","asset_id":"product","duration_s":3}],[source],music=mode=="static")
    assert report["physical_status"]=="FAIL"
    assert report["semantic_status"]!="PASS"
    if defect:
        assert any(r["state"]=="DISTRACTION" and r["observed"][defect] for r in report["intervals"])
    else:
        assert report["longest_confirmed_dead_zone"]["time_s"]==[0.,3.]


@pytest.mark.parametrize("mode",["continuous","reveal"])
def test_continuous_visual_change_and_reveal_do_not_need_cuts(tmp_path,mode):
    source=asset("product",product_media(tmp_path/"source.mp4",mode,seconds=3),"video")
    shots=[{"shot_id":"s","asset_id":"product","duration_s":3}]
    report=render(tmp_path,shots,[source])
    assert report["physical_status"]=="PASS" and report["semantic_status"]=="NOT_VERIFIED"
    assert report["boundaries"]==[]
    assert sum(r["state"]=="PHYSICAL_CHANGE" for r in report["intervals"])>=4


def test_intended_cta_can_hold_but_stacked_effects_still_fail(tmp_path):
    card={"shot_id":"cta","duration_s":3,"end_card":True,"on_screen_text":"MERIDIAN",
          "visual_intent":{"phase":"cta","hold_reason":"Leave time for exact campaign copy"}}
    report=render(tmp_path,[card],[])
    assert report["physical_status"]=="PASS" and report["longest_confirmed_dead_zone"] is None
    assert sum(r["end_frame"]-r["start_frame"] for r in report["intentional_holds"])==72
    another=tmp_path/"excessive"
    another.mkdir()
    effects=[{"type":"rectangle_fade_in","box_xywh":[i*40,0,30,30],
              "color":"#782323","start_s":0,"end_s":3,"fade_s":.25} for i in range(3)]
    overloaded=render(another,[{**card,"graphics":effects}],[])
    assert overloaded["physical_status"]=="FAIL" and overloaded["aesthetic_density"]["overloaded_intervals"]
    assert overloaded["recommended_corrections"][0]["kind"]=="treatment"


@pytest.mark.parametrize("intentional",[False,True])
def test_repetition_is_preserved_only_with_approved_motif(tmp_path,intentional):
    source=asset("dial",product_media(tmp_path/"source.mp4",seconds=3),"video")
    intent={"motif":"dial","motif_ref":"dial","motif_reason":"Return to the opening image"} if intentional else {}
    shots=[{"shot_id":f"s{i}","asset_id":"dial","duration_s":3,"visual_intent":intent} for i in range(2)]
    report=render(tmp_path,shots,[source])
    expected="INTENTIONAL_CALLBACK" if intentional else "ACCIDENTAL_REPETITION"
    assert report["repetition_findings"][0]["state"]==expected
    assert report["physical_status"]==("PASS" if intentional else "FAIL")
    if intentional:
        assert [cue["kind"] for cue in report["lookahead_cues"]]==["introduce","recall"]


def test_event_intervals_map_to_output_ticks_after_trim_rate_and_dissolve():
    clip={"shot_id":"s","kind":"video","asset":{"sha256":"same"},"timeline_in":48,"source_in_ticks":24,
          "duration_ticks":76,"transition_in":{"duration_ticks":4},"transition_handle_ticks":4}
    timeline={"fps":"24/1","video_track":[clip]}
    e={"check_id":"event:s:reveal","state":"PASS","evidence":["visible"],"time_s":[1.25,2.25]}
    report={"report_id":"agent-c","shot_ids":["s"],"subject_sha256":"same","checks":[e]}
    assert [(r["start_frame"],r["end_frame"]) for r in event_intervals(timeline,[report])]==[(54,79)]
    assert event_intervals(timeline,[{**report,"subject_sha256":"wrong"}])==[]
    assert event_intervals(timeline,[{**report,"checks":[{**e,"time_s":[1.,2.25]}]}])==[]


def test_adaptive_trim_preserves_agent_c_event_and_heavy_music_cannot_override_hold():
    shot=Shot(shot_id="s",description="dial",duration_s=4,modality="source_video",motion_requirement="subject")
    report=evidence_for("s",{"uri":"local","sha256":"a"*64},action=(2.55,3.4))
    event=CheckResult(check_id="event:s:dial",family="action",state="PASS",mandatory=False,time_s=(.5,.75),evidence=["source"])
    conservative=report.model_copy(update={"checks":[*report.checks,event]})
    assert select_interval(shot,6,report,rhythm_phase="hook")>1.25
    assert select_interval(shot,6,conservative,rhythm_phase="hook")<=.5
    assert shot_trajectory("cta","energetic",.65,1)==shot_trajectory("cta","energetic",.65,0)
    assert shot_trajectory("build_up","energetic",.65,1)["motion"]>shot_trajectory("build_up","luxury",.65,1)["motion"]


def test_retimed_media_uses_actual_delivered_frames_and_bound_source_clock(tmp_path):
    from rendering.tools import require_tool,run
    original=product_media(tmp_path/"original.mp4","continuous",seconds=2)
    retimed=tmp_path/"retimed.mp4"
    run([require_tool("ffmpeg"),"-nostdin","-v","error","-i",str(original),"-vf","setpts=2*PTS",
         "-r","24","-c:v","libx264","-threads:v","2",str(retimed)],timeout=20)
    source=asset("retimed",retimed,"video")
    e={"check_id":"event:s:reveal","state":"PASS","evidence":["Fixture interval on retimed media"],
       "time_s":[1.25,1.75]}
    report=render(tmp_path,[{"shot_id":"s","asset_id":"retimed","duration_s":2,"source_in_s":1}],
                  [source],clips=[{"report_id":"fixture-retimed","shot_ids":["s"],
                                   "subject_sha256":source["sha256"],"checks":[e]}])
    assert report["frame_count"]==48
    assert report["intervals"][-1]["time_s"][-1]==2
    assert [(r["start_frame"],r["end_frame"]) for r in report["semantic_evidence"]]==[(6,19)]
    assert any(r["state"]=="VERIFIED_PROGRESSION" for r in report["intervals"])


def test_creative_production_keeps_surface_receipt_with_final_progression(tmp_path):
    from rendering.tests.surface_production_demo import build
    output=asyncio.run(build(tmp_path/"creative",visual_rhythm={"style":"minimalist"}))
    reports=output["candidate"]["params"]["render"]["reports"]
    progression=json.loads(Path(reports["visual_progression"]).read_text(encoding="utf-8"))
    assert progression["source_sha256"]==output["candidate"]["sha256"]
    assert progression["semantic_status"]=="NOT_VERIFIED"
    assert Path(reports["environmental_tracking"]).is_file()
    assert len(output["candidate"]["params"]["storyboard_snapshot"]["shots"][0]["environmental_text"])==3


@pytest.mark.parametrize("mode,expected",[("static","FAIL"),("continuous","PASS")])
def test_saved_rhythm_timeline_remeasures_delivered_pixels(tmp_path,mode,expected):
    from rendering.api import render_timeline_file
    source=asset("product",product_media(tmp_path/"source.mp4",mode,seconds=3),"video")
    original=render(tmp_path,[{"shot_id":"s","asset_id":"product","duration_s":3}],[source])
    assert original["physical_status"]==expected
    saved=tmp_path/"render"/"timeline.json"
    out=tmp_path/"rerender"
    doc=render_timeline_file(timeline=saved,out_dir=out,timeout_s=55)
    report=json.loads(Path(doc["reports"]["visual_progression"]).read_text(encoding="utf-8"))
    assert report["source_sha256"]==doc["sha256"]
    assert report["timeline_id"]==doc["timeline_id"]
    assert report["frame_count"]==72
    assert report["physical_status"]==expected
    assert report["semantic_status"]=="NOT_VERIFIED"
    assert report["semantic_evidence"]==[]


def test_wider_context_distinguishes_slow_dolly_from_static_neighbor():
    import cv2
    import numpy as np
    from rendering.rhythm.features import thumbnail
    from rendering.rhythm.progression import _contextual_change

    field = np.full((90,160,3), 35, dtype=np.uint8)
    cv2.rectangle(field, (28,23), (131,67), (120,150,185), -1)
    for x in range(36, 131, 12):
        cv2.circle(field, (x,29), 2, (89,111,143), -1)

    def scan(steps):
        frames = []
        for amount in steps:
            matrix = cv2.getRotationMatrix2D((80,45), 0, 1+amount)
            frames.append(cv2.warpAffine(field, matrix, (160,90), borderMode=cv2.BORDER_REPLICATE))
        grays = [cv2.cvtColor(f, cv2.COLOR_RGB2GRAY) for f in frames]
        thumbs = [thumbnail(f) for f in frames]
        luma = np.array([f.mean()/255. for f in grays])
        return _contextual_change(frames,grays,thumbs,luma,0,12,0,36,24,None)

    slow = scan(np.arange(36)*.004)
    assert slow["supported"]
    assert slow["time_s"] == [0.,1.5]
    static = scan(np.maximum(np.arange(36)-11,0)*.006)
    assert static["state"] == "PHYSICAL_CHANGE"
    assert not static["supported"]

def test_progression_crash_keeps_technically_valid_video(tmp_path, monkeypatch):
    from rendering.rhythm import progression
    from rendering.api import render_timeline_file

    def unavailable(*args, **kwargs):
        raise RuntimeError("progression worker unavailable")

    monkeypatch.setattr(progression, "evaluate", unavailable)
    source = asset("product", product_media(tmp_path/"source.mp4", "continuous", seconds=3), "video")
    out = tmp_path/"render"
    out.mkdir()
    # A stale successful report must not become evidence for this invocation.
    (out/"visual-progression.json").write_text('{"physical_status":"PASS"}', encoding="utf-8")
    artifact = render_storyboard(
        storyboard={"shots":[{"shot_id":"s","asset_id":"product","duration_s":3}],
                    "output":{"width":480,"height":270,"fps":"24/1"},
                    "visual_rhythm":{"style":"luxury"},"audio":{"on_missing":"none"}},
        assets={"assets":[source]},assets_base_dir=tmp_path,out_dir=out,timeout_s=55)
    assert Path(artifact.video_path).is_file()
    assert artifact.qc["technical_pass"]
    assert "visual_progression" not in artifact.reports
    assert "visual_progression_sha256" not in artifact.reports
    assert any("measurement unavailable" in w for w in artifact.warnings)
    assert any(s["name"] == "rendering.visual_progression" and s["status"] == "error"
               for s in artifact.trace["steps"])
    saved = render_timeline_file(timeline=out/"timeline.json",out_dir=tmp_path/"rerender",timeout_s=55)
    assert (tmp_path/"rerender"/saved["uri"]).is_file()
    assert saved["qc"]["technical_pass"]
    assert "visual_progression" not in saved.get("reports",{})
    assert saved["warnings"]
