"""Editable HyperFrames motion graphics: real transparent renders, parameter-bound export, exact frame windows."""
import copy
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from rendering import motion_graphics as mg
from rendering import render_storyboard
from rendering.errors import CompileError
from rendering.motion_layers import manifest_entry
from rendering.tools import find_tool

OK, WHY = mg.available()
pytestmark = [pytest.mark.skipif(not find_tool('ffmpeg'), reason='ffmpeg required'),
              pytest.mark.skipif(not OK, reason=f'HyperFrames unavailable: {WHY}')]
W, H, FPS = 320, 180, '24'


def _frame(path, n):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', f"select='eq(n\\,{n})'", '-frames:v', '1',
                          '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(float)


@pytest.fixture(scope='module')
def title(tmp_path_factory):
    cache = tmp_path_factory.mktemp('mg')
    return mg.render('kinetic_title', {'text': 'Exact Copy', 'style': 'luxury', 'size': 0.14}, width=W, height=H,
                     fps=FPS, duration_s=1.5, cache_dir=cache)


def _board(tmp_path, meta, text='Exact Copy'):
    a = tmp_path / 'a.png'
    Image.new('RGB', (W, H), '#203040').save(a)
    board = {'output': {'width': W, 'height': H, 'fps': FPS}, 'audio': {'on_missing': 'silence'},
             'shots': [{'shot_id': 'a', 'duration_s': 2, 'asset_id': 'a'}],
             'motion_graphics': [{'id': 'title', 'template': 'kinetic_title', 'start_s': 0.25, 'duration_s': 1.5,
                                  'asset_id': 'mg_title',
                                  'params': {'text': text, 'style': 'luxury', 'size': 0.14}}]}
    assets = {'schema': '0.1', 'assets': [{'asset_id': 'a', 'uri': str(a), 'kind': 'image'},
                                          manifest_entry(meta, 'mg_title')]}
    return board, assets


def test_render_is_transparent_cached_and_parameter_bound(title, tmp_path_factory):
    assert title['pix_fmt'].startswith('yuva') and title['params']['text'] == 'Exact Copy'
    again = mg.render('kinetic_title', {'text': 'Exact Copy', 'style': 'luxury', 'size': 0.14}, width=W, height=H,
                      fps=FPS, duration_s=1.5, cache_dir=Path(title['uri']).parent)
    assert again['sha256'] == title['sha256']   # cache hit: same parameters, same bytes
    other = mg.params_sha256('kinetic_title', mg.normalise('kinetic_title', {'text': 'Exact copy', 'style': 'luxury',
                             'size': 0.14}, width=W, height=H, duration_s=1.5), width=W, height=H, fps=FPS,
                             duration_s=1.5)
    assert other != title['params_sha256']      # one changed character is a different graphic


def test_layer_composites_inside_its_exact_window_over_untouched_background(title, tmp_path):
    board, assets = _board(tmp_path, title)
    art = render_storyboard(storyboard=board, assets=assets, assets_base_dir=tmp_path, out_dir=tmp_path / 'out')
    assert art.qc['technical_pass'], art.qc
    timeline = json.loads((tmp_path / 'out' / 'timeline.json').read_text(encoding='utf-8'))
    item = timeline['motion_graphics'][0]
    assert (item['start_tick'], item['duration_ticks']) == (6, 36) and item['params']['text'] == 'Exact Copy'
    base = np.array([0x20, 0x30, 0x40])
    assert np.abs(_frame(art.video_path, 5) - base).max() < 10          # before the layer: untouched
    mid = _frame(art.video_path, 30)
    band = mid[int(H * 0.38):int(H * 0.62), int(W * 0.1):int(W * 0.9)]
    assert (np.abs(band - base).max(axis=2) > 80).mean() > 0.01           # glyphs are composited
    assert np.abs(mid[:int(H * 0.25)] - base).max() < 10                  # transparent area keeps the shot
    assert np.abs(_frame(art.video_path, 47) - base).max() < 10          # after the layer: untouched


def test_edited_parameters_refuse_stale_render(title, tmp_path):
    board, assets = _board(tmp_path, title, text='Exact Copy!')
    with pytest.raises(CompileError) as err:
        render_storyboard(storyboard=board, assets=assets, assets_base_dir=tmp_path, out_dir=tmp_path / 'out')
    assert 're-render' in json.dumps(getattr(err.value, 'details', None) or str(err.value))


def test_unknown_parameters_and_markup_text_are_handled_exactly():
    with pytest.raises(mg.MotionGraphicError):
        mg.normalise('kinetic_title', {'text': 'x', 'font_url': 'http://x'}, width=W, height=H, duration_s=1)
    html = mg.composition_html('kinetic_title', mg.normalise('kinetic_title', {'text': '</script><b>x</b>'},
                               width=W, height=H, duration_s=1), width=W, height=H, duration_s=1)
    assert '</script><b>' not in html and 'textContent' in html


def test_stalled_renderer_is_stopped_with_its_whole_process_tree():
    """A stalled capture must fail explicitly and leave no headless browser behind (grandchild included)."""
    import sys
    import time
    from rendering import motion_graphics as mg
    child = ('import subprocess, sys, time; '
             'p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]); '
             'print(p.pid, flush=True); time.sleep(120)')
    t0 = time.monotonic()
    code, out = mg._run_tree([sys.executable, '-c', child], cwd='.', timeout=3)
    assert code is None and time.monotonic() - t0 < 60
    grandchild = int(out.split()[0])
    time.sleep(1)
    assert not _alive(grandchild)


def _alive(pid):
    import os
    import subprocess
    if os.name == 'nt':
        out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
