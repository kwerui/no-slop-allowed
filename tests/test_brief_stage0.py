"""Brief Stage 0 (Louis Vuitton spec): validates the spec against the real brief bytes and the measurable camera
vocabulary, bounds the exposure per phase, blocks live work before any provider object exists, refuses references
that are not approved for the purpose, and rehearses offline through production `_generate`, the Core asset
evaluator and a negative control with a paid=False fake. Nothing here calls a real provider."""
import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from creative.experiments import brief_stage0 as bs
from creative.experiments import quality_pilot as qp
from creative.provider_schema import validate_arguments

SPEC = Path(bs.__file__).with_name("lv-stage0-spec.json")
AUTH = {"SLON_PAID_AUTHORIZED": "1", "SLON_UPLOADS_AUTHORIZED": "1", "SLON_MAX_SPEND_USD": "500",
        "SLON_MAX_REQUESTS": "2000", "FAL_KEY": "test-presence-only"}


@pytest.fixture(autouse=True)
def no_real_transport(monkeypatch):
    import core.providers

    class Forbidden:
        def __init__(self, *a, **k):
            raise AssertionError("a real provider transport must never be constructed in these tests")
    monkeypatch.setattr(core.providers, "FalTransport", Forbidden)


def spec_copy(tmp_path, mutate):
    data = json.loads(SPEC.read_text(encoding="utf-8"))
    mutate(data)
    p = tmp_path / "spec.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def references(tmp_path, ids=("lv-trunk", "lv-bag", "lv-leather", "lv-shoe"), uses=("rehearsal",), **override):
    from PIL import Image
    rows = []
    for n, rid in enumerate(ids):
        p = tmp_path / f"{rid}.png"
        Image.new("RGB", (512, 288), (40 + 50 * n, 60, 30)).save(p)
        rows.append({"id": rid, "path": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                     "approval": "approved", "allowed_uses": list(uses), "license": "TEST placeholder",
                     "provenance": "generated in test", **override})
    m = tmp_path / "references.json"
    m.write_text(json.dumps(rows), encoding="utf-8")
    return m


def prices(tmp_path, spec):
    entry = {"basis": qp.PRICE_BASIS, "evidence": "TEST FIXTURE, not a real price", "checked_on": "2026-12-03"}
    ep = bs.endpoints(spec, list(spec["motion_routes"]))
    routes = [ep["keyframe"], *ep["motion"].values(), ep["vlm"], ep["ocr"]]
    data = {"schema": "unflat.pilot-prices/1",
            "routes": {**{r: {**entry, "usd": 0.5} for r in routes}, "upload": {**entry, "usd": 0}}}
    p = tmp_path / "prices.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_lv_spec_binds_the_original_brief_and_every_route_matches_its_pinned_schema():
    spec = bs.load_spec(SPEC)
    assert spec["brief_path"] == "briefs/hidden/louis-vuitton.md"
    assert spec["delivery"] == {"duration_s": 30, "aspect_ratio": "16:9", "width": 1920, "height": 1080,
                                "fps": "30/1", "shots": "6-8"}
    assert 6 <= len(spec["items"]) <= 8 and 26 <= sum(i["duration_s"] for i in spec["items"]) <= 30
    for route in [spec["keyframe_route"], *spec["motion_routes"].values()]:
        args = {**route["arguments"], "prompt": "p",
                route["reference_field"]: ["https://fal.media/x.png"] if route["reference_field"].endswith("s")
                else "https://fal.media/x.png"}
        validate_arguments(route["endpoint"], args, required=True)
        assert route["arguments"].get("generate_audio", False) is False   # soundtrack is the approved music only


def test_brief_hash_ignores_crlf_but_not_content(tmp_path):
    a, b, c = tmp_path / "a.md", tmp_path / "b.md", tmp_path / "c.md"
    a.write_bytes(b"# X\nline\n"); b.write_bytes(b"# X\r\nline\r\n"); c.write_bytes(b"# X\nlinE\n")
    assert bs.brief_sha256(a) == bs.brief_sha256(b) != bs.brief_sha256(c)
    with pytest.raises(ValueError, match="brief_sha256"):
        bs.load_spec(spec_copy(tmp_path, lambda d: d.update(brief_sha256="0" * 64)))


def test_unmeasurable_camera_and_short_route_are_refused(tmp_path):
    with pytest.raises(ValueError, match="measurable"):
        bs.load_spec(spec_copy(tmp_path, lambda d: d["items"][0].update(camera="dreamy float")))
    with pytest.raises(ValueError, match="shorter"):
        bs.load_spec(spec_copy(tmp_path, lambda d: d["motion_routes"]["veo-3.1"]["arguments"].update(duration="4s")))


def test_phase_manifests_bound_exposure_and_block_without_prices_or_credentials():
    a = bs.manifest(SPEC, phase="A", env={})
    assert a["items"] == ["trunk-open", "bag-walk", "atelier-stitch"] and len(a["motion_labels"]) == 3
    gen = {r["route"]: r["requests"] for r in a["exposure"]["items"] if r["kind"] == "generation"}
    assert sum(gen.values()) == 3 + 9 and a["state"] == "BLOCKED"
    assert any("FAL_KEY" in b for b in a["blockers"]) and any("unverified price" in b for b in a["blockers"])
    with pytest.raises(ValueError, match="chosen after phase A"):
        bs.manifest(SPEC, phase="B", env={})
    b = bs.manifest(SPEC, phase="B", routes=["veo-3.1"], env={})
    assert len(b["items"]) == 4 and b["exposure"]["requests_bound"] < a["exposure"]["requests_bound"]


def test_priced_and_authorized_phase_a_is_admissible(tmp_path):
    spec = bs.load_spec(SPEC)
    m = bs.manifest(SPEC, phase="A", prices_path=prices(tmp_path, spec), env=AUTH)
    assert m["state"] == "ADMISSIBLE" and m["exposure"]["usd_bound"] > 0


def test_references_must_be_approved_for_the_purpose_and_complete(tmp_path):
    refs = references(tmp_path)
    assert set(bs.load_references(refs, {"lv-bag"}, purpose="rehearsal")) == {"lv-trunk", "lv-bag", "lv-leather",
                                                                             "lv-shoe"}
    with pytest.raises(ValueError, match="approved"):
        bs.load_references(refs, {"lv-bag"}, purpose="production")
    with pytest.raises(ValueError, match="missing: lv-shoe"):
        bs.load_references(references(tmp_path, ids=("lv-bag",)), {"lv-bag", "lv-shoe"}, purpose="rehearsal")
    with pytest.raises(ValueError, match="license"):
        bs.load_references(references(tmp_path, license=""), {"lv-bag"}, purpose="rehearsal")


def test_live_run_stops_before_any_transport(tmp_path):
    with pytest.raises(qp.PilotBlocked, match="blocked before any provider object"):
        asyncio.run(bs.run(tmp_path / "out", spec_path=SPEC, references_path=references(tmp_path, uses=("production",)),
                           phase="A", env={}))
    assert not (tmp_path / "out").exists()


def test_offline_rehearsal_keeps_every_clip_and_rejects_the_negative_control(tmp_path):
    r = asyncio.run(bs.run(tmp_path / "out", spec_path=SPEC, references_path=references(tmp_path),
                           items=["trunk-open", "bag-walk"], routes=["veo-3.1", "kling-v4"], offline=True))
    assert r["mode"] == "OFFLINE_REHEARSAL" and r["paid_transport"] is False and r["admitted_requests"] == 0
    assert r["spend"]["total_conservative_usd"] == 0
    assert r["attempts"] <= r["manifest"]["exposure"]["requests_bound"]
    for item_id, entry in r["items"].items():
        assert entry["keyframe"]["states"][f"identity@{item_id}"] == "PASS"
        for lb in ("veo-3.1", "kling-v4"):
            clip = entry["motion"][lb]
            assert clip["generated"] and len(clip["sha256"]) == 64 and clip["states"]   # kept even when refused
            assert clip["machine_pass"] == (clip["error"] is None and all(v == "PASS" for v in clip["states"].values()))
    assert r["negative_control"]["rejected"] is True and r["negative_control"]["item_id"] == "trunk-open"
    assert r["qualification_drafts"] == [] and r["claims"] == "none" and r["status"] == "OFFLINE_REHEARSAL_PASSED"
    with pytest.raises(ValueError, match="new output directory"):
        asyncio.run(bs.run(tmp_path / "out", spec_path=SPEC, references_path=references(tmp_path),
                           items=["trunk-open"], routes=["kling-v4"], offline=True))
