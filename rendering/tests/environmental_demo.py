"""Build the offline surface-text edit through the normal Creative production adapter."""
import argparse
import asyncio
import json
from pathlib import Path

from agent.planner import fallback_concept
from core.deadline import Deadline
from core.schemas import Brief, CheckResult, EvaluationReport
from creative import _font
from creative.planning import ground_brief, select_concept, to_plan, validate_concept
from creative.production import inspect_media, locked_references, render
from rendering import render_storyboard
from rendering.assets import sha256_file
from rendering.tests.test_environmental_text import CASES, specification, write_source


async def approved_source_check(*, asset, shot, plan, deadline):
    """Technical decode and byte identity of explicitly approved fixture video."""
    info = await inspect_media(asset.uri, "video", deadline=deadline)
    refs = {r.reference_id:r.sha256 for r in locked_references(plan, shot)}
    if set(refs.values()) != {info["sha256"]}:
        raise ValueError("Local fixture differs from approved bytes")
    from pathlib import Path as _Path
    from core.evaluation import _references, _video_technical, plan_hash
    # Measured, not scripted: core's own ffprobe/decode delivery checks and approved-reference provenance on the
    # exact bytes. Bound to the canonical plan and to this fixture evaluator's identity (never the core evaluator's).
    technical, _ = _video_technical(_Path(asset.uri), plan, shot_ids=[shot.shot_id], want_duration=shot.duration_s,
                                    deadline=deadline, stage="motion")
    _, _, provenance = _references(shot, plan)
    return EvaluationReport(kind="clip", subject_uri=asset.uri, subject_sha256=info["sha256"], plan_id=plan.plan_id,
        plan_hash=plan_hash(plan), evaluator_version=approved_source_check.version,
        shot_ids=[shot.shot_id], reference_hashes=refs, checks=[
            *technical, *provenance,
            CheckResult(check_id="identity@"+shot.shot_id, family="identity", state="PASS", mandatory=True,
                        evidence=["Exact local approved source SHA-256"], method="local-source-byte-identity"),
        ])


approved_source_check.version = "LOCAL_SOURCE_FIXTURE_DECODE_IDENTITY/1"


async def build(root):
    root.mkdir(parents=True,exist_ok=False)
    font = _font()
    if not font:
        raise RuntimeError("An approved local font is required")
    files = {case:write_source(root/(case+".mp4"),case) for case in CASES}
    refs = [{"id":case,"path":str(path),"sha256":sha256_file(path),"kind":"other",
             "approval":"approved","provenance":"Locally authored deterministic acceptance fixture",
             "allowed_uses":["production"]} for case,path in files.items()]
    brief = Brief(brief_id="surface-study",path="local-surface-fixture",title="North Pier",
                  text="# North Pier\nA typography material study.\nDelivery: 11 seconds, 16:9.")
    direction = ground_brief(brief,references=refs)
    design = fallback_concept(direction)
    design.update(name="North Pier surface study",central_idea="Lettering is part of each physical object",
                  narrative_device="material variations",story_logic="Move from signage to tag, packaging and occlusion")
    seed_shot = design["shots"][0]
    caps = {"approved-source":{"state":"VERIFIED","evidence_ref":"authored CFR clips",
                               "modalities":["source_footage"],"actions":[],"camera_moves":["hold"]}}
    design["shots"] = [{**seed_shot,"shot_id":case,"narrative_purpose":"Show "+case+" surface behavior",
                        "keyframe":"An authored flat object with an exposed textured surface",
                        "modality":"source_footage","reference_ids":[case],"capability_id":"approved-source",
                        "permitted_fallback":"fail","duration_s":2,"overlays":[],
                        "permitted_text":[specification(case,font)["text"]]} for case in CASES]
    design["shots"].append({**seed_shot,"shot_id":"end","duration_s":1,
                            "narrative_purpose":"Close with the supplied identity"})
    result = validate_concept(design,direction,capabilities=caps)
    if not result["preproduction_ready"]:
        raise ValueError(result["issues"])
    chosen, selection = select_concept([design],direction,capabilities=caps)
    plan = to_plan(brief,chosen,direction,selection,seed=8,capabilities=caps)
    surface = {case:specification(case,font,sha256_file(path)) for case,path in files.items()}
    plan = plan.model_copy(update={"production_environmental_text":surface,
                                   "production_output":{"width":480,"height":270,"fps":"12/1"}})
    candidate = await render(plan=plan,brief=brief,workdir=root/"production",deadline=Deadline.after(170),
                             evaluate_asset=approved_source_check,provider_authorized=False,allow_reference_upload=False)
    board_path = Path(candidate.params["creative_dir"])/"storyboard.json"
    assets_path = board_path.with_name("assets.json")
    board = json.loads(board_path.read_text(encoding="utf-8"))
    for shot in board["shots"]:
        if shot.pop("environmental_text", None) is not None:
            shot["on_screen_text"] = surface[shot["shot_id"]]["text"]
    baseline = render_storyboard(storyboard=board,assets=assets_path,out_dir=root/"generic-overlay",
                                typography={"font_file":font},timeout_s=90)
    result={"candidate":candidate.model_dump(mode="json"),"before":baseline.video_path,"after":candidate.asset_uri,
            "font":str(font),"storyboard":str(board_path),"assets":str(assets_path)}
    (root/"production-result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result


if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out",type=Path,required=True)
    result=asyncio.run(build(args.parse_args().out.resolve()))
    print(result["before"])
    print(result["after"])
