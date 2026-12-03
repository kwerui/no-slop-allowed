"""Bounded lifecycle for the retained manual-file PNG export adapter.

Connected production uses Backend native jobs. This only seals the existing
manual compositor's inputs; it does not introduce another renderer or API.
"""
from copy import deepcopy
import io
import json
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from PIL import Image


class LegacyExports:
    def __init__(self,root,*,quota=2*1024**3,max_sessions=64,ttl_s=86400,clock=time.time):
        self.root=Path(root).resolve();self.quota=quota;self.maximum=max_sessions;self.ttl=ttl_s;self.clock=clock
        self.lock=threading.RLock();self.rendering=threading.BoundedSemaphore(1);self.sessions={}
        self.index=self.root/'exports.json'
        try:rows=json.loads(self.index.read_text(encoding='utf-8'))
        except (OSError,ValueError):rows=[]
        if not isinstance(rows,list) or len(rows)>max_sessions:raise ValueError('Invalid legacy export index.')
        for row in rows:
            if not isinstance(row,dict) or not re.fullmatch('[a-f0-9]{32}',str(row.get('id',''))):raise ValueError('Invalid legacy export identity.')
            directory=(self.root/row['id']).resolve()
            if directory.parent!=self.root:raise ValueError('Legacy export escapes workspace.')
            row['path']=directory
            if row['state'] in {'SEALED','RENDERING'}:row['state']='INTERRUPTED'
            self.sessions[row['id']]=row
        self._save()

    def _save(self):
        self.root.mkdir(parents=True,exist_ok=True)
        temporary=self.index.with_suffix('.tmp')
        temporary.write_text(json.dumps([{k:v for k,v in s.items() if k!='path'} for s in self.sessions.values()]),encoding='utf-8')
        temporary.replace(self.index)

    def cleanup(self,*,protected_ids=()):
        removed=[]
        with self.lock:
            for identifier,session in list(self.sessions.items()):
                if session['state']=='RENDERING' or self.clock()-session['updated']<self.ttl:continue
                directory=session['path'].resolve()
                # Windows deletion target is verified absolutely and cannot be
                # a registered source folder, even if the index was corrupted.
                if identifier in protected_ids or directory.parent!=self.root or directory.name!=identifier:continue
                if directory.exists():shutil.rmtree(directory)
                del self.sessions[identifier];removed.append(identifier)
            self._save()
        return removed

    def create(self,project,count,*,protected_ids=()):
        with self.lock:
            self.cleanup(protected_ids=protected_ids)
            if len(self.sessions)>=self.maximum:raise ValueError('Legacy export storage is full; wait for expired sessions to be cleaned.')
            if sum(s['state'] in {'UPLOADING','SEALED','RENDERING'} for s in self.sessions.values())>=4:raise ValueError('Too many active local exports.')
            identifier=uuid.uuid4().hex;directory=self.root/identifier;directory.mkdir()
            self.sessions[identifier]={'id':identifier,'path':directory,'project':deepcopy(project),'count':count,
                'state':'UPLOADING','bytes':0,'updated':self.clock()};self._save()
            return identifier

    def frame(self,identifier,index,payload):
        with self.lock:
            session=self.sessions[identifier]
            if session['state']!='UPLOADING':raise ValueError('Export inputs are sealed; late frames cannot overwrite them.')
            if type(index) is not int or not 0<=index<session['count'] or not 0<len(payload)<=16*1024**2:raise ValueError('Unexpected or oversized video frame.')
            with Image.open(io.BytesIO(payload)) as image:
                if image.format!='PNG' or image.size!=(session['project']['width'],session['project']['height']):raise ValueError('A frame has the wrong format or size.')
                image.verify()
            path=session['path']/f'frame-{index:06}.png';old=path.stat().st_size if path.exists() else 0
            if sum(s['bytes'] for s in self.sessions.values())+len(payload)-old>self.quota:raise ValueError('Local export frame quota exceeded.')
            temporary=path.with_suffix('.tmp');temporary.write_bytes(payload);temporary.replace(path)
            session['bytes']+=len(payload)-old;session['updated']=self.clock();self._save()

    def finish(self,identifier,render):
        with self.lock:
            session=self.sessions[identifier]
            if session['state']=='COMPLETED':return deepcopy(session['finished'])
            if session['state'] not in {'UPLOADING','SEALED'}:raise ValueError('Export is already rendering or cannot be resumed; the source project is retained.')
            if any(not (session['path']/f'frame-{i:06}.png').is_file() for i in range(session['count'])):raise ValueError('Some video frames are missing. Please export again.')
            session['state']='SEALED';self._save()
            if not self.rendering.acquire(blocking=False):raise ValueError('Another local export is rendering. Retry this same export ID.')
            session['state']='RENDERING';self._save()
        try:
            result=render(session)
            with self.lock:
                session['finished']=deepcopy(result);session['state']='COMPLETED';session['updated']=self.clock();self._save()
            return result
        except BaseException:
            with self.lock:session['state']='FAILED';session['updated']=self.clock();self._save()
            raise
        finally:self.rendering.release()


def stream_exact(stream,destination,size,*,limit,chunk_size=65536):
    if type(size) is not int or not 0<size<=limit:raise ValueError('The selected file is too large.')
    remaining=size
    try:
        with Path(destination).open('xb') as output:
            while remaining:
                block=stream.read(min(chunk_size,remaining))
                if not block:raise ValueError('Upload was truncated; no partial media was registered.')
                output.write(block);remaining-=len(block)
    except BaseException:
        Path(destination).unlink(missing_ok=True);raise
