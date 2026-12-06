"""Rhythm-aware edit planning on UNFLAT's canonical timeline.

Input is the existing shot list (order, planned frame counts and *per-shot feasible frame counts* supplied by the
caller from its own source-interval / action evidence) and a music analysis from `rendering.rhythm.music`. Output is
a frame-exact re-allocation of the same shots, plus transitions and sound-effect cues. Nothing here invents footage,
reorders shots, drops shots or changes text: it only moves cut points, and only to durations the caller has declared
feasible.

Music-derived cut candidates come from OpenKatana's `music_plan.plan_cuts` (vendored unmodified) when the beat is
steady *and* confident; HyperFrames beats are used as the grid. Below the confidence gate the planner works in phrase
mode (section boundaries and strong onsets only) rather than snapping to a grid that real-music validation showed is
frequently wrong (octave and phase errors; see tests/test_rhythm_analysis.py docstring).

Placement is a small dynamic programme: choose N-1 cut frames so that every shot stays inside its feasible set, the
total length is unchanged, and the sum of (distance from planned length) + (penalty for a cut that is not on a musical
event) - (reward for strong events such as section changes, drops and downbeats) is minimal. Style changes only the
weights, the candidate pace and the transition/SFX vocabulary.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .vendor.openkatana import music_plan

SCHEMA = 'unflat.rhythm_edit/1'
BEAT_CONFIDENCE_GATE = 0.3   # real-music validation: HF steady & conf>=0.3 -> mean F 0.716 (9/26); below it, phrase mode

STYLES = {
    # pace: OpenKatana pace for the cut grid; burst: half-beat cuts after a drop.
    # deviation: cost per frame of moving away from the planned length (relative to off-grid penalty).
    'luxury': {'pace': 'bar', 'burst': False, 'deviation': 0.6, 'off_grid': 40.0, 'downbeat_bonus': 14.0,
               'section_bonus': 18.0, 'transition': 'dissolve', 'transition_s': 0.6, 'accent': 'dip_black',
               'sfx_on_cut': None, 'sfx_on_section': 'whoosh', 'sfx_on_reveal': 'ding', 'sfx_gain_offset_db': -4.0},
    'energetic': {'pace': 'auto', 'burst': True, 'deviation': 0.35, 'off_grid': 30.0, 'downbeat_bonus': 6.0,
                  'section_bonus': 14.0, 'transition': 'cut', 'transition_s': 0.0, 'accent': 'dip_white',
                  'sfx_on_cut': 'hit', 'sfx_on_section': 'whoosh', 'sfx_on_reveal': 'impact', 'sfx_gain_offset_db': 0.0},
    'cinematic': {'pace': 'two', 'burst': False, 'deviation': 0.5, 'off_grid': 36.0, 'downbeat_bonus': 8.0,
                  'section_bonus': 24.0, 'transition': 'cut', 'transition_s': 0.0, 'accent': 'dip_black',
                  'sfx_on_cut': None, 'sfx_on_section': 'riser', 'sfx_on_reveal': 'impact', 'sfx_gain_offset_db': -2.0},
}
ACCENT_S = {'dip_black': 0.5, 'dip_white': 0.2, 'dissolve': 0.6, 'wipe_left': 0.4, 'slide_left': 0.35}
MAX_SFX = 12   # renderer allows 16 timed SFX tracks; keep headroom


class RhythmEditError(ValueError):
    pass


@dataclass
class Slot:
    shot_id: str
    planned_ticks: int
    feasible: tuple[int, int]           # inclusive [min, max] frame counts the caller verified
    kind: str = 'video'                 # video | image | card
    role: str = 'shot'                  # shot | reveal | title | end_card
    handle_ticks: int = 0               # verified outgoing source frames after the shot (for transitions)
    lock: bool = False                  # keep planned length exactly
    extra: dict = field(default_factory=dict)


def _timeline_events(analysis, music_offset_s, total_s, fps, style):
    """Musical events on the delivery timeline: (frame, weight, kind, downbeat, section_index)."""
    shift = lambda t: t - music_offset_s
    steady = bool(analysis.get('steady_beat')) and (analysis.get('beat_confidence') or 0) >= BEAT_CONFIDENCE_GATE
    events = []
    if steady and analysis.get('tempo_bpm'):
        ok = {'duration': total_s, 'period': 60.0 / float(analysis['tempo_bpm']),
              'beats': [shift(b) for b in analysis['beats'] if 0 <= shift(b) <= total_s],
              'downbeats': [shift(b) for b in analysis['downbeats'] if 0 <= shift(b) <= total_s],
              'sections': [], 'phase': 0.0}
        for s in analysis['sections']:
            a, b = max(0.0, shift(s['t0'])), min(total_s, shift(s['t1']))
            if b > a:
                ok['sections'].append({**s, 't0': a, 't1': b, 'step_db': s.get('step_db') if a > 0 else None})
        if not ok['sections']:
            ok['sections'] = [{'t0': 0.0, 't1': total_s, 'label': 'mid', 'step_db': None}]
        ok['sections'][0] = {**ok['sections'][0], 't0': 0.0}
        if ok['beats']:
            ok['phase'] = ok['beats'][0]
        plan = music_plan.plan_cuts(ok, float(fps), pace=style['pace'], min_shot=0.15, burst=style['burst'])
        for c in plan['cuts']:
            weight = {'drop': style['section_bonus'] * 1.3, 'section': style['section_bonus']}.get(c['kind'], 0.0)
            weight += style['downbeat_bonus'] if c.get('downbeat') else 0.0
            events.append((c['frame'], weight, c['kind'], bool(c.get('downbeat')), c['section']))
        grid = {round(t * fps) for t in ok['beats']}
        known = {e[0] for e in events}
        events += [(f, style['downbeat_bonus'] * 0.25, 'beat', False, None) for f in sorted(grid - known)]
        mode = 'beat_grid'
        suggestions = plan['suggestions']
    else:
        for i, s in enumerate(analysis.get('sections') or []):
            t = shift(s['t0'])
            if 0 < t < total_s:
                events.append((round(t * fps), style['section_bonus'], 'section', False, i))
        for t in analysis.get('strong_onsets') or []:
            t = shift(t)
            if 0 < t < total_s:
                events.append((round(t * fps), style['downbeat_bonus'] * 0.5, 'onset', False, None))
        mode = 'phrase'
        suggestions = []
    best = {}
    for e in events:
        if e[0] not in best or e[1] > best[e[0]][1]:
            best[e[0]] = e
    return mode, steady, sorted(best.values()), suggestions


def plan_rhythm_edit(slots: list[Slot], analysis: dict, *, fps: float, total_ticks: int, style: str,
                     music_offset_s: float = 0.0, transitions_enabled: bool = True) -> dict:
    if style not in STYLES:
        raise RhythmEditError(f'unknown style {style!r} (have {", ".join(STYLES)})')
    if not slots:
        raise RhythmEditError('no shots to edit')
    cfg = STYLES[style]
    if sum(s.planned_ticks for s in slots) != total_ticks:
        raise RhythmEditError('planned shot lengths do not add up to the timeline length')
    for s in slots:
        lo, hi = s.feasible
        if s.lock:
            lo = hi = s.planned_ticks
        if not 1 <= lo <= hi or not lo <= s.planned_ticks <= hi:
            raise RhythmEditError(f'shot {s.shot_id}: planned length {s.planned_ticks} outside its feasible set {s.feasible}')
    total_s = total_ticks / fps
    mode, steady, events, suggestions = _timeline_events(analysis, music_offset_s, total_s, fps, cfg)
    event_at = {e[0]: e for e in events}

    # Dynamic programme over cut frames. State: (shot index, end frame). Transition cost uses feasible ranges only.
    n = len(slots)
    INF = float('inf')
    best = [{0: (0.0, None)}]
    for i, s in enumerate(slots):
        lo, hi = (s.planned_ticks, s.planned_ticks) if s.lock else s.feasible
        layer = {}
        for start, (cost, _) in best[i].items():
            ends = [total_ticks] if i == n - 1 else range(start + lo, min(start + hi, total_ticks - 1) + 1)
            for end in ends:
                if end - start < lo or end - start > hi:
                    continue
                c = cost + cfg['deviation'] * abs((end - start) - s.planned_ticks)
                if i < n - 1:
                    e = event_at.get(end)
                    c += -e[1] if e else cfg['off_grid']
                    if e is None:   # small credit for being within one frame of an event (rounding)
                        near = event_at.get(end - 1) or event_at.get(end + 1)
                        if near:
                            c -= near[1] * 0.5 + cfg['off_grid'] * 0.5
                if c < layer.get(end, (INF,))[0]:
                    layer[end] = (c, start)
        if not layer:
            raise RhythmEditError(f'no feasible cut for shot {s.shot_id}; keep the planned edit')
        best.append(layer)
    if total_ticks not in best[n]:
        raise RhythmEditError('feasible shot lengths cannot fill the timeline exactly; keep the planned edit')
    ends, f = [], total_ticks
    for i in range(n, 0, -1):
        ends.append(f)
        f = best[i][f][1]
    ends.reverse()
    starts = [0] + ends[:-1]

    shots_out, cue_list, decisions = [], [], []
    for i, (s, a, b) in enumerate(zip(slots, starts, ends)):
        event = event_at.get(a) or (event_at.get(a - 1) if a else None) or (event_at.get(a + 1) if a else None)
        transition = {'type': 'cut'}
        if i and transitions_enabled:
            prev = slots[i - 1]
            wanted, secs = cfg['transition'], cfg['transition_s']
            if event and event[2] in ('section', 'drop'):
                wanted, secs = cfg['accent'], ACCENT_S.get(cfg['accent'], 0.4)
            if s.role in ('end_card', 'title') and wanted == 'cut':
                wanted, secs = cfg['accent'], ACCENT_S.get(cfg['accent'], 0.4)
            if wanted != 'cut':
                count = max(2, round(secs * fps))
                count = min(count, b - a, ends[i - 1] - starts[i - 1])
                if prev.kind == 'video' and prev.handle_ticks < count:
                    decisions.append({'shot_id': s.shot_id, 'transition': wanted,
                                      'outcome': 'cut', 'reason': f'outgoing handle {prev.handle_ticks} < {count} frames'})
                elif prev.kind == 'card' and wanted not in ('dip_black', 'dip_white', 'dissolve'):
                    decisions.append({'shot_id': s.shot_id, 'transition': wanted, 'outcome': 'cut',
                                      'reason': 'card outgoing shot'})
                elif count >= 2:
                    transition = {'type': wanted, 'duration_ticks': count}
        sfx_name = None
        if i and event:
            if event[2] in ('section', 'drop'):
                sfx_name = cfg['sfx_on_section']
            elif cfg['sfx_on_cut'] and event[3]:
                sfx_name = cfg['sfx_on_cut']
        if s.role in ('reveal', 'end_card', 'title') and cfg['sfx_on_reveal']:
            sfx_name = cfg['sfx_on_reveal']
        if sfx_name:
            lead = {'whoosh': 0.2, 'riser': 1.4}.get(sfx_name, 0.0)
            at = max(0.0, a / fps - lead)
            cue_list.append({'sfx': sfx_name, 'at_s': round(at, 4), 'shot_id': s.shot_id,
                             'event': event[2] if event else s.role})
        shots_out.append({'shot_id': s.shot_id, 'timeline_in': a, 'duration_ticks': b - a,
                          'planned_ticks': s.planned_ticks, 'delta_ticks': (b - a) - s.planned_ticks,
                          'cut_event': ({'kind': event[2], 'downbeat': event[3]} if (event and i) else None),
                          'transition_in': transition})
    cue_list = sorted(cue_list, key=lambda c: c['at_s'])[:MAX_SFX]
    on_event = sum(1 for sh in shots_out[1:] if sh['cut_event'])
    return {'schema': SCHEMA, 'style': style, 'mode': mode, 'steady_beat': steady,
            'beat_confidence': analysis.get('beat_confidence'), 'tempo_bpm': analysis.get('tempo_bpm'),
            'music_sha256': analysis.get('source_sha256'), 'music_offset_s': music_offset_s, 'fps': fps,
            'total_ticks': total_ticks, 'shots': shots_out, 'sfx': cue_list, 'decisions': decisions,
            'cuts_on_musical_events': [on_event, max(0, n - 1)],
            'provenance': {'cut_grid': 'openkatana music_plan.plan_cuts' if mode == 'beat_grid' else
                           'phrase mode: openkatana level sections + strong onsets',
                           'beats': 'hyperframes rhythm()', 'gate': BEAT_CONFIDENCE_GATE}}


def retime_text_layers(layers: list[dict], old_s: float, new_s: float) -> list[dict]:
    """Keep exact copy; scale overlay timing with the shot so reading order and relative hierarchy are unchanged."""
    if not layers or abs(old_s - new_s) < 1e-9:
        return layers
    k = new_s / old_s
    out = []
    for layer in layers:
        layer = dict(layer)
        start = float(layer.get('start_s') or 0) * k
        end = float(layer.get('end_s') if layer.get('end_s') is not None else old_s) * k
        layer['start_s'] = round(min(start, new_s), 6)
        layer['end_s'] = round(min(end, new_s), 6)
        out.append(layer)
    return out
