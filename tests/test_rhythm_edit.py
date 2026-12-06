"""Rhythm edit planner invariants: same shots, same total, feasible lengths only, cuts on musical events."""
import pytest

from rendering.rhythm.edit import BEAT_CONFIDENCE_GATE, RhythmEditError, Slot, plan_rhythm_edit, retime_text_layers


def analysis(bpm=120.0, seconds=30.0, confidence=0.6, steady=True):
    p = 60 / bpm
    beats = [round(0.1 + i * p, 4) for i in range(int((seconds - 0.1) / p))]
    return {'steady_beat': steady, 'beat_confidence': confidence, 'tempo_bpm': bpm, 'beats': beats,
            'downbeats': beats[::4], 'source_sha256': 'x' * 64,
            'sections': [{'t0': 0.0, 't1': 12.0, 'label': 'mid', 'step_db': None},
                         {'t0': 12.0, 't1': seconds, 'label': 'loud', 'step_db': 5.0}],
            'strong_onsets': [3.3, 12.0, 20.4]}


def slots(fps=30):
    planned = [150, 120, 150, 150, 120, 210]   # 30 s
    out = []
    for i, t in enumerate(planned):
        out.append(Slot(f's{i}', t, (t - 45, t + 45), kind='card' if i == 5 else 'video',
                        role='end_card' if i == 5 else 'shot', handle_ticks=30))
    return out


@pytest.mark.parametrize('style', ['luxury', 'energetic', 'cinematic'])
def test_cuts_land_on_music_and_respect_feasible_lengths(style):
    s = slots()
    plan = plan_rhythm_edit(s, analysis(), fps=30, total_ticks=900, style=style)
    assert [x['shot_id'] for x in plan['shots']] == [x.shot_id for x in s]
    assert sum(x['duration_ticks'] for x in plan['shots']) == 900
    for slot, out in zip(s, plan['shots']):
        assert slot.feasible[0] <= out['duration_ticks'] <= slot.feasible[1]
    on, total = plan['cuts_on_musical_events']
    assert plan['mode'] == 'beat_grid' and on == total == 5
    cut_frames = [x['timeline_in'] for x in plan['shots'][1:]]
    beat_frames = {round((0.1 + i * 0.5) * 30) for i in range(60)}
    assert all(any(abs(f - b) <= 1 for b in beat_frames) for f in cut_frames)
    assert plan['shots'][-1]['transition_in']['type'] != 'cut'   # the end card gets an accent transition


def test_low_confidence_beat_uses_phrase_mode_not_a_grid():
    plan = plan_rhythm_edit(slots(), analysis(confidence=BEAT_CONFIDENCE_GATE - 0.01), fps=30, total_ticks=900,
                            style='energetic')
    assert plan['mode'] == 'phrase' and plan['steady_beat'] is False
    assert sum(x['duration_ticks'] for x in plan['shots']) == 900


def test_missing_outgoing_handle_keeps_a_cut_and_records_why():
    s = slots()
    for x in s:
        x.handle_ticks = 0
    plan = plan_rhythm_edit(s, analysis(), fps=30, total_ticks=900, style='luxury')
    assert all(x['transition_in']['type'] == 'cut' for x in plan['shots'][:-1])
    assert plan['decisions'] and all(d['outcome'] == 'cut' for d in plan['decisions'])


def test_locked_and_infeasible_shots():
    s = slots()
    s[0].lock = True
    plan = plan_rhythm_edit(s, analysis(), fps=30, total_ticks=900, style='energetic')
    assert plan['shots'][0]['duration_ticks'] == 150
    with pytest.raises(RhythmEditError):
        plan_rhythm_edit([Slot('a', 100, (90, 110)), Slot('b', 100, (90, 110))], analysis(), fps=30,
                         total_ticks=250, style='luxury')


def test_text_layers_keep_exact_copy_and_relative_timing():
    layers = [{'text': 'Exact copy', 'start_s': 0.5, 'end_s': 4.5}]
    out = retime_text_layers(layers, 5.0, 4.0)
    assert out[0]['text'] == 'Exact copy' and out[0]['start_s'] == 0.4 and out[0]['end_s'] == 3.6
