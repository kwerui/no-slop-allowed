"""Advanced incoming transitions render through the canonical compiler with exact frame counts and real blends."""
import json
import subprocess

import numpy as np
import pytest
from PIL import Image

from rendering import render_storyboard
from rendering.production_intent import TRANSITIONS
from rendering.tools import find_tool

pytestmark = pytest.mark.skipif(not find_tool('ffmpeg'), reason='ffmpeg required')


def _frame(path, n, w=64, h=36):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', f"select='eq(n\\,{n})',scale={w}:{h}",
                          '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(float)


@pytest.mark.parametrize('kind', sorted(TRANSITIONS))
def test_transition_blends_and_keeps_exact_frames(tmp_path, kind):
    a, b = tmp_path / 'a.png', tmp_path / 'b.png'
    Image.new('RGB', (320, 180), '#c03020').save(a)
    Image.new('RGB', (320, 180), '#2040c0').save(b)
    board = {'output': {'width': 320, 'height': 180, 'fps': '24'}, 'audio': {'on_missing': 'silence'},
             'shots': [{'shot_id': 'a', 'duration_s': 1, 'asset_id': 'a'},
                       {'shot_id': 'b', 'duration_s': 1, 'asset_id': 'b',
                        'transition_in': {'type': kind, 'duration_s': 0.5}}]}
    assets = {'schema': '0.1', 'assets': [{'asset_id': 'a', 'uri': str(a), 'kind': 'image'},
                                          {'asset_id': 'b', 'uri': str(b), 'kind': 'image'}]}
    art = render_storyboard(storyboard=board, assets=assets, assets_base_dir=tmp_path, out_dir=tmp_path / 'out')
    assert art.qc['technical_pass'], art.qc
    timeline = json.loads((tmp_path / 'out' / 'timeline.json').read_text(encoding='utf-8'))
    assert timeline['duration_ticks'] == 48
    assert timeline['video_track'][1]['transition_in'] == {'type': kind, 'duration_ticks': 12}
    pure_a, pure_b = np.array([0xc0, 0x30, 0x20]), np.array([0x20, 0x40, 0xc0])
    # Some frame inside the 12-frame window is neither shot alone: the blend is real, not a substituted cut.
    window = [_frame(art.video_path, n) for n in range(25, 36, 2)]
    assert any(np.abs(f - pure_a).mean() > 20 and np.abs(f - pure_b).mean() > 20 for f in window)
    assert np.abs(_frame(art.video_path, 23) - pure_a).mean() < 12
    assert np.abs(_frame(art.video_path, 47) - pure_b).mean() < 12
