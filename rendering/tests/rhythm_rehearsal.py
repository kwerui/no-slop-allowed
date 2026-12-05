"""Render the same authored product assets with baseline and adaptive cuts."""
import argparse
import json
import math
from pathlib import Path
import wave

import cv2
import numpy as np

from core.procs import BoundedWriter
from core.schemas import CheckResult, EvaluationReport, Shot, UsableInterval
from creative import _font
from creative.production import select_interval
from rendering import render_storyboard
from rendering.assets import sha256_file
from rendering.rhythm.music import analyze_music
from rendering.tools import require_tool

WIDTH, HEIGHT, SOURCE_FPS = 480, 270, 24


def product_media(path, mode="continuous", view=0, seconds=6):
    """An approved offline product study, with deterministic motion and defect fixtures."""
    rng=np.random.default_rng(22+view)
    y,x=np.mgrid[:HEIGHT,:WIDTH]
    grain=rng.normal(0,2.4,(HEIGHT,WIDTH,1))
    base=np.array([(26,20,32),(21,34,34),(39,29,22)][view]) + grain
    base+=np.maximum(0,1-((x-WIDTH*.5)**2+(y-HEIGHT*.46)**2)/69000)[...,None]*22
    base=np.uint8(np.clip(base,0,255))
    for _ in range(170):
        px,py=rng.integers((2,2),(WIDTH-3,HEIGHT-3))
        cv2.circle(base,(int(px),int(py)),int(rng.integers(1,4)),(67,66,72),-1)
    writer=BoundedWriter([require_tool("ffmpeg"),"-nostdin","-v","error","-f","rawvideo","-pixel_format","bgr24",
        "-video_size",f"{WIDTH}x{HEIGHT}","-framerate",str(SOURCE_FPS),"-i","pipe:0","-c:v","libx264",
        "-threads:v","2","-crf","13","-pix_fmt","yuv420p",str(path)],timeout_s=45)
    for tick in range(round(seconds*SOURCE_FPS)):
        t=tick/SOURCE_FPS
        p=max(0.,t-2.) if mode=="lead_in" else t if mode in {"continuous","reveal"} else 0.
        frame=base.copy()
        cx=int(105+min(p,4)*54) if view!=1 else int(360-min(p,4)*52)
        cy=133+view*7
        radius=int(39+min(p,4)*5)
        cv2.ellipse(frame,(cx+12,cy+31),(radius+18,22),0,0,360,(14,14,19),-1)
        cv2.circle(frame,(cx,cy),radius,(156,175,197),-1,cv2.LINE_AA)
        cv2.circle(frame,(cx,cy),radius-6,(52,64,79),-1,cv2.LINE_AA)
        cv2.circle(frame,(cx,cy),radius-9,(80,116,156) if view!=1 else (96,134,108),-1,cv2.LINE_AA)
        for n in range(12):
            angle=n*math.tau/12
            pt=(round(cx+(radius-15)*math.cos(angle)),round(cy+(radius-15)*math.sin(angle)))
            cv2.circle(frame,pt,2,(196,219,236),-1,cv2.LINE_AA)
        angle=p*.90-2.1
        cv2.line(frame,(cx,cy),(round(cx+radius*.58*math.cos(angle)),
                                round(cy+radius*.58*math.sin(angle))),(222,231,243),3,cv2.LINE_AA)
        cv2.circle(frame,(cx,cy),4,(220,228,236),-1,cv2.LINE_AA)
        if mode=="reveal":
            edge=max(0,230-round(t*83))
            frame[:,:edge]=base[:,:edge]
        elif mode=="shake":
            dx,dy=rng.integers(-15,16,2)
            frame=cv2.warpAffine(frame,np.float32([[1,0,dx],[0,1,dy]]),(WIDTH,HEIGHT),
                                 borderMode=cv2.BORDER_REFLECT_101)
        elif mode=="flicker":
            frame=np.uint8(np.clip(frame.astype(float)+(35 if tick%2 else -24),0,255))
        elif mode=="zoom":
            scale=1.03+.10*math.sin(t*math.tau*4)
            frame=cv2.warpAffine(frame,cv2.getRotationMatrix2D((WIDTH/2,HEIGHT/2),0,scale),(WIDTH,HEIGHT),
                                 borderMode=cv2.BORDER_REFLECT_101)
        writer.write(frame.tobytes())
    writer.close()
    return path


def soundtrack(path, seconds=18):
    rate=22050
    t=np.arange(rate*seconds)/rate
    # Locally authored sparse chord and percussive pulses.
    chords=sum(np.sin(2*np.pi*f*t) for f in (110,164.81,220,277.18))*.023
    pulse=.17*np.sin(2*np.pi*64*t)*np.exp(-16*(t%.5))
    wave_data=(chords*(.45+.55*np.sin(np.pi*t/seconds)**2)+pulse)*np.minimum(t*4,1)*np.minimum((seconds-t)*4,1)
    with wave.open(str(path),"wb") as out:
        out.setparams((1,2,rate,0,"NONE","not compressed"))
        out.writeframes(np.int16(wave_data*29000).tobytes())
    return path


def asset(name,path,kind):
    return {"asset_id":name,"kind":kind,"uri":str(path),"sha256":sha256_file(path)}


def evidence_for(shot_id,asset_row,action=(2.55,3.40)):
    check=CheckResult(check_id=f"action@{shot_id}",family="action",state="PASS",mandatory=True,
                      observed={"action_range_s":list(action)},evidence=["Authored physical fixture action"])
    return EvaluationReport(kind="clip",shot_ids=[shot_id],subject_uri=asset_row["uri"],subject_sha256=asset_row["sha256"],
        checks=[check],usable_intervals=[UsableInterval(start_s=0,end_s=6,action_state="PASS",
            action_evidence="Authored fixture shows the complete rotation")])


def rehearsal(root):
    root.mkdir(parents=True,exist_ok=False)
    files=[product_media(root/f"product-{i}.mp4","lead_in",i) for i in range(3)]
    score=soundtrack(root/"original-score.wav")
    music=analyze_music(score)
    manifest={"assets":[*[asset(f"view-{i}",p,"video") for i,p in enumerate(files)],asset("score",score,"audio")]}
    by_id={item["asset_id"]:item for item in manifest["assets"]}
    common={"output":{"width":WIDTH,"height":HEIGHT,"fps":"24/1"},
            "audio":{"music":{"asset_id":"score","loop":False},"on_missing":"none"},
            "visual_rhythm":{"style":"luxury","music_analysis":music,"approved_motif_references":["approved-dial"]}}
    outputs={}
    for adaptive in (False,True):
        shots=[]
        for index,(name,aid,seconds,phase) in enumerate((
            ("hook","view-0",4,"hook"),("anticipation","view-1",4,"anticipation"),("impact","view-2",4,"impact"),
            ("recall","view-0",4,"release"))):
            if adaptive:
                seconds=(3.75,4.50,4.00,3.75)[index]
            shot=Shot(shot_id=name,duration_s=seconds,description=name,modality="source_video",motion_requirement="subject")
            report=evidence_for(name,by_id[aid])
            offset=select_interval(shot,6,report,rhythm_phase=phase) if adaptive else 0
            # Preserve the dial callback even if a different use of the same
            # approved footage produces a slightly different phase-aligned trim.
            if adaptive and name=="recall":
                offset=shots[0]["source_in_s"]
            intent={"phase":phase,"cut_reason":"Show a distinct detail of the same dial"}
            if name in {"hook","recall"}:
                intent.update(motif="dial",motif_ref="approved-dial",motif_reason="Return to the opening dial for closure")
            region={"kind":"product","source_sha256":by_id[aid]["sha256"],"source_size":[WIDTH,HEIGHT],
                    "source_range_s":[0,6],"box_xywh":[42,62,371,153],"coverage":"whole_interval",
                    "method":"authored dial and camera geometry","evidence_ref":"fixture:meridian-dial-motion"}
            shots.append({"shot_id":name,"asset_id":aid,"duration_s":seconds,"protected_regions":[region],
                          "source_in_s":offset,"visual_intent":intent})
        shots.append({"shot_id":"cta","duration_s":2,"end_card":True,"on_screen_text":"MERIDIAN",
                      "visual_intent":{"phase":"cta","hold_reason":"Read the Meridian wordmark",
                                       "cut_reason":"Resolve the product reveal with the wordmark"}})
        label="adaptive" if adaptive else "baseline"
        output=render_storyboard(storyboard={**common,"shots":shots},assets=manifest,assets_base_dir=root,
                                 out_dir=root/label,typography={"font_file":_font()},timeout_s=100)
        outputs[label]={"video":output.video_path,"progression":output.reports["visual_progression"],
                        "trims":[s.get("source_in_s") for s in shots],"durations":[s["duration_s"] for s in shots],"sha256":output.sha256}
    (root/"rehearsal.json").write_text(json.dumps(outputs,indent=2),encoding="utf-8")
    return outputs


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    print(json.dumps(rehearsal(parser.parse_args().out.resolve()),indent=2))
