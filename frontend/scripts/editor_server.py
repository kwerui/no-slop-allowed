"""Loopback editor adapter. Existing rendering/ and semantic/ are never modified."""
from __future__ import annotations
import json, math, mimetypes, os, re, sys, threading, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from fractions import Fraction
from urllib.parse import urlparse, unquote
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
REPO=Path(os.environ.get('UNFLAT_REPO',str(ROOT.parent))).resolve()
DATA=Path(os.environ.get('UNFLAT_EDITOR_DATA',str(ROOT/'.editor-data'))).resolve()
DATA.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(REPO))
# Run exactly the assembled checkout. Never select mutable remote refs or copy
# older owner modules into a second execution environment.
from core.procs import run_bounded
from core.fileops import sha256_file
from frontend.scripts.backend_proxy import proxy as backend_proxy
from frontend.scripts.legacy_exports import LegacyExports,stream_exact
revision=run_bounded(['git','-C',str(REPO),'rev-parse','HEAD'],timeout_s=3,operation='editor.revision')
RENDERING_REV=revision.stdout.decode('utf-8','replace').strip() if revision.ok else None
from rendering import render_storyboard
from rendering.probe import ffprobe_json,summarize
from rendering.tools import require_tool, media_arg, run
FFMPEG=require_tool('ffmpeg'); FFPROBE=require_tool('ffprobe')
ASSETS={}; MASKS={}
LEGACY_EXPORTS=LegacyExports(DATA);EXPORTS=LEGACY_EXPORTS.sessions
REGISTRY_LOCK=threading.Lock()
try:ASSETS.update(json.loads((DATA/'registry.json').read_text(encoding='utf8')))
except (OSError,ValueError):pass
def save_registry():
    with REGISTRY_LOCK:
        temporary=DATA/'registry.tmp'
        temporary.write_text(json.dumps(ASSETS),encoding='utf8');temporary.replace(DATA/'registry.json')
SEMANTIC_REV=RENDERING_REV; SEMANTIC_ERROR=None
try:
    from semantic import models,tracking,compositor,protection
    from semantic.repair import serialize_layers,load_layers
except Exception as error:
    SEMANTIC_ERROR='Semantic module is unavailable ('+type(error).__name__+').'

def ff(args,timeout=180):
    result=run([FFMPEG,'-nostdin','-hide_banner','-v','error','-y',*map(str,args)],timeout=timeout,record=False)
    if result.returncode:raise ValueError('The media operation could not be completed.')
    return result

def path_for(identifier):
    if identifier not in ASSETS:raise ValueError('A source file is missing. Please reopen it.')
    return Path(ASSETS[identifier]['path'])

def register(path,name):
    identifier=path.parent.name
    item={'id':identifier,'name':name,'url':f'/media/{identifier}/{path.name}','path':str(path),'sha256':sha256_file(path)}
    if path.suffix.lower()=='.npy':
        item.update(kind='mask');ASSETS[identifier]=item;save_registry();return public(item)
    if path.suffix.lower() in ['.png','.jpg','.jpeg','.webp']:
        with Image.open(path) as image:item.update(kind='image',width=image.width,height=image.height,duration=5,fps=30,hasAudio=False)
    else:
        probe=ffprobe_json(path,count_frames=True,timeout=30)
        video=next((s for s in probe['streams'] if s['codec_type']=='video'),None)
        audio=next((s for s in probe['streams'] if s['codec_type']=='audio'),None)
        length=float(summarize(probe).duration or 0)
        if length<=0 or length>120:raise ValueError('Choose a file shorter than two minutes.')
        item.update(kind='video' if video else 'audio',duration=length,hasAudio=bool(audio),fps=30)
        if video:
            rate=Fraction(video.get('avg_frame_rate') or '0/1')
            count=video.get('nb_read_frames')
            if not 0<float(rate)<=120 or not isinstance(count,str) or not count.isdigit() or int(count)<1:
                raise ValueError('Source frame count and rate could not be verified.')
            item.update(width=int(video['width']),height=int(video['height']),fps=float(rate),frameCount=int(count))
            ff(['-i',media_arg(path),'-frames:v','1','-vf','scale=160:-2',str(path.parent/'thumb.png')])
            item['thumbnail']=f'/media/{identifier}/thumb.png'
        if audio:
            waveform=run_bounded([FFMPEG,'-nostdin','-v','error','-i',media_arg(path),'-t',str(length),
                '-vn','-ac','1','-ar','8000','-f','f32le','-'],timeout_s=30,operation='editor.waveform')
            if not waveform.ok:raise ValueError('Audio waveform could not be decoded within its allowance.')
            decoded=waveform.stdout
            signal=np.frombuffer(decoded,dtype='<f4');chunks=np.array_split(signal,min(512,max(1,math.ceil(length*30))))
            item['waveform']=[round(float(np.abs(chunk).max(initial=0)),4) for chunk in chunks]
    ASSETS[identifier]=item
    save_registry()
    return public(item)

def public(item):return {key:value for key,value in item.items() if key!='path'}

def read_video(path):
    import cv2
    capture=cv2.VideoCapture(str(path));frames=[]
    while True:
        ok,frame=capture.read()
        if not ok:break
        frames.append(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
    capture.release();return frames

def add_masks(doc,identifier=None):
    if SEMANTIC_ERROR:raise ValueError(SEMANTIC_ERROR)
    source=ASSETS.get(doc.get('sourceId'));mask_asset=ASSETS.get(doc.get('maskAssetId'))
    if not source or source['kind']!='video' or not mask_asset or mask_asset['kind']!='mask':raise ValueError('Choose a video and its mask file.')
    if doc.get('source_sha256')!=source['sha256']:raise ValueError('These masks do not match the source video hash.')
    expected=(source['frameCount'],source['height'],source['width'])
    mask_path=path_for(mask_asset['id'])
    # Validate shape, scalar dtype and actual payload length before np.load can
    # allocate based on an untrusted NPY header. Then read through a memory map.
    try:
        with mask_path.open('rb') as stream:
            version=np.lib.format.read_magic(stream)
            reader={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}.get(version)
            if reader is None:raise ValueError('Unsupported mask header version.')
            shape,order,dtype=reader(stream,max_header_size=10000)
            size=math.prod(shape)
            if shape!=expected or size>64_000_000 or dtype not in (np.dtype('bool'),np.dtype('uint8')):
                raise ValueError('Mask header dimensions/size/dtype do not match this video.')
            if mask_path.stat().st_size-stream.tell()!=size*dtype.itemsize:
                raise ValueError('Mask header payload size is invalid.')
    except (OSError,EOFError,TypeError) as error:
        raise ValueError('Mask header could not be verified.') from error
    masks=np.load(mask_path,allow_pickle=False,mmap_mode='r')
    if not math.isclose(float(doc.get('fps',0)),source['fps'],abs_tol=.001) or doc.get('frames')!=source['frameCount']:raise ValueError('Mask timing does not match this video.')
    if not np.isin(masks,[0,1]).all() or not masks.any():raise ValueError('Masks need actual zero/one object pixels.')
    tracking_id=doc.get('tracking_id')
    if not isinstance(tracking_id,str) or not tracking_id.strip():raise ValueError('A tracking ID from segmentation is required.')
    layer=models.SemanticLayer(tracking_id,str(doc.get('name') or 'Tracked object'),models.MaskSequence(tracking_id,[frame.astype(bool) for frame in masks]),locked=True)
    observations=tracking.tracking_manifest(layer,source['fps'])
    identifier=identifier or uuid.uuid4().hex;directory=DATA/identifier;directory.mkdir(exist_ok=True)
    # W4 owns serialization and source-byte binding. Keep the published format,
    # rather than maintaining a separate persistent unbound mask implementation.
    bound_manifest=serialize_layers([layer],directory/'bound-layers',source=path_for(source['id']),fps=source['fps'])
    layer=load_layers(bound_manifest)[0]
    frames=[]
    for index,mask in enumerate(masks):
        Image.fromarray(mask.astype('uint8')*255).save(directory/f'{index}.png')
        frames.append({'url':f'/media/{identifier}/{index}.png','bbox':observations[index].bbox_xywh,'state':observations[index].state})
    result={'id':identifier,'sourceId':source['id'],'source_sha256':source['sha256'],'tracking_id':tracking_id,'name':layer.name,'fps':source['fps'],'frames':frames,'width':source['width'],'height':source['height'],'semanticRevision':SEMANTIC_REV}
    result.update(binding=layer.masks.binding.__dict__,mask_sha256=layer.masks.mask_sha256(),
        tracking_verification='NOT_VERIFIED: supplied mask geometry is not model identity evidence')
    MASKS[identifier]={'public':result,'layer':layer,'bound_manifest':bound_manifest}
    (directory/'manifest.json').write_text(json.dumps({**doc,'id':identifier}),encoding='utf8')
    return result

def compose(doc):
    if SEMANTIC_ERROR:raise ValueError(SEMANTIC_ERROR)
    mask_ids=doc.get('maskIds') or [doc.get('maskId','')]
    if not isinstance(mask_ids,list) or not 1<=len(mask_ids)<=20:raise ValueError('Choose the object masks to preserve.')
    for mask_id in mask_ids:
        if isinstance(mask_id,str) and re.fullmatch(r'[a-f0-9]{32}',mask_id) and mask_id not in MASKS:
            cached=DATA/mask_id/'manifest.json'
            if cached.is_file():add_masks(json.loads(cached.read_text(encoding='utf8')),mask_id)
    selected_masks=[MASKS.get(identifier) for identifier in mask_ids]
    source=ASSETS.get(doc.get('sourceId'));background=ASSETS.get(doc.get('backgroundId'));mask=MASKS.get(doc.get('maskId'))
    if not source or not background or not mask or mask['public']['sourceId']!=source['id']:raise ValueError('Choose aligned source, masks and background.')
    if any(item is None or item['public']['sourceId']!=source['id'] for item in selected_masks):raise ValueError('All masks must belong to the original video.')
    if sha256_file(path_for(source['id']))!=source['sha256']:raise ValueError('Source bytes changed after mask registration.')
    for item in selected_masks:
        item['layer'].masks.binding.check(source_sha256=source['sha256'],width=source['width'],height=source['height'],
            fps=source['fps'],frame_count=source['frameCount'])
    if any(frame['state']=='identity-risk' for item in selected_masks for frame in item['public']['frames']):raise ValueError('Tracking is uncertain. Review these masks before separating the object.')
    if background.get('kind')!='video' or any(source.get(k)!=background.get(k) for k in ['width','height','frameCount']) or not math.isclose(source['fps'],background['fps'],abs_tol=.001):raise ValueError('Background must have the same size, frame rate and length.')
    if source['width']*source['height']*source['frameCount']>32_000_000:raise ValueError('This local mask composite is too large. Use a shorter clip.')
    original=read_video(path_for(source['id']));replacement=read_video(path_for(background['id']))
    layers=[item['layer'] for item in selected_masks]
    output=compositor.replace_background_frames(original,replacement,layers)
    evidence=protection.preservation_metrics(original,output,layers);protection.require_preservation(evidence)
    return {'preservation':evidence.as_dict(),'source_sha256':source['sha256'],'background_sha256':background['sha256'],'semanticRevision':SEMANTIC_REV}

def checked_project(project):
    if not isinstance(project,dict) or project.get('schema')!='unflat.editor/1':raise ValueError('Invalid project.')
    width=project.get('width');height=project.get('height');fps=project.get('fps')
    if not isinstance(width,int) or not isinstance(height,int) or not 16<=width<=1920 or not 16<=height<=1920 or width%2 or height%2 or not isinstance(fps,(int,float)) or not math.isfinite(fps) or not 1<=fps<=60:raise ValueError('Unsupported video dimensions.')
    layers=project.get('layers')
    if not isinstance(layers,list) or len(layers)>100:raise ValueError('Too many layers.')
    for layer in layers:
        if layer.get('type') not in ['video','image','audio','text','shape','semantic','mask']:raise ValueError('Unsupported layer.')
        for key in ['start','duration','in']:
            if not isinstance(layer.get(key),int) or layer[key]<(1 if key=='duration' else 0):raise ValueError('Invalid clip timing.')
        if layer['type'] not in ['text','shape']:path_for(layer.get('assetId'))
        if not isinstance(layer.get('volume'),(int,float)) or not math.isfinite(layer['volume']) or not 0<=layer['volume']<=1:raise ValueError('Invalid volume.')
        for key in ['fadeIn','fadeOut']:
            if not isinstance(layer.get(key,0),int) or layer.get(key,0)<0:raise ValueError('Invalid audio fade.')
    duck=project.get('ducking')
    if duck and (not isinstance(duck.get('duckDb'),(int,float)) or not math.isfinite(duck['duckDb']) or not -60<=duck['duckDb']<=0 or not isinstance(duck.get('ramp'),int) or duck['ramp']<0):raise ValueError('Invalid music ducking.')
    total=max([1]+[l['start']+l['duration'] for l in layers if l['type']!='mask'])
    if total>math.ceil(120*fps):raise ValueError('Exports are limited to two minutes.')
    return total

def finish_export(identifier):return LEGACY_EXPORTS.finish(identifier,_render_legacy_export)

def _render_legacy_export(session):
    identifier=session['id'];project=session['project'];directory=session['path'];count=session['count']
    for index in range(count):
        if not (directory/f'frame-{index:06}.png').is_file():raise ValueError('Some video frames are missing. Please export again.')
    fps=project['fps'];video=directory/'composite.mp4'
    fps_spec=str(Fraction(str(fps)).limit_denominator(100000))
    ff(['-framerate',fps_spec,'-i',str(directory/'frame-%06d.png'),'-frames:v',str(count),'-c:v','libx264','-pix_fmt','yuv420p','-crf','18',str(video)])
    assets=[{'asset_id':'composite','shot_id':'film','kind':'video','uri':str(video)}];voices=[]
    for layer in project['layers']:
        if layer['type']!='audio' or not layer['visible'] or layer['volume']==0:continue
        asset=ASSETS[layer['assetId']]
        if not asset.get('hasAudio'):raise ValueError('An audio track has no source audio.')
        audio=directory/f'audio-{len(voices)}.wav'
        length=layer['duration']/fps;filters=[f'apad=whole_dur={length}']
        if layer.get('fadeIn'):filters.append(f"afade=t=in:st=0:d={min(length,layer['fadeIn']/fps)}")
        if layer.get('fadeOut'):filters.append(f"afade=t=out:st={max(0,length-layer['fadeOut']/fps)}:d={min(length,layer['fadeOut']/fps)}")
        if layer.get('role')=='Music' and project.get('ducking'):
            duck=project['ducking'];r=max(1,duck['ramp'])/fps;offset=layer['start']/fps;envelopes=[]
            for voice in project['layers']:
                if voice['type']=='audio' and voice.get('role')=='Voiceover' and voice['visible']:
                    a=voice['start']/fps;b=(voice['start']+voice['duration'])/fps
                    envelopes.append(f'clip(min((t+{offset}-{a-r})/{r}\\,({b+r}-t-{offset})/{r})\\,0\\,1)')
            if envelopes:
                envelope=envelopes[0]
                for other in envelopes[1:]:envelope=f'max({envelope}\\,{other})'
                filters.append(f'volume=1-{1-math.pow(10,duck["duckDb"]/20)}*{envelope}:eval=frame')
        ff([*(['-stream_loop','-1'] if layer.get('loop') else []),'-ss',str(layer['in']/fps),'-i',media_arg(path_for(layer['assetId'])),'-t',str(length),'-vn','-ac','2','-ar','48000','-af',','.join(filters),str(audio)])
        aid=f'audio{len(voices)}';assets.append({'asset_id':aid,'kind':'audio','uri':str(audio)})
        voices.append({'asset_id':aid,'start_s':layer['start']/fps,'gain_db':max(-60,min(6,20*math.log10(layer['volume'])))})
    storyboard={'brief_id':'editor','output':{'width':project['width'],'height':project['height'],'fps':fps_spec},'shots':[{'shot_id':'film','asset_id':'composite','duration_s':count/fps}],'audio':{'voiceover':voices,'on_missing':'silence'}}
    artifact=render_storyboard(storyboard=storyboard,assets={'assets':assets},assets_base_dir=directory,out_dir=directory/'delivery',timeout_s=300)
    if not artifact.qc['technical_pass']:raise ValueError('The exported video did not pass the file checks.')
    (directory/'project.json').write_text(json.dumps(project,indent=2),encoding='utf8')
    session['finished']={'url':f'/media/{identifier}/delivery/final.mp4','frames':count,'duration':count/fps,'projectUrl':f'/media/{identifier}/project.json','technicalPass':True}
    return session['finished']

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(30)
    def log_message(self,format,*args):pass
    def json(self,value,status=200):
        payload=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
    def read(self,limit=4*1024*1024):
        size=int(self.headers.get('Content-Length','0'))
        if size<1 or size>limit:raise ValueError('The selected file is too large.')
        payload=self.rfile.read(size)
        if len(payload)!=size:raise ValueError('Request body was truncated.')
        return payload
    def local_request(self):
        host=self.headers.get('Host');origin=self.headers.get('Origin')
        return host in [f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'] and (
            not origin or origin==f'http://{host}') and self.headers.get('Sec-Fetch-Site')!='cross-site'
    def do_GET(self):
        if not self.local_request():return self.json({'error':'This editor only accepts local requests.'},403)
        if urlparse(self.path).path=='/api/client.js':
            body=(REPO/'backend/client.js').read_bytes();self.send_response(200);self.send_header('Content-Type','text/javascript; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(body);return
        if backend_proxy(self):return
        path=unquote(urlparse(self.path).path)
        if path=='/api/capabilities':return self.json({'export':True,'renderingRevision':RENDERING_REV,'semantic':not bool(SEMANTIC_ERROR),'semanticRevision':SEMANTIC_REV,'generation':False,'regeneration':False})
        try:
            if path.startswith('/media/'):
                relative=Path(path[len('/media/'):]);file=(DATA/relative).resolve()
                if len(relative.parts)<2 or not re.fullmatch(r'[a-f0-9]{32}',relative.parts[0]) or not file.is_relative_to((DATA/relative.parts[0]).resolve()) or file.suffix.lower() not in ['.mp4','.webm','.png','.jpg','.jpeg','.webp','.wav','.mp3','.m4a','.ogg','.json']:raise ValueError()
            else:
                if path=='/':path='/index.html'
                if not (path=='/index.html' or path.startswith('/src/')):raise ValueError()
                file=(ROOT/path.lstrip('/')).resolve()
                if not file.is_relative_to(ROOT) or any(p.startswith('.') for p in Path(path).parts if p not in ['/']):raise ValueError()
            size=file.stat().st_size;start=0;end=size-1
            range_header=self.headers.get('Range','')
            if range_header:
                match=re.fullmatch(r'bytes=(\d+)-(\d*)',range_header)
                if not match:raise ValueError()
                start=int(match[1]);end=min(size-1,int(match[2]) if match[2] else size-1)
                if start>end:raise ValueError()
            self.send_response(206 if range_header else 200);self.send_header('Content-Type',mimetypes.guess_type(file.name)[0] or 'application/octet-stream');self.send_header('Content-Length',str(end-start+1));self.send_header('Accept-Ranges','bytes');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'")
            if range_header:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            with file.open('rb') as stream:
                stream.seek(start);remaining=end-start+1
                while remaining:
                    block=stream.read(min(65536,remaining))
                    if not block:break
                    self.wfile.write(block);remaining-=len(block)
        except (ValueError,OSError):self.send_error(404)
    def do_POST(self):
        if not self.local_request():return self.json({'error':'This editor only accepts local requests.'},403)
        if backend_proxy(self):return
        path=urlparse(self.path).path
        try:
            if path=='/api/media':
                name=unquote(self.headers.get('X-File-Name','media'));extension=Path(name).suffix.lower()
                if extension not in ['.mp4','.webm','.mov','.png','.jpg','.jpeg','.webp','.wav','.mp3','.m4a','.ogg','.npy']:raise ValueError('Choose a video, image or audio file.')
                identifier=uuid.uuid4().hex;directory=DATA/identifier;directory.mkdir();file=directory/('source'+extension)
                try:
                    stream_exact(self.rfile,file,int(self.headers.get('Content-Length','0')),limit=256*1024*1024)
                    return self.json(register(file,Path(name).name))
                except BaseException:
                    if identifier not in ASSETS:
                        import shutil
                        if directory.resolve().parent==DATA:shutil.rmtree(directory)
                    raise
            if path=='/api/masks':
                if self.headers.get('Content-Type')!='application/octet-stream':
                    return self.json(add_masks(json.loads(self.read())))
                encoded=self.headers.get('X-Mask-Manifest','')
                if not encoded or len(encoded)>8192:raise ValueError('Invalid bounded mask manifest.')
                doc=json.loads(unquote(encoded))
                if not isinstance(doc,dict):raise ValueError('Invalid mask manifest.')
                identifier=uuid.uuid4().hex
                mask_id=uuid.uuid4().hex
                directory=DATA/identifier
                directory.mkdir()
                file=directory/'source.npy'
                try:
                    stream_exact(self.rfile,file,int(self.headers.get('Content-Length','0')),limit=65*1024*1024)
                    register(file,'Object masks.npy')
                    result=add_masks({**doc,'maskAssetId':identifier},identifier=mask_id)
                except BaseException:
                    ASSETS.pop(identifier,None)
                    MASKS.pop(mask_id,None)
                    save_registry()
                    import shutil
                    for target in (directory,DATA/mask_id):
                        if target.exists() and target.resolve().parent==DATA:shutil.rmtree(target)
                    raise
                return self.json(result)
            if path=='/api/compose':return self.json(compose(json.loads(self.read())))
            if path=='/api/exports':
                project=json.loads(self.read());count=checked_project(project);identifier=LEGACY_EXPORTS.create(project,count,protected_ids=ASSETS);return self.json({'id':identifier,'frames':count})
            match=re.fullmatch(r'/api/exports/([a-f0-9]{32})/frames/(\d+)',path)
            if match:
                LEGACY_EXPORTS.frame(match[1],int(match[2]),self.read(16*1024*1024))
                return self.json({'ok':True})
            match=re.fullmatch(r'/api/exports/([a-f0-9]{32})/finish',path)
            if match:return self.json(finish_export(match[1]))
            self.json({'error':'Unavailable operation.'},404)
        except (ValueError,KeyError,TypeError,OverflowError) as error:self.json({'error':str(error) if isinstance(error,ValueError) else 'The operation could not be completed.'},400)
        except Exception:self.json({'error':'The media operation failed. Your project has not changed.'},500)
    def do_PUT(self):
        if not self.local_request():return self.json({'error':'This editor only accepts local requests.'},403)
        if not backend_proxy(self):self.json({'error':'Unavailable operation.'},404)
    def do_HEAD(self):
        if not self.local_request():return self.json({'error':'This editor only accepts local requests.'},403)
        if not backend_proxy(self):self.send_error(404)

class BoundedEditorServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,handler):
        self.slots=threading.BoundedSemaphore(16);super().__init__(address,handler)
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            try:request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            finally:self.shutdown_request(request)
            return
        try:super().process_request(request,address)
        except BaseException:self.slots.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.slots.release()

if __name__=='__main__':
    port=int(os.environ.get('PORT','4173'));server=BoundedEditorServer(('127.0.0.1',port),Handler)
    print(f'UNFLAT editor: http://127.0.0.1:{port}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
