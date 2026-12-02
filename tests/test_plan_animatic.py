"""CR-002: generic offline animatic; integration tests use the actual renderer."""
import json
from pathlib import Path

import pytest
from PIL import Image

from creative.animatic_plan import compile_animatic, render_plan_animatic


def _font():
    paths = [Path('C:/Windows/Fonts/arial.ttf'), Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]
    font = next((p for p in paths if p.is_file()), None)
    if font is None:
        pytest.skip('Explicit Arial/DejaVu test font not installed')
    return font


def _plan(aspect='16:9', durations=(1, 1.5)):
    return {'brief_id': 'offline-fixture', 'aspect_ratio': aspect, 'duration_s': sum(durations),
            'shots': [{'shot_id': f's{index}', 'duration_s': seconds, 'description': 'A diagnostic scene',
                       'camera': 'hold', 'action': 'none', 'on_screen_text': 'Exact $20',
                       'overlays': [{'text': 'Exact $20', 'start_s': 0, 'end_s': seconds, 'position': 'bottom'}]}
                      for index, seconds in enumerate(durations)]}


@pytest.mark.parametrize('aspect,durations,size', [('16:9', (1, 1.5), (640, 360)),
                                                   ('9:16', (.5, 1, 1.5), (360, 640)),
                                                   ('1:1', (2,), (480, 480))])
def test_compile_different_plans_preserves_order_aspect_and_exact_overlays(tmp_path, aspect, durations, size):
    plan = _plan(aspect, durations)
    board, manifest = compile_animatic(plan, workdir=tmp_path/'work', font_file=_font())
    assert (board['output']['width'], board['output']['height']) == size
    assert [s['shot_id'] for s in board['shots']] == [s['shot_id'] for s in plan['shots']]
    assert [s['duration_s'] for s in board['shots']] == list(durations)
    assert len(manifest['assets']) == len(durations)
    for shot, asset in zip(board['shots'], manifest['assets']):
        assert shot['text_layers'][0]['text'] == 'Exact $20'
        assert shot['text_layers'][0]['end_s'] == shot['duration_s']
        assert shot['text_layers'][0]['y_fraction'] == .84
        with Image.open(asset['uri']) as image:
            assert image.size == size
        assert asset['model'] == 'deterministic:offline-animatic-placeholder'
    assert json.loads((tmp_path/'work/storyboard.json').read_text()) == board


def test_invalid_plan_is_rejected_before_writing(tmp_path):
    plan = _plan()
    plan['duration_s'] += 1
    with pytest.raises(ValueError, match='sum'):
        compile_animatic(plan, workdir=tmp_path/'work', font_file=_font())
    assert not (tmp_path/'work').exists()
    plan = _plan()
    plan['shots'][1]['shot_id'] = plan['shots'][0]['shot_id']
    with pytest.raises(ValueError, match='Unique'):
        compile_animatic(plan, workdir=tmp_path/'work', font_file=_font())
    assert not (tmp_path/'work').exists()


def test_existing_work_is_not_overwritten(tmp_path):
    work = tmp_path/'work'
    work.mkdir()
    sentinel = work/'panel-000.png'
    sentinel.write_bytes(b'PRESERVE')
    with pytest.raises(FileExistsError):
        compile_animatic(_plan(), workdir=work, font_file=_font())
    assert sentinel.read_bytes() == b'PRESERVE'


@pytest.mark.parametrize('aspect,durations', [('16:9', (1, 1.5)), ('9:16', (.5, 1, 1.5))])
def test_real_renderer_different_plan_layout_and_duration(tmp_path, aspect, durations):
    record = render_plan_animatic(_plan(aspect, durations), workdir=tmp_path/'work',
                                  out_dir=tmp_path/'out', font_file=_font(), fps='24/1')
    artifact = record['artifact']
    assert artifact['qc']['technical_pass']
    assert artifact['frames'] == round(sum(durations)*24)
    assert artifact['duration_s'] == pytest.approx(sum(durations), abs=1/24)
    assert (artifact['width'], artifact['height']) == ((640, 360) if aspect == '16:9' else (360, 640))
    assert record['accepted'] is False and record['real_generation'] is False
    assert Path(artifact['video_path']).is_file()
