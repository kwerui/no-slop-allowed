"""FE-015/FE-051: the Backend validator and the frontend validator agree on every shared conformance case
(frontend/tests/fixtures/editor-validation-cases.json, also run by frontend/tests/editor-state.test.mjs), and the
public save path validates against durations/kinds the server measured itself, not values the client sent."""
import copy
import json
from pathlib import Path

import pytest

from backend.editor_schema import asset_views, validate_editor_project
from backend.store import APIError, Store

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / 'frontend/tests/fixtures/editor-validation-cases.json').read_text(encoding='utf-8'))


def _apply(case):
    data = copy.deepcopy(CASES['base'])
    for change in case['changes']:
        parent = data
        for key in change['path'][:-1]:
            parent = parent[key]
        key = change['path'][-1]
        if change.get('remove'):
            del parent[key]
        elif isinstance(parent, list) and key == len(parent):     # JS assignment one past the end appends
            parent.append(copy.deepcopy(change['value']))
        else:
            parent[key] = copy.deepcopy(change['value'])
    return data


@pytest.mark.parametrize('case', CASES['cases'], ids=[c['id'] for c in CASES['cases']])
def test_backend_matches_shared_frontend_conformance(case):
    data = _apply(case)
    if case['valid']:
        assert validate_editor_project(data['project'], data['assets']) is True
    else:
        with pytest.raises(APIError) as e:
            validate_editor_project(data['project'], data['assets'])
        assert e.value.code == 'editor_schema'


def test_a_bare_id_set_cannot_stand_in_for_server_measured_assets():
    with pytest.raises(APIError, match='server asset map'):
        validate_editor_project(CASES['base']['project'], set(CASES['base']['assets']))


def test_server_views_use_stored_bytes_not_client_claims(tmp_path):
    from rendering.fixtures.make_fixtures import _ff
    clip = tmp_path / 'one-second.mp4'
    _ff(['-f', 'lavfi', '-i', 'testsrc2=size=64x36:rate=30:duration=1', '-pix_fmt', 'yuv420p', '-c:v', 'libx264',
         str(clip)])
    store = Store(tmp_path / 'server')
    pid = store.create_project({'text': 'conformance'})['id']
    asset = store.register_file(pid, clip, mime='video/mp4')
    views = asset_views(store, pid, {asset['id']})
    assert views[asset['id']]['kind'] == 'video' and views[asset['id']]['hasAudio'] is False
    assert views[asset['id']]['duration'] == pytest.approx(1.0, abs=0.05)
    project = copy.deepcopy(CASES['base']['project'])
    layer = project['layers'][0]
    layer['assetId'] = asset['id']
    layer['duration'] = 30                                         # 1 s at 30 fps: inside the measured source
    assert validate_editor_project(project, views)
    layer['duration'] = 60                                         # 2 s: exceeds the measured 1 s source
    with pytest.raises(APIError, match='exceeds its verified source'):
        validate_editor_project(project, views)
    layer.update(duration=30, type='audio', role='Original audio')  # the clip has no audio track
    with pytest.raises(APIError, match='does not match its source'):
        validate_editor_project(project, views)
