"""Bounded, network-free source/trace audit. Run from the repository root.

Uses installed project dependencies; never calls render(), a provider, or FFmpeg.
The fake downloads are arbitrary bytes, deliberately testing missing validation.
"""
import asyncio
import collections
import json
import pathlib
import sys
import tempfile
import types
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
import creative
from core.schemas import Brief, Plan, Shot, NextAction, Candidate


def blocked(*args, **kwargs):
    raise AssertionError('Network forbidden in offline reproduction')


urllib.request.urlopen = blocked
urllib.request.urlretrieve = blocked
out = {'baseline': '8af2b9faed9efc7d3626ee6f505db953b5022a79', 'paid_calls': 0, 'traces': []}
for path in sorted((ROOT / 'outputs').glob('*/traces.json')):
    doc = json.loads(path.read_text(encoding='utf-8'))
    calls = [c for s in doc['steps'] if s['name'] in ('render', 'creative') for c in s.get('tool_calls', [])]
    tools = collections.Counter(c['tool'] for c in calls if c['tool'].startswith('fal-ai/'))
    row = {'run': path.parent.name, 'source_kind': doc.get('source_kind'), 'generation_records': dict(tools),
           'declared_models': [s.get('model') or s.get('outputs', {}).get('candidate', {}).get('model')
                               for s in doc['steps'] if s['name'] in ('render', 'creative')],
           'score': doc.get('final', {}).get('score'), 'verdict': doc.get('final', {}).get('verdict')}
    for s in doc['steps']:
        if s['name'] == 'plan':
            row['planner'] = s.get('outputs', {}).get('planner')
        if s['name'] == 'measure_visual':
            row['motion_evidence'] = [c['evidence'] for c in s.get('outputs', {}).get('report', {}).get('checks', []) if c['name'] == 'motion']
    out['traces'].append(row)


async def checks():
    shot = Shot(shot_id='s1', duration_s=2, description='Black shoe stays on a red plinth', camera='locked off')
    plan = Plan(brief_id='audit', concept='Graphic product study', format='ad', duration_s=2,
                style='flat vector animation, hard studio spotlight', must_keep=['white logo'], shots=[shot])
    feedback = NextAction(route_to='creative', targets=['s1'], instructions='FIX_MOTION: keep the shoe stationary')
    captured = []
    original_fal = creative._fal

    def fake_get(url, dst):
        dst.write_bytes(b'not a valid image or video')
        return dst

    creative._get = fake_get
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as temp:
        root = pathlib.Path(temp)

        async def video_fails(app, args, calls, cost=0):
            captured.append((app, args))
            if app == creative.IMG_APP:
                return {'images': [{'url': 'fixture://image'}]}
            raise RuntimeError('simulated video failure')

        creative._fal = video_fails
        assets = await creative._make_shot(plan, shot, feedback, root, 1, [])
        out['reproductions'] = {'video_failure_returns_image_without_status': [a['kind'] for a in assets] == ['image'],
                               'invalid_image_bytes_accepted_before_i2v': len(captured) == 3,
                               'motion_feedback_absent_from_all_i2v_prompts': all('FIX_MOTION' not in a['prompt'] for _, a in captured[1:]),
                               'contradictory_image_prompt': captured[0][1]['prompt']}

        async def image_fallback(app, args, calls, cost=0):
            if app == creative.IMG_APP:
                raise RuntimeError('primary image failed')
            if app == 'fal-ai/flux/dev':
                return {'images': [{'url': 'fixture://fallback'}]}
            return {'video': {'url': 'fixture://video'}}

        creative._fal = image_fallback
        assets = await creative._make_shot(plan, shot, None, root, 1, [])
        out['reproductions']['image_fallback_recorded_as_primary'] = assets[0]['model'] == creative.IMG_APP
        parent = Candidate(brief_id='audit', plan_id=plan.plan_id, asset_uri='fixture.mp4', params={'creative_dir': 'fixture'})
        plan2 = plan.model_copy(update={'shots': [shot, shot.model_copy(update={'shot_id': 's2'})]})
        ambiguous = NextAction(route_to='creative', targets=['geometry'], instructions='fix geometry')
        out['reproductions']['ambiguous_target_regenerates_all'] = sorted(creative._regen_set(plan2, ambiguous, parent))
        exact = NextAction(route_to='creative', targets=['text:s2'], instructions='fix caption')
        out['reproductions']['exact_text_target_supported'] = sorted(creative._regen_set(plan2, exact, parent))

    creative._fal = original_fal
    async def cancel(*args, **kwargs):
        raise asyncio.CancelledError()
    sys.modules['fal_client'] = types.SimpleNamespace(subscribe_async=cancel)
    calls = []
    try:
        await original_fal('fixture/video', {}, calls)
    except asyncio.CancelledError:
        pass
    out['reproductions']['cancelled_fal_call_records'] = len(calls)


asyncio.run(checks())
r = out['reproductions']
for key in ('video_failure_returns_image_without_status', 'invalid_image_bytes_accepted_before_i2v',
            'motion_feedback_absent_from_all_i2v_prompts', 'image_fallback_recorded_as_primary'):
    assert r[key], key
assert r['ambiguous_target_regenerates_all'] == ['s1', 's2']
assert r['exact_text_target_supported'] == ['s2']
assert r['cancelled_fal_call_records'] == 0
assert len(out['traces']) == 6
result = json.dumps(out, indent=2)
if '--save' in sys.argv:
    pathlib.Path(__file__).with_suffix('.json').write_text(result + '\n', encoding='utf-8')
print(result)
