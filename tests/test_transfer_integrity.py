"""BUG-26: the exact bytes encoded or uploaded at the transfer boundary are hash-verified, for approved references
and for the generated motion anchor alike. Local files and fakes only, $0."""
import asyncio
import hashlib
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
