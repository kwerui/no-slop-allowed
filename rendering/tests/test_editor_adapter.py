"""Real local native composition, immutable server-shaped context, no providers."""
from copy import deepcopy
import json
import math
from pathlib import Path
import struct
import time
from types import SimpleNamespace
import wave
import pytest
from PIL import Image
from creative import _font
from rendering.assets import sha256_file
from rendering.editor_adapter import compose
from rendering.errors import CompileError
from rendering.tools import run,require_tool,media_arg


@pytest.fixture
def native(tmp_path):
    source=tmp_path/'red.png';Image.new('RGB',(32,32),'red').save(source)
    audio=tmp_path/'tone.wav'
    with wave.open(str(audio),'wb') as stream:
        stream.setparams((1,2,48000,0,'NONE','not compressed'))
        stream.writeframes(b''.join(struct.pack('<h',int(6000*math.sin(2*math.pi*440*i/48000))) for i in range(48000)))
    sources={'image':source,'audio':audio};snapshot={k:sha256_file(v) for k,v in sources.items()}
    def verified(aid,expected=None):
        path=sources[aid];sha=sha256_file(path)
        if sha!=snapshot[aid] or expected and sha!=expected:raise CompileError('Changed registered source')
        return {'mime':'image/png' if aid=='image' else 'audio/wav','sha256':sha},path
    context=SimpleNamespace(verified_path=verified,settings={'font_file':_font()},job={'timeout_s':40,'started':time.time(),'request':{}})
    project={'schema':'unflat.editor/1','id':'fixture','width':160,'height':90,'fps':12,'background':'#10251E','layers':[]}
    def layer(kind,**kw):
        return {'id':kind,'type':kind,'start':0,'in':0,'duration':24,'visible':True,'locked':False,'volume':1,
            'transform':{'x':40,'y':45,'width':32,'height':32,'rotation':0},**kw}
    return SimpleNamespace(**locals())


def test_native_compositor_real_pixels_audio_qc_and_parent_immutability(native):
    from backend.worker import verify_external_qc
    s=native;s.project['layers']=[s.layer('image',assetId='image',start=6,duration=12),
        s.layer('text',text='$4,000',fontSize=12,textBaseHeight=20,color='#FFFFFF',
            transform={'x':110,'y':45,'width':90,'height':20,'rotation':0}),
        s.layer('audio',assetId='audio',role='Music',loop=True,volume=.3,fadeIn=3,fadeOut=3)]
    manifest={'editor':{'project':s.project}};before=deepcopy(manifest)
    artifact=compose(context=s.context,manifest=manifest,workdir=s.tmp_path,progress=lambda *a,**k:None,cancelled=lambda:False)['artifact']
    assert artifact['frames']==24 and artifact['qc']['technical_pass']
    verify_external_qc(artifact,Path(artifact['video_path']))
    assert manifest==before and all(sha256_file(v)==s.snapshot[k] for k,v in s.sources.items())
    timeline=json.loads(Path(artifact['reports']['timeline']).read_text())
    assert timeline['audio']['tracks'][0]['fade_in_ticks']==3
    assert timeline['editor_layers'][1]['text']=='$4,000'
    frames=s.tmp_path/'decoded';frames.mkdir()
    result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-i',media_arg(Path(artifact['video_path'])),
        '-vf',"select='eq(n,5)+eq(n,6)+eq(n,17)+eq(n,18)'",'-fps_mode','vfr',str(frames/'%02d.png')],timeout=10)
    assert result.returncode==0
    colors=[]
    for path in sorted(frames.glob('*.png')):
        with Image.open(path) as image:colors.append(image.getpixel((40,45)))
    assert colors[1][0]>200 and colors[2][0]>200 and colors[0][0]<50 and colors[3][0]<50
    (s.tmp_path/'native-proof.json').write_text(json.dumps({'sha256':artifact['sha256'],'frames':24,'colors':colors,
        'qc':artifact['qc'],'source_hashes':s.snapshot},indent=2),encoding='utf-8')


def test_native_never_substitutes_a_different_declared_source_font(native):
    s=native;s.project['layers']=[s.layer('text',text='Exact brand copy',fontSize=12,color='#FFFFFF',sourceFontSha256='0'*64)]
    with pytest.raises(CompileError,match='font hash differs'):
        compose(context=s.context,manifest={'editor':{'project':s.project}},workdir=s.tmp_path,
            progress=lambda *a,**k:None,cancelled=lambda:False)


def test_native_video_loop_source_time_mapping(native):
    s=native;frames=s.tmp_path/'sourceframes';frames.mkdir()
    for n in range(12):Image.new('RGB',(32,32),'red' if n<6 else 'blue').save(frames/f'{n:02}.png')
    video=s.tmp_path/'motion.mp4'
    assert run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-framerate','12','-i',str(frames/'%02d.png'),
        '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(video)],timeout=10).returncode==0
    sha=sha256_file(video)
    s.context.verified_path=lambda aid,expected=None:({'mime':'video/mp4','sha256':sha},video)
    s.project['layers']=[s.layer('video',assetId='motion',start=0,**{'in':6},loop=True)]
    artifact=compose(context=s.context,manifest={'editor':{'project':s.project}},workdir=s.tmp_path/'loop',
        progress=lambda *a,**k:None,cancelled=lambda:False)['artifact']
    assert artifact['frames']==24 and artifact['qc']['technical_pass']
    out=s.tmp_path/'loopframes';out.mkdir()
    assert run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-i',media_arg(Path(artifact['video_path'])),
        '-vf',"select='eq(n,0)+eq(n,7)'",'-fps_mode','vfr',str(out/'%02d.png')],timeout=10).returncode==0
    with Image.open(out/'01.png') as image:assert image.getpixel((40,45))[2]>200
    with Image.open(out/'02.png') as image:assert image.getpixel((40,45))[0]>200


@pytest.mark.parametrize('change',[{'type':'semantic'},{'freezeTail':3},{'transform':{'x':0}},
    {'start':-1},{'transform':{'x':0,'y':0,'width':9000,'height':20,'rotation':0}}])
def test_native_unsupported_or_invalid_graph_cannot_silently_export(native,change):
    s=native;s.project['layers']=[s.layer('image',assetId='image',**change)]
    with pytest.raises(CompileError):compose(context=s.context,manifest={'editor':{'project':s.project}},
        workdir=s.tmp_path,progress=lambda *a,**k:None,cancelled=lambda:False)
    assert not (s.tmp_path/'native-render/final.mp4').exists()


def test_native_cancellation_and_immutable_visual_fingerprint(native):
    from rendering.timeline import visual_timeline_id
    s=native
    with pytest.raises(CompileError,match='cancelled'):compose(context=s.context,manifest={'editor':{'project':s.project}},
        workdir=s.tmp_path,progress=lambda *a,**k:None,cancelled=lambda:True)
    base={'time_base':{},'fps':'12/1','canvas':{},'duration_ticks':24,'duration_s':'2','video_track':[],
        'text':None,'dropped_text':[],'editor_layers':[{'id':'image','x':0}]}
    changed=deepcopy(base);changed['editor_layers'][0]['x']=1
    assert visual_timeline_id(base)!=visual_timeline_id(changed)


def test_real_backend_worker_consumes_native_adapter_and_preserves_base_version(native):
    from backend.store import Store
    from backend.service import DEFAULTS,Service
    from backend.worker import Context,exported
    s=native;store=Store(s.tmp_path/'server');project=store.create_project({'text':'Offline native fixture'})
    pid=project['id'];asset=store.register_file(pid,s.source,mime='image/png')
    s.project['layers']=[s.layer('image',assetId=asset['id'])]
    base=store.version(pid);base['manifest']['editor']={'project':s.project}
    version=store.save(pid,base['id'],base['manifest']);snapshot=deepcopy(version)
    job=store.enqueue(pid,{'kind':'export','timeout_s':35,'base_version':version['id']})
    lease=store.claim(job);context=Context(store.root,job,lease,{**DEFAULTS,
        'compositor_callable':'rendering.editor_adapter:compose','font_file':_font()})
    exported(context)
    result=store.job(job)
    assert result['state']=='completed' and result['result']['technical_qc']['technical_pass']
    assert result['result']['acceptance']=='pending_core'
    assert store.version(pid,version['id'])==snapshot
    assert store.asset(pid,asset['id'])['sha256']==sha256_file(s.source)
    # Worker adapter integration is real; public readiness belongs to A's verification allowlist, where A
    # registered this callable (BE-030). Without the configured server font the public gate stays closed.
    service=Service(s.tmp_path/'gate',{'compositor_callable':'rendering.editor_adapter:compose'})
    try:assert service.capabilities()['native_export']['reason']=='server_font_unconfigured'
    finally:service.close()
    service=Service(s.tmp_path/'ready',{'compositor_callable':'rendering.editor_adapter:compose','font_file':_font()})
    try:assert service.capabilities()['native_export']=={'state':'ready'}
    finally:service.close()
