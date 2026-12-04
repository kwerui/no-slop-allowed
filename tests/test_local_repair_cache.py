"""BUG-02: a locally repaired asset is cached under its own identity and keeps its prompt provenance on restart.

Fake provider (paid=False, local bytes) and the scripted FIXTURE_EVAL/1 evaluator; no quality claim.
"""
import json

import pytest

from core.schemas import thaw
from creative.experiments.hape_offline import FakeMediaTransport, FixtureEvaluator
from creative.media import fingerprint
from creative.production import repaired_cache_key
from test_hape_integration import Env


def repairable(root):
    e = Env(root)
    cp = thaw(e.plan.creative_planning)
    for group in (cp['selected_concept']['shots'], cp['shots']):
        for s in group:
            s['permitted_fallback'] = 'retry_same_stage'
    e.plan = e.plan.model_copy(update={'creative_planning': cp})
    return e


def motion(c):
    return next(a for a in c.assets if a.shot_id == 's1' and a.stage == 'motion')


class Replaying(FakeMediaTransport):
    """Same arguments, same response bytes: what the paid journal's saved-response replay gives on restart."""
    seen = {}
    async def submit(self, endpoint, arguments):
        rid = await super().submit(endpoint, arguments)
        self.keys = getattr(self, 'keys', {}); self.keys[rid] = json.dumps([endpoint, arguments], sort_keys=True)
        return rid
    async def result(self, endpoint, request_id):
        k = self.keys[request_id]
        if k not in Replaying.seen:
            Replaying.seen[k] = await super().result(endpoint, request_id)
        return Replaying.seen[k]


@pytest.fixture
def repaired(tmp_path):
    e = repairable(tmp_path)
    Replaying.seen = {}
    first, _, _ = e.render(transport=Replaying(tmp_path / 'provider'),
                           evaluator=FixtureEvaluator(script={('s1', 'motion'): [{'action:s1': 'FAIL'}, {}]}))
    child = motion(first)
    assert child.prompt_provenance['mode'] == 'patched'
    return e, child


def test_repaired_child_is_never_served_for_the_parent_identity(repaired):
    e, child = repaired
    cache = json.loads(next(e.work.rglob('production.json')).read_text(encoding='utf-8'))
    patched = [a for a in cache['assets'] if (a.get('prompt_provenance') or {}).get('mode') == 'patched']
    assert [a['cache_key'] for a in patched] == [child.cache_key]
    # Restart where the parent prompt now passes: the parent identity must yield parent bytes, not the patch.
    again, _, _ = e.render(evaluator=FixtureEvaluator())
    m = motion(again)
    assert m.sha256 != child.sha256 and m.prompt_provenance['mode'] != 'patched'
    assert m.cache_key != child.cache_key


def test_restart_reaching_the_same_repair_reuses_the_child_with_its_provenance(repaired):
    e, child = repaired
    transport = Replaying(e.root / 'provider')
    again, _, _ = e.render(transport=transport,
                           evaluator=FixtureEvaluator(script={('s1', 'motion'): [{'action:s1': 'FAIL'}, {}]}))
    m = motion(again)
    assert m.sha256 == child.sha256 and m.cache_key == child.cache_key
    p = m.prompt_provenance
    assert p['mode'] == 'patched' and p['media_sha256'] == child.sha256
    assert p['patch'] and p['defect_ids'] == child.prompt_provenance['defect_ids'] == ['action:s1']
    assert p['selection']['keep'] == 'child'
    # the child itself was not regenerated: no motion request carried the repaired prompt again
    assert sum(1 for ep, a in transport.calls if 'video' in ep) == 1


def test_repaired_key_binds_parent_key_and_repaired_prompt():
    class R:
        def __init__(self, text):
            self.compiled = type('C', (), {'prompt_text': text, 'endpoint': 'e', 'parameters': {'d': 5}})()
        def cache_identity(self): return {'compiled': 'c-' + self.compiled.prompt_text, 'profile': 1, 'schema': 2,
                                          'template': 3, 'compiler': 4, 'verification': object()}
    a, b = repaired_cache_key('k1', R('p')), repaired_cache_key('k1', R('q'))
    assert a != b != 'k1' and repaired_cache_key('k2', R('p')) != a and repaired_cache_key(None, R('p')) is None
    assert a == fingerprint({'repair_of': 'k1', 'endpoint': 'e', 'parameters': {'d': 5}, 'prompt': 'p',
                             'profile': 1, 'schema': 2, 'template': 3, 'compiler': 4})
