"""Autonomous single-pass launcher: no-call preflight pins the reviewed commit and admits the worst case."""
import json
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest

from creative import single_pass_launch as launch
from creative.experiments.production_config import build


def _args(tmp_path, config, **kw):
    brief = tmp_path / 'brief.md'
    brief.write_text('Brand: Atelier Field\n', encoding='utf-8')
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=launch.ROOT, capture_output=True, text=True).stdout.strip()
    base = dict(brief=brief, references=None, config=config, planning_model='vendor/planner', max_usd=35.0,
                max_requests=40, max_call_usd=1.6, surfaces=1, budget_min=90.0, commit=head, out=tmp_path / 'out')
    return Namespace(**{**base, **kw})


@pytest.fixture
def config(tmp_path):
    sources = tmp_path / 'sources'
    sources.mkdir()
    (sources / 'references.json').write_text('[]')
    (sources / 'audio-sources.json').write_text('[]')
    return Path(build(sources, tmp_path / 'config')['config'])


def test_envelope_prices_planner_keyframes_native_motion_surface_and_upload(config):
    data = json.loads(config.read_bytes())
    items = launch.envelope(data, shots=12, references=False, surfaces=2)
    assert items[0]['route'] == 'openrouter/router' and items[0]['count'] == 13   # master + 12 shot directions
    assert sum(1 for i in items if i['kind'] == 'generation') == 24
    assert {i['route'] for i in items if i['kind'] == 'generation'} == {
        'blackforestlabs/flux-3.1/text-to-image', 'fal-ai/veo3.1/image-to-video'}
    assert any(i['route'] == 'fal-ai/sam-3/video-rle' and i['count'] == 2 for i in items)


def test_cli_launch_uses_the_autonomous_planner(tmp_path, config):
    args = launch.cli_arguments(_args(tmp_path, config))
    assert args[:3] == ['run', str(tmp_path / 'brief.md'), '--single-pass']
    assert '--planning-model' in args and '--authorize-paid' in args and '--offline-planner' not in args


def test_preflight_refuses_a_checkout_that_is_not_the_reviewed_commit(tmp_path, config):
    with pytest.raises(ValueError, match='reviewed commit'):
        launch.preflight(_args(tmp_path, config, commit='0' * 40))


def test_preflight_refuses_caps_below_the_worst_case(tmp_path, config, monkeypatch):
    monkeypatch.setenv('SLON_CREATIVE_CONFIG', str(config))   # restored after the test
    monkeypatch.setattr(launch, 'checkout', lambda commit: {'commit': commit, 'clean': True})
    with pytest.raises(ValueError, match='caps do not cover'):
        launch.preflight(_args(tmp_path, config, max_usd=5.0))
    report = launch.preflight(_args(tmp_path, config))
    assert report['admission']['admitted'] and report['planner'].startswith('autonomous')
    assert report['exposure']['requests_bound'] == 13 + 24 + 1 + 1
