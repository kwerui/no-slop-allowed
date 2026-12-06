"""LV live run4 (run_5386dcc290e7), shot a_s0: the planned camera move reached Veo only as a bare fragment
("... completing a stitch in the leather panel. slow push in. Macro view of ...") and all three samples held the
camera static (camera:a_s0 FAIL, log_scale 0.0009). The camera component was locked, so the repair patch touched
only the action and the retry could not address the camera. The locked words are unchanged; they are labelled as
a camera direction, and a measured camera defect now asks the motion text for the planned move."""
import pytest

from core.lineage import canonical_hash
from core.schemas import CheckResult, RepairTarget
from creative.prompt_engine.compiler import compile_prompt
from creative.prompt_engine.profiles import PROFILES
from creative.prompt_engine.repair import propose_patch
from creative.prompt_engine.verify import verify_deterministic
from hape_fixtures import REF_SHA, manifest, plan, report, version

KLING, FLUX = PROFILES["kling25-i2v/1"], PROFILES["flux2-edit/1"]
SUBJECT = "Show exactly two red bottles left of the glass, the approved bottle"


def compiled(stage, camera):
    m, p = manifest(), plan(camera=camera)
    v = version(m, p, stage=stage, subject=SUBJECT, camera=camera)
    r = verify_deterministic(v, m, plan=p, shot=p.shots[0])
    profile = KLING if stage == "motion" else FLUX
    return compile_prompt(version=v, verification=r, plan=p, shot=p.shots[0], stage=stage, profile=profile,
                          anchor_sha256=REF_SHA if stage == "motion" else None).prompt_text


def test_motion_prompt_labels_the_planned_camera_move_with_its_exact_words():
    text = compiled("motion", "locked-off static camera")
    assert "Camera movement: locked-off static camera." in text
    assert text.count("locked-off static camera") == 1


def test_camera_text_that_already_names_the_camera_is_not_relabelled():
    text = compiled("motion", "Camera stays locked-off and static")
    assert "Camera stays locked-off and static." in text and "Camera movement:" not in text


@pytest.mark.parametrize("camera", ["locked-off static camera", "slow push in"])
def test_measured_camera_defect_on_a_locked_camera_patches_the_motion_text_only(camera):
    m, p = manifest(), plan(camera=camera)
    v = version(m, p, stage="motion", camera=camera)
    v = v.model_copy(update={"locked_components": ["subject", "camera"]})
    ev = report("a" * 64, canonical_hash(p)).model_copy(update={"checks": [
        CheckResult(check_id="camera:s1", family="camera", state="FAIL", mandatory=True)]})
    patch = propose_patch(v, plan=p, shot=p.shots[0], report=ev,
                          target=RepairTarget(shot_ids=["s1"], stage="motion", defect_ids=["camera:s1"]))
    assert list(patch.replacements) == ["components.motion"]
    assert patch.replacements["components.motion"].endswith(
        f"Camera for the whole shot, exactly as planned: {camera}")
    if camera == "slow push in":
        return            # the shared fixture brief says "The camera does not move"; full verification uses static
    from creative.prompt_engine.patch import apply_patch
    target = RepairTarget(shot_ids=["s1"], stage="motion", defect_ids=["camera:s1"])
    child = apply_patch(v, patch, intent=m, plan=p, repair_target=target, evidence_report=ev)
    assert child.component("camera") == v.component("camera")           # the locked move itself is unchanged
    assert verify_deterministic(child, m, plan=p, shot=p.shots[0]).state != "FAIL"
