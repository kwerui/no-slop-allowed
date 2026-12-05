"""Existing Louis Vuitton storyboard fixture with scripted, fixture-only planner transport."""
import asyncio
from types import SimpleNamespace

import pytest

from core.config import ExecutionConfig
from core.deadline import Deadline
from creative.camera_direction import camera_sequence
from creative.experiments.lv_production_rehearsal import concept_response
from creative.planning import validate_concept
from creative.prompt_engine.session import HapeSession, preflight, prepare
from test_planner_live_contract import CAPS, lv, plan_with


FLUX = "blackforestlabs/flux-3.1/edit-image"
VEO = "fal-ai/veo3.1/image-to-video"
MATCH = "The brass circle ends at frame center on the stitch insert and opens there on the trunk clasp."


def _response(lv):
    answer = concept_response({"direction": lv[2], "capabilities": CAPS})
    shots = answer["concepts"][0]["shots"]
    shots[0]["camera_dsl"] = "/ECU /INSERT:STITCH 0-6s: /DOLLYIN:SLOW"
    shots[1]["camera_dsl"] = "/HIGHANGLE /MATCHCUT:SHAPE /DOLLYIN:SLOW"
    shots[1]["continuity_from_previous"]["expectation"] = MATCH
    return answer


def test_scripted_brief_reaches_real_planner_and_hape(lv, tmp_path):
    response = _response(lv)
    plan, transport = plan_with(lv, [response])
    assert len(transport.calls) == 1 and not transport.paid
    system = transport.calls[0][1]["system_prompt"]
    for adopted in ("messaging angle", "The Implied Answer", "Curiosity opens a loop", "Cinematic B-Roll",
                    "six layers", "foreground, midground", "screen direction", "/MATCHACTION"):
        assert adopted in system
    assert plan.creative_planning["planner_mode"] == "bounded_competition"
    baseline, _ = plan_with(lv, [concept_response({"direction": lv[2], "capabilities": CAPS})])
    assert plan.must_keep == baseline.must_keep and plan.facts == baseline.facts
    assert plan.references == baseline.references and plan.shots == baseline.shots
    # Shot-local contract (b99ec01, V2 C1): an editorial match expectation names another shot's subject, so it is kept
    # in the storyboard for the editor and never written into either shot's generator prompt (collage/leak risk).
    for index in (0, 1):
        for stage in ("keyframe", "motion"):
            assert MATCH not in plan.creative_planning["shots"][index]["instructions"][stage]
    assert plan.creative_planning["selected_concept"]["shots"][1]["continuity_from_previous"]["expectation"] == MATCH
    session = HapeSession.open(config=ExecutionConfig(hape_enabled=True), brief=lv[0], plan=plan, run_id="fixture")

    async def compiled(index, stage):
        route = SimpleNamespace(endpoint=FLUX if stage == "keyframe" else VEO,
                                arguments={} if stage == "keyframe" else {"duration": "8s"})
        shot = plan.shots[index]
        preflight(session, plan=plan, shot=shot, stage=stage, route=route)
        return (await prepare(session, plan=plan, shot=shot, stage=stage, route=route,
                              anchor_sha256="a" * 64 if stage == "motion" else None, gateway=None,
                              deadline=Deadline.after(30), workdir=tmp_path)).compiled.prompt_text

    opening = asyncio.run(compiled(0, "keyframe"))
    motion = asyncio.run(compiled(0, "motion"))
    next_opening = asyncio.run(compiled(1, "keyframe"))
    assert "Opening framing: An extreme close-up" in opening and "Insert: a detail of the stitch" in opening
    assert "moves forward along the lens axis" not in opening and "a push-in would reach" not in opening
    assert "From 0s to 6s:" in motion and plan.shots[0].end_state in motion and plan.shots[0].description in motion
    assert MATCH not in opening and MATCH not in motion and MATCH not in next_opening
    assert "from a high angle" in next_opening
    from creative.camera_direction import camera_prompt
    with pytest.raises(ValueError, match="adapter unavailable"):
        camera_prompt(plan.creative_planning["selected_concept"], "s1", "motion", "unqualified/model")


@pytest.mark.parametrize("command,reason", [
    ("/STATIC /PAN:L", "G01-STATIC-MOVE"),
    ("/NOTACOMMAND", "camera_dsl"),
    ("/PAN:L", "approved movement"),
    ("/RACKFOCUS:FG>BG", "approved movement"),
    ("0-9s: /DOLLYIN:SLOW", "shot duration"),
])
def test_invalid_camera_input_is_rejected_by_production_concept_validation(lv, command, reason):
    concept = _response(lv)["concepts"][0]
    concept["shots"][0]["camera_dsl"] = command
    result = validate_concept(concept, lv[2], capabilities=CAPS)
    assert result["state"] == "FAIL"
    assert any(issue["code"] == "CAMERA_DSL" and reason in str(issue) for issue in result["issues"])


def test_existing_continuity_commands_use_upstream_cross_shot_state():
    shots = [{"shot_id": "s1", "camera_movement": "hold",
              "camera_dsl": "/INSERT:CLASP /SCREEN:L2R /AXIS:A-B"},
             {"shot_id": "s2", "camera_movement": "hold",
              "camera_dsl": "/CUTAWAY:CASE /SCREEN:L2R /AXIS:A-B /MATCHACTION:HAND",
              "continuity_from_previous": {"mode": "continuous_action", "expectation": "Carry the hand's action."}}]
    one, two = [row["state"] for row in camera_sequence(shots)]
    assert one["shot"]["function"] == "INSERT" and two["shot"]["function"] == "CUTAWAY"
    assert two["continuity"]["screen_direction"] == "L2R" and two["continuity"]["axis"] == "A-B"
    assert two["continuity"]["relation_to_previous_shot"][0]["type"] == "MATCHACTION"
    shots[1]["camera_dsl"] = shots[1]["camera_dsl"].replace("A-B", "B-A")
    with pytest.raises(ValueError, match="C01"):
        camera_sequence(shots)


@pytest.mark.parametrize("movement,command", [
    ("pull out", "/DOLLYOUT"), ("pan left", "/PAN:L"), ("pan right", "/PAN:R"),
    ("tilt up", "/TILT:UP"), ("tilt down", "/TILT:DOWN"), ("static", "/STATIC"),
])
def test_movement_annotation_has_to_match_the_approved_label(movement, command):
    spec = {"shot_id": "s1", "camera_movement": movement, "camera_dsl": command}
    state = camera_sequence([spec])[0]["state"]
    assert state["movement"] or state["rig"]["locked"]
    with pytest.raises(ValueError, match="approved movement"):
        camera_sequence([{**spec, "camera_movement": "slow push in"}])
