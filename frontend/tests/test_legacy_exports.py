"""Offline lifecycle/transport regressions; render callback is explicitly mocked."""
import io
import threading
import pytest
from PIL import Image
from frontend.scripts.legacy_exports import LegacyExports,stream_exact


def png():
    output=io.BytesIO();Image.new('RGB',(32,32),'green').save(output,format='PNG');return output.getvalue()


def test_late_frame_cannot_replace_sealed_input_and_finish_is_idempotent(tmp_path):
    exports=LegacyExports(tmp_path);project={'width':32,'height':32};identifier=exports.create(project,1)
    payload=png();exports.frame(identifier,0,payload);entered=threading.Event();release=threading.Event();results=[]
    def render(session):
        entered.set();assert release.wait(2);assert (session['path']/'frame-000000.png').read_bytes()==payload
        return {'url':'MOCK_NO_RENDER','technicalPass':True}
    thread=threading.Thread(target=lambda:results.append(exports.finish(identifier,render)));thread.start();assert entered.wait(2)
    with pytest.raises(ValueError,match='sealed'):exports.frame(identifier,0,payload)
    with pytest.raises(ValueError,match='already rendering'):exports.finish(identifier,render)
    release.set();thread.join(2);assert not thread.is_alive()
    assert exports.finish(identifier,lambda s:pytest.fail('Duplicate render'))==results[0]
    restored=LegacyExports(tmp_path)
    assert restored.finish(identifier,lambda s:pytest.fail('Restart duplicated completed render'))==results[0]


def test_quota_partial_recovery_and_expired_cleanup_preserve_registered_sources(tmp_path):
    now=[0];exports=LegacyExports(tmp_path,quota=len(png())-1,ttl_s=10,clock=lambda:now[0]);identifier=exports.create({'width':32,'height':32},1)
    with pytest.raises(ValueError,match='quota'):exports.frame(identifier,0,png())
    assert exports.sessions[identifier]['bytes']==0
    restored=LegacyExports(tmp_path,clock=lambda:now[0],ttl_s=10)
    assert restored.sessions[identifier]['state']=='UPLOADING'
    now[0]=11
    assert restored.cleanup(protected_ids={identifier})==[]
    assert restored.cleanup()==[identifier] and not (tmp_path/identifier).exists()


def test_interrupted_render_is_not_replayed_on_restart(tmp_path):
    exports=LegacyExports(tmp_path);identifier=exports.create({'width':32,'height':32},1)
    exports.sessions[identifier]['state']='RENDERING';exports._save()
    restored=LegacyExports(tmp_path)
    assert restored.sessions[identifier]['state']=='INTERRUPTED'
    with pytest.raises(ValueError,match='cannot be resumed'):restored.finish(identifier,lambda s:pytest.fail('Replayed'))


def test_streams_exact_declared_bytes_in_bounded_chunks_and_removes_partial_file(tmp_path):
    class Bounded(io.BytesIO):
        def read(self,size=-1):assert 0<size<=65536;return super().read(size)
    target=tmp_path/'source.bin';payload=b'x'*150000
    stream_exact(Bounded(payload),target,len(payload),limit=200000);assert target.read_bytes()==payload
    partial=tmp_path/'partial.bin'
    with pytest.raises(ValueError,match='truncated'):stream_exact(Bounded(payload[:-1]),partial,len(payload),limit=200000)
    assert not partial.exists()
