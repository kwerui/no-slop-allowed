"""Quality-first pilot launcher: blocks without verified prices/authorization before any provider object exists,
uses Core live admission, and rehearses Stage 0 offline through production `_generate` and the Core asset
evaluator with a paid=False fake. Nothing here calls a real provider."""
import asyncio
import json

import pytest

from creative.experiments import quality_pilot as qp

ROUTES = ("fal-ai/flux-2/edit", "fal-ai/kling-video/v2.5-turbo/pro/image-to-video", "openrouter/router/vision",
          "fal-ai/florence-2-large/ocr", "upload")
AUTH = {"SLON_PAID_AUTHORIZED": "1", "SLON_UPLOADS_AUTHORIZED": "1", "SLON_MAX_SPEND_USD": "5",
        "SLON_MAX_REQUESTS": "200", "FAL_KEY": "test-presence-only"}


@pytest.fixture(autouse=True)
def no_real_transport(monkeypatch):
    import core.providers

    class Forbidden:
        def __init__(self, *a, **k):
            raise AssertionError("a real provider transport must never be constructed in these tests")
    monkeypatch.setattr(core.providers, "FalTransport", Forbidden)


def prices(tmp_path, **override):
    entry = {"basis": qp.PRICE_BASIS, "evidence": "TEST FIXTURE, not a real price", "checked_on": "2026-12-03"}
    data = {"schema": "unflat.pilot-prices/1", "routes": {r: {**entry, "usd": 0 if r=='upload' else 0.05} for r in ROUTES}}
    data["routes"].update(override)
    p = tmp_path / "prices.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_manifest_blocks_every_unverified_price_and_missing_authorization():
    m = qp.manifest(None, env={})
    s0 = m["stage0"]
    assert s0["state"] == "BLOCKED" and s0["exposure"]["usd_bound"] is None
    for route in ROUTES:
        assert any(route in b for b in s0["blockers"])
    assert any("SLON_PAID_AUTHORIZED" in b for b in s0["blockers"]) and any("FAL_KEY" in b for b in s0["blockers"])
    kinds = {(i["kind"], i["route"]) for i in s0["exposure"]["items"]}
    assert ("upload", "upload") in kinds and ("evaluation", "openrouter/router/vision") in kinds


def test_complete_prices_and_authorization_admit_stage0_but_never_stage1(tmp_path):
    m = qp.manifest(prices(tmp_path), env=AUTH)
    s0, s1 = m["stage0"], m["stage1"]
    assert s0["state"] == "ADMISSIBLE" and s0["blockers"] == []
    gen = {i["route"]: i["requests"] for i in s0["exposure"]["items"] if i["kind"] == "generation"}
    assert gen == {ROUTES[0]: 1, ROUTES[1]: 1}
    assert s0["exposure"]["usd_bound"] == pytest.approx(0.05 * (s0["exposure"]["requests_bound"]-46))
    assert s1["state"] == "BLOCKED" and any("validate_paid_routes" in b for b in s1["blockers"])
    assert any("SLON_CREATIVE_CONFIG" in b for b in s1["blockers"])


def test_paid_storage_cannot_be_admitted_without_gateway_money_accounting(tmp_path):
    source=prices(tmp_path,upload={'usd':.01,'basis':qp.PRICE_BASIS,'evidence':'OFFLINE TEST','checked_on':'2026-12-03'})
    assert any("Positive upload pricing" in reason for reason in qp.manifest(source,env=AUTH)['stage0']['blockers'])


@pytest.mark.parametrize("env, match", [({}, "blocked before any provider object"),
                                        ({**AUTH, "SLON_MAX_SPEND_USD": "0.10"}, "Core live admission refused")])
def test_live_stage0_stops_before_any_transport(tmp_path, env, match):
    with pytest.raises(qp.PilotBlocked, match=match):
        asyncio.run(qp.stage0(tmp_path / "out", prices_path=prices(tmp_path), env=env))
    assert not (tmp_path / "out").exists()


def test_price_file_requires_basis_evidence_and_finite_usd(tmp_path):
    with pytest.raises(ValueError, match="basis"):
        qp.load_prices(prices(tmp_path, upload={"usd": 0}))
    with pytest.raises(ValueError, match="finite"):
        qp.load_prices(prices(tmp_path, upload={"usd": float("nan"), "basis": qp.PRICE_BASIS, "evidence": "x",
                                                "checked_on": "d"}))


def test_stage0_offline_rehearsal_runs_production_generation_core_evaluation_and_negative_control(tmp_path):
    r = asyncio.run(qp.stage0(tmp_path / "out", offline=True))
    assert r["mode"] == "OFFLINE_REHEARSAL" and r["paid_transport"] is False
    assert r["spend"]["total_conservative_usd"] == 0 and r["admitted_requests"] == 0
    assert r["keyframe"]["actual_model"] == "fake:fal-ai/flux-2/edit"
    assert r["keyframe"]["states"]["identity@s2"] == "PASS"
    assert r["clip"] is not None and r["clip"]["actual_model"].startswith("fake:fal-ai/kling")
    # the clip's own evidence is retained even when production refuses it (no ex-post selection)
    assert r["stopped"] is None or "required asset check" in r["stopped"]
    assert r["negative_control"]["rejected"] is True
    assert r["qualification_draft"] is None and r["qualification_drafts"] == {} and r["claims"] == "none"
    assert r["status"] == ("FAILED" if r["stopped"] else "OFFLINE_REHEARSAL_PASSED")
    assert len(r["manifest"]["stage0"]["exposure"]["items"]) >= 5
    assert (tmp_path / "out" / "stage0-report.json").is_file()
    with pytest.raises(ValueError, match="new output directory"):
        asyncio.run(qp.stage0(tmp_path / "out", offline=True))


def test_stage0_cli_surfaces_failed_gate_status(tmp_path, monkeypatch, capsys):
    async def failed(*args, **kwargs):
        return {"status": "FAILED", "negative_control": {"rejected": False}}
    monkeypatch.setattr(qp, "stage0", failed)
    assert qp.main(["stage0", "--offline", "--out", str(tmp_path/"out")]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "FAILED"
