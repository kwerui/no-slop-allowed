"""REN-NEW-001 cache policy without ffmpeg or fake quality claims."""
import hashlib

import pytest

from rendering.probe_cache import AssetChangedDuringProbe, probe_source


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_same_verified_source_is_reused_but_changed_bytes_are_not(tmp_path):
    source = tmp_path/'source.mp4'
    source.write_bytes(b'fixture-v1')
    calls = []
    cache = {}
    def probe(path):
        calls.append('probe')
        return {'bytes': path.read_bytes()}
    def decode(path):
        calls.append('decode')
        return []
    def check():
        return probe_source(source, digest(source), cache=cache, probe=probe,
                            decode_errors=decode, hash_file=digest)
    assert check()[2] is False
    assert check()[2] is True
    assert calls == ['probe', 'decode']
    source.write_bytes(b'fixture-v2')
    assert check()[0]['bytes'] == b'fixture-v2'
    assert calls == ['probe', 'decode', 'probe', 'decode']


def test_failed_decode_is_not_cached_and_probe_only_does_not_certify_decode(tmp_path):
    source = tmp_path/'source.mp4'
    source.write_bytes(b'fixture')
    cache, calls = {}, []
    def probe(path):
        calls.append('probe')
        return 'metadata'
    def decode(path):
        calls.append('decode')
        return ['corrupt']
    kw = dict(cache=cache, probe=probe, decode_errors=decode, hash_file=digest)
    assert probe_source(source, digest(source), decode=False, **kw)[2] is False
    assert probe_source(source, digest(source), decode=False, **kw)[2] is True
    for _ in range(2):
        assert probe_source(source, digest(source), **kw)[1:] == (['corrupt'], False)
    assert calls == ['probe', 'probe', 'decode', 'probe', 'decode']


def test_source_changed_during_probe_is_not_cached(tmp_path):
    source = tmp_path/'source.mp4'
    source.write_bytes(b'fixture-v1')
    cache = {}
    def probe(path):
        path.write_bytes(b'fixture-v2')
        return 'metadata'
    with pytest.raises(AssetChangedDuringProbe):
        probe_source(source, digest(source), cache=cache, probe=probe,
                     decode_errors=lambda _: [], hash_file=digest)
    assert not cache


def test_distinct_paths_do_not_reuse_path_sensitive_probe(tmp_path):
    a, b = tmp_path/'a.mp4', tmp_path/'b.mp4'
    a.write_bytes(b'fixture'); b.write_bytes(b'fixture')
    cache = {}
    kw = dict(cache=cache, probe=lambda p: str(p), decode_errors=lambda _: [], hash_file=digest)
    assert probe_source(a, digest(a), **kw)[2] is False
    assert probe_source(b, digest(b), **kw)[2] is False
