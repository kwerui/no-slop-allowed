"""Small, explicit edit controls inside the existing renderer. No inferred intent."""
import math
import re
from fractions import Fraction
from .errors import CompileError
from .rational import seconds_to_ticks,to_fraction,floor_ticks


def animation(value,available,fps):
    if value is None:return None
    if not isinstance(value,dict) or set(value)-{'type','duration_s'} or value.get('type')!='fade_in':
        raise CompileError('Supported text animation: explicit fade_in only')
    ticks=seconds_to_ticks(value.get('duration_s'),fps)
    if not 2<=ticks<=available:raise CompileError('Animation needs at least two frames and must fit its visible interval')
    return {'type':'fade_in','duration_ticks':ticks}


def graphics(shot,clip,w,h,fps):
    items=shot.get('graphics',[])
    if not isinstance(items,list) or len(items)>8:raise CompileError('At most eight explicit graphic primitives per shot')
    result=[]
    for value in items:
        if not isinstance(value,dict) or set(value)-{'type','box_xywh','color','start_s','end_s','fade_s'} or value.get('type')!='rectangle_fade_in':
            raise CompileError('Supported graphic primitive: rectangle_fade_in')
        box=value.get('box_xywh')
        if not isinstance(box,list) or len(box)!=4 or any(type(v) is not int for v in box):raise CompileError('Graphic box requires integer canvas pixels')
        x,y,bw,bh=box
        if min(x,y)<0 or min(bw,bh)<2 or bw%2 or bh%2 or x+bw>w or y+bh>h:raise CompileError('Graphic box exceeds canvas or has unsupported dimensions')
        color=value.get('color')
        if not isinstance(color,str) or not re.fullmatch('#[0-9a-fA-F]{6}',color):raise CompileError('Graphic color must be exact #RRGGBB')
        begin=seconds_to_ticks(value.get('start_s',0),fps);end=seconds_to_ticks(value.get('end_s',Fraction(clip['duration_ticks'],1)/fps),fps)
        fade=seconds_to_ticks(value.get('fade_s',Fraction(1,4)),fps)
        if not 0<=begin<end<=clip['duration_ticks'] or not 2<=fade<=end-begin:raise CompileError('Graphic timing exceeds its shot or fade has fewer than two frames')
        result.append({'box_xywh':box,'color':color,'start_tick':clip['timeline_in']+begin,
            'end_tick':clip['timeline_in']+end,'fade_ticks':fade,'shot_id':clip['shot_id']})
    return result


# Incoming transitions. Every type overlaps the real outgoing source handle exactly like a dissolve, so the same
# source-bound usable-interval evidence applies; only the blend differs (FFmpeg xfade names).
TRANSITIONS={
    'dissolve':{'xfade':'fade','min_ticks':1},
    'dip_black':{'xfade':'fadeblack','min_ticks':2},
    'dip_white':{'xfade':'fadewhite','min_ticks':2},
    'wipe_left':{'xfade':'wipeleft','min_ticks':2},
    'wipe_right':{'xfade':'wiperight','min_ticks':2},
    'slide_left':{'xfade':'slideleft','min_ticks':2},
    'slide_right':{'xfade':'slideright','min_ticks':2},
    'smooth_left':{'xfade':'smoothleft','min_ticks':2},
    'zoom_in':{'xfade':'zoomin','min_ticks':2},
}


def transitions(shots,clips,assets,fps,*,technical_only=False):
    for index,clip in enumerate(clips):
        value=shots[clip['shot_id']].get('transition_in','cut')
        if value=='cut':continue
        if not isinstance(value,dict) or set(value)-{'type','duration_s'} or value.get('type') not in TRANSITIONS or index==0:
            raise CompileError('Supported incoming transitions after the first shot: '+', '.join(TRANSITIONS))
        kind=value['type']
        count=seconds_to_ticks(value.get('duration_s'),fps);previous=clips[index-1]
        if not TRANSITIONS[kind]['min_ticks']<=count<=min(previous['duration_ticks'],clip['duration_ticks']) or count>seconds_to_ticks(1,fps):
            raise CompileError('Transition must fit adjoining shots, last at most one second and at least '
                               f"{TRANSITIONS[kind]['min_ticks']} frame(s)")
        if previous['freeze_tail_ticks']:raise CompileError('Transitions cannot use frozen video handles')
        if previous['kind']=='video':
            source=assets.assets[previous['asset']['asset_id']]
            needed=previous['source_in_ticks']+previous['duration_ticks']+count
            if source.duration is None or needed>floor_ticks(source.duration,fps):
                raise CompileError('Transition needs real outgoing source handles; freezing prohibited')
            if not technical_only:
                proof=shots[previous['shot_id']].get('transition_handle_evidence',{})
                if not isinstance(proof,dict) or proof.get('source_sha256')!=source.sha256 or not proof.get('evidence_ref'):
                    raise CompileError('Transition video handles require source-bound usable-interval evidence')
                ranges=proof.get('usable_ranges_s',[])
                if not isinstance(ranges,list) or len(ranges)>32 or not any(isinstance(span,list) and len(span)==2 and
                    0<=to_fraction(span[0])<=Fraction(previous['source_in_ticks'],1)/fps and to_fraction(span[1])>=Fraction(needed,1)/fps for span in ranges):
                    raise CompileError('Transition extends beyond verified usable source interval')
                previous['transition_handle_evidence']=proof
        # Extend only the real outgoing source handle, overlapping the incoming
        # interval. Nominal shot starts, total frames, text and audio stay fixed.
        previous['duration_ticks']+=count;previous['source_used_ticks']+=count
        previous['transition_handle_ticks']=count
        clip['transition_in']={'type':kind,'duration_ticks':count}


def regions(shot,clip,w,h,fps):
    values=shot.get('protected_regions',[])
    required=shot.get('protected_regions_required',False)
    if type(required) is not bool:raise CompileError('protected_regions_required must be boolean')
    if not isinstance(values,list) or len(values)>16 or required and not values:
        raise CompileError('Required protected subject/logo evidence unavailable or exceeds 16 regions')
    if not values:return []
    asset=clip['asset']
    if asset is None:raise CompileError('Subject regions require an actual source asset')
    if asset.get('noncanonical_display_geometry'):
        raise CompileError('Protected region requires normalized square-pixel display geometry')
    sw,sh=clip['source_size'];scale=min(w/sw,h/sh) if clip['fit']=='contain' else max(w/sw,h/sh)
    ox=(w-sw*scale)/2;oy=(h-sh*scale)/2;result=[]
    for value in values:
        if not isinstance(value,dict) or value.get('source_sha256')!=asset['sha256'] or value.get('source_size')!=[sw,sh]:
            raise CompileError('Protected region source hash/geometry mismatch')
        if value.get('kind') not in {'product','logo','subject'} or not value.get('method') or not value.get('evidence_ref'):
            raise CompileError('Protected region lacks localized provenance')
        if value.get('coverage')!='whole_interval':raise CompileError('Sampled box cannot certify a whole source interval')
        if clip['kind']=='video':
            span=value.get('source_range_s',[])
            if not isinstance(span,list) or len(span)!=2:raise CompileError('Video region requires a complete source-time interval')
            a,b=map(to_fraction,span)
            if not 0<=a<=Fraction(clip['source_in_ticks'],1)/fps or b<Fraction(clip['source_in_ticks']+clip['duration_ticks'],1)/fps:
                raise CompileError('Protected region evidence does not cover selected source/transition interval')
        box=value.get('box_xywh')
        if not isinstance(box,list) or len(box)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in box):raise CompileError('Invalid protected region box')
        x,y,bw,bh=box
        if min(x,y)<0 or min(bw,bh)<=0 or x+bw>sw or y+bh>sh:raise CompileError('Protected region outside source')
        left,top=x*scale+ox,y*scale+oy;right,bottom=(x+bw)*scale+ox,(y+bh)*scale+oy
        if left<-.01 or top<-.01 or right>w+.01 or bottom>h+.01:raise CompileError('Selected framing crops a required subject/logo region')
        # Conservative two-pixel guard for scale rounding/filter support.
        bx=max(0,math.floor(left)-2);by=max(0,math.floor(top)-2)
        result.append({'shot_id':clip['shot_id'],'kind':value['kind'],'source_sha256':value['source_sha256'],
            'source_size':[sw,sh],'source_box_xywh':box,'coverage':'whole_interval',
            'method':value['method'],'evidence_ref':value['evidence_ref'],'box_xywh':[bx,by,min(w,math.ceil(right)+2)-bx,min(h,math.ceil(bottom)+2)-by],
            'start_tick':clip['timeline_in'],'end_tick':clip['timeline_in']+clip['duration_ticks']})
    return result


def obstructions(items,layouts,protected,graphic_items=()):
    by_id={v['id']:v for v in layouts};out=[]
    occluders=[(v, [by_id[v['id']][k] for k in ('x','y','width','height')]) for v in items if v['id'] in by_id]
    occluders += [(v,v['box_xywh']) for v in graphic_items]
    for item,box in occluders:
        x,y,w,h=box
        for region in protected:
            a,b,c,d=region['box_xywh'];start=max(item['start_tick'],region['start_tick']);end=min(item['end_tick'],region['end_tick'])
            if start<end and x<a+c and a<x+w and y<b+d and b<y+h:
                out.append({'shot_id':region['shot_id'],'kind':region['kind'],'start_tick':start,'end_tick':end,
                    'source_sha256':region['source_sha256'],'occluder':item.get('id','graphic'),'region':region['box_xywh']})
    return out
