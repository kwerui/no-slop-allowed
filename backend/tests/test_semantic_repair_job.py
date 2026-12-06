"""FE-033: a typed, scoped semantic repair job on the public API. It replaces only the background around locked
layers of the base version's own decomposition, reusing semantic.repair (no new engine, no paid call). The base
version and its source are untouched; protected pixels survive; malformed requests fail before any work. Uses the
labelled known-mask fixtures in outputs/semantic-demo (no segmentation is performed or claimed)."""
import hashlib
import http.client
import json
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from backend.http import Server
from backend.service import TERMINAL, Service

ROOT = Path(__file__).resolve().parents[2]
MEDIA = ROOT / 'outputs/semantic-demo'
SETTINGS = {'decomposition_callable': 'backend.tests.fixture_adapters:decompose',
            'decomposition_requires_paid': False, 'decomposition_resume_safe': True, 'fixture': True}


@pytest.fixture
def api(tmp_path):
    service = Service(tmp_path / 'root', SETTINGS)
    service.start()
    server = Server(('127.0.0.1', 0), service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30)
        headers = dict(headers or {})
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
        time.sleep(.05)
    raise AssertionError('job did not finish: ' + job_id)


def upload(api, path, name):
    status, asset = api('POST', path + '/assets?filename=' + name, (MEDIA / name).read_bytes(), {'Content-Type': 'video/mp4'})
    assert status == 201, asset
    return asset


def frames(path):
    capture, out = cv2.VideoCapture(str(path)), []
    while True:
        ok, frame = capture.read()
        if not ok:
            return out
        out.append(frame.astype(np.int16))


def decomposed_project(api):
    status, project = api('POST', '/api/projects', {'brief': {'text': 'Scoped semantic repair', 'aspect': '16:9'}})
    assert status == 201
    path = '/api/projects/' + project['id']
    source = upload(api, path, 'original.mp4')
    status, job = api('POST', path + '/jobs', {'kind': 'ingest', 'source_asset_id': source['id'], 'timeout_s': 60})
    assert status == 202, job
    ingest = wait(api, job['id'])
    assert ingest['state'] == 'completed', ingest
    decomposition = wait(api, ingest['result']['decomposition_job_id'])
    assert decomposition['state'] == 'completed', decomposition
    version = api('GET', path + '/manifest')[1]
    assert version['manifest']['semantic']['status'] == 'ready'
    return path, project, version, upload(api, path, 'edited.mp4')


def test_scoped_semantic_repair_replaces_only_the_background(api):
    assert api.service.capabilities()['semantic_repair'] == {'state': 'ready'}
    path, project, base, background = decomposed_project(api)
    source_id = base['manifest']['source_asset_id']
    source_file = api.service.store.asset_path(project['id'], source_id)
    source_sha = hashlib.sha256(Path(source_file).read_bytes()).hexdigest()
    status, job = api('POST', path + '/jobs', {'kind': 'semantic_repair', 'base_version': base['id'], 'timeout_s': 120,
                                              'options': {'background_asset_id': background['id'],
                                                          'protected_layer_ids': ['fixture-product']}})
    assert status == 202, job
    done = wait(api, job['id'])
    assert done['state'] == 'completed', done
    assert done['result']['parent_source_asset_id'] == source_id and done['result']['acceptance'] == 'pending_core'
    # base version and its source bytes are untouched; the child is a new version with the repaired cut
    assert api('GET', path + '/manifest?version=' + base['id'])[1] == base
    assert hashlib.sha256(Path(source_file).read_bytes()).hexdigest() == source_sha
    child = api('GET', path + '/manifest?version=' + done['result']['version_id'])[1]['manifest']
    assert child['source_asset_id'] == done['result']['source_asset_id'] != source_id
    assert child['semantic'] == {'status': 'pending'} and child['layers'] == []
    record = child['provenance']['semantic_repair']
    assert record['parent_source_sha256'] == source_sha and record['paid_calls'] == 0 and record['fixture'] is True
    assert record['protected_layer_ids'] == ['fixture-product'] and record['edit_targets'] == ['background']
    # protected pixels keep the source; the background changed
    masks = np.load(MEDIA / 'product_masks.npy', allow_pickle=False)
    original = frames(source_file)
    repaired = frames(api.service.store.asset_path(project['id'], child['source_asset_id']))
    assert len(repaired) == len(original) == masks.shape[0]
    inside = np.mean([np.abs(r - o)[m].mean() for r, o, m in zip(repaired, original, masks) if m.any()])
    outside = np.mean([np.abs(r - o)[~m].mean() for r, o, m in zip(repaired, original, masks)])
    assert inside < 6 < outside, (inside, outside)


def test_semantic_repair_capability_needs_a_decomposition_source(tmp_path):
    service = Service(tmp_path / 'none', {'decomposition_callable': None})
    try:
        assert service.capabilities()['semantic_repair'] == {'state': 'unavailable', 'reason': 'decomposition_unconfigured'}
    finally:
        service.close()


def test_scoped_semantic_repair_rejects_untyped_or_unscoped_requests(api):
    path, project, base, background = decomposed_project(api)
    source_id = base['manifest']['source_asset_id']
    good = {'background_asset_id': background['id'], 'protected_layer_ids': ['fixture-product']}
    cases = [
        ({**good, 'background_uri': 'C:/x.mp4'}, 'invalid_options'),       # no paths or extra fields
        ({'background_asset_id': background['id']}, 'invalid_options'),
        ({**good, 'protected_layer_ids': []}, 'invalid_options'),
        ({**good, 'protected_layer_ids': ['nope']}, 'unknown_layer'),
        ({**good, 'background_asset_id': source_id}, 'invalid_options'),   # source cannot be its own background
        ({**good, 'background_asset_id': 'missing'}, None),
    ]
    for options, code in cases:
        status, error = api('POST', path + '/jobs', {'kind': 'semantic_repair', 'base_version': base['id'], 'options': options})
        assert status >= 400, (options, error)
        if code:
            assert error['error']['code'] == code, (options, error)
    status, error = api('POST', path + '/jobs', {'kind': 'semantic_repair', 'source_asset_id': background['id'],
                                                 'base_version': base['id'], 'options': good})
    assert status == 400 and error['error']['code'] == 'invalid_options'
    # a version without a ready decomposition cannot be repaired
    status, project2 = api('POST', '/api/projects', {'brief': {'text': 'no layers', 'aspect': '16:9'}})
    background2 = upload(api, '/api/projects/' + project2['id'], 'edited.mp4')
    status, error = api('POST', '/api/projects/' + project2['id'] + '/jobs', {'kind': 'semantic_repair', 'options': {
        'background_asset_id': background2['id'], 'protected_layer_ids': ['fixture-product']}})
    assert status == 409 and error['error']['code'] == 'semantic_layers_missing'
