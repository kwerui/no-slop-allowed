"""LV run4 a_s1/a_s1b were amended from exhausted motion shots to held stills (generated_still, camera hold, no
action). Their planned end state stayed a mandatory `event_order` atom, but the still's keyframe prompt carried
only the description, so intent verification stayed UNKNOWN and HAPE blocked. A held still is its own ending:
its keyframe prompt now states that end state verbatim, and verification establishes it from that text."""
from core.config import ExecutionConfig
from core.schemas import Shot
from creative.prompt_engine.expand import structure_prompt
from creative.prompt_engine.intent import extract_atoms
from creative.prompt_engine.verify import verify_deterministic
from hape_fixtures import brief, plan

ON = ExecutionConfig(hape_enabled=True)


def _plan(modality, action, camera):
    p = plan(overlays=False, facts=False)
    s = p.shots[0]
    shot = Shot(shot_id=s.shot_id, duration_s=s.duration_s, description="a closed leather trunk on a workbench",
                camera=camera, action=action, end_state="the trunk rests closed in warm window light",
                modality=modality, motion_requirement="none" if modality == "generated_still" else s.motion_requirement)
    return p.model_copy(update={"shots": [shot], "references": []})


def _verify(p, stage):
    m = extract_atoms(brief(), p)
    v = structure_prompt(intent=m, plan=p, shot=p.shots[0], stage=stage, config=ON, run_id="r")
    r = verify_deterministic(v, m, plan=p, shot=p.shots[0])
    end = next(a.atom_id for a in m.atoms if a.kind == "event_order" and a.origin == "plan")
    return v, r, {x.atom_id: x.verdict for x in r.verdicts}.get(end)


def test_held_still_keyframe_states_and_preserves_its_end_state():
    v, r, verdict = _verify(_plan("generated_still", "", "hold"), "keyframe")
    assert "Held final state: the trunk rests closed in warm window light" in v.text()
    assert verdict == "PRESERVED"


def test_video_keyframe_still_leaves_its_ending_to_the_motion_stage():
    v, _, verdict = _verify(_plan("generated_video", "the trunk lid opens", "static"), "keyframe")
    assert "Held final state" not in v.text() and verdict is None
