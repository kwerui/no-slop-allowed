"""BE-030 registration: B's verified native compositor (rendering.editor_adapter:compose) is reachable through the
public Backend API only with a configured server font, and an actual export of a saved unflat.editor/1 graph
completes with file-bound technical QC, pending Core acceptance, leaving the base version untouched. Local only."""
import http.client
import json
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from backend.http import Server
from backend.service import TERMINAL, VERIFIED_NATIVE_COMPOSITORS, Service
from backend.store import APIError
from creative import _font

NATIVE = 'rendering.editor_adapter:compose'
TOKEN = 'n' * 32


def test_registered_compositor_requires_a_real_server_font(tmp_path):
    assert NATIVE in VERIFIED_NATIVE_COMPOSITORS
    service = Service(tmp_path / 'a', {'compositor_callable': NATIVE})
    try:
        assert service.capabilities()['native_export'] == {'state': 'unavailable', 'reason': 'server_font_unconfigured'}
    finally:
        service.close()
    bad = tmp_path / 'font.txt'
    bad.write_text('not a font')
    for font in (str(bad), str(tmp_path / 'missing.ttf')):
        with pytest.raises(APIError, match='font_file'):
            Service(tmp_path / 'b', {'compositor_callable': NATIVE, 'font_file': font})


@pytest.fixture
def api(tmp_path):
    font = _font()
    if font is None:
        pytest.skip('no server font on this host')
    service = Service(tmp_path / 'root', {'compositor_callable': NATIVE, 'font_file': font, 'fixture': True})
    service.start()
    server = Server(('127.0.0.1', 0), service, token=TOKEN)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30)
        headers = {'Authorization': 'Bearer ' + TOKEN, **(headers or {})}
        if isinstance(body, dict):
            body, headers['Content-Type'] = json.dumps(body).encode(), 'application/json'
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data, status = response.read(), response.status
        connection.close()
        return status, json.loads(data) if data else None
    request.service = service
    yield request
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    service.close()


def wait(api, job_id, timeout=120):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        _, job = api('GET', '/api/jobs/' + job_id)
        if job['state'] in TERMINAL:
            return job
        time.sleep(.1)
    raise AssertionError('export did not finish')


def test_public_native_export_of_a_saved_editor_graph(api, tmp_path):
    assert api.service.capabilities()['native_export'] == {'state': 'ready'}
    status, project = api('POST', '/api/projects', {'brief': {'text': 'Native export fixture', 'aspect': '16:9'}})
    assert status == 201
    path = '/api/projects/' + project['id']
    png = tmp_path / 'red.png'
    Image.new('RGB', (32, 32), 'red').save(png)
    status, asset = api('POST', path + '/assets?filename=red.png', png.read_bytes(), {'Content-Type': 'image/png'})
    assert status == 201
    graph = {'schema': 'unflat.editor/1', 'id': 'fixture', 'width': 160, 'height': 90, 'fps': 12,
             'background': '#10251E', 'layers': [
                 {'id': 'image', 'type': 'image', 'assetId': asset['id'], 'start': 0, 'in': 0, 'duration': 24,
                  'visible': True, 'locked': False, 'volume': 1,
                  'transform': {'x': 40, 'y': 45, 'width': 32, 'height': 32, 'rotation': 0}},
                 {'id': 'copy', 'type': 'text', 'text': '$4,000', 'fontSize': 12, 'textBaseHeight': 20,
                  'color': '#FFFFFF', 'start': 0, 'in': 0, 'duration': 24, 'visible': True, 'locked': False,
                  'volume': 1, 'transform': {'x': 110, 'y': 45, 'width': 60, 'height': 20, 'rotation': 0}}]}
    base = api('GET', path + '/editor')[1]['version_id']
    status, saved = api('PUT', path + '/editor', {'base_version': base, 'project': graph})
    assert status == 201, saved
    before = api('GET', path + '/manifest?version=' + saved['id'])[1]
    status, job = api('POST', path + '/jobs', {'kind': 'export', 'timeout_s': 90})
    assert status in (200, 201, 202), job
    done = wait(api, job['id'])
    assert done['state'] == 'completed', done
    assert done['result']['technical_qc']['technical_pass'] is True
    assert done['result']['acceptance'] == 'pending_core'
    assert api('GET', path + '/manifest?version=' + saved['id'])[1] == before        # base graph immutable
    output = api.service.store.asset_path(project['id'], done['result']['asset_id'])
    assert Path(output).is_file() and Path(output).stat().st_size > 0
