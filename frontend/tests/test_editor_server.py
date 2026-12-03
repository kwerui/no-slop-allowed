"""Offline regression coverage for the legacy local adapter until Backend W6 replaces its execution contour."""
import importlib.util
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import subprocess
from types import SimpleNamespace
import uuid
from urllib.parse import quote

import numpy as np
import pytest

REPO=Path(__file__).resolve().parents[2]


@pytest.fixture
def server(tmp_path,monkeypatch):
    script=tmp_path/'frontend/scripts/editor_server.py';script.parent.mkdir(parents=True)
    shutil.copyfile(REPO/'frontend/scripts/editor_server.py',script)
    monkeypatch.setenv('UNFLAT_REPO',str(REPO));monkeypatch.setenv('UNFLAT_EDITOR_DATA',str(tmp_path/'data'))
    monkeypatch.setattr(sys,'path',list(sys.path))
    spec=importlib.util.spec_from_file_location('editor_regression_'+uuid.uuid4().hex,script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    yield module
    for key in list(sys.modules):
        if key=='_unflat_semantic' or key.startswith('_unflat_semantic.'):
            del sys.modules[key]


def test_fe_045_uses_current_checkout_semantic_implementation(server):
    assert server.SEMANTIC_ERROR is None
    assert Path(server.models.__file__).resolve()==REPO/'semantic/models.py'
    import rendering.api
    assert Path(rendering.api.__file__).resolve()==REPO/'rendering/api.py'


def test_fe_047_048_registration_uses_bounded_probe_and_measured_video_frames(server,tmp_path,monkeypatch):
    directory=tmp_path/('a'*32);directory.mkdir();path=directory/'fixture.mp4';path.write_bytes(b'MOCK_MEDIA_PROBE_ONLY')
    def unbounded(*args,**kwargs):raise AssertionError('Unbounded legacy subprocess used')
    monkeypatch.setattr(subprocess,'check_output',unbounded)
    monkeypatch.setattr(server,'ff',lambda *a,**kw:None)
    monkeypatch.setattr(server,'ffprobe_json',lambda *a,**kw:{'format':{'duration':'10','format_name':'mov,mp4'},'streams':[
        {'codec_type':'video','codec_name':'h264','width':64,'height':48,'avg_frame_rate':'30/1',
         'duration':'.4','nb_frames':'999','nb_read_frames':'12'}]},raising=False)
    item=server.register(path,'fixture.mp4')
    assert item['frameCount']==12 and item['duration']==.4


def test_fe_049_rejects_oversized_npy_header_before_loading(server,tmp_path,monkeypatch):
    source=tmp_path/'source.mp4';source.write_bytes(b'LOCAL_SOURCE_FIXTURE')
    masks=tmp_path/'oversized.npy'
    with masks.open('wb') as stream:
        np.lib.format.write_array_header_1_0(stream,{'descr':'|u1','fortran_order':False,'shape':(2**30,2**30,2)})
    sha=hashlib.sha256(source.read_bytes()).hexdigest()
    server.ASSETS.update(source={'id':'source','kind':'video','path':str(source),'sha256':sha,
        'width':2,'height':2,'frameCount':2,'fps':1},mask={'id':'mask','kind':'mask','path':str(masks)})
    def prohibit_load(*a,**kw):raise AssertionError('NPY loaded before shape/size verification')
    monkeypatch.setattr(server.np,'load',prohibit_load)
    with pytest.raises(ValueError,match='header|dimensions|size'):
        server.add_masks({'sourceId':'source','maskAssetId':'mask','source_sha256':sha,'fps':1,'frames':2,'tracking_id':'fixture'})


def test_fe_036_rejected_combined_mask_upload_leaves_no_registration(server):
    handler=object.__new__(server.Handler)
    handler.path='/api/masks';handler.command='POST';handler.server=SimpleNamespace(server_port=4173)
    payload=b'INVALID_NPY_FIXTURE'
    handler.headers={'Host':'127.0.0.1:4173','Content-Type':'application/octet-stream',
        'Content-Length':str(len(payload)),'X-Mask-Manifest':quote(json.dumps({'sourceId':'missing'}))}
    handler.rfile=io.BytesIO(payload)
    results=[];handler.json=lambda value,status=200:results.append(status)
    handler.do_POST()
    assert results==[400]
    assert server.ASSETS=={} and server.MASKS=={}
    assert not any(path.is_dir() for path in server.DATA.iterdir())
    assert json.loads((server.DATA/'registry.json').read_text())=={}


@pytest.mark.parametrize('headers',[{'Host':'attacker.example'},
    {'Host':'127.0.0.1:4173','Origin':'https://attacker.example'},
    {'Host':'127.0.0.1:4173','Sec-Fetch-Site':'cross-site'}])
def test_fe_057_get_uses_the_same_local_origin_policy_as_post(server,headers):
    handler=object.__new__(server.Handler);handler.headers=headers
    handler.server=SimpleNamespace(server_port=4173);handler.path='/api/capabilities';results=[]
    handler.json=lambda value,status=200:results.append(status)
    handler.do_GET()
    assert results==[403]


def test_w4_real_local_mask_serialization_binds_exact_source_and_rejects_tampering(server,tmp_path):
    fixtures=REPO/'frontend/tests/fixtures'
    def register(name,identifier):
        folder=tmp_path/(identifier*32);folder.mkdir();path=folder/name
        shutil.copyfile(fixtures/name,path)
        return server.register(path,name),path
    source,path=register('original.mp4','a');mask,_=register('product_masks.npy','b')
    background,_=register('background.mp4','c')
    result=server.add_masks({'sourceId':source['id'],'maskAssetId':mask['id'],
        'source_sha256':source['sha256'],'fps':source['fps'],'frames':source['frameCount'],
        'tracking_id':'LOCAL_AUTHORED_MASK_FIXTURE','name':'Authored fixture object'})
    stored=server.MASKS[result['id']]
    assert Path(stored['bound_manifest']).is_file()
    assert result['binding']['source_sha256']==source['sha256'] and len(result['mask_sha256'])==64
    assert result['tracking_verification'].startswith('NOT_VERIFIED')
    stored['layer'].masks.binding.check(source_sha256=source['sha256'],width=source['width'],
        height=source['height'],fps=source['fps'],frame_count=source['frameCount'])
    path.write_bytes(b'TAMPERED_LOCAL_COPY_ONLY')
    with pytest.raises(ValueError,match='Source bytes changed'):
        server.compose({'sourceId':source['id'],'backgroundId':background['id'],'maskId':result['id']})
