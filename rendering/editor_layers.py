"""Compile and composite the existing frontend canonical layer graph."""
import math
import re
from fractions import Fraction
from pathlib import Path
from .errors import CompileError
from .rational import floor_ticks


# Incoming transitions the native layer compositor reproduces with FFmpeg xfade timing (measured against the canonical
# renderer: wipes reveal the incoming layer linearly by frame index; dips reach the colour within ~20% of the window and
# bring the incoming layer up over the remainder). Slides, smooth and zoom move the outgoing picture too and stay
# canonical-timeline-only; the importer refuses them instead of substituting a cut.
EDITOR_TRANSITIONS=('dip_black','dip_white','wipe_left','wipe_right')


def compile_layers(project,assets,timeline):
    def fail(message):raise CompileError('Editor graph: '+message)
    if project.get('schema')!='unflat.editor/1' or not isinstance(project.get('layers'),list) or len(project['layers'])>100:fail('invalid schema/layers')
    if (project.get('width'),project.get('height'))!=(timeline['canvas']['width'],timeline['canvas']['height']):fail('canvas mismatch')
    ids=set();compiled=[];fps=Fraction(timeline['fps']);total=timeline['duration_ticks']
    for layer in project['layers']:
        identifier=layer.get('id')
        if not isinstance(identifier,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',identifier) or identifier in ids:fail('invalid/duplicate layer ID')
        ids.add(identifier)
        if any(type(layer.get(k)) is not int or layer[k]<minimum for k,minimum in [('start',0),('in',0),('duration',1)]):fail('invalid frame interval')
        if layer['start']+layer['duration']>total or total>math.ceil(float(fps)*120):fail('timeline exceeds bounds')
        if type(layer.get('visible')) is not bool or type(layer.get('locked')) is not bool:fail('invalid flags')
        if not layer['visible']:continue
        kind=layer.get('type')
        if kind=='audio':continue  # existing audio compiler owns source/range validation
        if kind not in {'image','video','shape','text','motion'}:fail('unsupported '+str(kind)+'; source-bound semantic compositor required')
        if layer.get('freezeTail'):fail('frozen padding is not authorized by native export')
        tr=layer.get('transform',{});fields={'x','y','width','height','rotation'};limit=max(project['width'],project['height'])*16
        if set(tr)!=fields or any(type(tr[k]) not in (int,float) or not math.isfinite(tr[k]) for k in fields):fail('invalid transform')
        if not 0<tr['width']<=limit or not 0<tr['height']<=limit or max(abs(tr['x']),abs(tr['y']))>limit or abs(tr['rotation'])>360:fail('transform exceeds bounds')
        # Bound decoded intermediate surfaces as well as final canvas.
        if tr['width']*tr['height']>8_000_000 or max(tr['width'],tr['height'])>4096:fail('intermediate surface exceeds native bounds')
        spec={**layer,'transform':dict(tr)}
        fade=layer.get('opacityFadeIn',0)
        if type(fade) is not int or not 0<=fade<=layer['duration'] or fade==1:fail('invalid frame-based opacity fade')
        transition=layer.get('transitionIn')
        if transition is not None:
            if not isinstance(transition,dict) or set(transition)!={'type','duration'} or transition['type'] not in EDITOR_TRANSITIONS \
                or type(transition['duration']) is not int or not 2<=transition['duration']<=layer['duration'] or fade:
                fail('invalid incoming transition')
            if transition['type'].startswith('wipe') and tr['rotation']!=0:fail('wipes need an unrotated layer')
            if kind=='text':fail('text layers animate with opacityFadeIn, not picture transitions')
        if kind=='motion':
            from . import motion_graphics as mg
            asset=assets.assets.get(layer.get('assetId'))
            if asset is None or asset.kind!='video':fail('motion graphic render is not a registered video')
            if layer['in']!=0 or layer.get('loop'):fail('motion graphics play from their first frame')
            try:
                params=mg.normalise(layer.get('template'),layer.get('params'),width=project['width'],height=project['height'],
                    duration_s=float(Fraction(layer['duration'])/fps))
            except mg.MotionGraphicError as exc:fail(f'motion graphic: {exc}')
            record=asset.extra.get('motion_graphic') or {}
            digest=mg.params_sha256(layer['template'],params,width=project['width'],height=project['height'],
                fps=str(fps),duration_s=float(Fraction(layer['duration'])/fps),font_sha256=record.get('font_sha256'))
            if record.get('params_sha256')!=digest:
                fail('motion graphic render is stale for its parameters or duration; re-render required')
            if asset.duration is None or floor_ticks(asset.duration,fps)<layer['duration']:fail('motion graphic render is shorter than its layer')
            spec.update(params=params,paramsSha256=digest,source=asset.to_json())
        elif kind in {'video','image'}:
            asset=assets.assets.get(layer.get('assetId'))
            if asset is None or asset.kind!=kind:fail('source kind/identity mismatch')
            if type(layer.get('loop',False)) is not bool:fail('invalid loop flag')
            if kind=='video' and (asset.duration is None or layer['in']>=floor_ticks(asset.duration,fps) or
                not layer.get('loop') and layer['in']+layer['duration']>floor_ticks(asset.duration,fps)):fail('video interval exceeds source')
            spec['source']=asset.to_json()
        else:
            if not re.fullmatch(r'#[0-9a-fA-F]{6}|black|white',str(layer.get('color',''))):fail('invalid color')
            if kind=='text':
                if not isinstance(layer.get('text'),str) or len(layer['text'])>4000 or type(layer.get('fontSize')) not in (int,float) or not 8<=layer['fontSize']<=300:fail('invalid exact text')
                base=layer.get('textBaseHeight',80)
                if type(base) not in (float,int) or not math.isfinite(base) or base<=0:fail('invalid text size base')
                if tr['rotation']!=0:fail('rotated text requires a qualified typography adapter')
                if not timeline.get('_editor_font'):fail('server font required for exact text')
                if layer.get('sourceFontSha256') is not None and layer['sourceFontSha256']!=timeline['_editor_font'].get('sha256'):fail('source font hash differs from the configured native font; no silent substitution')
        compiled.append(spec)
    return compiled


def append_graph(timeline,args,graph,current,index,*,text_files=None):
    from .render import _sec,_color,_fit_filters
    from .tools import media_arg
    from .color import conversion_filters
    fps=Fraction(timeline['fps']);w,h=timeline['canvas']['width'],timeline['canvas']['height']
    for ordinal,layer in enumerate(timeline.get('editor_layers',[])):
        kind=layer['type'];tr=layer['transform'];duration=layer['duration'];start=layer['start'];label=f'el{ordinal}';out=f'ec{ordinal}'
        tw,th=max(1,round(tr['width'])),max(1,round(tr['height']))
        if kind=='text':
            size=layer['fontSize']*tr['height']/layer.get('textBaseHeight',80)
            if not 1<=size<=1000:raise CompileError('Native glyph size exceeds bounds')
            file=text_files[layer['id']]
            alpha=f":alpha='min(1\\,max(0\\,(n-{start})/{layer['opacityFadeIn']-1}))'" if layer.get('opacityFadeIn') else ''
            # Text is file-backed, never interpolated into filter expressions.
            font='font'+Path(timeline['_editor_font']['path']).suffix.lower()
            graph.append(current+f"drawtext=textfile={file}:fontfile={font}:fontsize={size:.6f}:fontcolor={_color(layer['color'])}:"
                f"expansion=none:text_align=C:line_spacing={size*.2:.6f}:x={tr['x']:.6f}-text_w/2:y={tr['y']:.6f}-text_h/2:"
                f"enable=between(n\\,{start}\\,{start+duration-1})"+alpha+f"[{out}]")
        else:
            if kind=='shape':
                graph.append(f"color=c={_color(layer['color'])}:s={tw}x{th}:r={timeline['fps']}:d={_sec(duration+1,fps)},format=rgba[{label}src]")
                source=f'[{label}src]';chain=[f'trim=end_frame={duration}']
            else:
                if layer.get('loop') and kind=='video':args+=['-stream_loop','-1']
                if kind=='motion':kind='video'
                if kind=='image':args+=['-loop','1','-framerate',timeline['fps'],'-t',_sec(duration+1,fps)]
                args+=['-i',media_arg(layer['source']['path'])];source=f'[{index}:v:0]';index+=1
                color=layer['source'].get('color_policy')
                chain=([f"trim=start={_sec(layer['in'],fps)}"] if kind=='video' else [])+['setpts=PTS-STARTPTS',f"fps={timeline['fps']}",f'trim=end_frame={duration}']
                opts='flags=lanczos:out_color_matrix=bt709:out_range=tv'
                if color:opts+=f":in_color_matrix={color['input_matrix']}:in_range={color['input_range']}"
                if conversion_filters(color):
                    # NEW-09: the colour conversion outputs yuv420p, which has no alpha. Convert colour on one branch
                    # and carry the alpha plane around it, so transparent overlay pixels stay transparent.
                    graph.append(source+','.join(chain+['format=yuva444p',f'split[{label}c][{label}a]']))
                    graph.append(f'[{label}a]alphaextract,scale={tw}:{th}:flags=lanczos[{label}al]')
                    graph.append(f'[{label}c]format=yuv444p,'+','.join(conversion_filters(color))+
                                 f',scale={tw}:{th}:{opts},format=rgb24[{label}cc]')
                    graph.append(f'[{label}cc][{label}al]alphamerge,format=rgba[{label}m]')
                    source,chain=f'[{label}m]',[]
                else:
                    chain+=[f'scale={tw}:{th}:{opts}','format=rgba']
            radians=tr['rotation']*math.pi/180
            if layer.get('opacityFadeIn'):chain.append(f"fade=t=in:d={_sec(layer['opacityFadeIn']-1,fps)}:alpha=1")
            transition=layer.get('transitionIn')
            if transition:
                count=transition['duration']
                if transition['type'].startswith('dip'):
                    # Colour under the incoming layer: reaches full strength in the first fifth of the window.
                    rise=max(1,round(count/5));colour='black' if transition['type']=='dip_black' else 'white'
                    graph.append(f"color=c={colour}:s={w}x{h}:r={timeline['fps']}:d={_sec(count+1,fps)},format=rgba,"
                        f"trim=end_frame={count},fade=t=in:d={_sec(rise,fps)}:alpha=1,settb=expr=1/({timeline['fps']}),setpts=N+{start}[{label}dip]")
                    graph.append(current+f'[{label}dip]overlay=x=0:y=0:eof_action=pass:repeatlast=0:'
                        f'enable=between(n\\,{start}\\,{start+count-1})[{label}dipped]')
                    current=f'[{label}dipped]'
                    lead=max(1,round(count/4))
                    chain.append(f"fade=t=in:st={_sec(lead,fps)}:d={_sec(count-lead,fps)}:alpha=1")
                    graph.append(source+(','.join(chain) or 'null')+f'[{label}pre]')
                else:
                    # Wipe: the incoming layer is revealed across the canvas, one column band per frame index.
                    ox=f"{tr['x']-tw/2:.6f}"
                    edge=f"W*(1-N/{count})" if transition['type']=='wipe_left' else f"W*N/{count}"
                    test=f"gte(X+{ox},{edge.replace('W',str(w))})" if transition['type']=='wipe_left' else f"lt(X+{ox},{edge.replace('W',str(w))})"
                    graph.append(source+','.join(chain+['format=rgba'])+f'[{label}raw]')
                    if duration>count:
                        graph.append(f'[{label}raw]split[{label}h][{label}t]')
                        graph.append(f"[{label}h]trim=end_frame={count},geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if({test},alpha(X,Y),0)'[{label}hw]")
                        graph.append(f'[{label}t]trim=start_frame={count},setpts=PTS-STARTPTS[{label}tt]')
                        graph.append(f'[{label}hw][{label}tt]concat=n=2:v=1:a=0[{label}pre]')
                    else:
                        graph.append(f"[{label}raw]geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if({test},alpha(X,Y),0)'[{label}pre]")
                source,chain=f'[{label}pre]',[]
            chain += [f"rotate={radians:.12f}:ow=rotw({radians:.12f}):oh=roth({radians:.12f}):c=none",
                f'settb=expr=1/({timeline["fps"]})',f'setpts=N+{start}']
            graph.append(source+','.join(chain)+f'[{label}]')
            graph.append(current+f'[{label}]overlay=x={tr["x"]:.6f}-overlay_w/2:y={tr["y"]:.6f}-overlay_h/2:'
                f'eof_action=pass:repeatlast=0:enable=between(n\\,{start}\\,{start+duration-1})[{out}]')
        current=f'[{out}]'
    return current,index
