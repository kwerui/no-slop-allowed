from copy import deepcopy
from pathlib import Path
import json

import pytest

from core.fileops import sha256_file
from core.resume_migration import _rebind, validate


def test_config_rebind_preserves_terms_and_rejects_unapproved_bytes(tmp_path):
    media = tmp_path / "approved.wav"
    media.write_bytes(b"original")
    old = {"pricing":{"vision":{"usd":.03,"source":"old signed price","evaluator_fingerprint":"before"}},
           "approved_audio_sources":[{"path":"approved.wav","sha256":sha256_file(media)}],
           "production_output":{"width":1920,"height":1080,"fps":"30/1"}}
    snapshot = deepcopy(old)
    updated = _rebind(old,tmp_path/"original.json",tmp_path/"new"/"migrated.json","before","after")
    assert old == snapshot and updated["production_output"] == old["production_output"]
    assert updated["approved_audio_sources"][0]["path"] == str(media)
    assert updated["pricing"]["vision"] == {**old["pricing"]["vision"],"evaluator_fingerprint":"after"}
    with pytest.raises(ValueError,match="does not bind"):
        _rebind(old,tmp_path/"original.json",tmp_path/"new.json","other","after")
    media.write_bytes(b"modified")
    with pytest.raises(ValueError,match="input bytes changed"):
        _rebind(old,tmp_path/"original.json",tmp_path/"new.json","before","after")


def test_actual_run4_migration_is_bound_and_refuses_budget_change(tmp_path):
    run = Path("K:/unflat-production/louis-vuitton-v3/run4/louis-vuitton")
    directory = Path(__file__).resolve().parents[2]/"lv-recovery-evidence/run4-recovery"
    available = ("resume-config-migration-edited.json","resume-config-migration-restage.json",
                 "resume-config-migration-verified.json")
    evidence = next((directory/name for name in available if (directory/name).is_file()),directory/"unavailable")
    if not evidence.is_file() or not (run/"traces.json").is_file():
        pytest.skip("actual run4 artifacts unavailable")
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))
    audit = read(evidence)
    trace = read(run/"traces.json")
    plan, retained = validate(evidence,run,audit["new_binding"],trace)
    assert plan["plan_id"] == audit["plan_id"]
    assert ("a_s0","motion") not in retained
    assert {a.asset_id for a in retained.values()} == {r["asset"]["asset_id"] for r in audit["retained"]}
    bad = deepcopy(audit["new_binding"])
    bad["config"]["max_spend_usd"] += 1
    with pytest.raises(ValueError,match="does not match"):
        validate(evidence,run,bad,trace)
    if previous := audit.get("previous_migration"):
        approved = read(Path(previous["path"]))
        previous_trace = {**trace,"resume_binding":approved["new_binding"],
                          "resume_migration_sha256":previous["sha256"]}
        assert validate(evidence,run,audit["new_binding"],previous_trace)[0]["plan_id"] == plan["plan_id"]
        with pytest.raises(ValueError,match="does not match"):
            validate(evidence,run,audit["new_binding"],
                     {**previous_trace,"resume_migration_sha256":"0"*64})
