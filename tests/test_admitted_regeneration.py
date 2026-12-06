"""LV run4 a_s1:keyframe: an approved still keyframe failed art direction and was explicitly admitted for a
targeted regeneration. The launcher quoted the new keyframe, but production's own resume admission still counted
the stage as cached (stale video-era a_s1 keyframes in production.json) and as a free replay (saved
`creative.keyframe:a_s1` answers), so the new still prompt hit the guard "Resume admission excluded cached
a_s1:keyframe but its cache entry no longer matches". An admitted stage must be neither cached nor free."""
import asyncio
import json

from core.providers import ProviderGateway, SpendingPolicy
from creative.experiments.resume_edited_cut import reconcile_cache
from creative.production import _cached_stages
from tests.test_w1_contracts import AUTH, Paid


class _Once(Paid):
    async def result(self, endpoint, rid):
        return {"output": "{}"}


class _NoNetwork(Paid):
    async def submit(self, *a, **k):
        raise AssertionError("network must not be used")


def test_admitted_stage_is_not_a_free_replay_but_exact_ids_still_replay(tmp_path):
    path = tmp_path / "j.jsonl"
    asyncio.run(ProviderGateway(_Once(), spending=SpendingPolicy(**AUTH), journal=path).call(
        "fal-ai/x", {"prompt": "old"}, operation="creative.keyframe:a_s1", cost_estimate_usd=.06, logical_id="K1"))
    gw = ProviderGateway(_NoNetwork(), spending=SpendingPolicy(**AUTH), journal=path)
    assert "creative.keyframe:a_s1" in gw.persisted_operations()
    gw.regeneration_admitted = frozenset({"creative.keyframe:a_s1"})
    assert "creative.keyframe:a_s1" not in gw.persisted_operations()
    again = asyncio.run(gw.call("fal-ai/x", {"prompt": "old"}, operation="creative.keyframe:a_s1",
                                cost_estimate_usd=.06, logical_id="K1"))
    assert again.status == "succeeded"                      # the exact saved request is still served at $0


def test_reconciled_cache_no_longer_counts_the_admitted_stage_and_records_what_moved(tmp_path):
    img = tmp_path / "k.png"
    img.write_bytes(b"png")
    import hashlib
    sha = hashlib.sha256(b"png").hexdigest()
    row = lambda sid, aid: {"asset_id": aid, "shot_id": sid, "stage": "keyframe", "validation": "PASS",
                            "cache_key": "c", "reference_hashes": [], "uri": str(img), "sha256": sha}
    cache = tmp_path / "production.json"
    cache.write_text(json.dumps({"assets": [row("a_s1", "old"), row("a_s1b", "kept")], "other": 1}))
    shot = lambda sid: type("S", (), {"shot_id": sid, "modality": "generated_still"})()
    generated, refs = [shot("a_s1"), shot("a_s1b")], {"a_s1": [], "a_s1b": []}
    assert _cached_stages(cache_path=cache, generated=generated, refs_by_shot=refs) == [
        ("a_s1", "keyframe"), ("a_s1b", "keyframe")]
    receipt = reconcile_cache(cache, {("a_s1", "keyframe")})
    assert _cached_stages(cache_path=cache, generated=generated, refs_by_shot=refs) == [("a_s1b", "keyframe")]
    doc, moved = json.loads(cache.read_text()), json.loads(receipt.read_text())
    assert doc["other"] == 1 and [a["asset_id"] for a in doc["assets"]] == ["kept"]
    assert [a["asset_id"] for a in moved["superseded_assets"]] == ["old"] and moved["cache_sha256_before"]
    assert reconcile_cache(cache, {("a_s1", "keyframe")}) is None      # idempotent: nothing left to move
