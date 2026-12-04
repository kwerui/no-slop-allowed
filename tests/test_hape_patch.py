"""HAPE-011/012/013/015/019 (A parts): patches, history, preferences, config and exposure."""
import json

import pytest

from core.config import ConfigError, ExecutionConfig
from core.lineage import canonical_hash
from core.schemas import ComparisonResult, RepairTarget
from creative.prompt_engine import history
from creative.prompt_engine.budget import hape_exposure
from creative.prompt_engine.patch import PatchRejected, apply_patch
from creative.prompt_engine.preferences import export_pairs, record_preference
from creative.prompt_engine.schemas import PromptPatch
from creative.prompt_engine.verify import verify_deterministic
from hape_fixtures import manifest, plan, report, version

MEDIA_A, MEDIA_B = "1" * 64, "2" * 64


def setup(stage="motion"):
    m, p = manifest(), plan()
    v = version(m, p, stage=stage)
    ev = report(MEDIA_A, canonical_hash(p))
    target = RepairTarget(shot_ids=["s1"], stage=stage, defect_ids=["action:s1"])
    return m, p, v, ev, target


def mk(v, ev, repl, stage="motion", defects=("action:s1",), **kw):
    return PromptPatch(base_hash=v.content_hash(), shot_id="s1", stage=stage, replacements=repl,
                       defect_ids=list(defects), evidence_report_sha256=canonical_hash(ev), rationale="measured defect",
                       **kw)


# HAPE-011/012 ─ admissible patch
def test_authorized_motion_patch_creates_verified_child_and_keeps_parent():
    m, p, v, ev, t = setup()
    text = "Petals open then close slowly and completely around the bottles; petals closed at the end"
    child = apply_patch(v, mk(v, ev, {"components.motion": text}), intent=m, plan=p, repair_target=t, evidence_report=ev)
    assert child.parent_hash == v.content_hash() and child.content_hash() != v.content_hash()
    assert child.component("motion").origin == "repair" and child.changed_components == ["components.motion"]
    assert child.component("subject") == v.component("subject") and v.component("motion").origin == "planner"
    assert verify_deterministic(child, m, plan=p, shot=p.shots[0]).state != "FAIL"


def test_scoped_action_repair_preserves_exact_end_state_punctuation():
    from core.schemas import CheckResult
    from creative.prompt_engine.repair import propose_patch

    _, p, v, ev, target = setup()
    before = v.component("motion").text.rstrip(".") + "."
    motion = v.component("motion").model_copy(update={"text": before})
    v = v.model_copy(update={"components": [motion if c.name == "motion" else c for c in v.components]})
    ev = ev.model_copy(update={"checks": [CheckResult(check_id="action:s1", family="action",
                                                     state="FAIL", mandatory=True)]})
    patch = propose_patch(v, plan=p, shot=p.shots[0], target=target, report=ev)
    assert patch.replacements["components.motion"].startswith(before + " ")


@pytest.mark.parametrize("repl,match", [
    ({"components.subject": "x"}, "locked|outside"),
    ({"components.lighting": "warm light"}, "outside"),
    ({"global_components.style": "noir"}, "global"),
    ({"components.camera": "fast handheld whip pan"}, "verification"),
    ({"components.motion": "Petals open then close; sale now $5"}, "ungrounded"),
    ({"temporal.t9.event": "x"}, "existing segment"),
])
def test_out_of_scope_or_harmful_patches_rejected(repl, match):
    m, p, v, ev, t = setup()
    with pytest.raises(PatchRejected, match=match):
        apply_patch(v, mk(v, ev, repl), intent=m, plan=p, repair_target=t, evidence_report=ev)


def test_noop_wildcard_and_previously_rejected_content():
    m, p, v, ev, t = setup()
    with pytest.raises(PatchRejected, match="no-op"):
        apply_patch(v, mk(v, ev, {"components.motion": v.component("motion").text}), intent=m, plan=p,
                    repair_target=t, evidence_report=ev)
    with pytest.raises(Exception):
        mk(v, ev, {"components.*": "x"})
    text = "Petals open then close gently; petals closed at the end"
    child = apply_patch(v, mk(v, ev, {"components.motion": text}), intent=m, plan=p, repair_target=t, evidence_report=ev)
    with pytest.raises(PatchRejected, match="already rejected"):
        apply_patch(v, mk(v, ev, {"components.motion": text}), intent=m, plan=p, repair_target=t, evidence_report=ev,
                    rejected_hashes=frozenset({child.content_hash()}))


def test_wrong_shot_stage_defect_evidence_or_parameters_rejected():
    m, p, v, ev, t = setup()
    good = {"components.motion": "Petals open then close softly; petals closed at the end"}
    cases = [
        (mk(v, ev, good), RepairTarget(shot_ids=["s2"], stage="motion", defect_ids=["action:s1"]), ev, "one shot"),
        (mk(v, ev, good), RepairTarget(stage="motion", full_cut=True, defect_ids=["action:s1"]), ev, "one shot"),
        (mk(v, ev, good), RepairTarget(shot_ids=["s1"], stage="keyframe", defect_ids=["action:s1"]), ev, "stage"),
        (mk(v, ev, good, defects=("other",)), t, ev, "defects"),
        (mk(v, ev, good), t, report(MEDIA_B, canonical_hash(p)), "stale"),
        (mk(v, ev, good, parameter_changes={"cfg_scale": 7}), t, ev, "parameters"),
    ]
    for patch, target, evidence, match in cases:
        with pytest.raises(PatchRejected, match=match):
            apply_patch(v, patch, intent=m, plan=p, repair_target=target, evidence_report=evidence)


def test_overlay_stage_patch_never_generates_prompt():
    m, p, v, ev, _ = setup(stage="overlay")
    t = RepairTarget(shot_ids=["s1"], stage="overlay", defect_ids=["action:s1"])
    with pytest.raises(PatchRejected, match="without prompt generation"):
        apply_patch(v, mk(v, ev, {"components.motion": "x y"}, stage="overlay"), intent=m, plan=p, repair_target=t,
                    evidence_report=ev)


def test_evidence_without_media_binding_rejected():
    m, p, v, _, t = setup()
    ev = report(None, canonical_hash(p))
    with pytest.raises(PatchRejected, match="media bytes"):
        apply_patch(v, mk(v, ev, {"components.motion": "Petals open then close; petals closed at the end now"}),
                    intent=m, plan=p, repair_target=t, evidence_report=ev)


# HAPE-013 ─ history
def test_history_is_atomic_content_addressed_and_survives_restart(tmp_path):
    m, p, v, ev, t = setup()
    ref = history.save_version(v, workdir=tmp_path)
    again = history.save_version(v.__class__(**{**v.content(), "created_at": "2031-01-01T00:00:00Z"}), workdir=tmp_path)
    assert ref.content_hash == again.content_hash == v.content_hash() and ref.bytes_sha256 == again.bytes_sha256
    child = apply_patch(v, mk(v, ev, {"components.motion": "Petals open then close fully; petals closed at the end"}),
                        intent=m, plan=p, repair_target=t, evidence_report=ev)
    history.save_version(child, workdir=tmp_path)
    history.save(m, workdir=tmp_path)
    chain = history.lineage(child.content_hash(), workdir=tmp_path)            # a "restart": everything re-read
    assert [x.content_hash() for x in chain] == [child.content_hash(), v.content_hash()]
    assert [e["kind"] for e in history.index(tmp_path)] == ["version", "version", "intent"]
    assert not [f for f in tmp_path.rglob("*") if f.name.startswith(".")]   # no temp leftovers


def test_corrupt_tampered_or_mismatched_history_fails_closed(tmp_path):
    m, p, v, *_ = setup()
    ref = history.save_version(v, workdir=tmp_path)
    path = tmp_path / ref.relpath
    data = json.loads(path.read_text(encoding="utf-8"))
    data["components"][1]["text"] = "handheld"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(history.HistoryError, match="reproduce"):
        history.load_version(ref.content_hash, workdir=tmp_path)
    with pytest.raises(history.HistoryError):
        history.save_version(v, workdir=tmp_path)                                # never overwrites mismatched file
    data["schema_version"] = "unflat.prompt/2"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(history.HistoryError, match="schema"):
        history.load_version(ref.content_hash, workdir=tmp_path)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(history.HistoryError, match="corrupt"):
        history.load_version(ref.content_hash, workdir=tmp_path)
    with pytest.raises(history.HistoryError):
        history.load_version("../../etc", workdir=tmp_path)


# HAPE-019 ─ preferences
def _pair():
    m, p, v, ev, t = setup()
    child = apply_patch(v, mk(v, ev, {"components.motion": "Petals open then close fully; petals closed at the end"}),
                        intent=m, plan=p, repair_target=t, evidence_report=ev)
    return p, v, child


CTX = {"parent_media_sha256": MEDIA_A, "child_media_sha256": MEDIA_B, "brief_sha256": "3" * 64, "profile_id": "kling",
       "experiment_id": "exp1", "replicate_id": "r1"}


def test_decided_comparable_pair_exports_and_ties_do_not():
    p, v, c = _pair()
    reps = (report(MEDIA_A, canonical_hash(p), candidate="c1", states={"fact:x": "FAIL"}),
            report(MEDIA_B, canonical_hash(p), candidate="c2", states={"fact:x": "PASS"}))
    win = record_preference(v, c, comparison=ComparisonResult(winner_id="c2", basis="child passes action:s1"),
                            evidence=reps, experiment_context=CTX)
    tie = record_preference(v, c, comparison=ComparisonResult(winner_id=None), evidence=reps, experiment_context=CTX)
    assert win.decision == "chosen_child" and tie.decision == "tie" and win.human_review == "none"
    assert export_pairs([win, tie]) == [{"axis": "correctness", "chosen_prompt": c.content_hash(), "rejected_prompt": v.content_hash(),
                                         "experiment_id": "exp1", "replicate_id": "r1", "human_review": "none",
                                         "evidence": [win.parent_report_sha256, win.child_report_sha256]}]


@pytest.mark.parametrize("child_report", [
    lambda p: report(MEDIA_B, "9" * 64, candidate="c2"),                           # other plan
    lambda p: report(MEDIA_B, canonical_hash(p), candidate="c2", version="other"),  # other evaluator
    lambda p: report(MEDIA_B, canonical_hash(p), candidate="c2", checks=("a", "b")),
    lambda p: report("4" * 64, canonical_hash(p), candidate="c2"),                  # wrong bytes
])
def test_incomparable_evidence_never_names_a_winner(child_report):
    p, v, c = _pair()
    rec = record_preference(v, c, comparison=ComparisonResult(winner_id="c2"),
                            evidence=(report(MEDIA_A, canonical_hash(p)), child_report(p)), experiment_context=CTX)
    assert rec.decision == "incomparable" and not rec.trainable and export_pairs([rec]) == []


def test_no_claimed_human_review_without_reviewers_and_no_fake_seed():
    p, v, c = _pair()
    reps = (report(MEDIA_A, canonical_hash(p), candidate="c1"), report(MEDIA_B, canonical_hash(p), candidate="c2"))
    with pytest.raises(Exception, match="reviewers"):
        record_preference(v, c, comparison=ComparisonResult(winner_id="c2"), evidence=reps,
                          experiment_context={**CTX, "human_review": "reviewed"})
    with pytest.raises(Exception, match="seed"):
        record_preference(v, c, comparison=ComparisonResult(winner_id="c2"), evidence=reps,
                          experiment_context={**CTX, "seed": 7, "seed_supported": False})


# HAPE-015 (A part) ─ config and exposure
def test_hape_disabled_by_default_and_limits_validated():
    cfg = ExecutionConfig()
    assert cfg.hape_enabled is False and cfg.hape_max_prompt_revisions == 1 and cfg.hape_max_prompt_repairs_per_shot == 2
    assert hape_exposure([("s1", "motion")], config=cfg, expand_usd=0.01, judge_usd=0.01)["requests_bound"] == 0
    for bad in ({"hape_max_prompt_revisions": 9}, {"hape_max_prompt_repairs_per_shot": True}, {"hape_enabled": 1}):
        with pytest.raises(ConfigError):
            ExecutionConfig(**bad)


def test_hape_exposure_counts_revisions_repairs_and_blocks_unknown_price():
    cfg = ExecutionConfig(hape_enabled=True)
    pairs = [("s1", "keyframe"), ("s1", "motion"), ("s2", "motion")]
    ex = hape_exposure(pairs, config=cfg, expand_usd=0.01, judge_usd=0.002, max_attempts=2)
    per = (3 * 2 + 2 * 2) * 2                     # (pairs x (1 + revisions) + repairs x shots) x attempts
    assert ex["requests_bound"] == 2 * per and ex["usd_bound"] == pytest.approx(per * 0.012)
    unknown = hape_exposure(pairs, config=cfg, expand_usd=None, judge_usd=0.002)
    assert unknown["usd_bound"] is None and not unknown["live_admissible"]


def test_core_winner_without_strict_dominance_is_not_a_training_pair():
    """VPO compare_fn_strict adaptation: a regression on any mandatory check, or no improvement, is not a win."""
    from creative.prompt_engine.preferences import dominance
    p, v, c = _pair()
    checks = ("action:s1", "identity:s1")
    parent = report(MEDIA_A, canonical_hash(p), candidate="c1", checks=checks,
                    states={"action:s1": "FAIL", "identity:s1": "PASS"})
    child = report(MEDIA_B, canonical_hash(p), candidate="c2", checks=checks,
                   states={"action:s1": "PASS", "identity:s1": "NOT_VERIFIED"})
    assert dominance(child, parent) == (False, ["identity:s1"])
    rec = record_preference(v, c, comparison=ComparisonResult(winner_id="c2"), evidence=(parent, child),
                            experiment_context=CTX)
    assert rec.decision == "tie" and "identity:s1" in rec.reason and export_pairs([rec]) == []
    same = report(MEDIA_B, canonical_hash(p), candidate="c2", checks=checks,
                  states={"action:s1": "FAIL", "identity:s1": "PASS"})
    assert dominance(same, parent) == (False, [])
