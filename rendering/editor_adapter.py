"""Backend owner adapter: immutable unflat.editor/1 -> existing Rendering Engine.

No media URL is trusted; every source is resolved by the server context. Native
export capability registration remains owned by Backend after integration tests.
"""
from copy import deepcopy
from fractions import Fraction
import json
import math
import time
from pathlib import Path
from .errors import CompileError


def compose(*,context,manifest,workdir,progress,cancelled):
    from . import render_storyboard
    from .assets import sha256_file
    if cancelled():raise CompileError('Export cancelled before composition')
    project=deepcopy(manifest.get('editor',{}).get('project'))
    if not isinstance(project,dict) or project.get('schema')!='unflat.editor/1':raise CompileError('Canonical editor project unavailable')
    if any(type(project.get(k)) is not int or not 16<=project[k]<=1920 for k in ('width','height')) or type(project.get('fps')) not in (float,int) or not math.isfinite(project['fps']) or not 1<=project['fps']<=60:
        raise CompileError('Invalid editor delivery format')
    if not isinstance(project.get('layers'),list) or len(project['layers'])>100 or any(not isinstance(v,dict) or
        any(type(v.get(k)) is not int or v[k]<low for k,low in [('start',0),('in',0),('duration',1)]) for v in project['layers']):
        raise CompileError('Invalid editor frame graph')
    sources={}
    for layer in project.get('layers',[]):
        if layer.get('type') not in {'text','shape'}:
            aid=layer.get('assetId')
            if aid not in sources:
                asset,path=context.verified_path(aid)
                kind=next((k for k in ('video','image','audio') if asset.get('mime','').startswith(k+'/')),None)
                if kind is None:raise CompileError('Unsupported registered editor media type')
                sources[aid]={'asset_id':aid,'uri':str(path),'sha256':asset['sha256'],'kind':kind}
    fps=Fraction(str(project['fps']));layers=project['layers']
    # Motion graphics are exported from their saved parameters, never from client-supplied pixels: each visible motion
    # layer is (re)rendered by HyperFrames for its exact params, canvas, fps and duration (cached by that hash). The
    # registered asset only identifies the layer for preview; the render is a derived, hash-bound source.
    derived={}
    motion=[v for v in layers if v.get('type')=='motion' and v.get('visible')]
    if motion:
        from . import motion_graphics as mg
        from .motion_layers import manifest_entry
        cache=Path(context.settings.get('motion_cache_dir') or Path(workdir)/'motion-cache')
        for index,layer in enumerate(motion):
            if cancelled():raise CompileError('Export cancelled before motion graphics')
            progress('motion_graphics','running',layer=index+1,layers=len(motion))
            try:
                meta=mg.render(layer.get('template'),layer.get('params'),width=project['width'],height=project['height'],
                    fps=str(fps),duration_s=float(Fraction(layer['duration'],1)/fps),cache_dir=cache,
                    font_file=context.settings.get('font_file'))
            except mg.MotionGraphicError as exc:raise CompileError(f'Motion graphic {layer.get("id")}: {exc}') from exc
            aid=f"{layer['assetId']}.mg-{meta['params_sha256'][:12]}"
            derived[aid]=manifest_entry(meta,aid);layer['assetId']=aid
    total=max([1]+[v['start']+v['duration'] for v in layers if v.get('type')!='mask'])
    board={'output':{'width':project['width'],'height':project['height'],'fps':str(fps)},
        'shots':[{'shot_id':'editor-canvas','duration_s':str(Fraction(total,1)/fps),
            'graphic_card':True,'background':project.get('background','#111713')}],
        'editor_project':project,'audio':{'on_missing':'silence','editor_tracks':[]}}
    for layer in layers:
        if layer.get('type')!='audio' or not layer.get('visible') or layer.get('volume')==0:continue
        volume=layer.get('volume')
        if type(volume) not in (float,int) or not 0<volume<=1:raise CompileError('Invalid editor audio gain')
        if volume<.001:raise CompileError('Native nonzero audio gain below existing mixer range; mute explicitly or increase gain')
        track={'asset_id':layer['assetId'],'start_s':str(Fraction(layer['start'],1)/fps),
            'source_in_s':str(Fraction(layer['in'],1)/fps),'duration_s':str(Fraction(layer['duration'],1)/fps),
            'gain_db':max(-60,20*math.log10(volume)),'fade_in_s':str(Fraction(layer.get('fadeIn',0),1)/fps),
            'fade_out_s':str(Fraction(layer.get('fadeOut',0),1)/fps),'loop':layer.get('loop',False)}
        roles={'Music':'music','Voiceover':'voiceover','Original audio':'original'}
        if layer.get('role') not in roles:raise CompileError('Unsupported editor audio role')
        role = roles[layer['role']]
        if layer.get('sourceRole') == 'foreground':
            linked = [v for v in layers if v.get('type') == 'video' and layer.get('linkedGroupId')
                      and v.get('linkedGroupId') == layer['linkedGroupId']]
            source = layer.get('sourceVideoAssetId') or layer['assetId']
            if (role != 'original' or len(linked) != 1 or linked[0]['assetId'] != source
                    or any(linked[0].get(key) != layer.get(key) for key in ('start', 'in', 'duration'))
                    or layer.get('loop') or layer.get('freezeTail')):
                raise CompileError('Foreground audio must retain its linked video source and timing')
            role = 'foreground'
        elif role == 'original' and layer.get('sourceRole') in ('sfx', 'ambience'):
            role = layer['sourceRole']   # keep the production role of effects and the ambience bed
        if layer.get('pan') is not None:
            track['pan'] = layer['pan']
        board['audio']['editor_tracks'].append({**track,'role':role})
    if project.get('ducking'):
        board['audio']['ducking']={'enabled':True,'duck_db':project['ducking']['duckDb'],
            'ramp_s':str(Fraction(project['ducking']['ramp'],1)/fps)}
    options=context.job.get('request',{}).get('options',{})
    if options.get('output'):raise CompileError('Native export uses the saved canonical canvas; change the project explicitly')
    progress('native_compile','running',layers=len(layers),frames=total)
    font=context.settings.get('font_file')
    remaining=context.job['timeout_s']-(time.time()-(context.job.get('started') or time.time()))-2
    if remaining<=0:raise CompileError('Native export job deadline exhausted')
    artifact=render_storyboard(storyboard=board,assets={'schema':'0.1','assets':list(sources.values())+list(derived.values())},
        assets_base_dir=workdir,out_dir=Path(workdir)/'native-render',
        timeout_s=remaining,
        typography={'font_file':font} if font else None,
        loudness=options.get('loudness',{'target_lufs':-16,'true_peak_dbtp':-1.5}))
    if cancelled():raise CompileError('Export cancelled; no result committed')
    for aid,source in sources.items():
        context.verified_path(aid,source['sha256'])
        if sha256_file(source['uri'])!=source['sha256']:raise CompileError('Source changed while rendering')
    result=artifact.to_dict()
    # Backend checks the full renderer QC against the delivered file, not the
    # convenience summary carried by RenderArtifact.qc.
    qc=Path(artifact.reports['qc'])
    if qc.stat().st_size>4*1024*1024:raise CompileError('QC report exceeds bounded size')
    result['qc']=json.loads(qc.read_text(encoding='utf-8'))
    return {'artifact':result}
