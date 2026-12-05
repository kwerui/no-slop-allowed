"""Production editing only retimes to lengths the evaluator's own intervals still verify."""
import pytest

from core.schemas import CheckResult, EvaluationReport, Shot, UsableInterval
from creative.production import select_interval
from creative.rhythm_production import _feasible, _window, parse_editing


def _shot(duration=4.0, requirement='subject'):
    return Shot(shot_id='s1', duration_s=duration, description='MOCK', modality='generated_video',
                motion_requirement=requirement, action='MOCK')


def _report(start=0.0, end=8.0, action=(3.0, 4.0)):
    return EvaluationReport(kind='clip', subject_uri='MOCK', checks=[
        CheckResult(check_id='action:s1', family='action', state='PASS', mandatory=True,
                    observed={'action_range_s': list(action)})],
        usable_intervals=[UsableInterval(start_s=start, end_s=end, action_state='PASS', action_evidence='MOCK')])


def test_span_reports_every_verified_in_point_without_changing_the_default():
    shot, report = _shot(), _report()
    first, last, end = select_interval(shot, 8, report, fps=30, span=True)
    assert select_interval(shot, 8, report, fps=30) == first == 0
    assert last == 3.0 and end == 8       # in-points 0..3 s keep the 3..4 s action inside a 4 s shot


def test_feasible_lengths_are_exactly_those_select_interval_verifies():
    shot, report = _shot(), _report(start=1.0, end=6.0, action=(2.0, 4.5))
    ev = {'kind': 'video', 'report': report, 'source_duration_s': 8.0}
    lo, hi = _feasible(shot, ev, 30, 120, 45, select_interval)
    assert (lo, hi) == (75, 150)          # >= 2.5 s keeps the action; <= 5 s fits the 1..6 s interval
    for ticks in range(60, 170):
        assert (_window(shot, ev, 30, ticks, select_interval) is not None) == (lo <= ticks <= hi)


def test_required_start_is_preserved_for_targeted_repairs():
    shot, report = _shot(), _report()
    ev = {'kind': 'video', 'report': report, 'source_duration_s': 8.0}
    assert _window(shot, ev, 30, 120, select_interval, required_start=2.0)[:2] == (2.0, 2.0)
    assert _window(shot, ev, 30, 120, select_interval, required_start=3.5) is None


def test_configuration_is_strict():
    assert parse_editing({'rhythm': {'enabled': True, 'style': 'cinematic'}})['style'] == 'cinematic'
    for bad in ({'rhythm': {'enabled': True, 'style': 'tiktok'}}, {'rhythm': {'max_shift_s': 9}},
                {'colour': {}}, {'sfx': {'gain_db': 40}}, {'motion_graphics': {'lower_third': True}}):
        with pytest.raises(ValueError):
            parse_editing(bad)


def _plan(durations=(4.0, 4.0)):
    from core.schemas import OverlaySpec, Plan
    shots = [Shot(shot_id=f's{i}', duration_s=d, description='MOCK', modality='generated_video',
                  motion_requirement='subject', action='MOCK',
                  overlays=[OverlaySpec(overlay_id=f'o{i}', text='Exact', start_s=0.5, end_s=d - 0.5)])
             for i, d in enumerate(durations)]
    return Plan(brief_id='b', concept='MOCK', format='MOCK', duration_s=sum(durations), shots=shots)


def _cand(plan, editing=True):
    from core.schemas import Candidate
    params = {'plan_snapshot': plan.model_dump(mode='json')}
    if editing:
        params['editing'] = {'plan': {'style': 'luxury'}}
    return Candidate(brief_id='b', plan_id=plan.plan_id, asset_uri='MOCK', params=params)


def test_pipeline_adopts_only_the_rendered_edit_timing():
    from core.pipeline import adopt_edited_timing
    planned = _plan()
    edited = _plan((3.5, 4.5)).model_copy(update={'plan_id': planned.plan_id, 'brief_id': planned.brief_id})
    adopted = adopt_edited_timing(planned, _cand(edited))
    assert [s.duration_s for s in adopted.shots] == [3.5, 4.5]
    assert adopted.shots[1].overlays[0].end_s == 4.0 and adopted.plan_id == planned.plan_id
    assert adopt_edited_timing(planned, _cand(edited, editing=False)) is planned    # no editing: unchanged
    for bad in (_plan((3.0, 4.5)),                                                    # total changed
                _plan().model_copy(update={'shots': list(reversed(_plan().shots))})): # order changed
        with pytest.raises(ValueError):
            adopt_edited_timing(planned, _cand(bad))
    changed = edited.model_copy(update={'shots': [edited.shots[0].model_copy(update={'action': 'other'}),
                                                  edited.shots[1]]})
    with pytest.raises(ValueError, match='more than timing'):
        adopt_edited_timing(planned, _cand(changed))
