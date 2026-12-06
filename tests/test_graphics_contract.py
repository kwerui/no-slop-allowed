"""Planner-Renderer graphics contract: a moving deterministic_graphics shot (compiled to a motion_graphic) must be
the renderer's executable fade_in preset with explicit primitives before concept selection, never only at render
preflight (LV live run run_f58383ff0e73, shot b5: fade_in card with no rendering.graphics)."""
import copy

import pytest

import agent.planner as planner
from agent.planner import SYSTEM, apply_edits, repair_scope
from creative.planning import graphics_feasibility, render_canvas, validate_concept
from test_planner_live_contract import CAPS, live, lv, message_edit, plan_with  # noqa: F401  (fixture reuse)

RULE = {"type": "rectangle_fade_in", "box_xywh": [760, 700, 400, 4], "color": "#B08D57",
        "start_s": 0.4, "end_s": 2.5, "fade_s": 0.5}


def card_concept(rendering=None):
    """The real live answer's first concept, its final shot turned into the failing live shape: a moving
    deterministic card (fade_in, hold) that names its capability but carries no executable graphics."""
    concept = copy.deepcopy(live()['concepts'][0])
    shot = concept['shots'][-1]
    shot.update(modality='deterministic_graphics', subject_actions=['fade_in'], camera_movement='hold',
                capability_id='graphics-fade-in', reference_ids=[], requires_exact_identity=False,
                permitted_fallback='retry_same_stage')
    shot.pop('rendering', None)
    if rendering is not None:
        shot['rendering'] = rendering
    return concept, shot['shot_id']


def graphics_issues(concept, direction):
    return [i for i in validate_concept(concept, direction, capabilities=CAPS)['issues']
            if i['code'] == 'RENDERING_INTENT']


def test_moving_card_without_graphics_fails_before_selection(lv):
    _, _, direction = lv
    concept, sid = card_concept()
    issues = graphics_issues(concept, direction)
    assert [(i['state'], i['shot_id']) for i in issues] == [('FAIL', sid)]
    assert 'rendering.graphics' in issues[0]['message']


def test_valid_primitives_on_the_delivery_canvas_pass(lv):
    _, _, direction = lv
    concept, _ = card_concept({'graphics': [RULE]})
    assert graphics_issues(concept, direction) == []


@pytest.mark.parametrize('bad,fragment', [
    ({**RULE, 'box_xywh': [1800, 700, 400, 4]}, 'exceeds canvas'),       # outside the 1920-wide canvas
    ({**RULE, 'box_xywh': [760, 700, 401, 4]}, 'unsupported dimensions'),   # odd width
    ({**RULE, 'end_s': 99}, 'timing exceeds'),                              # past the shot
    ({**RULE, 'fade_s': 0.01}, 'two frames'),                               # fade below two frames
    ({**RULE, 'type': 'slide_in'}, 'rectangle_fade_in'),                    # unsupported primitive
])
def test_renderer_geometry_and_frame_timing_rules_apply_at_planning(lv, bad, fragment):
    _, _, direction = lv
    concept, sid = card_concept({'graphics': [bad]})
    issues = graphics_issues(concept, direction)
    assert issues and issues[0]['shot_id'] == sid and fragment in issues[0]['message']


def test_only_the_fade_in_hold_preset_is_executable():
    canvas = {'width': 1920, 'height': 1080, 'fps': '30/1'}
    shot = {'shot_id': 's9', 'duration_s': 3, 'rendering': {'graphics': [RULE]}}
    assert graphics_feasibility({**shot, 'subject_actions': ['fade_in'], 'camera_movement': 'hold'}, canvas) == []
    assert graphics_feasibility({**shot, 'subject_actions': ['fade_in'], 'camera_movement': 'pan left'}, canvas)
    assert graphics_feasibility({**shot, 'subject_actions': [], 'camera_movement': 'slow push in'}, canvas)


def test_static_title_cards_are_unaffected(lv):
    _, _, direction = lv
    concept, _ = card_concept()
    concept['shots'][-1].update(subject_actions=[], permitted_fallback='hold_as_designed')
    concept['shots'][-1].pop('capability_id')
    assert graphics_issues(concept, direction) == []


def test_canvas_is_the_one_the_planner_shows_the_model(monkeypatch, tmp_path):
    import json
    cfg = tmp_path / 'c.json'
    cfg.write_text(json.dumps({'production_output': {'width': 1920, 'height': 1080, 'fps': '30/1'}}))
    monkeypatch.setenv('SLON_CREATIVE_CONFIG', str(cfg))
    assert planner._render_canvas(aspect='16:9') == render_canvas('16:9') == {'width': 1920, 'height': 1080,
                                                                             'fps': '30/1'}


def test_system_prompt_states_the_graphics_contract():
    for rule in ('subject_actions ["fade_in"], camera_movement hold', 'nonempty',
                 'rendering.graphics list of 1..8', 'Overlays alone do not animate a card'):
        assert rule in SYSTEM


def test_rendering_issue_opens_only_the_affected_shot_rendering(lv):
    _, _, direction = lv
    concept, sid = card_concept()
    issues = graphics_issues(concept, direction)
    scope = repair_scope(issues, concept)
    assert scope == {'concept_fields': [], 'shots': {sid: ['rendering']}}
    other = concept['shots'][0]['shot_id']
    child, applied, refused = apply_edits(concept, [
        {'shot_id': sid, 'field': 'rendering', 'value': {'graphics': [RULE]}},
        {'shot_id': sid, 'field': 'subject_actions', 'value': []},          # never silently drops the animation
        {'shot_id': other, 'field': 'rendering', 'value': {'graphics': [RULE]}}], scope)
    assert [a['path'] for a in applied] == [f'shots[{sid}].rendering'] and len(refused) == 2
    assert child['shots'][-1]['subject_actions'] == ['fade_in'] and graphics_issues(child, direction) == []


def _repair(sid, rendering=True):
    edits = message_edit()['edits']
    if rendering:
        edits.append({'shot_id': sid, 'field': 'rendering', 'value': {'graphics': [RULE]}, 'reason': 'fixture'})
    return {'edits': edits}


def test_scoped_repair_makes_the_card_executable_before_production(lv, tmp_path):
    from creative.production import _preflight_storyboard
    from creative.routes import delivery_output
    concept, sid = card_concept()
    p, transport = plan_with(lv, [{'concepts': [concept]}, _repair(sid)])
    repair = [r for r in planner.json.loads(transport.calls[1][1]['prompt'])['validation_issues']]
    assert {'code': 'RENDERING_INTENT', 'shot_id': sid} in [{k: r[k] for k in ('code', 'shot_id')} for r in repair]
    log = p.creative_planning['planner_resolution']['repair']
    assert log['state'] == 'applied' and f'shots[{sid}].rendering' in [e['path'] for e in log['edits']]
    card = next(s for s in p.shots if s.shot_id == sid)
    assert card.modality == 'motion_graphic' and card.action == 'fade_in' and card.rendering['graphics']
    # the renderer's unchanged preflight accepts what planning admitted
    from creative import _font
    font = _font()
    if not font:
        pytest.skip('production typography font unavailable')
    _preflight_storyboard(p, delivery_output(None, p.aspect_ratio), p.production_design or {}, font, tmp_path)


def test_unrepaired_card_is_rejected_never_handed_to_production(lv):
    concept, sid = card_concept()
    p, transport = plan_with(lv, [{'concepts': [concept]}, _repair(sid, rendering=False)])
    assert len(transport.calls) == 2                                   # one bounded repair, no more
    failure = p.creative_planning['planner_failure']
    assert failure['resolution']['repair']['state'] == 'rejected_by_validation'
    assert ('RENDERING_INTENT', sid) in {(i['code'], i['shot_id']) for r in failure['rejections'] for i in r['issues']}
    assert p.creative_planning['planner_mode'] == 'grounded_fallback'
