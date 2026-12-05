"""One delivered-frame progression report. Artistic diagnostics are separate from final acceptance."""
from collections import defaultdict
from fractions import Fraction
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from core.temporal_events import event_intervals

from ..assets import sha256_file
from ..errors import CompileError
from ..tools import require_tool, run
from ..trace import current
from .features import _motion_continuity, _scene_motion, analyze_scene_visuals, novelty, similarity, thumbnail
from .music import energy_at
from .trajectory import PHASES, STYLES, plan_lookahead_cues, shot_trajectory, trajectory_scene_score, trajectory_transition_score

SCHEMA = "unflat.visual_progression/1"
MAX_DEAD_ZONE_S = 1.5
ANALYSIS_SIZE = (160, 90)
MAX_FRAMES = 3600


def compile_intent(storyboard, clips, timeline):
    """Use only declared pacing intent and already approved reference IDs."""
    policy = storyboard.get("visual_rhythm")
    if policy is None:
        return None
    if not isinstance(policy,dict) or set(policy)-{"style","music_analysis","approved_motif_references"}:
        raise CompileError("Invalid visual rhythm settings")
    style = policy.get("style","cinematic")
    if style not in STYLES:
        raise CompileError("Unknown visual rhythm style")
    shot_by_id={shot["shot_id"]:shot for shot in storyboard["shots"]}
    refs=policy.get("approved_motif_references",[])
    if not isinstance(refs,list) or any(not isinstance(ref,str) or not ref for ref in refs):
        raise CompileError("Invalid approved motif references")
    rows=[]
    for index,clip in enumerate(clips):
        shot=shot_by_id[clip["shot_id"]]
        intent=shot.get("visual_intent",{})
        if not isinstance(intent,dict) or set(intent)-{"phase","hold_reason","cut_reason","motif","motif_ref","motif_reason"}:
            raise CompileError("Unknown visual intent field")
        if any(not isinstance(v,str) or not v.strip() or len(v)>240 for v in intent.values()):
            raise CompileError("Visual intent descriptions must be short nonempty strings")
        phase=intent.get("phase","cta" if clip.get("card") and index==len(clips)-1 else "hook" if index==0 else "build_up")
        if phase not in PHASES or intent.get("hold_reason") and phase not in {"cta","rest","release","anticipation"}:
            raise CompileError("Intentional holds require a compatible narrative phase")
        if phase=="cta" and intent.get("hold_reason") and not any(
                text["shot_id"]==clip["shot_id"] and text["start_tick"]<=clip["timeline_in"]
                and text["end_tick"]>=clip["timeline_in"]+clip["duration_ticks"]-clip.get("transition_handle_ticks",0)
                for text in (timeline.get("text") or {}).get("items",[])):
            raise CompileError("A CTA hold needs existing exact text for the full visible interval")
        if intent.get("motif") and (intent.get("motif_ref") not in refs or not intent.get("motif_reason")):
            raise CompileError("Motifs require an approved reference and narrative reason")
        start=clip["timeline_in"]
        main_end=start+clip["duration_ticks"]-clip.get("transition_handle_ticks",0)
        if isinstance(clip["transition_in"],dict):
            incoming=clip["transition_in"]["duration_ticks"]
        else:
            incoming=0
        rows.append({**intent,"phase":phase,"shot_id":clip["shot_id"],"start_frame":start,
                     "clear_start_frame":start+incoming,"end_frame":main_end})
    return {"style":style,"shots":rows,"music":_placed_music(policy.get("music_analysis"),timeline)}


def _placed_music(analysis,timeline):
    if analysis is None:
        return {}
    from .music import SCHEMA as MUSIC_SCHEMA
    if not isinstance(analysis,dict) or analysis.get("schema") != MUSIC_SCHEMA:
        raise CompileError("Visual rhythm needs the existing music-analysis schema")
    tracks=[t for t in timeline["audio"]["tracks"] if t["role"]=="music"]
    if len(tracks)!=1 or analysis.get("source_sha256") != tracks[0]["asset"]["sha256"]:
        raise CompileError("Music analysis must bind to the exact placed soundtrack")
    track=tracks[0]
    if track.get("loop"):
        return {"source_sha256":analysis["source_sha256"],"reason":"looped music beat grid is unverified"}
    fps=Fraction(timeline["fps"])
    source=float(track["source_in_ticks"]/fps)
    shift=float((track["timeline_in"]-track["source_in_ticks"])/fps)
    stop=source+float(track["duration_ticks"]/fps)
    beats=[float(t)+shift for t in analysis["downbeats"] if source<=t<stop]
    energy=[{"t":float(e["t"])+shift,"energy":float(e["energy"])} for e in analysis["energy"]
            if source<=e["t"]<stop]
    return {"source_sha256":analysis["source_sha256"],"downbeats":beats,"energy":energy,
            "steady_beat":analysis.get("steady_beat") is True}


def _decode(path,count,deadline):
    width,height=ANALYSIS_SIZE
    if not 0<count<=MAX_FRAMES:
        raise CompileError("Visual progression analysis frame limit exceeded")
    with TemporaryDirectory(prefix="rhythm-",dir=Path(path).parent) as temp:
        raw=Path(temp)/"frames.rgb"
        run([require_tool("ffmpeg"),"-nostdin","-v","error","-threads","2","-i",str(path),
             "-map","0:v:0","-vf",f"scale={width}:{height}:flags=area","-fps_mode","passthrough",
             "-frames:v",str(count+1),"-pix_fmt","rgb24","-threads:v","1","-f","rawvideo",str(raw)],
            timeout=deadline)
        if raw.stat().st_size!=count*width*height*3:
            raise CompileError("Decoded progression frames do not match the output timeline")
        return np.fromfile(raw,dtype=np.uint8).reshape((count,height,width,3))


def measure_aesthetic_density(timeline):
    """Count actual concurrent canonical treatment families and uninterrupted clean runs."""
    count=timeline["duration_ticks"]
    families=defaultdict(lambda:np.zeros(count,dtype=bool))
    for graphic in timeline.get("graphics",[]):
        a,b=graphic["start_tick"],graphic["end_tick"]
        families["graphic"][a:b] |= True
    for item in (timeline.get("text") or {}).get("items",[]):
        animation=item.get("animation")
        if animation:
            a=item["start_tick"]
            families["animated_text"][a:a+animation["duration_ticks"]]=True
    for clip in timeline["video_track"]:
        transition=clip["transition_in"]
        if isinstance(transition,dict):
            a=clip["timeline_in"]; families["dissolve"][a:a+transition["duration_ticks"]]=True
    values=np.sum(list(families.values()),axis=0) if families else np.zeros(count,dtype=int)
    # Track individual simultaneously visible treatments as well as family count.
    stack=values.copy()
    if "graphic" in families:
        stack-=families["graphic"]
        for graphic in timeline["graphics"]:
            stack[graphic["start_tick"]:graphic["end_tick"]]+=1
    return stack, {"treated_fraction":float(np.mean(stack>0)),"max_concurrent_treatments":int(stack.max()),
                   "families":{k:int(v.sum()) for k,v in families.items()}}


def _region(timeline,shot,a,b):
    rows=[r for r in timeline.get("protected_regions",[]) if r["shot_id"]==shot
          and r["start_tick"]<=a<b<=r["end_tick"] and r["kind"] in {"subject","product"}]
    if not rows:
        return None,[]
    bx,by,w,h=rows[0]["box_xywh"]
    sx=ANALYSIS_SIZE[0]/timeline["canvas"]["width"]
    sy=ANALYSIS_SIZE[1]/timeline["canvas"]["height"]
    return (bx*sx,by*sy,(bx+w)*sx,(by+h)*sy),[r["evidence_ref"] for r in rows]


def _window(frames, grays, thumbs, luma, a,b,fps,roi):
    begin=max(1,a+1)
    stride=max(1,round(fps/16))
    motion=[]
    for i in range(max(a+stride,begin),b,stride):
        motion.append(_scene_motion(grays[i-stride],grays[i],stride/fps,roi))
    look=analyze_scene_visuals(frames[a:b:max(1,round(fps/4))],
                              float(np.median([v["residual"] for v in motion])) if motion else 0.)
    travel=np.stack([v["camera"] for v in motion]) if motion else np.zeros((1,2))
    travel_len=np.linalg.norm(travel,axis=1)
    travel_total=float(travel_len.sum())
    coherence=float(np.linalg.norm(travel.sum(axis=0))/travel_total) if travel_total else 0.
    zoom=np.array([v["scale_rate"] for v in motion])
    # Fast exposure reversals with little underlying structural change are not cuts.
    light=np.diff(luma[a:b])
    reversals=(light[1:]*light[:-1]<0)&(np.minimum(abs(light[1:]),abs(light[:-1]))>.055)
    spatial=novelty(thumbs[a],thumbs[b-1])
    stepped=[novelty(thumbs[i-1],thumbs[i]) for i in range(begin,b)]
    frame_motion=max(stepped,default=0.)
    camera=float(np.median(travel_len))
    zoom_motion=float(np.mean(abs(zoom))) if len(zoom) else 0.
    zoom_backtrack=float(abs(zoom.sum())/abs(zoom).sum()) if np.any(zoom) else 0.
    shake=travel_total>.16 and coherence<.39 and np.count_nonzero(travel_len>.035)>=3
    flicker=np.count_nonzero(reversals)>=2 and float(np.median(stepped or [0.]))<.045
    oscillating_zoom=zoom_motion>.055 and zoom_backtrack<.40 and np.count_nonzero(abs(zoom)>.04)>=3
    if flicker or shake or oscillating_zoom:
        status="DISTRACTION"
    elif (spatial>=.009 or (look["motion"]>=.12 and frame_motion>=.004)
          or (roi is not None and look["motion"]>=.30 and spatial>=.006
              and any(v["camera_measured"] for v in motion))):
        status="PHYSICAL_CHANGE"
    elif spatial<.0035 and frame_motion<.005 and look["motion"]<.07 and camera<.009 and zoom_motion<.012:
        status="NO_CHANGE"
    else:
        status="UNCERTAIN"
    return status, look, {"composition_change":spatial,"frame_change_peak":frame_motion,"camera_motion":camera,
                         "camera_coherence":coherence,"zoom_motion":zoom_motion,"flicker":bool(flicker),
                         "shake":bool(shake),"repetitive_zoom":bool(oscillating_zoom),
                         "localized_subject_motion":look["motion"] if roi is not None else None,
                         "camera_measured":any(v["camera_measured"] for v in motion)}


def _contextual_change(frames, grays, thumbs, luma, left, right, start, end, fps, roi):
    """Look farther within the same clear shot and corroborate change in the original window."""
    width = min(end-start, math.floor(MAX_DEAD_ZONE_S*fps))
    a = max(start, min((left+right-width)//2, end-width))
    b = a+width
    if width <= right-left or right-left < 3:
        return None
    state, _, wide = _window(frames, grays, thumbs, luma, a, b, fps, roi)
    midpoint = (left+right-1)//2

    def change(first, last):
        delta = thumbs[last]-thumbs[first]
        return (delta-delta.mean()).ravel()

    trend = change(a,b-1)
    pieces = (change(left,midpoint), change(midpoint,right-1))
    def align(piece):
        norm = np.linalg.norm(piece)*np.linalg.norm(trend)
        return float(np.dot(piece,trend)/norm) if norm else 0.

    alignment = [align(piece) for piece in pieces]
    aggregate = align(change(left,right-1))
    # Require local change and directional agreement throughout. A single
    # jump, static neighbor, or movement that reverses cannot borrow evidence.
    supported = (state == "PHYSICAL_CHANGE" and wide["composition_change"] >= .009
                 and novelty(thumbs[left],thumbs[right-1]) >= .0035
                 and aggregate >= .6 and min(alignment) >= .25)
    return {**_span(a,b,fps), "state": state, "observed": wide,
            "local_trend_alignment": alignment, "aggregate_alignment": aggregate, "supported": supported}


def _span(a,b,fps):
    return {"start_frame":a,"end_frame":b,"time_s":[round(a/fps,6),round(b/fps,6)]}


def _dead_zones(rows,fps,breaks):
    runs=[]
    for row in rows:
        if row["state"] not in {"NO_CHANGE","DISTRACTION","REPETITION"}:
            continue
        a,b=row["start_frame"],row["end_frame"]
        if runs and a==runs[-1][1] and a not in breaks:
            runs[-1]=(runs[-1][0],b)
        else:
            runs.append((a,b))
    return [_span(a,b,fps) for a,b in runs]


def evaluate(video,timeline,*,clip_reports=(),timeout=60):
    """Analyze delivered pixels. Missing semantic evidence never certifies progression."""
    from ..timeline import timeline_id
    tempo=timeline["visual_rhythm"]
    fps=float(Fraction(timeline["fps"]))
    count=timeline["duration_ticks"]
    trace=current()
    allowance=trace.effective_timeout(timeout) if trace else timeout
    delivered_sha=sha256_file(Path(video))
    frames=_decode(video,count,allowance)
    grays=[cv2.cvtColor(f,cv2.COLOR_RGB2GRAY) for f in frames]
    luma=np.array([float(f.mean())/255 for f in grays])
    thumbs=[thumbnail(f) for f in frames]
    stacks,density=measure_aesthetic_density(timeline)
    duty=tempo["shots"]
    semantics=event_intervals(timeline,clip_reports)
    reports=[]; repetition=[]; boundaries=[]; seen=[]
    audio=tempo["music"]
    previous_features=None
    clip_map={c["shot_id"]:c for c in timeline["video_track"]}
    for shot in duty:
        if trace: trace.effective_timeout(timeout)
        sid=shot["shot_id"]
        a,clear,b=(shot[k] for k in ("start_frame","clear_start_frame","end_frame"))
        if clear>a:
            reports.append({**_span(a,clear,fps),"shot_id":sid,"state":"TRANSITION","semantic_refs":[]})
        if clear>=b:
            continue
        midpoint=(clear+b-1)//2
        signature=(thumbs[clear],thumbs[midpoint],thumbs[b-1])
        asset=(clip_map[sid].get("asset") or {}).get("sha256")
        repeat=None
        for past,images,previous_asset in seen:
            exact=all(novelty(p,q)<.013 and similarity(p,q)>.95 for p,q in zip(images,signature))
            if not exact and asset is not None and asset==previous_asset:
                exact=all(float(np.mean(abs(p-q)))<.016 for p,q in zip(images,signature))
            if exact:
                intentional=(shot.get("motif") is not None and shot.get("motif")==past.get("motif")
                             and shot["motif_ref"]==past.get("motif_ref"))
                repeat={"shot_id":sid,"previous_shot_id":past["shot_id"],"state":
                        "INTENTIONAL_CALLBACK" if intentional else "ACCIDENTAL_REPETITION",
                        "reference":shot["motif_ref"] if intentional else None}
                repetition.append(repeat)
                break
        seen.append((shot,signature,asset))
        step=max(1,round(fps/2))
        shot_features=None
        for left in range(clear,b,step):
            if trace:
                trace.effective_timeout(timeout)
            right=min(b,left+step)
            roi,refs=_region(timeline,sid,left,right)
            status,look,observed=_window(frames,grays,thumbs,luma,left,right,fps,roi)
            context = None
            if status == "UNCERTAIN":
                wide_roi,_ = _region(timeline,sid,clear,b)
                context = _contextual_change(frames,grays,thumbs,luma,left,right,clear,b,fps,wide_roi)
                if context and context["supported"]:
                    status = "PHYSICAL_CHANGE"
            entry=(left-clear)/(b-clear)
            energy=energy_at(audio,left/fps,right/fps) if audio.get("energy") else None
            target=shot_trajectory(shot["phase"],tempo["style"],entry,energy)
            evidence=[e["reference"] for e in semantics if e["shot_id"]==sid and
                      max(left,e["start_frame"])<min(right,e["end_frame"])]
            if repeat and repeat["state"]=="ACCIDENTAL_REPETITION" and status!="DISTRACTION":
                status="REPETITION"
            if status=="NO_CHANGE" and shot.get("hold_reason"):
                status="INTENTIONAL_HOLD"
            elif status=="PHYSICAL_CHANGE" and evidence:
                status="VERIFIED_PROGRESSION"
            if shot_features is None:
                shot_features=look
                if clear and clear==a:
                    delta=novelty(thumbs[a-1],thumbs[a])
                    motivated=bool(delta>=.022 and shot.get("cut_reason") and status!="DISTRACTION" and (
                                   not repeat or repeat["state"]=="INTENTIONAL_CALLBACK"))
                    boundaries.append({"frame":a,"shot_id":sid,"picture_contrast":delta,"motivated":motivated,
                                       "motivation":shot.get("cut_reason"),"fit":
                                       trajectory_transition_score(previous_features,look,target),
                                       "motion_continuity":
                                       _motion_continuity(previous_features["motion"],look["motion"]) if previous_features else None})
            reports.append({**_span(left,right,fps),"shot_id":sid,"state":status,"observed":observed,
                            **({"initial_state":"UNCERTAIN","context":context} if context else {}),
                            "semantic_refs":evidence,"product_visibility":{"state":"SOURCE_REGION_PROTECTED" if refs else
                            "NOT_VERIFIED","references":refs},"visual_features":look,"target":target,
                            "trajectory_fit":trajectory_scene_score(look,target),
                            "treatment_peak":int(stacks[left:right].max())})
        previous_features=shot_features
    dead=_dead_zones(reports,fps,{c["frame"] for c in boundaries if c["motivated"]})
    longest=max(dead,key=lambda row:row["end_frame"]-row["start_frame"],default=None)
    hold=[r for r in reports if r["state"]=="INTENTIONAL_HOLD"]
    uncertain=[r for r in reports if r["state"] in {"PHYSICAL_CHANGE","UNCERTAIN","TRANSITION","MOTIVATED_CUT"}]
    excessive=[r for r in reports if r.get("treatment_peak",0)>r.get("target",{}).get("effect_limit",3)]
    defects=[r for r in reports if r["state"] in {"REPETITION","DISTRACTION"}]
    limit=Fraction(3,2)*Fraction(timeline["fps"])
    longest_ticks=longest["end_frame"]-longest["start_frame"] if longest else 0
    fails=longest_ticks>limit or bool(defects or excessive)
    correction={}
    for r in reports:
        reason=None
        kind="footage"
        if r["state"] in {"DISTRACTION","REPETITION"}:
            reason="Use a verified usable interval with a distinct composition and coherent motion"
        elif any(d["end_frame"]-d["start_frame"]>limit and
                 max(r["start_frame"],d["start_frame"])<min(r["end_frame"],d["end_frame"]) for d in dead):
            reason="Trim the dead interval while preserving the complete action and readable copy"
        elif r in excessive:
            kind="treatment"
            reason="Reduce simultaneous graphics or transitions while preserving exact text"
        if reason:
            correction[(r["shot_id"],reason)]={"shot_ids":[r["shot_id"]],"stage":"edit","kind":kind,
                                               "instructions":reason}
    if sha256_file(Path(video))!=delivered_sha:
        raise CompileError("Delivered video changed during progression analysis")
    verified=any(r["state"]=="VERIFIED_PROGRESSION" for r in reports)
    return {"schema":SCHEMA,"source_sha256":delivered_sha,"timeline_id":timeline_id(timeline),
            "fps":timeline["fps"],"frame_count":count,"window_max_dead_zone_s":MAX_DEAD_ZONE_S,
            "analysis_strategy":"same_shot_context_v1",
            "physical_status":"FAIL" if fails else "NOT_VERIFIED" if any(r["state"]=="UNCERTAIN" for r in reports) else "PASS",
            "semantic_status":"NOT_VERIFIED" if not verified else "FAIL" if fails else "NOT_VERIFIED" if uncertain else "PASS",
            "longest_confirmed_dead_zone":longest,"semantic_evidence":semantics,"intervals":reports,
            "uncertain_intervals":uncertain,"intentional_holds":hold,"boundaries":boundaries,
            "intensity_trajectory":[{**_span(r["start_frame"],r["end_frame"],fps),"shot_id":r["shot_id"],
                                     **r["target"]} for r in reports if "target" in r],
            "lookahead_cues":plan_lookahead_cues(duty,fps,audio),"repetition_findings":repetition,
            "aesthetic_density":{**density,"overloaded_intervals":excessive},
            "recommended_corrections":list(correction.values())}
