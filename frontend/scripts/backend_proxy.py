"""Same-origin bounded loopback transport to the existing Backend, not a second API."""
import http.client
import os
import time
from urllib.parse import urlsplit


def proxy(handler):
    path=urlsplit(handler.path).path
    if path not in {'/api/health','/api/projects'} and not any(path.startswith(p) for p in
        ('/api/projects/','/api/jobs/','/api/project-creations/')):return False
    try:target=urlsplit(os.environ.get('UNFLAT_BACKEND_URL','http://127.0.0.1:8080'));target.port
    except ValueError:
        handler.json({'error':{'code':'backend_configuration','message':'Invalid fixed Backend origin.'}},503);return True
    if target.scheme!='http' or target.hostname not in {'127.0.0.1','localhost','::1'} or target.username or target.password or target.path not in {'','/'} or target.query or target.fragment:
        handler.json({'error':{'code':'backend_configuration','message':'Backend proxy requires a fixed loopback HTTP origin.'}},503);return True
    length=handler.headers.get('Content-Length','0')
    if not length.isdigit() or int(length)>50*1024*1024:
        handler.json({'error':{'code':'upload_limit','message':'Request exceeds the bounded transport allowance.'}},413);return True
    connection=None;started=time.monotonic();sent=False
    try:
        connection=http.client.HTTPConnection(target.hostname,target.port or 80,timeout=10)
        headers={k:handler.headers[k] for k in ('Content-Type','Content-Length','Range','Idempotency-Key') if k in handler.headers}
        token=os.environ.get('UNFLAT_BACKEND_TOKEN')
        if token:headers['Authorization']='Bearer '+token
        elif handler.headers.get('Authorization'):headers['Authorization']=handler.headers['Authorization']
        # The browser origin is validated by the static adapter before entering
        # here. Backend receives an authenticated server-to-server request.
        connection.putrequest(handler.command,handler.path)
        for key,value in headers.items():connection.putheader(key,value)
        connection.endheaders()
        remaining=int(length)
        while remaining:
            if time.monotonic()-started>30:raise TimeoutError()
            block=handler.rfile.read(min(65536,remaining))
            if not block:raise OSError('Truncated request')
            connection.send(block);remaining-=len(block)
        response=connection.getresponse();handler.send_response(response.status)
        for key in ('Content-Type','Content-Length','Content-Range','Accept-Ranges','Content-Disposition'):
            if response.getheader(key) is not None:handler.send_header(key,response.getheader(key))
        handler.send_header('Cache-Control','no-store');handler.send_header('X-Content-Type-Options','nosniff');handler.end_headers();sent=True
        if handler.command!='HEAD':
            while True:
                if time.monotonic()-started>30:raise TimeoutError()
                block=response.read(65536)
                if not block:break
                handler.wfile.write(block)
    except (OSError,ValueError,http.client.HTTPException):
        if not sent:handler.json({'error':{'code':'backend_unavailable','message':'The configured Backend is unavailable.'}},503)
        else:handler.close_connection=True
    finally:
        if connection:connection.close()
    return True
