"""BUG-07: a torn JSONL journal tail is recovered before the next append, its bytes kept as evidence.
BUG-08: restart reconciliation never waits past the deadline, and every provider operation gets the time
actually left when it starts. Local fake transports only (no network, no paid work)."""
import asyncio
import subprocess
import sys
import time

import pytest

from core.deadline import Deadline
from core.entry import exclusive_pilot
from core.providers import ProviderGateway, SpendingPolicy
from core.schemas import ProviderAttempt
from tests.test_w1_contracts import AUTH, Paid


def go(coro):
    return asyncio.run(coro)


def done(lid, rid):
    return ProviderAttempt(logical_id=lid, operation='op', endpoint='fal-ai/x', state='failed',
                           provider_request_id=rid, duration_ms=10).model_dump_json()


# ── BUG-07 ───────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('tail', ['{"attempt_id": "att_torn", "logical_id": "L', ''])
def test_torn_tail_is_quarantined_before_the_next_append(tmp_path, tail):
    """A crash mid-append leaves either a partial record or a complete record without its newline; the next
    append must not fuse onto it, and a later restart must still load the journal."""
    journal = tmp_path / 'journal.jsonl'
    complete = done('L0', 'r0')
    raw = complete + '\n' + tail if tail else complete          # '' = only the trailing newline was lost
    journal.write_text(raw, encoding='utf-8')
    gw = ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH), journal=journal)
    assert go(gw.call('fal-ai/x', {'p': 1}, operation='op', timeout_s=1, cost_estimate_usd=0.5, logical_id='L1')).ok
    again = ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH), journal=journal)   # must not raise
    assert {'L0', 'L1'} <= set(again._logical) and again._logical['L1'].state == 'succeeded'
    assert journal.read_text(encoding='utf-8').endswith('\n')
    torn = sorted(tmp_path.glob('journal.jsonl.torn-*'))
    if tail:
        assert [p.read_text(encoding='utf-8') for p in torn] == [tail]     # the evidence, byte for byte
    else:
        assert torn == []                                                 # a valid record is kept, not moved


def test_corruption_before_the_tail_still_refuses_a_paid_restart(tmp_path):
    journal = tmp_path / 'journal.jsonl'
    journal.write_text('{"broken\n' + done('L0', 'r0') + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match='corrupt'):
        ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH), journal=journal)
    assert journal.read_text(encoding='utf-8').startswith('{"broken\n')    # untouched


# ── BUG-08 ───────────────────────────────────────────────────────────────────────────────────────
class Slow(Paid):
    def __init__(self, status_s=0.0, result_s=0.0):
        super().__init__(); self.status_s, self.result_s, self.statuses, self.results = status_s, result_s, 0, 0
    async def status(self, endpoint, rid):
        self.statuses += 1; await asyncio.sleep(self.status_s); return 'completed'
    async def result(self, endpoint, rid):
        self.results += 1; await asyncio.sleep(self.result_s); return await super().result(endpoint, rid)


def unknown_on_disk(tmp_path):
    journal = tmp_path / 'journal.jsonl'
    journal.write_text(ProviderAttempt(logical_id='L1', operation='op', endpoint='fal-ai/x', state='unknown',
                                       provider_request_id='rid1').model_dump_json() + '\n', encoding='utf-8')
    return journal


def test_zero_deadline_reconciliation_makes_no_provider_call(tmp_path):
    t = Slow(status_s=2.0)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH), journal=unknown_on_disk(tmp_path))
    deadline = Deadline.after(0.01); time.sleep(0.02)
    started = time.monotonic()
    r = go(gw.call('fal-ai/x', {'p': 1}, operation='op', deadline=deadline, cost_estimate_usd=0.5, logical_id='L1'))
    assert time.monotonic() - started < 0.5
    assert r.status == 'unknown' and t.statuses == t.results == t.submits == 0


def test_result_fetch_gets_only_the_time_left_after_the_status_check(tmp_path):
    t = Slow(status_s=0.6, result_s=0.8)
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH), journal=unknown_on_disk(tmp_path))
    deadline = Deadline.after(1.0)
    r = go(gw.call('fal-ai/x', {'p': 1}, operation='op', deadline=deadline, cost_estimate_usd=0.5, logical_id='L1'))
    assert deadline.remaining() > -0.15                       # never overran the deadline by the result wait
    assert r.status == 'unknown' and t.statuses == 1 and t.submits == 0


def test_emergency_request_id_is_recovered_before_new_paid_work(tmp_path):
    journal = tmp_path / 'journal.jsonl'
    att = ProviderAttempt(logical_id='recovery', operation='op', endpoint='fal-ai/x',
                          state='unknown', provider_request_id='durable-rid', cost_estimate_usd=.5)
    emergency = tmp_path / 'journal.jsonl.emergency'
    evidence = att.model_dump_json() + '\n'
    emergency.write_text(evidence, encoding='utf-8')
    transport = Slow()
    gw = ProviderGateway(transport, spending=SpendingPolicy(**AUTH), journal=journal)
    assert gw.open_requests[att.attempt_id].provider_request_id == 'durable-rid'
    assert gw.spend_breakdown()['unknown_outcome_usd'] == .5
    result = go(gw.call('fal-ai/x', {}, operation='op', logical_id='recovery', timeout_s=2))
    assert result.ok and transport.submits == 0 and transport.statuses == 1
    restarted = ProviderGateway(Slow(), spending=SpendingPolicy(**AUTH), journal=journal)
    assert restarted._logical['recovery'].state == 'succeeded'
    assert emergency.read_text(encoding='utf-8') == evidence


def test_pilot_lease_excludes_second_process_and_releases_on_exit(tmp_path):
    journal = tmp_path / 'journal.jsonl'
    child_code = ('import sys; from pathlib import Path; from core.entry import exclusive_pilot\n'
                  'with exclusive_pilot(Path(sys.argv[1])): print("acquired")')
    command = [sys.executable, '-c', child_code, str(journal)]
    with exclusive_pilot(journal):
        refused = subprocess.run(command, capture_output=True, text=True, timeout=20)
        assert refused.returncode and 'Another process owns' in refused.stderr
    acquired = subprocess.run(command, capture_output=True, text=True, timeout=20)
    assert not acquired.returncode and acquired.stdout.strip() == 'acquired'


def test_child_deadline_has_one_clock_read_and_keeps_expired_parent_end():
    times = iter((9.0, 11.0))
    parent = Deadline(10.0, clock=lambda: next(times))
    child = parent.child(30)
    assert child.end_monotonic == parent.end_monotonic
    assert child.expired()


def test_waiting_for_an_existing_logical_request_obeys_own_deadline():
    async def run():
        gw = ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH))
        async with gw._flight('in-flight'):
            result = await gw.call('fal-ai/x', {}, operation='op', logical_id='in-flight',
                                   deadline=Deadline.after(.03))
        assert result.status == 'unknown' and gw.admitted_requests == 0

    go(asyncio.wait_for(run(), .5))
