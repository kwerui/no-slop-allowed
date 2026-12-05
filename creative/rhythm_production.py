"""Production rhythm editing: music-aware cuts, cut-on-action, transitions, event SFX and HyperFrames titles.

Runs inside `creative.production.render` after every shot is produced and evaluated and *before* boundary continuity
is assessed, so continuity always judges the edited boundaries. It never invents footage, reorders or drops shots,
or changes text: a shot length may only move to a value for which `select_interval` (the evaluator's own usable,
action-complete intervals) still proves a source in-point, and the in-point stays inside that verified window.

Root runs plan the edit and write the retimed shot lengths into the plan snapshot. Targeted repairs inherit them
from that snapshot (no re-planning, so unaffected shots keep their accepted cuts) and re-apply the recorded
transitions, cues and titles, re-verifying every transition handle against the repaired sources.

Configuration (creative config `editing`):
  {"rhythm": {"enabled": true, "style": "luxury|energetic|cinematic", "max_shift_s": 1.5, "cut_on_action": true},
   "sfx": {"enabled": true, "gain_db": 0},
   "motion_graphics": {"end_card": true, "accent": "#d8b46a"}}
"""
from __future__ import annotations

import math
from fractions import Fraction
from pathlib import Path

from core.schemas import MediaAsset, thaw

from .media import digest, inspect_media, offload

SCHEMA = 'unflat.production_editing/1'
OPENKATANA = 'b9282bf0740a7df5b5a8862b5e289ef4cd642641'


def parse_editing(raw) -> dict:
    if not isinstance(raw, dict) or set(raw) - {'rhythm', 'sfx', 'motion_graphics'}:
        raise ValueError('editing: supported sections are rhythm, sfx, motion_graphics')
    from rendering.rhythm.edit import STYLES
    rhythm = raw.get('rhythm') or {}
    if not isinstance(rhythm, dict) or set(rhythm) - {'enabled', 'style', 'max_shift_s', 'cut_on_action'}:
        raise ValueError('editing.rhythm: enabled, style, max_shift_s, cut_on_action')
    style = rhythm.get('style', 'luxury')
    shift = rhythm.get('max_shift_s', 1.5)
    if style not in STYLES or type(rhythm.get('enabled', False)) is not bool or \
            not isinstance(shift, (int, float)) or not 0 <= shift <= 3:
        raise ValueError(f'editing.rhythm: style in {sorted(STYLES)}, enabled boolean, max_shift_s in [0, 3]')
    sfx = raw.get('sfx') or {}
    if not isinstance(sfx, dict) or set(sfx) - {'enabled', 'gain_db'} or \
            not isinstance(sfx.get('gain_db', 0), (int, float)) or not -30 <= sfx.get('gain_db', 0) <= 6:
        raise ValueError('editing.sfx: enabled, gain_db in [-30, 6]')
    graphics = raw.get('motion_graphics') or {}
    if not isinstance(graphics, dict) or set(graphics) - {'end_card', 'accent'}:
        raise ValueError('editing.motion_graphics: end_card, accent')
    return {'rhythm': bool(rhythm.get('enabled')), 'style': style, 'max_shift_s': float(shift),
            'cut_on_action': bool(rhythm.get('cut_on_action', True)), 'sfx': bool(sfx.get('enabled')),
            'sfx_gain_db': float(sfx.get('gain_db', 0)), 'end_card_motion': bool(graphics.get('end_card')),
            'accent': graphics.get('accent', '#d8b46a')}


def _ticks(plan, fps):
    from rendering.rational import frame_span, to_fraction
    out, cursor = {}, Fraction(0)
    for shot in plan.shots:
        end = cursor + to_fraction(shot.duration_s)
        out[shot.shot_id] = frame_span(cursor, end, fps)
        cursor = end
    return out


def _window(shot, ev, fps, ticks, select_interval, required_start=None):
    """(first in-point s, last in-point s, verified interval end s) for `ticks` frames, or None if unverified."""
    if shot.motion_requirement == 'none':
        start = required_start or 0
        if start * fps + ticks > math.floor(ev['source_duration_s'] * fps + 1e-6):
            return None
        return start, start, ev['source_duration_s']
    try:
        return select_interval(shot, ev['source_duration_s'], ev['report'], fps=float(fps),
                               required_start=required_start, delivery_ticks=ticks, span=True)
    except ValueError:
        return None


def _feasible(shot, ev, fps, planned, shift, select_interval):
    lo = hi = planned
    while lo - 1 >= max(1, planned - shift) and _window(shot, ev, fps, lo - 1, select_interval):
        lo -= 1
    while hi + 1 <= planned + shift and _window(shot, ev, fps, hi + 1, select_interval):
        hi += 1
    return lo, hi


async def apply_editing(*, plan, parent, editing, board_shots, evidence, fps, output, root, deadline, design, font):
    """Returns (plan, board_shots, new assets, record). The record is stored in candidate params['editing']."""
    from rendering.rhythm.edit import STYLES, RhythmEditError, Slot, plan_rhythm_edit, retime_text_layers
    from .production import select_interval
    cfg = parse_editing(editing)
    fps = Fraction(fps)
    root = Path(root)
    by_id = {s.shot_id: s for s in plan.shots}
    if [s['shot_id'] for s in board_shots] != [s.shot_id for s in plan.shots]:
        raise ValueError('Editing needs the produced shots in plan order')
    ticks = _ticks(plan, fps)
    total = sum(ticks.values())
    record = {'schema': SCHEMA, 'config': cfg, 'decisions': [], 'shots': {}}
    inherited = thaw(parent.params.get('editing') or {}) if parent is not None else None
    music = getattr(plan, 'production_audio', None)
    analysis = None
    if cfg['rhythm'] or cfg['sfx'] or cfg['end_card_motion']:
        if not music:
            raise ValueError('Rhythm editing, SFX and beat-timed titles need the approved music; none is selected')
        sha = await offload(digest, deadline=deadline, operation='creative.editing.hash', path=music['path'])
        if music.get('approval') != 'approved' or sha != music.get('sha256'):
            raise ValueError('Editing analyses only approved, hash-locked music')
        from rendering.rhythm.music import analyze_music
        analysis = await offload(analyze_music, deadline=deadline, operation='creative.editing.music', max_s=240,
                                 path=music['path'], cache_dir=root.parent / 'rhythm-cache')
        record['music'] = {k: analysis.get(k) for k in ('source_sha256', 'tempo_bpm', 'beat_confidence',
                                                       'steady_beat', 'beat_reason', 'meter')}
        record['music']['sections'] = [{k: s.get(k) for k in ('t0', 't1', 'label')} for s in analysis['sections']]

    # ---------------------------------------------------------------------------------------------- cut placement
    edit_plan = None
    if inherited:
        edit_plan = inherited.get('plan')            # lengths already in the plan snapshot; keep accepted cuts
        record['mode'] = 'inherited'
    elif cfg['rhythm']:
        shift = round(cfg['max_shift_s'] * fps)
        slots = []
        for spec in board_shots:
            sid, ev = spec['shot_id'], evidence.get(spec['shot_id'])
            planned = ticks[sid]
            if ev and ev['kind'] == 'video':
                lo, hi = _feasible(by_id[sid], ev, fps, planned, shift, select_interval)
                win = _window(by_id[sid], ev, fps, planned, select_interval)
                handle = math.floor(win[2] * fps + 1e-6) - (round(win[0] * fps) + planned)
                slots.append(Slot(sid, planned, (lo, hi), kind='video', handle_ticks=max(0, handle)))
            elif spec.get('end_card'):
                floor_ = max(1, round(Fraction(3, 2) * fps))
                slots.append(Slot(sid, planned, (max(floor_, planned - shift), planned + shift), kind='card',
                                  role='end_card'))
            elif ev and ev['kind'] == 'image':
                slots.append(Slot(sid, planned, (max(1, planned - shift), planned + shift), kind='image'))
            else:   # pre-rendered deterministic graphic or anything without retiming evidence: keep exactly
                slots.append(Slot(sid, planned, (planned, planned), kind='card' if not spec.get('asset_id') else 'image',
                                  lock=True))
        try:
            edit_plan = plan_rhythm_edit(slots, analysis, fps=float(fps), total_ticks=total, style=cfg['style'])
            record['mode'] = edit_plan['mode']
            record['feasible_ticks'] = {s.shot_id: list(s.feasible) for s in slots}
        except RhythmEditError as exc:
            record['decisions'].append({'scope': 'edit', 'outcome': 'kept_planned_edit', 'reason': str(exc)})
            record['mode'] = 'kept_planned_edit'
    record['plan'] = edit_plan

    # -------------------------------------------------------------------------------------- apply lengths + in-points
    new_shots, cursor = [], 0
    plan_shots = []
    for index, spec in enumerate(board_shots):
        sid = spec['shot_id']
        shot, old = by_id[sid], ticks[sid]
        planned = next((p for p in edit_plan['shots'] if p['shot_id'] == sid), None) if edit_plan else None
        new = planned['duration_ticks'] if (planned and not inherited) else old
        spec = dict(spec)
        info = {'planned_ticks': old, 'ticks': new, 'timeline_in': cursor}
        ev = evidence.get(sid)
        if ev and ev['kind'] == 'video':
            win = _window(shot, ev, fps, new, select_interval, ev.get('required_start'))
            if win is None:
                raise ValueError(f'Editing chose an unverified length for {sid}; keep the planned edit')
            first, last, end = win
            start = first
            if cfg['cut_on_action'] and last > first and not inherited and ev.get('required_start') is None:
                from rendering.rhythm.visual import cut_on_action_start, motion_profile
                profile = await offload(motion_profile, deadline=deadline, operation='creative.editing.motion',
                                        max_s=60, path=ev['uri'], t0=first, t1=min(end, last + 0.45))
                choice = cut_on_action_start(profile, first, last, fps=float(fps))
                start = choice['source_in_s']
                info['cut_on_action'] = choice
            elif inherited or ev.get('required_start') is not None:
                start = spec['source_in_s']        # accepted trim stays exactly as approved
            spec['source_in_s'] = start
            info['handle_ticks'] = max(0, math.floor(end * fps + 1e-6) - (round(start * fps) + new))
            info['source_in_s'] = start
        if new != old:
            seconds = float(Fraction(new) / fps)
            if spec.get('text_layers'):
                spec['text_layers'] = retime_text_layers(spec['text_layers'], float(Fraction(old) / fps), seconds)
            spec['duration_s'] = seconds
            overlays = [o.model_copy(update={k: (None if getattr(o, k) is None else
                                                 round(getattr(o, k) * seconds / shot.duration_s, 6))
                                             for k in ('start_s', 'end_s')}) for o in shot.overlays]
            shot = shot.model_copy(update={'duration_s': seconds, 'overlays': overlays})
        plan_shots.append(shot)
        record['shots'][sid] = info
        new_shots.append(spec)
        cursor += new
    if sum(v['ticks'] for v in record['shots'].values()) != total:
        raise ValueError('Editing changed the film length')
    plan = plan.model_copy(update={'shots': plan_shots})
    if _ticks(plan, fps) != {sid: v['ticks'] for sid, v in record['shots'].items()}:
        raise ValueError('Retimed plan does not reproduce the edited frame counts')

    # ---------------------------------------------------------------------------------------------- transitions
    if edit_plan:
        wanted = {p['shot_id']: p['transition_in'] for p in edit_plan['shots']}
        for index, spec in enumerate(new_shots):
            t = wanted.get(spec['shot_id']) or {'type': 'cut'}
            if index == 0 or t['type'] == 'cut':
                continue
            prev = new_shots[index - 1]
            prev_info = record['shots'][prev['shot_id']]
            count = min(t['duration_ticks'], round(fps), prev_info['ticks'], record['shots'][spec['shot_id']]['ticks'])
            if 'handle_ticks' in prev_info and prev_info['handle_ticks'] < count:
                record['decisions'].append({'shot_id': spec['shot_id'], 'transition': t['type'], 'outcome': 'cut',
                                            'reason': f"outgoing verified handle {prev_info['handle_ticks']} < {count}"})
                continue
            spec['transition_in'] = {'type': t['type'], 'duration_s': float(Fraction(count) / fps)}
            record['shots'][spec['shot_id']]['transition_in'] = {'type': t['type'], 'duration_ticks': count}

    assets = []
    # ------------------------------------------------------------------------------------------------- event SFX
    cues = (edit_plan or {}).get('sfx', []) if cfg['sfx'] else []
    if cues:
        from rendering.rhythm.vendor.openkatana import sfx as library
        tracks = []
        for n, cue in enumerate(cues):
            # The planner already leads whooshes/risers into their cut; snap the cue to a delivery frame.
            at = max(Fraction(0), Fraction(round(cue['at_s'] * float(fps))) / fps)
            path = await offload(library.ensure, deadline=deadline, operation='creative.editing.sfx',
                                 root=root / 'sfx', name=cue['sfx'], variant=1 + n % 4)
            meta = await inspect_media(path, 'audio', deadline=deadline)
            asset = MediaAsset(shot_id=cue['shot_id'], stage='edit', uri=str(path), sha256=meta['sha256'],
                               intended_media_type='audio', actual_media_type='audio',
                               actual_model=f'deterministic:openkatana-sfx@{OPENKATANA[:7]}', validation='PASS',
                               metadata=meta)
            assets.append(asset)
            length = min(Fraction(meta['duration_s']).limit_denominator(48000), Fraction(total) / fps - at)
            if length * fps < 1:
                continue
            tracks.append({'asset_id': asset.asset_id, 'start_s': float(at),
                           'duration_s': float(Fraction(math.floor(length * fps)) / fps),
                           'gain_db': library.LIBRARY[cue['sfx']][2] + STYLES[cfg['style']]['sfx_gain_offset_db']
                           + cfg['sfx_gain_db']})
            cue['placed_s'] = float(at)
        record['sfx_tracks'] = tracks
        record['sfx'] = cues

    # ------------------------------------------------------------------------------------- HyperFrames end title
    if cfg['end_card_motion']:
        from rendering import motion_graphics as mg
        cache = root.parent / 'motion-cache'
        layers = []
        for spec in new_shots:
            if not spec.get('end_card'):
                continue
            text_layers = spec.get('text_layers') or []
            text = '\n'.join(layer['text'] for layer in text_layers) if text_layers else spec.get('on_screen_text')
            if not text:
                continue
            info = record['shots'][spec['shot_id']]
            start_s, dur_s = Fraction(info['timeline_in']) / fps, Fraction(info['ticks']) / fps
            beats = [round(b - float(start_s), 4) for b in (analysis or {}).get('beats', [])
                     if float(start_s) <= b < float(start_s + dur_s)]
            size = 0.075 * (text_layers[0].get('size_scale', 1) if text_layers else 1)
            params = {'text': text, 'style': cfg['style'], 'accent': cfg['accent'],
                      'color': (design.get('text_color') if isinstance(design.get('text_color'), str) else None) or '#ffffff',
                      'size': round(min(0.2, max(0.02, size)), 4), 'beats': beats[:256],
                      'y_fraction': text_layers[0].get('y_fraction', 0.5) if text_layers else 0.5}
            meta = await offload(mg.render, deadline=deadline, operation='creative.editing.motion_graphic', max_s=600,
                                 template='kinetic_title', params=params, width=output['width'],
                                 height=output['height'], fps=str(output['fps']), duration_s=float(dur_s),
                                 cache_dir=cache, font_file=font)
            asset = MediaAsset(shot_id=spec['shot_id'], stage='overlay', uri=meta['uri'], sha256=meta['sha256'],
                               intended_media_type='video', actual_media_type='video',
                               intended_modality='motion_graphic',
                               actual_model=f"deterministic:hyperframes@{mg.HYPERFRAMES_COMMIT[:7]}",
                               validation='PASS', metadata={'width': meta['width'], 'height': meta['height'],
                                                            'duration_s': meta['duration_s'],
                                                            'motion_graphic': {k: meta[k] for k in (
                                                                'schema', 'template', 'template_version', 'params',
                                                                'params_sha256', 'font_sha256', 'renderer')}})
            assets.append(asset)
            # The exact copy moves from drawtext into the title's parameters; the card keeps its background only.
            spec.pop('text_layers', None)
            spec['motion_text'] = spec.pop('on_screen_text', text)
            spec.pop('end_card', None)
            spec['graphic_card'] = True
            layers.append({'id': f"title-{spec['shot_id']}", 'template': 'kinetic_title', 'params': meta['params'],
                           'start_s': float(start_s), 'duration_s': float(dur_s), 'asset_id': asset.asset_id})
        record['motion_graphics'] = layers
    return plan, new_shots, assets, record
