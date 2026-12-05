"""Offline production rehearsal with a measured missing event and a single HAPE motion repair."""
import argparse
import asyncio
import json
from pathlib import Path

import cv2
import numpy as np

from core.config import ExecutionConfig
from core.deadline import Deadline
from core.evaluation import EVALUATOR_VERSION, evaluate_advertisement
from core.procs import BoundedWriter
from core.providers import ProviderGateway, SpendingPolicy, TransportResult
from core.schemas import CheckResult
from core.temporal_events import event_question_id, stage_checks
from creative.planning import select_concept, to_plan
from creative.production import render
from creative.prompt_engine.session import HapeSession
from rendering.tools import require_tool

from .hape_offline import FakeMediaTransport, FixtureEvaluator, fixture
from rendering.tests.rhythm_rehearsal import soundtrack
from rendering.assets import sha256_file


def write_clip(path, restores_event):
    writer=BoundedWriter([require_tool("ffmpeg"),"-v","error","-f","rawvideo","-pixel_format","bgr24",
        "-video_size","160x90","-framerate","24","-i","pipe:0","-c:v","libx264","-threads:v","2",
        "-pix_fmt","yuv420p",str(path)],timeout_s=20)
    try:
        for tick in range(120):
            frame=np.full((90,160,3),50,np.uint8)
            center = (42+min(tick,70), 45)
            color = (25,30,232) if 12<=tick<=23 else (230,35,25) if restores_event and 38<=tick<=52 else (80,190,80)
            cv2.circle(frame,center,20,color,-1)
            writer.write(frame.tobytes())
        writer.close()
    except BaseException:
        writer.abort()
        raise


class TemporalTransport(FakeMediaTransport):
    def __init__(self, root):
        super().__init__(root)
        self.motion_attempts=0

    async def result(self, endpoint, request_id):
        if "video" not in endpoint:
            return await super().result(endpoint,request_id)
        self.motion_attempts+=1
        path=self.root/f"motion-{self.motion_attempts}.mp4"
        await asyncio.to_thread(write_clip,path,self.motion_attempts>1)
        return TransportResult({"video":{"url":str(path)}},actual_model=f"fake:{endpoint}")


class TemporalFixture:
    """Measure the two deterministic color events from actual decoded provider fixture pixels."""
    version = EVALUATOR_VERSION

    def __init__(self):
        self.other=FixtureEvaluator()

    async def __call__(self, *, asset, shot, plan, **kw):
        base=await self.other(asset=asset,shot=shot,plan=plan,**kw)
        result=base.model_copy(update={"evaluator_version":self.version})
        if asset.stage!="motion":
            return result
        return await asyncio.to_thread(self._measure,result,asset,shot,plan)

    @staticmethod
    def _measure(result,asset,shot,plan):
        capture=cv2.VideoCapture(asset.uri)
        fps=capture.get(cv2.CAP_PROP_FPS)
        found={"red":[],"blue":[]}
        index=0
        try:
            while True:
                ok,frame=capture.read()
                if not ok:
                    break
                b,g,r=(p.astype(np.int16) for p in cv2.split(frame))
                if ((r-g>100)&(r-b>100)).sum()>200:
                    found["red"].append(index/fps)
                if ((b-g>100)&(b-r>100)).sum()>200:
                    found["blue"].append(index/fps)
                index+=1
        finally:
            capture.release()
        if index!=120:
            raise ValueError("The temporal fixture did not decode completely")
        events=[]
        for name,times in found.items():
            events.append(CheckResult(check_id=event_question_id(shot.shot_id,name),family="action",
                mandatory=True,state="PASS" if times else "FAIL",shot_ids=[shot.shot_id],
                time_s=(times[0],times[-1]) if times else None,
                evidence=[f"Decoded {index} frames and measured {len(times)} matching {name} frames"]))
        # the decoded measurement replaces the base fixture's scripted stage entries (one result per check ID)
        from core.temporal_events import is_stage_check
        kept=[c for c in result.checks if not is_stage_check(c.check_id)]
        return result.model_copy(update={"checks":[*kept,*stage_checks(plan,shot,events)]})


async def run(root: Path):
    from copy import deepcopy

    root.mkdir(parents=True,exist_ok=False)
    fx=fixture(root/"inputs")
    brief, original, routes=fx["brief"],fx["plan"],fx["routes"]
    direction=original.creative_planning["direction"]
    concept=deepcopy(original.model_dump(mode="json")["creative_planning"]["selected_concept"])
    concept["shots"][0].update(permitted_fallback="retry_same_stage", overlays=[],action_stages=[
        {"stage_id":"red","start_s":.3,"end_s":1.1,"event":"The moving flower face becomes red"},
        {"stage_id":"blue","start_s":1.4,"end_s":2.5,"event":"The moving flower face becomes blue",
         "depends_on":"red"},
    ])
    for shot in concept["shots"]:
        shot.update(audio_mode="music", audio_intent="An authored local score continues beneath the action.")
    chosen,selection=select_concept([concept],direction,capabilities=fx["capabilities"])
    plan=to_plan(brief,chosen,direction,selection,seed=4,capabilities=fx["capabilities"])
    audio=soundtrack(root/"authored-score.wav",12)
    plan=plan.model_copy(update={
        "production_audio":{"path":str(audio),"sha256":sha256_file(audio),"approval":"approved"},
        "production_visual_rhythm":{"style":"cinematic"},
        "production_output":{"width":480,"height":270,"fps":"24/1"},
    })
    transport=TemporalTransport(root/"provider")
    gateway=ProviderGateway(transport, spending=SpendingPolicy(uploads_authorized=True))
    hape=HapeSession.open(config=ExecutionConfig(hape_enabled=True),brief=brief,plan=plan,run_id="temporal-offline")
    deadline=Deadline.after(150)
    candidate=await render(plan=plan,brief=brief,workdir=root/"production",deadline=deadline,
                           gateway=gateway,routes=routes,provider_authorized=True,allow_reference_upload=True,
                           evaluate_asset=TemporalFixture(),local_result_roots=(root,),hape=hape)
    from core.schemas import EvaluationReport
    clips=[EvaluationReport.model_validate(r) for r in candidate.params["clip_reports"]]
    cut=evaluate_advertisement(candidate=candidate,plan=plan,brief=brief,workdir=root,shot_reports=clips,
                                deadline=deadline)
    delivered={c.check_id:c for c in cut.checks}
    production=Path(candidate.params["creative_dir"])
    rejected=next(production.glob("rejected-*.json"))
    rejection=json.loads(rejected.read_text(encoding="utf-8"))
    rejected_state=next(c["state"] for c in rejection["evaluation"]["checks"] if c["check_id"]=="event:s1:blue")
    motion=next(a for a in candidate.assets if a.stage=="motion")
    key=next(a for a in candidate.assets if a.stage=="keyframe")
    result={"final_mp4":candidate.asset_uri,"sha256":candidate.sha256,
            "stage_states":[rejected_state,delivered["event:s1:blue"].state],
            "delivered_order":delivered["temporal:order@s1"].state,
            "delivered_dependency":delivered["temporal:dependency@s1"].state,
            "generation_calls":transport.generation_calls(),"motion_endpoint":routes["motion"].endpoint,
            "keyframe_preserved":motion.source_hashes==rejection["asset"]["source_hashes"]==[key.sha256],
            "spend_usd":gateway.spent_usd(),"cut_verdict":cut.verdict,
            "rejected_evidence":str(rejected),"renderer_reports":candidate.params["render"]["reports"],
            "stage_provenance":motion.prompt_provenance,
            "fixture_scope":"Generated media and unrelated asset judgments are fixtures; color events were measured in decoded pixels."}
    (root/"evaluation.json").write_text(cut.model_dump_json(indent=2),encoding="utf-8")
    (root/"rehearsal.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    return result


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    result=asyncio.run(run(parser.parse_args().out.resolve()))
    print(json.dumps(result,indent=2))
