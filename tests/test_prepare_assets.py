"""Asset pack: the evaluator probe gates everything; references and scores are hash-bound with provenance and
written in the CLI formats; the spend cap is enforced before any provider object. No real provider is called."""
import asyncio
import json
from pathlib import Path

import pytest

from creative.experiments import prepare_assets as pa

SPEC = Path(pa.__file__).with_name("lv-assets-spec.json")


class FakeTransport:
    paid = True
    supports_cancel = True
    label = "FAKE"

    def __init__(self, vlm_ok=True):
        self.calls, self.vlm_ok, self.n = [], vlm_ok, 0

    async def upload(self, path):
        return "https://fal.media/files/probe.png"

    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, arguments))
        self.n += 1
        return f"req-{self.n}"

    async def result(self, endpoint, rid):
        from core.providers import TransportResult
        if endpoint == "openrouter/router/vision":
            if not self.vlm_ok:
                raise RuntimeError("model not available")
            return TransportResult({"output": '{"colour": "red"}'}, actual_model="fake-vlm")
        if "music" in endpoint:
            return TransportResult({"audio": {"url": f"https://fal.media/files/{rid}.mp3"}}, actual_model="fake")
        return TransportResult({"images": [{"url": f"https://fal.media/files/{rid}.png"}]}, actual_model="fake")

    async def cancel(self, endpoint, rid):
        return True


@pytest.fixture
def offline(monkeypatch):
    import core.fetch
    import creative.media

    def fake_fetch(url, dst, **kw):
        Path(dst).write_bytes(("bytes of " + url).encode())
    monkeypatch.setattr(core.fetch, "fetch", fake_fetch)

    async def fake_inspect(path, kind, **kw):
        return {"duration_s": 36.0}
    monkeypatch.setattr(creative.media, "inspect_media", fake_inspect)


def test_bound_is_small_and_every_request_matches_its_pinned_schema():
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    b = pa.bound(spec)
    assert b == {"generation_requests": 7, "uploads": 1, "vision_requests": 1, "requests_bound": 9,
                 "usd_bound": pytest.approx(4 * 0.06 + 3 * 0.60 + 0.012)}
    for r in pa.plan_requests(spec):
        assert "logo" in r["arguments"]["prompt"].lower() or r["kind"] == "music"
        if r["kind"] == "music":
            assert r["arguments"]["force_instrumental"] is True and r["arguments"]["music_length_ms"] >= 30000


def test_spend_cap_below_bound_blocks_before_any_transport(tmp_path):
    with pytest.raises(ValueError, match="exceeds the authorized"):
        asyncio.run(pa.run(SPEC, tmp_path / "out", max_spend_usd=1.0, env={}))
    assert not (tmp_path / "out").exists()


def test_unserved_evaluator_model_stops_before_any_generation(tmp_path, offline):
    t = FakeTransport(vlm_ok=False)
    r = asyncio.run(pa.run(SPEC, tmp_path / "out", max_spend_usd=2.5, transport=t))
    assert r["errors"] and "vision probe failed" in r["errors"][0]
    assert [e for e, _ in t.calls] == ["openrouter/router/vision"] and not r["references"] and not r["music"]


def test_assets_are_hash_bound_with_provenance_in_cli_formats(tmp_path, offline):
    t = FakeTransport()
    r = asyncio.run(pa.run(SPEC, tmp_path / "out", max_spend_usd=2.5, transport=t))
    assert not r["errors"] and r["vision_probe"]["answer"]
    refs = json.loads((tmp_path / "out" / "references.json").read_text())
    music = json.loads((tmp_path / "out" / "audio-sources.json").read_text())
    assert [e["id"] for e in refs] == ["lv-trunk", "lv-bag", "lv-leather", "lv-shoe"]
    assert [e["id"] for e in music] == ["lv-score-heritage", "lv-score-voyage", "lv-score-intimate"]
    from creative.planning import reference_state
    for e in refs:
        state, _ = reference_state({**e, "path": str(tmp_path / "out" / e["path"])})
        assert state == "PASS" and "request req-" in e["provenance"] and e["license"]
    assert all(m["kind"] == "music" and m["tags"] and m["duration_s"] >= 30 for m in music)
    assert r["spend"]["paid_transport"] is True and r["attempts"] == 9


def test_production_config_admits_a_generated_lv_cut_within_budget(tmp_path, offline, monkeypatch):
    """Offline: asset pack -> config -> CLI references/capabilities -> route selection -> per-cut exposure."""
    from creative.experiments.production_config import build
    from core.schemas import Plan, ReferenceAsset, Shot
    from core.deadline import Deadline
    from creative.route_selection import select, validate_paid_routes
    from PIL import Image
    import core.fetch

    def png_fetch(url, dst, **kw):
        Image.new("RGB", (64, 48), (120, 80, 40)).save(dst) if str(dst).endswith(".png") else Path(dst).write_bytes(b"x")
    monkeypatch.setattr(core.fetch, "fetch", png_fetch)
    asyncio.run(pa.run(SPEC, tmp_path / "assets", max_spend_usd=2.5, transport=FakeTransport()))
    out = build(tmp_path / "assets", tmp_path / "cfg")
    monkeypatch.setenv("SLON_CREATIVE_CONFIG", out["config"])
    from agent.cli import approved_score, production_inputs
    refs, caps = production_inputs(tmp_path / "cfg" / "references.json")
    assert approved_score() and len(refs) == 4 and len(caps) == 4
    items = json.loads(Path(pa.__file__).with_name("lv-stage0-spec.json").read_text(encoding="utf-8"))["items"]
    shots = [Shot(shot_id=f"s{i}", duration_s=it["duration_s"], modality="generated_video", description=it["description"],
                  camera=it["camera"], motion_requirement=it["motion_requirement"], action=it["action"],
                  reference_ids=[it["reference_id"]], identity_ids=[it["reference_id"]], audio_intent="music")
             for i, it in enumerate(items, 1)]
    plan = Plan(brief_id="lv", concept="offline", format="16:9", aspect_ratio="16:9", duration_s=sum(s.duration_s for s in shots),
                shots=shots, references=[ReferenceAsset(reference_id=r["id"], uri=r["path"], sha256=r["sha256"],
                                                        kind="product", approved=True, provenance=r["provenance"]) for r in refs],
                creative_planning={"selected_concept": {"shots": [{"shot_id": s.shot_id, "subject_actions": [s.action]}
                                                                  for s in shots]}})
    routes = select(plan, Deadline.after(9000))
    assert {r.endpoint for k, r in routes.items() if k.endswith(":motion")} == {"fal-ai/veo3.1/image-to-video"}
    assert {r.endpoint for k, r in routes.items() if k.endswith(":keyframe")} == {"blackforestlabs/flux-3.1/edit-image"}
    assert all(routes[f"{s.shot_id}:motion"].arguments["duration"] in ("4s", "6s") for s in shots)
    adm = validate_paid_routes(plan, routes, shots, Deadline.after(9000))
    # The admitted test prices now reserve an additional asset measurement.
    # Six cold cuts exceed the old film cap even before planning is counted.
    assert adm["exposure"]["usd_bound"] == pytest.approx(15.035)
    assert 6 * adm["exposure"]["usd_bound"] > 79.9


    # Qualification here is a controlled pricing fixture. It cannot establish
    # commercial availability or real quality for the audio-enabled option.
    from creative.media import digest
    config_path = Path(out["config"])
    settings = json.loads(config_path.read_text(encoding="utf-8"))
    shot = shots[0]
    silent = routes[f"{shot.shot_id}:motion"]
    selected_record = next(entry for entry in settings["route_qualifications"]
                           if entry["sha256"] == silent.qualification_sha256)
    record = json.loads(Path(selected_record["path"]).read_text(encoding="utf-8"))
    record["arguments"]["generate_audio"] = True
    record.update(diegetic_audio_qualified=True, pricing_key=record["pricing_key"] + "-audio",
                  qualification_method="offline pricing fixture")
    qualification = tmp_path / "qualified-audio.json"
    qualification.write_text(json.dumps(record), encoding="utf-8")
    settings["route_qualifications"].append({
        "path": str(qualification), "sha256": digest(qualification),
        "approval": "approved", "provenance": "offline pricing fixture"})
    from creative.foreground_audio import LISTEN, SEPARATE
    from core.admission import evaluator_fingerprint
    for endpoint, stage in [(LISTEN, 'foreground_evaluation'), (SEPARATE, 'foreground_separation')]:
        evidence = tmp_path/(stage+'.json')
        evidence.write_text(json.dumps(dict(stage=stage, endpoint=endpoint, model='mock/audio', state='VERIFIED',
            qualification_method='offline pricing fixture', max_duration_s=8, max_latency_s=5)), encoding='utf-8')
        settings['route_qualifications'].append(dict(approval='approved', path=str(evidence), sha256=digest(evidence),
                                                     provenance='offline pricing fixture'))
        settings['pricing'][endpoint] = dict(endpoint=endpoint, source='offline', usd=.1, model='mock/audio',
            unit='request_upper_bound', basis='conservative_request_upper_bound',
            evaluator_fingerprint=evaluator_fingerprint()['fingerprint'])
    config_path.write_text(json.dumps(settings), encoding="utf-8")
    sounded = plan.model_copy(update={"shots": [
        shot.model_copy(update={"audio_intent": "sound", "audio": "Leather creak"}), *shots[1:]]})
    deadline = Deadline.after(9000)
    sounding_routes = select(sounded, deadline)
    quote = validate_paid_routes(sounded, sounding_routes, sounded.shots, deadline, repair_shots={shot.shot_id})
    baseline = validate_paid_routes(plan, routes, shots, deadline, repair_shots={shot.shot_id})
    sound = sounding_routes[f"{shot.shot_id}:motion"]
    premium = sound.cost_estimate_usd - silent.cost_estimate_usd
    assert sound.arguments["generate_audio"] is True and premium > 0
    assert quote["exposure"]["requests_bound"] - baseline["exposure"]["requests_bound"] == 5
    assert quote["exposure"]["usd_bound"] - baseline["exposure"]["usd_bound"] == pytest.approx(2 * premium + .3)
