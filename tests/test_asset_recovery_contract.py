"""BUG-02/03/04 asset recovery contract on the existing offline HAPE production path.

Fake provider (paid=False, local PNG/H.264 bytes) and the scripted FIXTURE_EVAL/1 evaluator: verdicts are fixture
states, never evidence of creative quality. What is verified is the recovery mechanics: bounded attempts, distinct
journaled request identities, unchanged protected intent, preserved evidence and restart reuse.
"""
import asyncio
import json
from types import SimpleNamespace

import pytest

from core.schemas import CheckResult, EvaluationReport
from creative.experiments.hape_offline import FakeMediaTransport, FixtureEvaluator
from creative.production import ASSET_RECOVERY_GENERATIONS, AssetRejected, _collect_shots, recovery_class
from test_local_repair_cache import motion, repairable


def _motion_calls(transport):
    return [a for e, a in transport.calls if 'video' in e]


def _ops(gateway, stage='motion'):
    return [a.operation for a in gateway.attempts if a.operation.startswith(f'creative.{stage}:s1')]


def _receipt(e, stage='motion'):
    return json.loads(next(e.work.rglob(f'asset-recovery-s1-{stage}.json')).read_text(encoding='utf-8'))


def test_failed_prompt_patch_reaches_the_admitted_fresh_sample(tmp_path):
    e = repairable(tmp_path)
    ev = FixtureEvaluator(script={('s1', 'motion'): [{'action:s1': 'FAIL'}, {'action:s1': 'FAIL'}, {}]})
    c, t, g = e.render(evaluator=ev)
    m = motion(c)
    calls = _motion_calls(t)
    assert len(calls) == 1 + ASSET_RECOVERY_GENERATIONS == 3
    # the fresh sample is the unchanged validated request (same prompt and anchor) under a new request identity
    assert calls[2]['prompt'] == calls[0]['prompt'] != calls[1]['prompt']
    assert calls[2]['image_url'] == calls[0]['image_url']
    ops = _ops(g)
    assert ops[2].startswith('creative.motion:s1:resample:') and len(set(a.logical_id for a in g.attempts
                                                                        if a.operation in ops)) == 3
    r = _receipt(e)
    assert [(s['step'], s.get('outcome')) for s in r['steps']] == [
        ('initial', None), ('prompt_patch', 'rejected'), ('fresh_sample', 'accepted')]
    assert r['outcome'] == 'recovered' and m.sha256 == r['steps'][-1]['sha256']
    # both rejected clips are preserved with their reports; the keyframe was generated once and kept
    rejected = [json.loads(p.read_text(encoding='utf-8')) for p in e.work.rglob('rejected-*.json')]
    assert sorted(x['asset']['stage'] for x in rejected) == ['motion', 'motion']
    assert len([a for a_e, a in t.calls if 'video' not in a_e and 'llm' not in a_e.lower()]) >= 1
    assert sum(1 for x, _ in t.calls if 'flux' in x) == 1


def test_recovery_is_bounded_and_genuine_defects_stay_rejected(tmp_path):
    e = repairable(tmp_path)
    ev = FixtureEvaluator(script={('s1', 'motion'): [{'action:s1': 'FAIL'}]})      # every sample FAILs
    t = FakeMediaTransport(tmp_path / 'provider')
    with pytest.raises(AssetRejected):
        e.render(transport=t, evaluator=ev)
    assert len(_motion_calls(t)) == 1 + ASSET_RECOVERY_GENERATIONS
    r = _receipt(e)
    assert r['outcome'] == 'exhausted' and r['steps'][-1]['outcome'] == 'rejected'
    blocked = json.loads(next(e.work.rglob('production-blocked.json')).read_text(encoding='utf-8'))
    assert blocked['blockers'][0]['state'] == 'FAILED'


def test_locked_camera_intent_is_preserved_by_a_fresh_motion_sample(tmp_path):
    e = repairable(tmp_path)
    assert e.plan.shots[0].camera.strip()             # camera component is locked for this shot
    ev = FixtureEvaluator(script={('s1', 'motion'): [{'camera:s1': 'FAIL'}, {}]})
    c, t, g = e.render(evaluator=ev)
    calls = _motion_calls(t)
    assert len(calls) == 2 and calls[1] == calls[0]      # identical request: protected camera intent unchanged
    ops = _ops(g)
    assert ops[0] == 'creative.motion:s1' and ops[1].startswith('creative.motion:s1:resample:')
    r = _receipt(e)
    assert r['steps'][1]['step'] == 'prompt_patch' and r['steps'][1]['outcome'] == 'not_admissible'
    assert 'locked' in r['steps'][1]['reason']
    assert motion(c).prompt_provenance['mode'] != 'patched'


def test_static_shot_is_not_silently_accepted_when_the_fresh_sample_fails_too(tmp_path):
    e = repairable(tmp_path)
    ev = FixtureEvaluator(script={('s1', 'motion'): [{'camera:s1': 'FAIL'}]})
    t = FakeMediaTransport(tmp_path / 'provider')
    with pytest.raises(AssetRejected, match='camera:s1'):
        e.render(transport=t, evaluator=ev)
    assert len(_motion_calls(t)) == 2                   # no patch is possible: one fresh sample, then stop


class Journal(FakeMediaTransport):
    """What the paid journal gives across a restart: the n-th identical request of a run replays the n-th
    saved response (a fresh sample is a distinct logical request, so it never replays the rejected bytes)."""
    saved = {}

    async def submit(self, endpoint, arguments):
        rid = await super().submit(endpoint, arguments)
        k = json.dumps([endpoint, arguments], sort_keys=True)
        self.n = getattr(self, 'n', {})
        self.n[k] = self.n.get(k, -1) + 1
        self.keys = getattr(self, 'keys', {})
        self.keys[rid] = (k, self.n[k])
        return rid

    async def result(self, endpoint, request_id):
        k = self.keys[request_id]
        if k not in Journal.saved:
            Journal.saved[k] = await super().result(endpoint, request_id)
        return Journal.saved[k]


class ByBytes(FixtureEvaluator):
    """Verdict bound to the exact bytes (as a real evaluator is), not to the order they were first seen."""
    def __init__(self, failing):
        super().__init__()
        self.failing = failing

    async def __call__(self, *, asset, shot, plan, **kw):
        self.script = {('s1', 'motion'): [{'action:s1': 'FAIL'} if asset.sha256 in self.failing else {}]}
        self.seen = {}
        return await super().__call__(asset=asset, shot=shot, plan=plan, **kw)


def test_recovery_survives_restart_without_new_generation(tmp_path):
    e = repairable(tmp_path)
    Journal.saved = {}
    script = {('s1', 'motion'): [{'action:s1': 'FAIL'}, {'action:s1': 'FAIL'}, {}]}
    t1 = Journal(tmp_path / 'provider')
    first, _, _ = e.render(transport=t1, evaluator=FixtureEvaluator(script=script))
    rejected = {json.loads(p.read_text(encoding='utf-8'))['asset']['sha256'] for p in e.work.rglob('rejected-*.json')}
    assert len(rejected) == 2
    t2 = Journal(tmp_path / 'provider')
    again, _, _ = e.render(transport=t2, evaluator=ByBytes(rejected))
    assert motion(again).sha256 == motion(first).sha256 and motion(again).cache_key == motion(first).cache_key
    # restart replays only requests the first run already made (the paid journal serves these at $0) and the
    # recovered asset comes from the verified cache: no request outside the first run's bounded ladder
    before = [json.dumps(a, sort_keys=True) for a in _motion_calls(t1)]
    assert all(json.dumps(a, sort_keys=True) in before for a in _motion_calls(t2))
    assert len(_motion_calls(t2)) <= ASSET_RECOVERY_GENERATIONS


def _rejection(*checks, missing=()):
    report = EvaluationReport(kind='clip', subject_uri='x', checks=[CheckResult(mandatory=True, **c) for c in checks])
    return SimpleNamespace(report=report, missing=tuple(missing))


def test_unacquirable_evidence_is_terminal_and_spends_no_generation():
    measured = dict(check_id='camera:s1', family='camera', state='FAIL', method='optical_flow')
    undecided = dict(check_id='text:unintended@s1', family='text', state='NOT_VERIFIED', method='ocr+vlm',
                     reason='image inspection could not decide')
    unavailable = dict(check_id='action:s1', family='action', state='NOT_VERIFIED',
                       reason='image inspection analyzer failed: RuntimeError')
    assert recovery_class(_rejection(measured)) == 'content'
    assert recovery_class(_rejection(undecided)) == 'content'
    assert recovery_class(_rejection(measured, unavailable)) == 'terminal'
    assert recovery_class(_rejection(measured, missing=['identity@s1'])) == 'terminal'


def test_recoverable_failure_does_not_stop_admission_and_terminal_failure_does(tmp_path):
    from core.deadline import Deadline
    order = []

    async def produce(shot):
        order.append(shot.shot_id)
        if shot.shot_id == 'a1':
            raise AssetRejected(SimpleNamespace(), SimpleNamespace(blocking=[]))     # exhausted: terminal
        await asyncio.sleep(0)
        return shot.shot_id

    shots = [SimpleNamespace(shot_id=f'a{i}') for i in range(1, 6)]
    out = asyncio.run(_collect_shots(shots, produce, deadline=Deadline.after(30), max_parallel_shots=2))
    # a recovered shot never reaches _collect_shots as an exception; an exhausted one stops new admissions
    assert isinstance(out[0], AssetRejected) and 'a5' not in order
    assert all(type(x).__name__ == '_ShotNotStarted' for x, sid in zip(out, ['a1', *'2345']) if sid not in order)


def test_cached_asset_rejected_by_current_evaluation_enters_recovery(tmp_path):
    """B1: a cache hit re-evaluated under a new evaluator and rejected is recovered by the same bounded ladder
    (no initial generation is spent on it), instead of terminating the shot."""
    e = repairable(tmp_path)
    first, t1, _ = e.render()
    cached = motion(first).sha256
    newer = ByBytes({cached})
    newer.version = 'FIXTURE_EVAL/2'                   # the evaluator changed: cached verdicts are not reused
    t2 = FakeMediaTransport(tmp_path / 'provider2')
    again, _, g2 = e.render(transport=t2, evaluator=newer)
    calls = _motion_calls(t2)
    assert 1 <= len(calls) <= ASSET_RECOVERY_GENERATIONS          # only recovery generations, never an initial one
    assert motion(again).sha256 != cached
    r = _receipt(e)
    assert r['steps'][0] == {**r['steps'][0], 'step': 'initial', 'cached': True, 'sha256': cached}
    assert r['outcome'] == 'recovered'
    assert sum(1 for x, _ in t2.calls if 'flux' in x) == 0        # the accepted keyframe was reused, not regenerated
    assert any(json.loads(p.read_text(encoding='utf-8'))['asset']['sha256'] == cached
               for p in e.work.rglob('rejected-*.json'))
