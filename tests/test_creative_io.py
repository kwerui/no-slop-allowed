"""Offline I/O regressions; fake transfers are not generation capability evidence."""
import asyncio
import sys
from pathlib import Path

import pytest

from core.deadline import Deadline
from creative import media


def test_cr_009_provider_cannot_request_arbitrary_local_file(tmp_path):
    source = tmp_path / 'private-local-file.txt'
    source.write_bytes(b'PRIVATE_TEST_FIXTURE')
    with pytest.raises(ValueError, match='local|HTTPS'):
        asyncio.run(media.materialize(str(source), tmp_path / 'copied.png', deadline=Deadline.after(5)))
    assert not (tmp_path / 'copied.png').exists()


def test_cr_007_media_download_uses_shared_streaming_fetch(tmp_path, monkeypatch):
    from core import fetch
    calls = []
    def fake_fetch(url, dst, **kw):
        calls.append((url, kw))
        Path(dst).write_bytes(b'OFFLINE_TRANSFER_FIXTURE')
    async def forbid_buffering(*a, **kw):
        raise AssertionError('media must not buffer the entire HTTP response')
    monkeypatch.setattr(fetch, 'fetch', fake_fetch)
    monkeypatch.setattr(media, 'fetch_bytes', forbid_buffering)
    target = tmp_path / 'result.mp4'
    asyncio.run(media.materialize('https://approved.example/media.mp4', target,
        deadline=Deadline.after(5), allowed_hosts=('approved.example',)))
    assert target.read_bytes() == b'OFFLINE_TRANSFER_FIXTURE'
    assert calls[0][1]['max_bytes'] == 256 * 1024 * 1024
    assert calls[0][1]['allowed_hosts'] == ('approved.example',)


def test_cr_003_media_process_uses_shared_bounded_worker_and_process(tmp_path, monkeypatch):
    from core import procs
    calls = []
    def fake_run(args, **kw):
        calls.append((args, kw))
        return procs.ProcResult(args=args, returncode=0, stdout=b'SHARED_PROCESS_FIXTURE')
    monkeypatch.setattr(procs, 'run_bounded', fake_run)
    out = asyncio.run(media.process([sys.executable, '-c', 'print("OLD_PROCESS")'], 5))
    assert out == b'SHARED_PROCESS_FIXTURE'
    assert calls[0][1]['timeout_s'] == 5


def test_cr_009_local_fixture_requires_explicit_resolved_root(tmp_path):
    allowed = tmp_path / 'allowed'
    allowed.mkdir()
    inside = allowed / 'fixture.png'
    inside.write_bytes(b'LOCAL_FIXTURE_ONLY')
    outside = tmp_path / 'private.txt'
    outside.write_bytes(b'UNRELATED_PRIVATE_FIXTURE')
    target = tmp_path / 'result.png'
    asyncio.run(media.materialize(str(inside), target, deadline=Deadline.after(5),
        allowed_local_roots=(allowed,)))
    assert target.read_bytes() == inside.read_bytes()
    with pytest.raises(ValueError, match='Unapproved local'):
        asyncio.run(media.materialize(str(outside), target, deadline=Deadline.after(5),
            allowed_local_roots=(allowed,)))
    assert target.read_bytes() == inside.read_bytes()


@pytest.mark.parametrize('uri', ['file:///private', 'http://unapproved.test/a',
    'ftp://unapproved.test/a', 'data:image/png;base64,AA', 'https://u:p@approved.example/a'])
def test_cr_009_protocols_and_credentials_are_rejected(tmp_path, uri):
    with pytest.raises(ValueError):
        asyncio.run(media.materialize(uri, tmp_path/'result', deadline=Deadline.after(5),
            allowed_hosts=('approved.example',), allowed_local_roots=(tmp_path,)))


def test_cr_003_worker_limit_cannot_be_bypassed_by_media_io(monkeypatch):
    from core import modules
    monkeypatch.setattr(modules, 'MAX_LIVE', 0)
    called = []
    with pytest.raises(modules.TooManyAbandonedCalls):
        asyncio.run(media.offload(lambda: called.append(True), deadline=Deadline.after(5), operation='fixture'))
    assert not called


def test_cr_021_failed_json_publication_preserves_valid_cache(tmp_path, monkeypatch):
    target = tmp_path / 'cache.json'
    target.write_text('{"assets":[]}', encoding='utf-8')
    before = target.read_bytes()
    with pytest.raises(ValueError):
        media.write_json(target, {'invalid': float('nan')})
    assert target.read_bytes() == before
    assert list(tmp_path.iterdir()) == [target]
    def fail_publish(*a, **kw):
        raise OSError('OFFLINE simulated publication failure')
    monkeypatch.setattr(media, 'publish', fail_publish)
    with pytest.raises(OSError):
        media.write_json(target, {'assets': ['new']})
    assert target.read_bytes() == before
    assert list(tmp_path.iterdir()) == [target]


def test_cr_008_streamed_copy_refuses_source_alias_and_preserves_hash(tmp_path):
    from core.fileops import SourceAliasError
    source = tmp_path / 'source.bin'
    source.write_bytes(b'AUTHORED_FIXTURE' * 100000)
    before = media.digest(source)
    with pytest.raises(SourceAliasError):
        media.copy_local(source, source, deadline=Deadline.after(5))
    target = tmp_path / 'copy.bin'
    media.copy_local(source, target, deadline=Deadline.after(5))
    assert media.digest(target) == media.digest(source) == before
    target.write_bytes(b'PREVIOUS_VALID_DESTINATION')
    with pytest.raises(ValueError, match='hash mismatch'):
        media.copy_local(source, target, deadline=Deadline.after(5), expected_sha256='0'*64)
    assert target.read_bytes() == b'PREVIOUS_VALID_DESTINATION'


def test_cr_003_process_failure_is_explicit_and_redacted(monkeypatch):
    from core import procs
    monkeypatch.setattr(procs, 'run_bounded', lambda args, **kw:
        procs.ProcResult(args=args, returncode=1, stderr=b'https://secret.invalid/?credential=SECRET'))
    with pytest.raises(ValueError, match='Media command failed') as exc:
        asyncio.run(media.process([sys.executable, '-c', 'pass'], 5))
    assert 'SECRET' not in str(exc.value)
