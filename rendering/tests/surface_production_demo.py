"""Offline production rehearsal for three independently localized surface inscriptions."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from agent.planner import fallback_concept
from core.deadline import Deadline
from core.procs import BoundedWriter
from core.schemas import Brief
from creative import _font
from creative.planning import ground_brief, select_concept, to_plan
from creative.production import render
from creative.prompt_engine.session import HapeSession
from rendering.assets import sha256_file
from rendering.tests.environmental_demo import approved_source_check
from rendering.tools import require_tool
from semantic.models import MaskSequence, SemanticLayer
from semantic.repair import serialize_layers

OBJECTS = ("wood sign", "key tag", "carton")
COPY = ("NORTH PIER", "FIELD NOTES", "HARBOR CLUB")
COLORS = ((90,169,222), (167,211,100), (203,150,219))
HSV_RANGES = ((12,27), (65,95), (136,168))


def fixture(folder):
    """Compose approved local footage, then find semantic masks in the decoded pixels."""
    path = folder/"source.mp4"
    canvas = (640,360)
    rng = np.random.default_rng(6)
    surfaces = []
    for color in COLORS:
        texture = np.asarray(color) + rng.normal(0,4,(100,240,1))
        surfaces.append(np.uint8(np.clip(texture,0,255)))
    writer = BoundedWriter([require_tool("ffmpeg"), "-v","error","-f","rawvideo","-pixel_format","bgr24",
        "-video_size","640x360","-framerate","12","-i","pipe:0","-c:v","libx264","-threads:v","2",
        "-crf","12","-pix_fmt","yuv420p",str(path)],timeout_s=30)
    for i in range(42):
        frame = np.full((360,640,3),30,np.uint8)
        for j, (x,y) in enumerate(((22,27),(350,99),(76,228))):
            if j==2 and i>=24:
                continue
            sway = int((2*j-1)*.5*i)
            corners = np.float32([[x+sway,y+i*.3],[x+231+sway,y-4+i*.4],
                                  [x+219+sway,y+91+i*.6],[x+5+sway,y+87-i*.4]])
            matrix = cv2.getPerspectiveTransform(np.float32([[0,0],[239,0],[239,99],[0,99]]),corners)
            warped = cv2.warpPerspective(surfaces[j],matrix,canvas)
            foreground = warped.any(axis=2)
            frame[foreground] = warped[foreground]
        if 12<=i<=17:
            frame[20:128,123:152] = (72,76,80)
        writer.write(frame.tobytes())
    writer.close()
    frames = [[] for _ in range(4)]
    capture = cv2.VideoCapture(str(path))
    try:
        for _ in range(42):
            ok, frame = capture.read()
            assert ok
            hue = cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
            for j, (low,high) in enumerate(HSV_RANGES):
                mask = cv2.inRange(hue,(low,45,95),(high,255,255))
                if j == 0:
                    # Infer the physical planar face from its visible perimeter.
                    points = cv2.findNonZero(mask)
                    mask = cv2.fillConvexPoly(mask,cv2.convexHull(points),255)
                frames[j].append(mask>0)
            v, s = hue[...,2], hue[...,1]
            frames[3].append((v>=64)&(v<=90)&(s<44))
    finally:
        capture.release()
    layers = [SemanticLayer(f"object-{i}",name,MaskSequence(f"object-{i}",frames[i]),locked=True,
              metadata={"target_object":name,"target_surface":"front face"}) for i,name in enumerate(OBJECTS)]
    layers.append(SemanticLayer("foreground","foreground prop",MaskSequence("foreground",frames[3]),locked=True,
                                metadata={"occludes":"object-0"}))
    manifests = Path(serialize_layers(layers,folder/"masks",fps=12,source=path))
    return path, manifests


async def build(root, *, visual_rhythm=None):
    root.mkdir(parents=True,exist_ok=False)
    video, manifest = fixture(root)
    path = root/"creative-config.json"
    digest = sha256_file(video)
    path.write_text(json.dumps({"surface_mask_manifests":{digest:{"path":str(manifest),
                             "sha256":sha256_file(manifest)}}}),encoding="utf-8")
    refs = [{"id":"surface-study","path":str(video),"sha256":digest,"kind":"other",
             "approval":"approved","provenance":"Locally authored footage and decoded semantic masks",
             "allowed_uses":["production"]}]
    brief = Brief(brief_id="surface-multiple",path="local-surface-fixture",title="NORTH PIER",
                text="# NORTH PIER\nApproved lettering: FIELD NOTES and HARBOR CLUB.\nDelivery: 6 seconds, 16:9.")
    direction = ground_brief(brief,references=refs)
    concept = fallback_concept(direction)
    seed = concept["shots"][0]
    caps = {"source":{"state":"VERIFIED","evidence_ref":"local authored footage","modalities":["source_footage"],
                      "actions":[],"camera_moves":["hold"]}}
    surface = [{"surface_id":f"face-{i}", "text":label, "target_object":target, "target_surface":"front face",
                "font":"configured", "material":material, "align":"center","color":"#18252e",
                "start_s":0,"end_s":2.5,"fact_ids":[]}
                for i,(label,target,material) in enumerate(zip(COPY,OBJECTS,("painted","printed","distressed")))]
    hero = {**seed,"shot_id":"hero","duration_s":2.5,"modality":"source_footage","reference_ids":["surface-study"],
            "permitted_fallback":"fail","capability_id":"source","overlays":[],"surface_text":surface,
            "narrative_purpose":"The individual printed objects share one composition"}
    end = {**seed,"shot_id":"end","duration_s":3.5,"overlays":[],"modality":"source_footage",
           "reference_ids":["surface-study"],"permitted_fallback":"fail","capability_id":"source",
           "narrative_purpose":"Close the local material demonstration"}
    concept["shots"]=[hero,end]
    concept["name"]="Three working surfaces"
    chosen, selection = select_concept([concept],direction,capabilities=caps)
    plan = to_plan(brief,chosen,direction,selection,seed=8,capabilities=caps)
    plan = plan.model_copy(update={"production_output":{"width":640,"height":360,"fps":"24/1"}})
    if visual_rhythm is not None:
        plan = plan.model_copy(update={"production_visual_rhythm":visual_rhythm})
    hape = HapeSession.open(config=SimpleNamespace(hape_enabled=True),brief=brief,plan=plan,run_id="surface-demo")
    previous = os.environ.get("SLON_CREATIVE_CONFIG")
    os.environ["SLON_CREATIVE_CONFIG"] = str(path)
    try:
        candidate = await render(plan=plan,brief=brief,workdir=root/"production",deadline=Deadline.after(140),
                                 evaluate_asset=approved_source_check,provider_authorized=False,
                                 allow_reference_upload=False,hape=hape)
    finally:
        if previous is None:
            os.environ.pop("SLON_CREATIVE_CONFIG",None)
        else:
            os.environ["SLON_CREATIVE_CONFIG"] = previous
    result = {"candidate":candidate.model_dump(mode="json"),"after":candidate.asset_uri,"font":str(_font()),
              "plan":plan.model_dump(mode="json"),"brief":brief.model_dump(mode="json")}
    (root/"production-result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    print(asyncio.run(build(parser.parse_args().out.resolve()))["after"])
