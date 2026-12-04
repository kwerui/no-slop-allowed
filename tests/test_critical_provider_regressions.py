"""Critical provider regressions. Local fake transports only."""
import asyncio
from pathlib import Path

from core.providers import ProviderGateway, SpendingPolicy
from tests.test_w1_contracts import Paid


def test_inflight_charge_is_counted_once(tmp_path):
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()

        class Blocking(Paid):
            async def result(self, endpoint, request_id):
                if request_id == "rid1":
                    entered.set()
                    await release.wait()
                return await super().result(endpoint, request_id)

        transport = Blocking()
        gw = ProviderGateway(transport, spending=SpendingPolicy(
            paid_authorized=True, max_total_usd=1.0), journal=tmp_path / "journal")
        first = asyncio.create_task(gw.call("test", {}, operation="first",
                                           cost_estimate_usd=.6, timeout_s=5))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            assert abs(gw.spent_usd() - .6) < 1e-9
            assert gw.spend_breakdown()["reserved_usd"] == 0
            second = await gw.call("test", {}, operation="second",
                                   cost_estimate_usd=.4, timeout_s=2)
            assert second.ok
        finally:
            release.set()
            await first

    asyncio.run(exercise())


def test_upload_uses_verified_snapshot_not_mutable_source(tmp_path):
    source = tmp_path / "reference.png"
    source.write_bytes(b"approved")
    seen = []

    class Mutating(Paid):
        async def upload(self, path):
            source.write_bytes(b"unapproved")
            seen.append(Path(path).read_bytes())
            source.write_bytes(b"approved")
            return "https://cdn.example/reference"

    gw = ProviderGateway(Mutating(), spending=SpendingPolicy(
        paid_authorized=True, uploads_authorized=True), journal=tmp_path / "journal")
    result = asyncio.run(gw.upload(source, operation="reference"))
    assert result.ok and seen == [b"approved"]
    assert not list(tmp_path.glob("unflat-upload-*"))


def test_changed_source_while_waiting_for_upload_lock_is_refused(tmp_path):
    source = tmp_path / "reference.png"
    source.write_bytes(b"approved")
    import hashlib
    digest = hashlib.sha256(b"approved").hexdigest()
    seen = []

    class Recording(Paid):
        async def upload(self, path):
            seen.append(path)
            return "https://cdn.example/reference"

    async def exercise():
        gw = ProviderGateway(Recording(), spending=SpendingPolicy(
            paid_authorized=True, uploads_authorized=True), journal=tmp_path / "journal")
        lock = gw._flight("upload:" + digest)
        async with lock:
            pending = asyncio.create_task(gw.upload(source, operation="reference",
                                                   expected_sha256=digest))
            await asyncio.sleep(0)
            source.write_bytes(b"unapproved")
        result = await pending
        assert not result.ok and not seen

    asyncio.run(exercise())


def test_journal_failure_blocks_new_upload(tmp_path):
    source = tmp_path / "reference.png"
    source.write_bytes(b"approved")
    seen = []

    class Recording(Paid):
        async def upload(self, path):
            seen.append(path)
            return "https://cdn.example/reference"

    gw = ProviderGateway(Recording(), spending=SpendingPolicy(
        paid_authorized=True, uploads_authorized=True), journal=tmp_path / "journal")
    gw.journal_failure = "disk full"
    result = asyncio.run(gw.upload(source, operation="reference"))
    assert result.status == "skipped_unauthorized" and not seen
