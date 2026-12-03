"""Fixed-destination local transport tests; no external requests or providers."""
import io
from types import SimpleNamespace
import pytest
from frontend.scripts.backend_proxy import proxy


def handler(path='/api/health',method='GET',payload=b''):
    out=[]
    return SimpleNamespace(path=path,command=method,headers={'Content-Length':str(len(payload))},
        rfile=io.BytesIO(payload),wfile=io.BytesIO(),json=lambda value,status=200:out.append((status,value)),
        send_response=lambda value:out.append(('status',value)),send_header=lambda k,v:out.append((k,v)),
        end_headers=lambda:None,out=out)


@pytest.mark.parametrize('origin',['https://other.invalid','http://127.0.0.1:8080/path','http://user:secret@localhost:8080','http://['])
def test_proxy_rejects_unapproved_destinations_without_connecting(monkeypatch,origin):
    monkeypatch.setenv('UNFLAT_BACKEND_URL',origin)
    monkeypatch.setattr('http.client.HTTPConnection',lambda *a,**k:pytest.fail('Must not connect'))
    h=handler();assert proxy(h) and h.out[0][0]==503


def test_proxy_streams_bounded_chunks_and_never_reflects_private_auth(monkeypatch):
    data=b'x'*200000;reads=[];sent=[]
    class Response:
        status=206
        def __init__(self):self.stream=io.BytesIO(data)
        def getheader(self,key):return {'Content-Length':str(len(data)),'Content-Type':'video/mp4','Content-Range':'bytes 0-199999/200000'}.get(key)
        def read(self,n):reads.append(n);return self.stream.read(n)
    class Connection:
        def __init__(self,*a,**kw):pass
        def putrequest(self,*a):sent.append(a)
        def putheader(self,*a):sent.append(a)
        def endheaders(self):pass
        def getresponse(self):return Response()
        def close(self):pass
    monkeypatch.setenv('UNFLAT_BACKEND_URL','http://127.0.0.1:8080');monkeypatch.setenv('UNFLAT_BACKEND_TOKEN','PRIVATE_TEST_ONLY')
    monkeypatch.setattr('http.client.HTTPConnection',Connection)
    h=handler('/api/projects/p/assets/a/media?media_token=MOCK');assert proxy(h)
    assert h.wfile.getvalue()==data and max(reads)<=65536
    assert ('Authorization','Bearer PRIVATE_TEST_ONLY') in sent
    assert 'PRIVATE_TEST_ONLY' not in str(h.out)


def test_proxy_does_not_duplicate_local_editor_routes(monkeypatch):
    assert proxy(handler('/api/media')) is False
    assert proxy(handler('/api/client.js')) is False  # served from exact assembled checkout
