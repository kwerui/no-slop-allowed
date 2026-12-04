"""BUG-26: the exact bytes encoded or uploaded at the transfer boundary are hash-verified, for approved references
and for the generated motion anchor alike. Local files and fakes only, $0."""
import asyncio
import hashlib
import time
from types import SimpleNamespace

import pytest

from core.providers import ProviderGateway, SpendingPolicy
from core.schemas import MediaAsset
from creative.production import _reference_payload
from tests.test_w1_contracts import AUTH, Paid

PNG = b"\x89PNG\r\n\x1a\n" + b"approved-bytes"
SWAPPED = b"\x89PNG\r\n\x1a\n" + b"other-bytes!!!"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def test_reference_swapped_after_locking_is_never_encoded(tmp_path):
    f = tmp_path / "ref.png"; f.write_bytes(PNG)
    ref = SimpleNamespace(uri=str(f), sha256=sha(PNG))
    assert _reference_payload([ref], allow_reference_upload=True)[0].startswith("data:image/png;base64,")
    f.write_bytes(SWAPPED)                              # replaced after locked_references verified it
    with pytest.raises(ValueError, match="changed"):
        _reference_payload([ref], allow_reference_upload=True)


def test_motion_anchor_bytes_are_verified_against_the_accepted_keyframe(tmp_path):
    f = tmp_path / "key.png"; f.write_bytes(SWAPPED)
    anchor = MediaAsset(stage="keyframe", uri=str(f), sha256=sha(PNG), actual_media_type="image")
    with pytest.raises(ValueError, match="changed"):
        _reference_payload([anchor], allow_reference_upload=True)
    unbound = MediaAsset(stage="keyframe", uri=str(f), sha256=None, actual_media_type="image")
    with pytest.raises(ValueError, match="changed|hash"):
        _reference_payload([unbound], allow_reference_upload=True)


def test_upload_whose_bytes_change_in_transfer_is_not_bound_to_the_digest(tmp_path):
    f = tmp_path / "frame.png"; f.write_bytes(PNG)

    class Mutating(Paid):
        async def upload(self, path):
            open(path, "wb").write(SWAPPED)               # the bytes actually sent differ from the ones hashed
            return "https://cdn/x"
    path = tmp_path / "j.jsonl"
    gw = ProviderGateway(Mutating(), spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=path)
    r = asyncio.run(gw.upload(f, operation="eval.upload"))
    assert not r.ok and "changed" in (r.error or "")
    # neither this gateway nor a restarted one may serve that URL as the original bytes
    f.write_bytes(PNG)
    again = ProviderGateway(Paid(), spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=path)
    r2 = asyncio.run(again.upload(f, operation="eval.upload"))
    assert not (r2.ok and r2.output.get("reused"))


def test_expected_digest_mismatch_is_refused_before_transfer(tmp_path):
    f = tmp_path / "frame.png"; f.write_bytes(SWAPPED)
    t = Paid()
    called = []
    async def up(path): called.append(path); return "https://cdn/x"
    t.upload = up
    gw = ProviderGateway(t, spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=tmp_path / "j.jsonl")
    r = asyncio.run(gw.upload(f, operation="eval.upload", expected_sha256=sha(PNG)))
    assert not r.ok and not called
    ok = asyncio.run(gw.upload(f, operation="eval.upload", expected_sha256=sha(SWAPPED)))
    assert ok.ok and called


def test_upload_verification_spends_the_original_transfer_allowance(tmp_path, monkeypatch):
    from core import providers

    source = tmp_path / "frame.png"
    source.write_bytes(PNG)
    transport = Paid()
    transmitted = []

    async def upload(snapshot):
        transmitted.append(snapshot)
        return "https://cdn/x"

    transport.upload = upload
    original = providers._file_digest

    def slow_post_transfer(path, deadline=None):
        if transmitted:
            time.sleep(.35)
        return original(path, deadline)

    monkeypatch.setattr(providers, "_file_digest", slow_post_transfer)
    kwargs = dict(spending=SpendingPolicy(**AUTH, uploads_authorized=True), journal=tmp_path / "j.jsonl")
    gateway = ProviderGateway(transport, **kwargs)
    result = asyncio.run(gateway.upload(source, operation="eval.upload", timeout_s=.2))
    assert len(transmitted) == 1 and result.status == "unknown" and not result.output
    monkeypatch.setattr(providers, "_file_digest", original)
    restarted = ProviderGateway(transport, **kwargs)
    repeat = asyncio.run(restarted.upload(source, operation="eval.upload", timeout_s=.5))
    assert repeat.status == "unknown" and len(transmitted) == 1


def test_parallel_uploads_cannot_overrun_the_last_request_slot(tmp_path):
    sources = [tmp_path / "a.png", tmp_path / "b.png"]
    for source, body in zip(sources, (PNG, SWAPPED)):
        source.write_bytes(body)
    transport = Paid()
    sent = []

    async def upload(path):
        sent.append(path)
        await asyncio.sleep(.05)
        return "https://cdn/x"

    transport.upload = upload
    gateway = ProviderGateway(transport,
        spending=SpendingPolicy(**{**AUTH, "max_requests": 1}, uploads_authorized=True),
        journal=tmp_path / "j.jsonl")

    async def run():
        return await asyncio.gather(*(gateway.upload(source, operation="eval.upload") for source in sources))

    assert {result.status for result in asyncio.run(run())} == {"succeeded", "skipped_budget"}
    assert len(sent) == gateway.admitted_requests == 1
