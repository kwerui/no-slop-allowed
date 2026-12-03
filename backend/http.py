"""Small JSON/streaming HTTP service with project-scoped immutable media URLs."""

import hashlib
import hmac
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import uuid
import time
import threading
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import parse_qs, unquote, urlsplit

from .service import Service
from .sniff import verify_upload
from .editor_schema import asset_views, validate_editor_project
from .store import APIError, encode


LOOPBACK_HOSTS = ('127.0.0.1', 'localhost', '::1')


def host_name(header):
    """Host header -> bare host name: 'h', 'h:port', '[v6]', '[v6]:port' (BE-017). Malformed -> ''."""
    header = (header or '').strip().lower()
    if header.startswith('['):
        end = header.find(']')
        rest = header[end + 1:] if end > 0 else 'x'
        if end < 0 or (rest and not (rest.startswith(':') and rest[1:].isdigit())):
            return ''
        return header[1:end]
    name, _, port = header.partition(':')
    if port and not port.isdigit():
        return ''
    return name


def reject_constant(value):
    raise ValueError('Non-finite JSON number')


MIN_TOKEN_CHARS = 24
MEDIA_TOKEN_TTL_S = 300.0         # BE-043: default life of a scoped media token
MEDIA_TOKEN_MAX_TTL_S = 900.0
MAX_HANDLERS = 32                 # concurrent request threads (BE-013)
UPLOAD_DEADLINE_S = 300.0         # whole-body deadline for one upload, on top of the per-read socket timeout


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, service, *, token=None, max_handlers=MAX_HANDLERS):
        # Paid operations are never served unauthenticated (BE-014); unpaid local mode may stay token-free.
        if service.settings['allow_paid'] and (not isinstance(token, str) or len(token) < MIN_TOKEN_CHARS):
            raise APIError('auth_required', f'Paid mode requires UNFLAT_BACKEND_TOKEN of at least {MIN_TOKEN_CHARS} '
                           'characters', 409)
        self.service, self.token = service, token
        # BE-043: per-process secret; media tokens never outlive the process and are never persisted.
        self.media_secret = secrets.token_bytes(32)
        self.slots = threading.BoundedSemaphore(max_handlers)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        """Bounded worker threads: when every slot is busy the connection gets an immediate 503."""
        if not self.slots.acquire(blocking=False):
            try:
                body = b'{"error":{"code":"server_busy","message":"Too many concurrent requests"}}'
                request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n'
                                b'Connection: close\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def diagnose(self, method, path, error):
        """Record an unexpected failure under a request id with the shared Core scrub (BE-018)."""
        from core.trace import scrub
        request_id = 'req_' + uuid.uuid4().hex[:16]
        entry = {'request_id': request_id, 'at': time.time(), 'method': method, 'path': path.split('?', 1)[0],
                 'error_type': type(error).__name__, 'detail': scrub(str(error))[:2000]}
        try:
            with (self.service.root / 'diagnostics.jsonl').open('a', encoding='utf-8') as log:
                log.write(json.dumps(entry) + '\n')
        except OSError:
            pass
        return request_id


class Handler(BaseHTTPRequestHandler):
    server_version = 'UNFLAT-Backend/0.1'
    protocol_version = 'HTTP/1.1'

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, *args):
        pass  # no request bodies, credentials, query strings or signed URLs in logs

    def _headers(self, status, length, content_type, extra=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(length))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        origin = self.headers.get('Origin')
        if origin in self.server.service.settings['allowed_origins']:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type, Idempotency-Key')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, OPTIONS')
            self.send_header('Access-Control-Expose-Headers', 'ETag, Content-Range')
        for key, value in (extra or {}).items():
            self.send_header(key, str(value))
        self.end_headers()

    def _json(self, status, value):
        body = encode(value).encode('utf-8')
        self._headers(status, len(body), 'application/json; charset=utf-8')
        self.wfile.write(body)

    def _authorize(self):
        origin = self.headers.get('Origin')
        if origin and origin not in self.server.service.settings['allowed_origins']:
            raise APIError('origin_denied', 'Origin is not allowed', 403)
        if host_name(self.headers.get('Host', '')) not in LOOPBACK_HOSTS:
            raise APIError('host_denied', 'Use the configured loopback host', 403)
        if self.command != 'OPTIONS' and self.server.token:
            supplied = self.headers.get('Authorization', '')
            if not hmac.compare_digest(supplied, 'Bearer ' + self.server.token) and not self._media_token_ok():
                raise APIError('unauthorized', 'A valid bearer token is required', 401)

    def _media_signature(self, project_id, asset_id, sha256, expires):
        message = f'{project_id}|{asset_id}|{sha256}|{expires}'.encode()
        return hmac.new(self.server.media_secret, message, hashlib.sha256).hexdigest()

    def _media_token_ok(self):
        """BE-043: a GET/HEAD of exactly one asset's media route with an unexpired token bound to its bytes."""
        if self.command not in ('GET', 'HEAD'):
            return False
        parsed = urlsplit(self.path)
        parts = [unquote(part) for part in parsed.path.strip('/').split('/')]
        tokens = parse_qs(parsed.query).get('media_token', [])
        if len(parts) != 6 or parts[:2] != ['api', 'projects'] or parts[3] != 'assets' or parts[5] != 'media'                 or len(tokens) != 1:
            return False
        expires, _, signature = tokens[0].partition('.')
        if not expires.isdigit() or not time.time() <= int(expires) <= time.time() + MEDIA_TOKEN_MAX_TTL_S:
            return False
        try:
            asset = self.server.service.store.asset(parts[2], parts[4])
        except APIError:
            return False
        return hmac.compare_digest(signature, self._media_signature(parts[2], parts[4], asset['sha256'], expires))

    def _issue_media_token(self, project_id, asset_id, body):
        asset = self.server.service.store.asset(project_id, asset_id)
        ttl = body.get('ttl_s', MEDIA_TOKEN_TTL_S)
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not 1 <= ttl <= MEDIA_TOKEN_MAX_TTL_S:
            raise APIError('invalid_ttl', f'ttl_s must be within 1..{int(MEDIA_TOKEN_MAX_TTL_S)} seconds')
        expires = str(int(time.time() + ttl))
        token = expires + '.' + self._media_signature(project_id, asset_id, asset['sha256'], expires)
        return {'url': f'/api/projects/{project_id}/assets/{asset_id}/media?media_token={token}',
                'expires_at': int(expires), 'sha256': asset['sha256'], 'scope': 'asset_media_read'}

    def _body_length(self, limit):
        if self.headers.get('Transfer-Encoding'):
            raise APIError('unsupported_transfer', 'Use Content-Length for uploads', 400)
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise APIError('invalid_length', 'Invalid Content-Length') from None
        self._request_remaining = max(0, length)
        if not 0 <= length <= limit:
            raise APIError('body_too_large', 'Request exceeds configured size limit', 413)
        return length

    def _body(self):
        length = self._body_length(2 * 1024 * 1024)
        raw = self.rfile.read(length)
        self._request_remaining = max(0, length - len(raw))
        if len(raw) != length:
            raise APIError('incomplete_body', 'Incomplete request body')
        try:
            value = json.loads(raw, parse_constant=reject_constant) if raw else {}
        except (ValueError, UnicodeError):
            raise APIError('invalid_json', 'Body must be valid JSON') from None
        if not isinstance(value, dict):
            raise APIError('invalid_json', 'Body must be a JSON object')
        return value

    def _upload(self, project_id, query):
        service = self.server.service
        service.store.project(project_id)
        length = self._body_length(service.settings['max_upload_bytes'])
        if length == 0:
            raise APIError('empty_asset', 'Empty assets are not accepted')
        mime = self.headers.get('Content-Type', 'application/octet-stream').split(';')[0]
        if not (mime.startswith(('image/', 'video/', 'audio/')) or mime in ('application/pdf', 'application/json', 'application/octet-stream')) or mime == 'image/svg+xml':
            raise APIError('unsupported_media', 'Upload passive reference/media/JSON files only', 415)
        name = query.get('filename', ['reference.bin'])[0]
        directory = service.root / 'uploads'
        directory.mkdir(exist_ok=True)
        # reserve before receiving: concurrent uploads cannot jointly exceed the quota (BE-011)
        reservation = service.store.reserve_bytes(project_id, length, service.settings['project_quota_bytes'])
        try:
            return self._receive(service, project_id, directory, length, name, mime, reservation)
        finally:
            service.store.release(reservation)

    def _receive(self, service, project_id, directory, length, name, mime, reservation):
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as upload:
            path = Path(upload.name)
            try:
                remaining = length
                deadline = time.monotonic() + UPLOAD_DEADLINE_S
                while remaining:
                    if time.monotonic() > deadline:            # a slow client cannot hold a slot forever
                        raise APIError('request_timeout', 'Upload exceeded the whole-request deadline', 408)
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise APIError('incomplete_body', 'Incomplete asset upload')
                    upload.write(chunk)
                    remaining -= len(chunk)
                    self._request_remaining = remaining
                upload.flush()
                upload.close()
                verified = verify_upload(path, mime)            # signature/decode, not the client's word (BE-012)
                return service.store.register_file(project_id, path, name=name, mime=mime,
                                                   metadata={'role': 'reference', **verified}, reservation=reservation)
            finally:
                upload.close()
                path.unlink(missing_ok=True)

    def _media(self, project_id, asset_id):
        store = self.server.service.store
        asset = store.asset(project_id, asset_id)
        path = store.asset_path(project_id, asset_id)
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        requested = self.headers.get('Range')
        if requested:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
            if not match or not any(match.groups()):
                raise APIError('invalid_range', 'One byte range is supported', 416)
            if match[1]:
                start = int(match[1])
                end = min(int(match[2]), size - 1) if match[2] else size - 1
            else:
                start = max(0, size - int(match[2]))
            if start > end or start >= size:
                self._headers(416, 0, 'application/octet-stream', {'Content-Range': f'bytes */{size}'})
                return
            status = 206
        extra = {'Accept-Ranges': 'bytes', 'ETag': '"' + asset['sha256'] + '"',
                 'Content-Security-Policy': "default-src 'none'; sandbox"}
        if status == 206:
            extra['Content-Range'] = f'bytes {start}-{end}/{size}'
        mime = asset['mime']
        if mime in ('text/html', 'image/svg+xml', 'application/javascript'):
            mime = 'application/octet-stream'
        self._headers(status, end - start + 1, mime, extra)
        with path.open('rb') as stream:
            stream.seek(start)
            remaining = end - start + 1
            while remaining:
                data = stream.read(min(1024 * 1024, remaining))
                if not data:
                    break
                self.wfile.write(data)
                remaining -= len(data)

    def _route(self):
        self._authorize()
        parsed = urlsplit(self.path)
        parts = [unquote(part) for part in parsed.path.strip('/').split('/')]
        if any(not re.fullmatch(r'[A-Za-z0-9_.-]+', part) or part in ('.', '..') for part in parts):
            raise APIError('invalid_path', 'Invalid path', 404)
        query = parse_qs(parsed.query)
        service, store = self.server.service, self.server.service.store
        method = self.command
        if method == 'OPTIONS':
            self._headers(204, 0, 'application/json')
            return
        if parts == ['api', 'client.js'] and method == 'GET':
            body = Path(__file__).with_name('client.js').read_bytes()
            self._headers(200, len(body), 'text/javascript; charset=utf-8')
            self.wfile.write(body)
            return
        if parts == ['api', 'health'] and method == 'GET':
            readiness = service.capabilities()
            return self._json(200, {'status': 'ok', 'schema': 'unflat.backend/0.2',
                'fixture': service.settings['fixture'], 'paid_enabled': service.settings['allow_paid'],
                # booleans are true only when READY (BE-015); details carry ready/blocked/unavailable/unconfigured
                'capabilities': {**{name: item['state'] == 'ready' for name, item in readiness.items()},
                                 'generation_configured': bool(service.settings['generation_callable']),
                                 'details': readiness}})
        if parts == ['api', 'projects']:
            if method == 'POST':                        # BE-042: Idempotency-Key makes creation replayable
                created = store.create_project(self._body().get('brief'), key=self.headers.get('Idempotency-Key'))
                return self._json(200 if created.get('replayed') else 201, created)
            if method == 'GET':
                try:
                    limit = int(query.get('limit', ['100'])[0])
                    offset = int(query.get('offset', ['0'])[0])
                except ValueError:
                    raise APIError('invalid_query', 'limit and offset must be integers') from None
                return self._json(200, {'projects': store.projects(limit=limit, offset=offset),
                                        'limit': max(1, min(limit, 500)), 'offset': max(0, offset)})
        if len(parts) == 3 and parts[:2] == ['api', 'project-creations'] and method == 'GET':
            return self._json(200, store.creation(parts[2]))           # BE-042 lost-response reconciliation
        if len(parts) >= 3 and parts[:2] == ['api', 'projects']:
            project_id = parts[2]
            store.project(project_id)
            tail = parts[3:]
            if not tail and method == 'GET':
                return self._json(200, store.project(project_id))
            if tail == ['manifest']:
                if method == 'GET':
                    return self._json(200, store.version(project_id, query.get('version', [None])[0]))
                if method == 'PUT':
                    body = self._body()
                    return self._json(201, service.save(project_id, body.get('base_version'), body.get('manifest')))
            if tail == ['versions'] and method == 'GET':
                return self._json(200, {'versions': store.versions(project_id)})
            if tail == ['editor']:
                version = store.version(project_id)
                if method == 'GET':
                    return self._json(200, {'version_id': version['id'], 'project': version['manifest']['editor'].get('project')})
                if method == 'PUT':
                    body = self._body()
                    native = body.get('project')
                    layers = native.get('layers') if isinstance(native, dict) else None
                    referenced = {l.get('assetId') for l in layers if isinstance(l, dict)} if isinstance(layers, list) else set()
                    validate_editor_project(native, asset_views(store, project_id, referenced))   # BE-016/FE-051
                    base = store.version(project_id, body.get('base_version'))
                    base['manifest']['editor']['project'] = native
                    return self._json(201, service.save(project_id, body.get('base_version'), base['manifest']))
            if len(tail) == 3 and tail[0] == 'versions' and tail[2] == 'restore' and method == 'POST':
                body = self._body()
                version = store.version(project_id, tail[1])
                return self._json(201, store.save(project_id, body.get('base_version'), version['manifest'], 'restore'))
            if tail == ['assets']:
                if method == 'GET':
                    return self._json(200, {'assets': store.assets(project_id)})
                if method == 'POST':
                    return self._json(201, self._upload(project_id, query))
            if len(tail) == 3 and tail[0] == 'assets' and tail[2] == 'media-token' and method == 'POST':
                return self._json(201, self._issue_media_token(project_id, tail[1], self._body()))
            if len(tail) == 3 and tail[0] == 'assets' and tail[2] == 'media' and method == 'GET':
                return self._media(project_id, tail[1])
            if tail == ['layers'] and method == 'GET':
                manifest = store.version(project_id, query.get('version', [None])[0])['manifest']
                return self._json(200, {'semantic': manifest.get('semantic'), 'layers': manifest['layers'],
                                        'assets': manifest['assets']})
            if tail == ['jobs']:
                if method == 'GET':
                    return self._json(200, {'jobs': store.jobs(project_id)})
                if method == 'POST':
                    return self._json(202, service.submit(project_id, self._body(), key=self.headers.get('Idempotency-Key')))
        if len(parts) >= 3 and parts[:2] == ['api', 'jobs']:
            job_id, tail = parts[2], parts[3:]
            if not tail and method == 'GET':
                job = store.job(job_id)
                job['progress'] = {'percent': None, 'events_url': f'/api/jobs/{job_id}/events'}
                return self._json(200, job)
            if tail == ['events'] and method == 'GET':
                try:
                    after = int(query.get('after', ['0'])[0])
                except ValueError:
                    raise APIError('invalid_cursor', 'after must be an integer') from None
                events = store.events(job_id, after)
                return self._json(200, {'events': events, 'next_cursor': events[-1]['seq'] if events else after})
            if tail == ['cancel'] and method == 'POST':
                return self._json(200, service.cancel(job_id))
            if tail == ['retry'] and method == 'POST':
                return self._json(202, service.retry(job_id))
        raise APIError('not_found', 'Endpoint does not exist', 404)

    def _handle(self):
        self._request_remaining = None
        try:
            self._route()
        except APIError as error:
            self.close_connection = True
            # Closing with unread small request bodies can reset the TCP connection on
            # Windows and discard the JSON error. Drain only a bounded, short body.
            try:
                remaining = self._request_remaining
                if remaining is None:
                    remaining = int(self.headers.get('Content-Length', '0'))
                if 0 < remaining <= 65536:
                    self.connection.settimeout(.2)
                    self.rfile.read(remaining)
            except (ValueError, OSError, TimeoutError):
                pass
            self._json(error.status, {'error': {'code': error.code, 'message': error.message}})
        except (ConnectionError, TimeoutError, BrokenPipeError):
            self.close_connection = True
        except Exception as error:
            self.close_connection = True
            request_id = self.server.diagnose(self.command, self.path, error)
            self._json(500, {'error': {'code': 'internal_error', 'message': 'Request could not be completed',
                                       'request_id': request_id}})

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_OPTIONS = _handle
