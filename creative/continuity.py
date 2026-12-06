"""Source-bound adjoining-shot checks through the existing Core evaluator."""
from pathlib import Path
from core.schemas import CheckResult
from core.evaluation import Question
from .media import digest,offload,process,write_json,fingerprint

MODES={'same_identity','continuous_action','intentional_discontinuity'}
PANEL_W,PANEL_H,LABEL_H=640,360,28


def boundary_intents(planning):
    specs=planning.get('selected_concept',{}).get('shots',[])
    return {s['shot_id']:s['continuity_from_previous'] for s in specs if s.get('continuity_from_previous')}


def required_boundaries(plan):
    intents=boundary_intents(getattr(plan,'creative_planning',None) or {})
    return sum(intents.get(s.shot_id,{}).get('mode') in {'same_identity','continuous_action'} for s in plan.shots[1:])


def contact_sheet(frames,destination):
    from PIL import Image,ImageDraw
    sheet=Image.new('RGB',(2*PANEL_W,2*(PANEL_H+LABEL_H)),'#202020');draw=ImageDraw.Draw(sheet)
    for index,(_,path) in enumerate(frames):
        with Image.open(path) as source:
            if source.width*source.height>40_000_000:raise ValueError('Boundary image exceeds decoded pixel bound')
            panel=source.convert('RGB')
            panel.thumbnail((PANEL_W,PANEL_H),Image.Resampling.LANCZOS)
        x=(index%2)*PANEL_W;y=(index//2)*(PANEL_H+LABEL_H)
        sheet.paste(panel,(x+(PANEL_W-panel.width)//2,y+LABEL_H+(PANEL_H-panel.height)//2))
        draw.text((x+8,y+6),('LEFT END' if index<2 else 'RIGHT START')+' / '+str(index),fill='white')
    sheet.save(destination)
    return destination


def validate_intent(value):
    if value is None:return
    if not isinstance(value,dict) or value.get('mode') not in MODES:
        raise ValueError('Unsupported adjoining-shot continuity intent')
    if value['mode']!='intentional_discontinuity' and (not isinstance(value.get('expectation'),str) or not value['expectation'].strip()):
        raise ValueError('Required continuity needs an explicit visible expectation')


BOUNDARY_BUDGET_S=20


async def assess(*,plan,assets,shots,root,deadline,analyzers=None,gateway=None,paid_admission=None,delivery_fps=None):
    from rendering.tools import require_tool,media_arg
    from rendering.rational import frame_span,parse_fps,seconds_to_ticks,to_fraction
    from rendering.render import video_source_filters
    from fractions import Fraction
    intent_by_id=boundary_intents(getattr(plan,'creative_planning',None) or {})
    fps=parse_fps(delivery_fps or getattr(plan,'production_output',{}).get('fps','24/1'))
    durations={};cursor=Fraction(0)
    for shot in shots:
        start=cursor
        cursor+=to_fraction(shot['duration_s'])
        durations[shot['shot_id']]=frame_span(start,cursor,fps)
    indexed={a.asset_id:a for a in assets};checks=[]
    for left,right in zip(shots,shots[1:]):
        # NEW-08: each boundary gets its own bounded budget; one slow comparison cannot starve the others
        stage=deadline.child(BOUNDARY_BUDGET_S,name='creative.continuity')
        intent=intent_by_id.get(right['shot_id']);validate_intent(intent)
        cid='continuity:'+left['shot_id']+':'+right['shot_id']
        mode=(intent or {}).get('mode')
        common=dict(check_id=cid,family='temporal' if mode=='continuous_action' else 'identity',
            shot_ids=[left['shot_id'],right['shot_id']],mandatory=mode in {'same_identity','continuous_action'})
        if mode=='intentional_discontinuity':
            checks.append(CheckResult(**common,state='NOT_APPLICABLE',reason='Explicit intentional montage/discontinuity; no match-cut requirement',method='declared_intent'));continue
        if intent is None:
            checks.append(CheckResult(**common,state='NOT_VERIFIED',reason='No explicit boundary continuity requirement; no continuity success inferred',method='declared_intent'));continue
        observed={'mode':mode,'expectation':intent['expectation'],'source_hashes':{},'frames':[],
                  'media_clock':str(fps),'sampling_basis':'pre-composite delivery frame clock',
                  'panel_max_pixels':[PANEL_W,PANEL_H]}
        from core.evaluation import plan_hash
        observed.update(plan_hash=plan_hash(plan),reference_hashes={r.reference_id:r.sha256 for r in plan.references},
            confidence_basis='analyzer_self_report_uncalibrated')
        try:
            frames=[]
            transition=right.get('transition_in','cut')
            # Every supported incoming transition overlaps the outgoing source handle, not only dissolves.
            overlap=seconds_to_ticks(transition['duration_s'],fps) if isinstance(transition,dict) and transition.get('type') not in (None,'cut') else 0
            observed['transition_type']=transition.get('type') if isinstance(transition,dict) else 'cut'
            observed['transition_overlap_ticks']=overlap
            for spec,side in ((left,'left'),(right,'right')):
                asset=indexed.get(spec.get('asset_id'))
                if asset is None:raise ValueError('Boundary visual source unavailable')
                sha=await offload(digest,deadline=stage,operation='continuity.source.hash',path=asset.uri)
                if sha!=asset.sha256:raise ValueError('Boundary source hash changed')
                observed['source_hashes'][spec['shot_id']]=sha
                duration=durations[spec['shot_id']]
                if duration<1:raise ValueError('Boundary shot has no delivery frame')
                start=seconds_to_ticks(spec.get('source_in_s',0),fps) if asset.actual_media_type=='video' else 0
                step=max(1,seconds_to_ticks(.2,fps))
                offsets=([duration-1,duration+overlap-1] if overlap else [max(0,duration-1-step),duration-1]
                    ) if side=='left' else [0,min(duration-1,overlap-1 if overlap else step)]
                for index,offset in enumerate(offsets):
                    source_tick=start+offset
                    destination=Path(root)/(fingerprint([cid,sha,side,index,start,offset,str(fps)])+'.png')
                    if asset.actual_media_type=='image':
                        frame=Path(asset.uri)  # intentional photography; no synthetic motion
                    else:
                        filters=[*video_source_filters(start,fps),f"select='eq(n,{offset})'",f"scale=w='min({PANEL_W},iw)':h='min({PANEL_H},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"]
                        await process([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-i',media_arg(Path(asset.uri)),
                            '-frames:v','1','-vf',','.join(filters),media_arg(destination)],
                            stage.admit('continuity.frame',min_s=.1,cap_s=5),deadline=stage)
                        frame=destination
                    frame_sha=await offload(digest,deadline=stage,operation='continuity.frame.hash',path=frame)
                    frames.append((len(frames),frame))
                    observed['frames'].append({'side':side,'source_tick':source_tick,
                                               'requested_source_time_s':float(source_tick/fps),'sha256':frame_sha})
                if await offload(digest,deadline=stage,operation='continuity.source.recheck',path=asset.uri)!=sha:
                    raise ValueError('Boundary source changed during sampling')
            inspector=getattr(analyzers,'inspect_image',None)
            if inspector is None:raise ValueError('Boundary comparison analyzer unavailable')
            if gateway is not None and gateway.paid and not paid_admission:
                raise ValueError('Paid boundary comparison lacks published evaluator exposure contract')
            question=Question(question_id=cid,family=common['family'],shot_id=right['shot_id'],prompt=(
                'This contact sheet shows panels 0/1 as the left shot ending and 2/3 as the next shot beginning. A hard cut, new framing and palette treatment alone are not defects. '
                'Does the declared '+mode+' remain coherent? Required visible expectation: '+intent['expectation']+
                '. Judge only visible identity/action continuity; missing evidence must be NOT_VERIFIED.'))
            contact=await offload(contact_sheet,deadline=stage,operation='continuity.contact',frames=frames,
                destination=Path(root)/(fingerprint([cid,observed])+'.png'))
            observed['contact_sha256']=await offload(digest,deadline=stage,operation='continuity.contact.hash',path=contact)
            result=await offload(inspector,deadline=stage,operation='continuity.inspect',path=contact,questions=[question],pass_deadline=True)
            if await offload(digest,deadline=stage,operation='continuity.contact.recheck',path=contact)!=observed['contact_sha256']:
                raise ValueError('Boundary contact changed during evaluation')
            judgement=result.get(cid)
            if judgement is None or judgement.state not in {'PASS','FAIL','NOT_VERIFIED'} or not judgement.evidence:
                raise ValueError('Boundary judgement missing explicit evidence')
            checks.append(CheckResult(**common,state=judgement.state,evidence=list(judgement.evidence),
                defects=list(judgement.defects),confidence=judgement.confidence,observed=observed,
                reason=judgement.reason if judgement.state=='NOT_VERIFIED' else '',method=judgement.method))
        except Exception as exc:
            from core.providers import redact
            checks.append(CheckResult(**common,state='NOT_VERIFIED',observed=observed,
                reason=redact(str(exc) or type(exc).__name__,limit=250),method='boundary_comparison_unavailable'))
    report=[c.model_dump(mode='json') for c in checks]
    await offload(write_json,deadline=deadline,operation='continuity.report',destination=Path(root)/'continuity.json',value=report)
    return report
