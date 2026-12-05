"""HAPE-006/008/009/010/016/020/026/028/029 (offline parts): structure, expansion, compiler, dry-run benchmark."""
import asyncio
import json

import pytest

from core.config import ExecutionConfig
from core.lineage import canonical_hash
from core.providers import ProviderResult
from core.schemas import RepairTarget
from creative.experiments.prompt_benchmark import plan_workload
from creative.prompt_engine import history
from creative.prompt_engine.compiler import CompileBlocked, compile_prompt
from creative.prompt_engine.expand import (ExpandRoute, ExpansionFailed, HapeDisabled, expand_prompt,
                                           parse_expansion, structure_prompt)
from creative.prompt_engine.patch import apply_patch
from creative.prompt_engine.profiles import PROFILES
from creative.prompt_engine.schemas import PromptPatch
from creative.prompt_engine.templates import I2V, T2V
from creative.prompt_engine.verify import verify_deterministic
from hape_fixtures import REF_SHA, manifest, plan, report, version

ON = ExecutionConfig(hape_enabled=True)
KLING, H3, FLUX = PROFILES["kling25-i2v/1"], PROFILES["h3max-i2v/1"], PROFILES["flux2-edit/1"]
ROUTE = ExpandRoute("openrouter/router", "planner-model", 0.004)


def passing(stage="motion", **kw):
    """A version whose deterministic verification is PASS (fixture wording covers the relation atom exactly)."""
    m, p = manifest(), plan()
    v = version(m, p, stage=stage, subject="Show exactly two red bottles left of the glass, the approved bottle", **kw)
    r = verify_deterministic(v, m, plan=p, shot=p.shots[0])
    return m, p, v, r


def test_fixture_version_passes_verification():
    assert passing()[3].state == "PASS"


# HAPE-010 ─ deterministic compile, fingerprint, binding, no truncation
def test_compile_is_deterministic_and_fingerprinted():
    m, p, v, r = passing()
    a = compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=KLING,
                       anchor_sha256=REF_SHA)
    b = compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=KLING,
                       anchor_sha256=REF_SHA)
    assert a == b and a.parameters == {"duration": "5"} and a.source_prompt_hash == v.content_hash()
    assert a.prompt_text.startswith("Petals open then close") and "$29.99" not in a.prompt_text
    assert a.temporal_mode == "soft" and any("no frame-level control" in x for x in a.limitations)
    c = compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=H3,
                       anchor_sha256=REF_SHA)
    assert c.fingerprint != a.fingerprint and c.parameters["prompt_expansion_mode"] == "disabled"


def test_compile_refuses_unverified_or_unbound_versions():
    m, p, v, r = passing()
    for state in ("UNKNOWN", "FAIL"):
        with pytest.raises(CompileBlocked, match=state):
            compile_prompt(version=v, verification=r.model_copy(update={"state": state}), plan=p, shot=p.shots[0],
                           stage="motion", profile=KLING, anchor_sha256=REF_SHA)
    other = version(m, p, motion="Petals open then close softly; petals closed at the end")
    with pytest.raises(CompileBlocked, match="not bound"):
        compile_prompt(version=other, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=KLING,
                       anchor_sha256=REF_SHA)
    with pytest.raises(CompileBlocked, match="anchor"):
        compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=KLING)


def test_too_long_prompt_is_blocked_not_truncated():
    m, p, v, r = passing(motion="Petals open then close; petals closed at the end. " + "slow drift " * 260)
    assert r.state == "PASS"
    with pytest.raises(CompileBlocked, match="no silent truncation"):
        compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=KLING,
                       anchor_sha256=REF_SHA)


# HAPE-009 ─ endpoint / enum / schema validation
def test_unsupported_duration_and_stage_mismatch_blocked():
    m, p, v, r = passing()
    shot = p.shots[0].model_copy(update={"duration_s": 7})
    with pytest.raises(CompileBlocked, match="planning authorization"):
        compile_prompt(version=v, verification=r, plan=p, shot=shot, stage="motion", profile=KLING, anchor_sha256=REF_SHA)
    with pytest.raises(CompileBlocked, match="do not match"):
        compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=FLUX,
                       anchor_sha256=REF_SHA)


def test_profiles_never_send_unverified_controls_and_bind_schema():
    for prof in PROFILES.values():
        assert prof.schema_sha256() and not prof.verified_controls
        assert not {"seed", "cfg_scale", "negative_prompt"} & set(prof.fixed)
    from creative.prompt_engine.profiles import profile_for
    with pytest.raises(ValueError):
        profile_for("fal-ai/unknown", "motion")


# HAPE-006/016/026/028 ─ structure and expansion
class Gate:
    paid = False

    def __init__(self, output, status="succeeded"):
        self.output, self.status, self.calls = output, status, []

    async def call(self, endpoint, args, **kw):
        self.calls.append((endpoint, args, kw))
        return ProviderResult(status=self.status, output=self.output)


def test_disabled_hape_and_non_generative_shots_do_nothing():
    m, p = manifest(), plan()
    with pytest.raises(HapeDisabled):
        structure_prompt(intent=m, plan=p, shot=p.shots[0], stage="motion", config=ExecutionConfig(), run_id="r")
    gfx = p.shots[0].model_copy(update={"modality": "title_card"})
    with pytest.raises(ExpansionFailed, match="no prompt expansion"):
        structure_prompt(intent=m, plan=p, shot=gfx, stage="motion", config=ON, run_id="r")


def test_expansion_is_one_priced_gateway_call_and_keeps_fixed_components():
    m, p = manifest(), plan()
    out = {"components": {"lighting": "soft window light from the left", "environment": "pale stone table"},
           "conflicts": []}
    gw = Gate(out)
    v = asyncio.run(expand_prompt(intent=m, plan=p, shot=p.shots[0], stage="motion", config=ON, gateway=gw,
                                  deadline=None, route=ROUTE, run_id="r", run_scope="exp", anchor_sha256=REF_SHA))
    assert len(gw.calls) == 1 and gw.calls[0][2]["cost_estimate_usd"] == 0.004
    assert gw.calls[0][1]["system_prompt"] == I2V and gw.calls[0][2]["operation"] == "hape.expand"
    assert v.component("lighting").origin == "inferred_style" and v.component("subject").text == p.shots[0].description
    t2v = Gate(out)
    asyncio.run(expand_prompt(intent=m, plan=p, shot=p.shots[0], stage="keyframe", config=ON, gateway=t2v,
                              deadline=None, route=ROUTE, run_id="r", run_scope="exp"))
    assert t2v.calls[0][1]["system_prompt"] == T2V


@pytest.mark.parametrize("raw", ['{"components": {"subject": "a blue bottle"}}', '{"components": {"camera": "dolly"}}',
                                 "not json", '{"components": {}, "extra": 1}',
                                 '{"components": {"lighting": "x"}, "conflicts": ["anchor shows one bottle"]}'])
def test_bad_or_conflicting_expansion_has_no_hidden_fallback(raw):
    with pytest.raises(ExpansionFailed):
        parse_expansion(raw)


def test_unpriced_route_or_missing_anchor_blocks_without_calls():
    m, p = manifest(), plan()
    gw = Gate({"components": {}})
    for route, anchor, match in ((ExpandRoute("e", "m", None), REF_SHA, "price"), (ROUTE, None, "anchor")):
        with pytest.raises(ExpansionFailed, match=match):
            asyncio.run(expand_prompt(intent=m, plan=p, shot=p.shots[0], stage="motion", config=ON, gateway=gw,
                                      deadline=None, route=route, run_id="r", run_scope="exp", anchor_sha256=anchor))
    assert not gw.calls


def test_expansion_that_adds_a_fact_is_rejected():
    m, p = manifest(), plan()
    gw = Gate({"components": {"style": "bold sale look, only $9.99 today"}, "conflicts": []})
    with pytest.raises(ExpansionFailed, match="verification"):
        asyncio.run(expand_prompt(intent=m, plan=p, shot=p.shots[0], stage="keyframe", config=ON, gateway=gw,
                                  deadline=None, route=ROUTE, run_id="r", run_scope="exp"))


# HAPE-020 ─ dry-run benchmark
def test_dry_run_enumerates_arms_blocks_unknown_prices_and_instantiates_nothing():
    shots = [{"shot_id": "s1", "stages": ["keyframe", "motion"]}, {"shot_id": "s2", "stages": ["motion"]}]
    m = plan_workload(shots=shots, profile_id="kling25-i2v/1", replicates=3,
                      prices={"generation": 0.35, "expand": None, "verify": 0.002})
    arms = {r["arm"]: r for r in m["arms"]}
    assert m["transport_instantiated"] is False and m["paid_requests"] == 0 and "NONE" in m["quality_evidence"]
    assert arms["B"]["state"] == "NOT_APPLICABLE" and arms["A"]["state"] == "READY_FOR_APPROVAL"
    assert arms["A"]["usd_bound"] == pytest.approx(9 * 0.35)
    assert arms["C"]["state"] == "BLOCKED" and arms["D"]["state"] == "BLOCKED" and arms["E"]["usd_bound"] is None
    assert plan_workload(shots=shots, profile_id="kling25-i2v/1", replicates=3,
                         prices={"generation": 0.35, "expand": None, "verify": 0.002})["manifest_sha256"] == m["manifest_sha256"]


# HAPE-029 (offline slice) ─ structure -> verify -> compile -> history -> scoped patch -> recompile
def test_offline_chain_from_plan_to_patched_compiled_child(tmp_path):
    m, p, v, r = passing()
    c1 = compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage="motion", profile=KLING,
                        anchor_sha256=REF_SHA)
    for rec in (m, v, r, c1):
        history.save(rec, workdir=tmp_path)
    ev = report("5" * 64, canonical_hash(p))
    patch = PromptPatch(base_hash=v.content_hash(), shot_id="s1", stage="motion",
                        replacements={"components.motion": "Petals open then close slowly and fully; petals closed at the end"},
                        defect_ids=["action:s1"], evidence_report_sha256=canonical_hash(ev), rationale="incomplete action")
    child = apply_patch(v, patch, intent=m, plan=p, repair_target=RepairTarget(shot_ids=["s1"], stage="motion",
                                                                              defect_ids=["action:s1"]), evidence_report=ev)
    r2 = verify_deterministic(child, m, plan=p, shot=p.shots[0])
    c2 = compile_prompt(version=child, verification=r2, plan=p, shot=p.shots[0], stage="motion", profile=KLING,
                        anchor_sha256=REF_SHA)
    history.save(child, workdir=tmp_path)
    history.save(c2, workdir=tmp_path)
    assert c2.fingerprint != c1.fingerprint and "slowly and fully" in c2.prompt_text
    assert [x.content_hash() for x in history.lineage(child.content_hash(), workdir=tmp_path)] == \
        [child.content_hash(), v.content_hash()]
    assert json.loads((tmp_path / "prompt_manifest.json").read_text())["entries"][-1]["kind"] == "compiled"


# HAPE-030 ─ source lock and licensed extracts
def test_vendored_extracts_are_verbatim_licensed_and_locked():
    import hashlib
    from pathlib import Path
    lock = json.loads(Path("docs/research/hape/UPSTREAM_LOCK.json").read_text(encoding="utf-8"))
    by = {s["id"]: s for s in lock["sources"]}
    assert set(by) == {f"U0{i}" for i in range(1, 10)} | {"U10"}
    vendor = Path("creative/prompt_engine/vendor")
    assert (vendor / "LICENSE-APACHE-2.0.txt").read_text(encoding="utf-8").lstrip().startswith("Apache License")
    for sid in ("U01", "U02"):
        copied = [f for f in by[sid]["files"] if f["copied"]]
        assert copied and all(f["destination"] is None for f in by[sid]["files"] if not f["copied"])
        for f in copied:
            assert f["copied"] == "verbatim_extract" and f["license_sha256"] == hashlib.sha256(
                (vendor / "LICENSE-APACHE-2.0.txt").read_bytes()).hexdigest()
            assert (vendor / f["destination"]).exists()
    for sid in ("U04", "U05", "U06"):
        assert by[sid]["license"] == "LICENSE_UNCONFIRMED" and not any(f.get("copied") for f in by[sid]["files"])
    assert sorted(p.name for p in vendor.iterdir() if p.suffix == ".py") == [
        "__init__.py", "direction_excerpts.py", "ltx_prompt_enhance.py", "tempact_prompts.py", "wan_system_prompt.py"]
    # Temporal choreography extracts (TempAct, VGIF-Score) carry their own upstream license bytes.
    licences = {"U09": vendor / "LICENSE-TempAct.txt", "U10": Path("core/vendor/LICENSE-VGIF-Score.txt")}
    for sid, licence in licences.items():
        assert by[sid]["license"] == "Apache-2.0" and licence.read_text(encoding="utf-8").lstrip().startswith("Apache License")
        for f in by[sid]["files"]:
            assert f["copied"] == "verbatim_extract"
            assert f["license_sha256"] == hashlib.sha256(licence.read_bytes()).hexdigest()
    # The MIT adoption has its own provenance and must not be mistaken for an Apache verbatim extract.
    provenance = (vendor / "UPSTREAM.md").read_text(encoding="utf-8")
    for pin in ("8e467a3547dcd2118e4d08fa58099553677d52ff",
                "7cbc087dabe0d4a8ec7a4ecf5b24d786783806d3",
                "0e5b3fe575740cd022d9ffdec7b7568684c885a5"):
        assert pin in provenance
    for name in ("marketing", "camera_dsl", "shot_director"):
        assert (vendor / name / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")


def test_adapted_templates_exclude_intent_overriding_upstream_rules():
    from creative.prompt_engine import templates as t
    for excluded in (*t.LTX_I2V_EXCLUDED, *t.WAN_I2V_EXCLUDED):
        assert excluded not in t.I2V and excluded not in t.T2V
    assert "Align to the image caption" not in t.I2V and "never resolve it in favour of the image" in t.I2V
    assert "比基尼" not in t.T2V and "Day time" not in t.T2V          # no content-replacement rules, no time default
    assert all(line in t.T2V for line in t.LTX_T2V_LINES) and all(line in t.I2V for line in t.WAN_I2V_LINES)
    assert set(t.TEMPLATE_PROVENANCE["originals"]) == {"wan.T2V_A14B_EN_SYS_PROMPT", "wan.I2V_A14B_EN_SYS_PROMPT",
                                                     "ltx.T2V_CINEMATIC_PROMPT", "ltx.I2V_CINEMATIC_PROMPT"}


def test_expansion_word_limits_from_upstream_are_enforced():
    long = {"components": {"lighting": " ".join(["soft"] * 101)}, "conflicts": []}
    with pytest.raises(ExpansionFailed, match="i2v limit is 100"):
        parse_expansion(long, "i2v")
    assert parse_expansion(long, "t2v")["lighting"].startswith("soft")


def test_bug60_declared_temporal_events_keep_start_order_and_end_without_motion_component():
    from creative.prompt_engine.compiler import _sentences, I2V_ORDER
    from creative.prompt_engine.schemas import TemporalSegment
    m,p=manifest(),plan()
    v=version(m,p)
    v=v.model_copy(update={
        'components':[c for c in v.components if c.name!='motion'],
        'temporal_segments':[
            TemporalSegment(segment_id='t2',start_s=2.5,end_s=5,event='petals close',end_state='petals closed'),
            TemporalSegment(segment_id='t1',start_s=0,end_s=2.5,event='petals open',start_state='petals closed')]})
    words=' '.join(_sentences(v,I2V_ORDER))
    assert 'Start this event with petals closed' in words
    assert words.index('petals open')<words.index('petals close, ending with petals closed')
    assert 'Intended shot interval 0 to 2.5 seconds' in words
    assert 'Intended shot interval 2.5 to 5 seconds' in words
