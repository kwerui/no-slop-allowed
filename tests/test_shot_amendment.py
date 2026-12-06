"""Local shot amendment after recovery exhaustion (LV run4 a_s0/a_s1), on the real run4 plan checkpoint."""
import json
import shutil
from pathlib import Path

import pytest

from creative.shot_amendment import AmendmentRefused, amend_checkpoint

RUN = Path("K:/unflat-production/louis-vuitton-v3/run4/louis-vuitton")
EVID = Path(__file__).resolve().parents[2] / "lv-recovery-evidence/v7-run4-amendment"
pytestmark = pytest.mark.skipif(not (RUN / "plan-checkpoint.json").exists() or not EVID.exists(),
                                reason="run4 artifacts unavailable")


def workspace(tmp_path, outcome="exhausted"):
    b = tmp_path / "louis-vuitton"
    (b / "work/run_x/creative-y").mkdir(parents=True)
    shutil.copy(RUN / "plan-checkpoint.json", b / "plan-checkpoint.json")
    src = next((RUN / "work").glob("run_*/creative-*"))
    for sid in ("a_s0", "a_s1"):
        r = json.loads((src / f"asset-recovery-{sid}-motion.json").read_text(encoding="utf-8"))
        r["outcome"] = outcome
        (b / f"work/run_x/creative-y/asset-recovery-{sid}-motion.json").write_text(json.dumps(r), encoding="utf-8")
    return b


def amendments():
    return json.loads((EVID / "amendments.json").read_text(encoding="utf-8"))


def test_amends_only_exhausted_shots_keeps_history_and_refuses_a_second_round(tmp_path):
    b = workspace(tmp_path)
    original = (b / "plan-checkpoint.json").read_bytes()
    archive = amend_checkpoint(b, amendments())
    assert archive.read_bytes() == original
    before, after = json.loads(original)["plan"], json.loads((b / "plan-checkpoint.json").read_text())["plan"]
    assert before["plan_id"] == after["plan_id"] and before["duration_s"] == after["duration_s"]
    assert [x["shot_id"] for x, y in zip(before["shots"], after["shots"]) if x != y] == ["a_s0"]
    a0 = next(s for s in after["shots"] if s["shot_id"] == "a_s0")
    assert a0["camera"] == "static" and a0["action"] == next(s for s in before["shots"] if s["shot_id"] == "a_s0")["action"]
    records = after["creative_planning"]["shot_amendments"]
    assert [r["shot_id"] for r in records] == ["a_s0", "a_s1"] and all(r["justification"] for r in records)
    assert records[0]["before"]["camera"] == "slow push in" and "camera:a_s0" in records[0]["exhausted_defects"]
    with pytest.raises(AmendmentRefused, match="already amended"):
        amend_checkpoint(b, amendments()[:1])


def test_refuses_before_exhaustion_and_protected_or_invalid_changes(tmp_path):
    with pytest.raises(AmendmentRefused, match="not exhausted"):
        amend_checkpoint(workspace(tmp_path / "a", outcome="recovered"), amendments())
    b = workspace(tmp_path / "b")
    bad = amendments()[1]
    with pytest.raises(AmendmentRefused, match="camera may only become static"):
        amend_checkpoint(b, [{**bad, "camera": "static"}])          # a_s1 never failed camera
    with pytest.raises(AmendmentRefused, match="only camera and execution_alternative"):
        amend_checkpoint(b, [{**bad, "end_state": "The lid is half open."}])
    late = json.loads(json.dumps(bad))
    late["execution_alternative"]["completion_window"]["finish_by_s"] = 4.5
    with pytest.raises(ValueError, match="clear delivery window"):
        amend_checkpoint(b, [late])
    assert not list(b.glob("plan-checkpoint.before-amendment-*"))   # refused amendments write nothing
