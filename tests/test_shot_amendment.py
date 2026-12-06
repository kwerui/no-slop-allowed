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
    shutil.copy(RUN / "plan-checkpoint.before-amendment-1.json", b / "plan-checkpoint.json")
    src = next((EVID / "trial" / "work").glob("run_*/creative-*"))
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
    with pytest.raises(AmendmentRefused, match="unsupported amendment fields"):
        amend_checkpoint(b, [{**bad, "end_state": "The lid is half open."}])
    late = json.loads(json.dumps(bad))
    late["execution_alternative"]["completion_window"]["finish_by_s"] = 4.5
    with pytest.raises(ValueError, match="clear delivery window"):
        amend_checkpoint(b, [late])
    assert not list(b.glob("plan-checkpoint.before-amendment-*"))   # refused amendments write nothing


def test_narrative_amendment_requires_explicit_approval_and_keeps_untouched_shots(tmp_path):
    from creative.shot_amendment import amend_plan

    prior = RUN / "plan-checkpoint.before-amendment-2.json"
    if not prior.exists():
        pytest.skip("run4 pre-narrative checkpoint unavailable")
    old = json.loads(prior.read_text(encoding="utf-8"))["plan"]
    receipt = json.loads(next(RUN.glob("work/run_*/creative-*/asset-recovery-a_s0-motion.json")).read_text(encoding="utf-8"))
    change = {"shot_id":"a_s0","justification":"Replace infeasible movement under documented approval.",
              "narrative_revision":{"subject_actions":["a craftsman's hands smooth the leather trim"],
                  "end_state":"The seam is smooth.",
                  "keyframe":"Macro of resting fingertips beside a stitched seam.",
                  "composition":"Fixed macro includes both fingertips and seam."}}
    with pytest.raises(AmendmentRefused,match="scope-specific approval"):
        amend_plan(json.loads(json.dumps(old)),change,receipt,fps="30/1",evidence={})
    change["narrative_revision"]["approval"] = "Explicit fixture approval for a_s0 only"
    revised = amend_plan(json.loads(json.dumps(old)),change,receipt,fps="30/1",evidence={})
    assert revised["shots"][1:] == old["shots"][1:]
    assert revised["shots"][0]["action"] == change["narrative_revision"]["subject_actions"][0]
    assert revised["shots"][0]["end_state"] == change["narrative_revision"]["end_state"]
    assert not revised["creative_planning"]["selected_concept"]["shots"][0].get("execution_alternatives")


def test_direct_staging_spends_only_the_validated_variant_and_keeps_the_action():
    from core.schemas import Plan
    from creative.production import staging_judge_stages
    from creative.shot_amendment import amend_plan

    path = RUN / "plan-checkpoint.before-amendment-3.json"
    if not path.exists():
        pytest.skip("run4 pre-restaging checkpoint unavailable")
    original = json.loads(path.read_text(encoding="utf-8"))["plan"]
    spec = original["creative_planning"]["selected_concept"]["shots"][0]
    fix = {"shot_id":"a_s0","direct_staging":True,"justification":"Keep the ending visible.",
           "execution_alternative":{"id":"visible-stop","authorization":"same_intent_staging",
               "opening":spec["keyframe"],"action_execution":"Complete the pass and hold the hand beside the seam.",
               "completion_window":{"start_s":.2,"finish_by_s":2.5},"applicable_defects":["end_state"],
               "refresh_anchor":True}}
    receipt = {"shot_id":"a_s0","stage":"motion","outcome":"exhausted",
               "steps":[{"sha256":"1"*64,"blocking":[["end_state:a_s0","FAIL"]]}]}
    result = amend_plan(json.loads(json.dumps(original)),fix,receipt,fps="30/1",evidence={})
    assert result["shots"] == original["shots"]
    assert result["creative_planning"]["shot_amendments"][-1]["rejected_sha256"] == "1"*64
    assert staging_judge_stages(Plan.model_validate(result),{"a_s0"}) == [("a_s0","keyframe"),("a_s0","motion")]
    fix["execution_alternative"]["applicable_defects"] = ["action"]
    with pytest.raises(AmendmentRefused,match="measured matching failure"):
        amend_plan(json.loads(json.dumps(original)),fix,receipt,fps="30/1",evidence={})


REJECTED = next(RUN.glob("work/run_*/creative-*/rejected-asset_3f1bac2c2f17.json"), None)


@pytest.mark.skipif(REJECTED is None, reason="run4 a_s1 rejection unavailable")
def test_timing_revision_once_only_for_a_clip_that_failed_only_its_usable_interval(tmp_path):
    b = workspace(tmp_path)
    amend_checkpoint(b, amendments())
    work = b / "work/run_x/creative-y"
    record = json.loads(REJECTED.read_text(encoding="utf-8"))
    plan = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    old = next(s for s in plan["creative_planning"]["selected_concept"]["shots"]
               if s["shot_id"] == "a_s1")["execution_alternatives"][0]
    alt = {**old, "id": "immediate-swing", "completion_window": {"start_s": 0.0, "finish_by_s": 2.8},
           "action_execution": "the lid begins rising in the very first frame and swings steadily fully upright"}
    fix = {"shot_id": "a_s1", "justification": "still lead-in shortened the usable interval",
           "execution_alternative": alt, "revision_of": "rejected-asset_000000000001.json"}

    def write(rec):
        (work / "rejected-asset_000000000001.json").write_text(json.dumps(rec), encoding="utf-8")

    bad = json.loads(json.dumps(record))
    next(c for c in bad["evaluation"]["checks"] if c["check_id"] == "end_state:a_s1")["state"] = "FAIL"
    write(bad)
    with pytest.raises(AmendmentRefused, match="timing revision"):
        amend_checkpoint(b, [fix])
    write(record)
    with pytest.raises(AmendmentRefused, match="timing revision"):
        amend_checkpoint(b, [{**fix, "execution_alternative": {**alt, "opening": "an open trunk"}}])
    with pytest.raises(AmendmentRefused, match="rejected asset record"):
        amend_checkpoint(b, [{**fix, "revision_of": "../plan-checkpoint.json"}])
    before = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    amend_checkpoint(b, [fix])
    after = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    assert [x["shot_id"] for x, y in zip(before["shots"], after["shots"]) if x != y] in ([], ["a_s1"])
    spec = next(s for s in after["creative_planning"]["selected_concept"]["shots"] if s["shot_id"] == "a_s1")
    assert spec["execution_alternatives"] == [alt]
    rec = after["creative_planning"]["shot_amendments"][-1]
    assert rec["kind"] == "timing_revision" and rec["revised_from"]["asset_sha256"] == record["asset"]["sha256"]
    assert rec["evidence"]["rejected_record"] == "rejected-asset_000000000001.json"
    with pytest.raises(AmendmentRefused, match="already amended"):
        amend_checkpoint(b, [fix])


def test_editorial_split_keeps_duration_other_shots_and_is_recorded_once(tmp_path):
    b = workspace(tmp_path)
    first = {"shot_id": "a_s1", "subject_actions": ["curtains stir as light fills the atelier"],
             "keyframe": "A closed tan leather trunk sits in a warm atelier.", "composition": "Centred medium shot",
             "end_state": "The closed trunk rests in warm light.", "duration_s": 2.0}
    second = {"shot_id": "a_s1b", "subject_actions": ["hands fold tissue paper into the open trunk"],
              "keyframe": "The same trunk stands fully open.", "composition": "Centred medium shot, open trunk",
              "end_state": "The lid stands fully open, showing a tissue-lined interior.", "duration_s": 2.0,
              "continuity_from_previous": {"mode": "intentional_discontinuity", "expectation": "A deliberate cut."}}
    split = lambda a, c: [{"shot_id": "a_s1", "justification": "continuous action exhausted",
                           "editorial_split": {"approval": "approved by the user", "shots": [a, c]}}]
    with pytest.raises(AmendmentRefused, match="sum to the duration"):
        amend_checkpoint(b, split(first, {**second, "duration_s": 3.0}))
    with pytest.raises(AmendmentRefused, match="sum to the duration"):
        amend_checkpoint(b, split(first, {**second, "narrative_purpose": "something else"}))
    before = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    amend_checkpoint(b, split(first, second))
    after = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    assert [s["shot_id"] for s in after["shots"]] == ["a_s0", "a_s1", "a_s1b", "a_s2", "a_s3"]
    assert sum(s["duration_s"] for s in after["shots"]) == before["duration_s"] == after["duration_s"]
    keep = lambda p: [s for s in p["shots"] if s["shot_id"] not in ("a_s1", "a_s1b")]
    assert keep(before) == keep(after)
    specs = {s["shot_id"]: s for s in after["creative_planning"]["selected_concept"]["shots"]}
    assert specs["a_s1b"]["narrative_purpose"] == specs["a_s1"]["narrative_purpose"]
    record = after["creative_planning"]["shot_amendments"][-1]
    assert record["kind"] == "editorial_split" and record["approval"] and record["before"]["spec"]["duration_s"] == 4.0
    with pytest.raises(AmendmentRefused, match="already amended"):
        amend_checkpoint(b, split(first, second))


def test_still_photography_holds_the_keyframe_without_motion_once_only(tmp_path):
    b = workspace(tmp_path)
    still = lambda end: [{"shot_id": "a_s1", "justification": "motion exhausted",
                          "still_photography": {"approval": "approved by the user", "end_state": end}}]
    with pytest.raises(AmendmentRefused, match="held end state"):
        amend_checkpoint(b, still(""))
    before = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    amend_checkpoint(b, still("A closed trunk rests in warm light."))
    after = json.loads((b / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"]
    shot = next(s for s in after["shots"] if s["shot_id"] == "a_s1")
    old = next(s for s in before["shots"] if s["shot_id"] == "a_s1")
    assert (shot["modality"], shot["camera"], shot["motion_requirement"]) == ("generated_still", "hold", "none")
    assert shot["duration_s"] == old["duration_s"] and shot["description"] == old["description"]
    assert [s for s in after["shots"] if s["shot_id"] != "a_s1"] == [s for s in before["shots"] if s["shot_id"] != "a_s1"]
    assert after["creative_planning"]["shot_amendments"][-1]["kind"] == "still_photography"
    with pytest.raises(AmendmentRefused, match="already amended"):
        amend_checkpoint(b, still("A closed trunk rests in warm light."))
