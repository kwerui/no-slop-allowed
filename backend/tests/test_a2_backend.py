"""A2: BE-042 idempotent project creation/reconciliation, BE-043 scoped media tokens, BE-030 native export gate."""
import http.client
import json
from pathlib import Path
import threading
import time

import pytest

from backend import http as backend_http
from backend.http import Server
from backend.service import Service

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'outputs/semantic-demo/original.mp4'
TOKEN = 'a' * 32
BRIEF = {'text': 'Fixture product commercial', 'aspect': '16:9'}


@pytest.fixture
def api(tmp_path):
    service = Service(tmp_path / 'root', {'fixture': True})
    server = Server(('127.0.0.1', 0), service, token=TOKEN)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, body=None, headers=None, *, auth=True, raw=False):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=15)
        headers = dict(headers or {})
        if auth:
            headers['Authorization'] = 'Bearer ' + TOKEN
        if isinstance(body, dict):
            body, headers['Content-Type'] = json.dumps(body).encode(), 'application/json'
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data, status, got = response.read(), response.status, dict(response.getheaders())
        connection.close()
        return (status, data, got) if raw else (status, json.loads(data) if data else None)
    request.service = service
    yield request
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    service.close()


# ── BE-042 ──────────────────────────────────────────────────────────────────────────────────────

def test_same_key_and_brief_returns_the_same_project(api):
    status, first = api('POST', '/api/projects', {'brief': BRIEF}, {'Idempotency-Key': 'create-0001'})
    assert status == 201 and 'replayed' not in first
    status, again = api('POST', '/api/projects', {'brief': BRIEF}, {'Idempotency-Key': 'create-0001'})
    assert status == 200 and again['replayed'] and again['id'] == first['id']
    assert len(api('GET', '/api/projects')[1]['projects']) == 1


def test_lost_response_is_reconciled_without_resubmitting(api):
    status, missing = api('GET', '/api/project-creations/never-sent-1')
    assert status == 404 and missing['error']['code'] == 'creation_not_found'
    _, created = api('POST', '/api/projects', {'brief': BRIEF}, {'Idempotency-Key': 'lost-response-1'})
    status, found = api('GET', '/api/project-creations/lost-response-1')
    assert status == 200 and found['project_id'] == created['id']


def test_key_reuse_with_a_different_brief_conflicts_and_bad_keys_fail(api):
    api('POST', '/api/projects', {'brief': BRIEF}, {'Idempotency-Key': 'create-0002'})
    status, body = api('POST', '/api/projects', {'brief': {**BRIEF, 'text': 'Other'}}, {'Idempotency-Key': 'create-0002'})
    assert status == 409 and body['error']['code'] == 'idempotency_conflict'
    status, body = api('POST', '/api/projects', {'brief': BRIEF}, {'Idempotency-Key': 'short'})
    assert status == 400 and body['error']['code'] == 'invalid_idempotency_key'
    assert len(api('GET', '/api/projects')[1]['projects']) == 1


def test_concurrent_creations_with_one_key_create_one_project(api):
    results = []
    threads = [threading.Thread(target=lambda: results.append(
        api('POST', '/api/projects', {'brief': BRIEF}, {'Idempotency-Key': 'race-key-01'}))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({body['id'] for _, body in results}) == 1
    assert sorted(status for status, _ in results).count(201) == 1
    assert len(api('GET', '/api/projects')[1]['projects']) == 1


# ── BE-043 ──────────────────────────────────────────────────────────────────────────────────────

def _asset(api):
    _, project = api('POST', '/api/projects', {'brief': BRIEF})
    path = '/api/projects/' + project['id']
    status, asset = api('POST', path + '/assets?filename=reference.mp4', FIXTURE.read_bytes(), {'Content-Type': 'video/mp4'})
    assert status == 201, asset
    return path, asset


def test_scoped_media_token_streams_ranges_without_bearer(api):
    path, asset = _asset(api)
    assert api('GET', f"{path}/assets/{asset['id']}/media", auth=False, raw=True)[0] == 401
    status, grant = api('POST', f"{path}/assets/{asset['id']}/media-token", {'ttl_s': 60})
    assert status == 201 and grant['scope'] == 'asset_media_read' and grant['sha256'] == asset['sha256']
    status, data, headers = api('GET', grant['url'], headers={'Range': 'bytes=0-99'}, auth=False, raw=True)
    assert status == 206 and len(data) == 100 and headers['Content-Range'].startswith('bytes 0-99/')
    assert data == FIXTURE.read_bytes()[:100]


def test_media_token_is_scoped_to_one_asset_and_read_only(api):
    path, asset = _asset(api)
    _, other = api('POST', path + '/assets?filename=second.mp4', FIXTURE.read_bytes() + b'\0', {'Content-Type': 'video/mp4'})
    _, grant = api('POST', f"{path}/assets/{asset['id']}/media-token", {})
    token = grant['url'].split('media_token=')[1]
    assert api('GET', f"{path}/assets/{other['id']}/media?media_token={token}", auth=False, raw=True)[0] == 401
    assert api('GET', f"{path}/assets?media_token={token}", auth=False, raw=True)[0] == 401
    assert api('POST', f"{path}/assets/{asset['id']}/media-token?media_token={token}", {}, auth=False)[0] == 401
    tampered = token[:-1] + ('0' if token[-1] != '0' else '1')
    assert api('GET', f"{path}/assets/{asset['id']}/media?media_token={tampered}", auth=False, raw=True)[0] == 401


def test_media_token_expires_and_ttl_is_bounded(api, monkeypatch):
    path, asset = _asset(api)
    status, body = api('POST', f"{path}/assets/{asset['id']}/media-token", {'ttl_s': 10_000})
    assert status == 400 and body['error']['code'] == 'invalid_ttl'
    _, grant = api('POST', f"{path}/assets/{asset['id']}/media-token", {'ttl_s': 5})
    real = time.time
    monkeypatch.setattr(backend_http.time, 'time', lambda: real() + 6)
    assert api('GET', grant['url'], auth=False, raw=True)[0] == 401


# ── BE-030 ──────────────────────────────────────────────────────────────────────────────────────

def test_native_editor_export_is_explicitly_unavailable_until_verified(api):
    api.service.settings['compositor_callable'] = None   # explicit opt-out of the verified default
    caps = api.service.capabilities()['native_export']
    assert caps == {'state': 'unavailable', 'reason': 'compositor_unconfigured'}
    _, project = api('POST', '/api/projects', {'brief': BRIEF})
    path = '/api/projects/' + project['id']
    version = api('GET', path + '/manifest')[1]
    manifest = version['manifest']
    manifest['editor']['project'] = {'schema': 'unflat.editor/1'}
    api.service.store.save(project['id'], version['id'], manifest)
    status, body = api('POST', path + '/jobs', {'kind': 'export'})
    assert status == 409 and body['error']['code'] == 'native_export_unavailable'
    assert 'compositor_unconfigured' in body['error']['message']


def test_default_native_export_uses_the_verified_compositor_and_server_font(tmp_path):
    from creative import _font
    service = Service(tmp_path / 'root')
    expected = {'state': 'ready'} if _font() else {'state': 'unavailable', 'reason': 'server_font_unconfigured'}
    assert service.settings['compositor_callable'] == 'rendering.editor_adapter:compose'
    assert service.capabilities()['native_export'] == expected


def test_configured_but_unverified_compositor_stays_unavailable(tmp_path):
    service = Service(tmp_path / 'root', {'compositor_callable': 'backend.tests.fixture_adapters:generation'})
    assert service.capabilities()['native_export'] == {'state': 'unavailable', 'reason': 'compositor_not_verified'}
