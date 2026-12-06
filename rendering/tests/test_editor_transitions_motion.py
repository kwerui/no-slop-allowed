"""Editor native export keeps rhythm-edit transitions and motion graphics editable and faithful.

Each editor transition is compared frame by frame with the canonical xfade render of the same two shots. Motion layers
are parameters bound to a HyperFrames render; an edit to the parameters is refused until the layer is re-rendered.
"""
import copy
import subprocess

import numpy as np
import pytest
from PIL import Image

from rendering import motion_graphics as mg
from rendering import render_storyboard
from rendering.editor_layers import EDITOR_TRANSITIONS
from rendering.errors import CompileError
from rendering.motion_layers import manifest_entry
from rendering.tools import find_tool

pytestmark = pytest.mark.skipif(not find_tool('ffmpeg'), reason='ffmpeg required')
W, H = 320, 180


def _frames(path):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3).astype(float)


def _layer(lid, aid, start, duration, kind='image', **extra):
    return {'id': lid, 'name': lid, 'type': kind, 'assetId': aid, 'start': start, 'in': 0, 'duration': duration,
            'visible': True, 'locked': False, 'volume': 1,
            'transform': {'x': W / 2, 'y': H / 2, 'width': W, 'height': H, 'rotation': 0}, **extra}


def _editor_board(project, seconds):
    return {'output': {'width': W, 'height': H, 'fps': '24'},
            'shots': [{'shot_id': 'editor-canvas', 'duration_s': str(seconds), 'graphic_card': True,
                       'background': '#000000'}],
            'editor_project': project, 'audio': {'on_missing': 'silence', 'editor_tracks': []}}


def _project(layers):
    return {'schema': 'unflat.editor/1', 'id': 'p', 'name': 'p', 'width': W, 'height': H, 'fps': 24,
            'background': '#000000', 'layers': layers}


@pytest.fixture
def two_images(tmp_path):
    a, b = tmp_path / 'a.png', tmp_path / 'b.png'
    Image.new('RGB', (W, H), '#c03020').save(a)
    Image.new('RGB', (W, H), '#2040c0').save(b)
    return {'schema': '0.1', 'assets': [{'asset_id': 'a', 'uri': str(a), 'kind': 'image'},
                                        {'asset_id': 'b', 'uri': str(b), 'kind': 'image'}]}


@pytest.mark.parametrize('kind', EDITOR_TRANSITIONS)
def test_editor_transition_matches_canonical_render(tmp_path, two_images, kind):
    board = {'output': {'width': W, 'height': H, 'fps': '24'}, 'audio': {'on_missing': 'silence'},
             'shots': [{'shot_id': 'a', 'duration_s': 1, 'asset_id': 'a'},
                       {'shot_id': 'b', 'duration_s': 1, 'asset_id': 'b',
                        'transition_in': {'type': kind, 'duration_s': 0.5}}]}
    canonical = render_storyboard(storyboard=board, assets=two_images, assets_base_dir=tmp_path,
                                  out_dir=tmp_path / 'canonical')
    # Editor form of the same cut: the outgoing layer carries its real 12-frame handle, the incoming layer the type.
    project = _project([_layer('A', 'a', 0, 36), _layer('B', 'b', 24, 24,
                                                         transitionIn={'type': kind, 'duration': 12})])
    native = render_storyboard(storyboard=_editor_board(project, 2), assets=two_images, assets_base_dir=tmp_path,
                               out_dir=tmp_path / 'native')
    c, e = _frames(canonical.video_path), _frames(native.video_path)
    assert len(c) == len(e) == 48
    diff = [float(np.abs(c[n] - e[n]).mean()) for n in range(48)]
    assert max(diff[:24] + diff[36:]) < 2                 # outside the window both are the plain shots
    assert max(diff[24:36]) < (3 if kind.startswith('wipe') else 20)
    if kind.startswith('dip'):                            # the dip really reaches its colour mid-window
        level = 0 if kind == 'dip_black' else 255
        assert np.abs(e[27] - level).mean() < 12


def test_rotated_wipe_and_text_transitions_are_refused(tmp_path, two_images):
    layer = _layer('B', 'b', 0, 24, transitionIn={'type': 'wipe_left', 'duration': 12})
    layer['transform']['rotation'] = 5
    with pytest.raises(CompileError):
        render_storyboard(storyboard=_editor_board(_project([layer]), 1), assets=two_images,
                          assets_base_dir=tmp_path, out_dir=tmp_path / 'r')


OK, WHY = mg.available()


@pytest.mark.skipif(not OK, reason=f'HyperFrames unavailable: {WHY}')
def test_motion_layer_exports_natively_and_refuses_stale_parameters(tmp_path, two_images):
    params = {'text': 'Exact Copy', 'style': 'energetic', 'size': 0.14, 'beats': [0.1, 0.4, 0.7]}
    meta = mg.render('kinetic_title', params, width=W, height=H, fps='24', duration_s=1.0,
                     cache_dir=tmp_path / 'mg')
    assets = copy.deepcopy(two_images)
    assets['assets'].append(manifest_entry(meta, 'mg1'))
    motion = _layer('M', 'mg1', 12, 24, kind='motion', template='kinetic_title', params=params)
    project = _project([_layer('A', 'a', 0, 48), motion])
    art = render_storyboard(storyboard=_editor_board(project, 2), assets=assets, assets_base_dir=tmp_path,
                            out_dir=tmp_path / 'native')
    frames = _frames(art.video_path)
    base = np.array([0xc0, 0x30, 0x20])
    assert np.abs(frames[11] - base).max() < 10           # before the layer
    band = frames[30][int(H * 0.38):int(H * 0.62)]
    assert (np.abs(band - base).max(axis=2) > 80).mean() > 0.01
    assert np.abs(frames[30][:int(H * 0.25)] - base).max() < 10   # transparency preserved
    edited = copy.deepcopy(project)
    edited['layers'][1]['params']['text'] = 'Exact Copy.'
    with pytest.raises(CompileError, match='stale'):
        render_storyboard(storyboard=_editor_board(edited, 2), assets=assets, assets_base_dir=tmp_path,
                          out_dir=tmp_path / 'stale')
    longer = copy.deepcopy(project)
    longer['layers'][1]['duration'] = 30                  # retiming changes the render too
    with pytest.raises(CompileError, match='stale'):
        render_storyboard(storyboard=_editor_board(longer, 2), assets=assets, assets_base_dir=tmp_path,
                          out_dir=tmp_path / 'longer')
