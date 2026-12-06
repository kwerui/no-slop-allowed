from dataclasses import dataclass
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FilmMaterial(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    name: Literal['wood', 'glass', 'leather', 'metal', 'paper', 'fabric', 'stone', 'ceramic', 'plastic']
    finish: Literal['matte', 'polished', 'brushed', 'woven', 'grained', 'uncoated']
    shot_ids: tuple[str, ...] = Field(min_length=1, max_length=8)


class FilmLook(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    palette: tuple[str, ...] = Field(min_length=1, max_length=6)
    tone: Literal['neutral', 'warm', 'cool', 'muted', 'high_contrast']
    texture: Literal['clean', 'fine_grain', 'soft_diffusion']
    materials: tuple[FilmMaterial, ...] = Field(default=(), max_length=8)


class CompletionWindow(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)
    start_s: float = Field(ge=0)
    finish_by_s: float = Field(gt=0)


class ExecutionAlternative(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    id: str = Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,31}$')
    authorization: Literal['same_intent_staging']
    opening: str = Field(min_length=1, max_length=240)
    action_execution: str = Field(min_length=1, max_length=240)
    completion_window: CompletionWindow
    applicable_defects: tuple[Literal['start_compatible', 'action', 'end_state', 'usable_interval'], ...] = Field(
        min_length=1, max_length=4)
    refresh_anchor: bool = Field(strict=True)


def execution_alternative(spec, *, start_s=0, finish_by_s=None):
    raw = spec.get('execution_alternatives', [])
    if not isinstance(raw, list) or len(raw) > 1:
        raise ValueError('Use at most one explicitly authorized execution alternative')
    if not raw:
        return None
    if spec['modality'] != 'generative_motion' or not spec.get('subject_actions'):
        raise ValueError('Execution alternative requires an existing generated subject action')
    alt = ExecutionAlternative.model_validate(raw[0])
    if not alt.opening.strip() or not alt.action_execution.strip():
        raise ValueError('Execution staging must specify an opening and action')
    window = alt.completion_window
    if not start_s <= window.start_s < window.finish_by_s <= (
            spec['duration_s'] if finish_by_s is None else finish_by_s) + 1e-8:
        raise ValueError('Execution staging falls outside the clear delivery window')
    if len(set(alt.applicable_defects)) != len(alt.applicable_defects):
        raise ValueError('Duplicate execution-staging defect')
    if 'start_compatible' in alt.applicable_defects and not alt.refresh_anchor:
        raise ValueError('Opening compatibility recovery requires a refreshed anchor')
    if not alt.refresh_anchor and alt.opening.strip() != spec['keyframe'].strip():
        raise ValueError('An alternative that changes the opening must refresh the anchor')
    return alt


def staging_cue(alternative, stage):
    if stage == 'keyframe':
        return f'Stage the opening instant as follows: {alternative.opening}'
    window = alternative.completion_window
    return (f'Stage the original required action this way: {alternative.action_execution}. '
            f'Start no earlier than {window.start_s:g} seconds and visibly complete the original ending '
            f'by {window.finish_by_s:g} seconds.')


def staging_defects(rejection):
    def kind(check_id):
        if ':start_compatible@' in check_id:return 'start_compatible'
        if ':usable_interval@' in check_id:return 'usable_interval'
        return check_id.partition(':')[0]
    return {kind(c.check_id) for c in rejection.report.blocking if c.state == 'FAIL'}


def delivery_windows(plan, fps):
    """The same integer frame clock used by trim selection and rendering."""
    from fractions import Fraction

    from rendering.rational import frame_span, parse_fps, seconds_to_ticks, to_fraction
    from .route_selection import outgoing_dissolves

    rate = parse_fps(fps) if isinstance(fps, str) else fps
    outgoing = outgoing_dissolves(plan)
    windows, cursor = {}, Fraction(0)
    for shot in plan.shots:
        end = cursor + to_fraction(shot.duration_s)
        # transition_in is 'cut' (the planner's documented default) or {type: dissolve, duration_s}
        transition = (getattr(shot, 'rendering', None) or {}).get('transition_in')
        dissolve = isinstance(transition, dict) and transition.get('type') == 'dissolve'
        clear = seconds_to_ticks(transition['duration_s'], rate) if dissolve else 0
        handle = seconds_to_ticks(outgoing.get(shot.shot_id, 0), rate)
        windows[shot.shot_id] = (frame_span(cursor, end, rate), clear, handle)
        cursor = end
    return windows


def motion_delivery_cue(shot, window, fps):
    ticks, clear, handle = window
    if ticks <= clear:
        raise ValueError(f'{shot.shot_id}: no unoccluded delivery frames for the required motion')
    cue = (f'Begin the required movement at or after {clear / float(fps):.6g} seconds. '
           f'Visibly complete it by {(ticks - 1) / float(fps):.6g} seconds, the last clear delivery frame.')
    if shot.end_state:
        cue += ' Keep the required ending visible through the remaining source footage'
        if handle:
            cue += f', including the {handle / float(fps):.6g}-second outgoing handle'
        cue += ', with natural visible motion where appropriate.'
    return cue


def film_look(concept):
    if 'film_look' not in concept:
        return None
    look = FilmLook.model_validate(concept['film_look'])
    if any(not re.fullmatch(r'#[0-9a-fA-F]{6}', color) for color in look.palette):
        raise ValueError('Film look palette requires six-digit hex colours')
    ids = {shot.get('shot_id') for shot in concept.get('shots', ()) if isinstance(shot, dict)}
    for material in look.materials:
        if len(set(material.shot_ids)) != len(material.shot_ids) or set(material.shot_ids) - ids:
            raise ValueError('Film look materials require distinct, existing shot IDs')
    return look


@dataclass(frozen=True)
class ShotDirection:
    opening: str
    setting: str
    composition: str
    lighting: str
    materials: str
    palette: str
    atmosphere: str

    @classmethod
    def from_spec(cls, spec, look=None):
        appearance = {key: spec.get(key, '') for key in
                      ('composition', 'lighting', 'materials', 'palette', 'atmosphere')}
        if look is not None:
            if not appearance['palette']:
                appearance['palette'] = ', '.join(look.palette)
            if not appearance['materials']:
                appearance['materials'] = ', '.join(f'{m.finish} {m.name}' for m in look.materials
                                                    if spec['shot_id'] in m.shot_ids)
            style = f"{look.tone.replace('_', ' ')} tone, {look.texture.replace('_', ' ')} texture"
            appearance['atmosphere'] = '. '.join(filter(None, (appearance['atmosphere'], style)))
        return cls(spec['keyframe'], spec.get('setting') or spec.get('background', ''),
                   **appearance)

    def visual_fields(self):
        return {key: value for key in ('setting','composition','lighting','materials','palette','atmosphere')
                if (value := getattr(self, key))}

def from_plan(plan, shot):
    concept = (getattr(plan, 'creative_planning', None) or {}).get('selected_concept') or {}
    spec = next((s for s in concept.get('shots', []) if s['shot_id'] == shot.shot_id), None)
    return ShotDirection.from_spec(spec, film_look(concept)) if spec else None
