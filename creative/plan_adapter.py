"""Translate core-owned Plan without making creative decisions on its behalf."""

from copy import deepcopy
from fractions import Fraction
import json
import math

from .planning import duration, identifier, strings, text
from .provider import GenerationError


def plain(value):
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    return deepcopy(value)


def fingerprint(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def adapt_plan(plan, brief):
    p, b = plain(plan), plain(brief)
    if not isinstance(p, dict) or not isinstance(b, dict):
        raise GenerationError('invalid_plan', 'Plan and Brief must be objects')
    brief_id = identifier(p.get('brief_id'), 'brief_id')
    if b.get('brief_id') != brief_id:
        raise GenerationError('brief_mismatch', 'Plan and Brief refer to different briefs')
    identifier(p.get('plan_id'), 'plan_id')
    aspect = p.get('aspect_ratio')
    if aspect not in ('16:9', '9:16', '1:1'):
        raise GenerationError('invalid_plan', 'Unsupported aspect_ratio')
    total = duration(p.get('duration_s'), 'plan duration_s')
    must_keep = strings(p.get('must_keep', []), 'must_keep')
    raw_shots = p.get('shots')
    if not isinstance(raw_shots, list) or not 1 <= len(raw_shots) <= 24:
        raise GenerationError('invalid_plan', 'Plan needs 1..24 explicit shots')
    shots = []
    for raw in raw_shots:
        sid = identifier(raw.get('shot_id'), 'shot_id')
        description = text(raw.get('description'), 'description')
        camera, cue, on_screen = raw.get('camera', ''), raw.get('audio', ''), raw.get('on_screen_text', '')
        if any(not isinstance(v, str) for v in (camera, cue, on_screen)):
            raise GenerationError('invalid_plan', 'Camera, audio and on_screen_text must be strings')
        shot = {'shot_id': sid, 'duration_s': duration(raw.get('duration_s'), 'shot duration_s'),
                'description': description, 'camera': camera, 'audio_cue': cue,
                'on_screen_text': on_screen, 'protect_hints': must_keep,
                'prompt': (f"Selected concept: {p.get('concept', '')}. Supplied brief: {b.get('text', '')}. "
                           f"Style: {p.get('style', '')}. Audience: {p.get('audience', '')}. "
                           f"Shot: {description}. Camera: {camera}. "
                           f"Preserve: {json.dumps(must_keep, ensure_ascii=False)}. "
                           'Use only supplied product facts. Do not bake text into the generated image/video; typography is rendered separately.')}
        if raw.get('inputs'):
            shot['inputs'] = deepcopy(raw['inputs'])
        shots.append(shot)
    if len({s['shot_id'] for s in shots}) != len(shots):
        raise GenerationError('invalid_plan', 'Duplicate shot_id')
    if not math.isclose(sum(s['duration_s'] for s in shots), total, abs_tol=1e-6):
        raise GenerationError('invalid_plan', 'Shot durations do not sum to plan duration_s')
    default_size = {'16:9': (320, 180), '9:16': (180, 320), '1:1': (256, 256)}[aspect]
    output = {'width': default_size[0], 'height': default_size[1], 'fps': '30/1', 'fit': 'contain', 'background': 'black'}
    if p.get('output') is not None:
        if not isinstance(p['output'], dict):
            raise GenerationError('invalid_plan', 'Plan.output must be an object')
        output.update(p['output'])
    for name in ('width', 'height'):
        value = output[name]
        if isinstance(value, bool) or not isinstance(value, int) or not 16 <= value <= 4096 or value % 2:
            raise GenerationError('invalid_plan', 'Output dimensions must be even integers in [16,4096]')
    if not math.isclose(output['width'] / output['height'], float(Fraction(aspect.replace(':', '/'))), abs_tol=.015):
        raise GenerationError('invalid_plan', 'Output dimensions conflict with plan aspect_ratio')
    try:
        fps = Fraction(str(output['fps']))
        if not 1 <= fps <= 120:
            raise ValueError()
    except (ValueError, ZeroDivisionError):
        raise GenerationError('invalid_plan', 'Invalid output FPS') from None
    return {'schema_version': '0.1', 'brief_id': brief_id, 'plan_id': p['plan_id'],
            'storyboard_id': p['plan_id'], 'aspect': aspect, 'duration_s': total,
            'concept': p.get('concept', ''), 'style': p.get('style', ''), 'must_keep': must_keep,
            'shots': shots, 'output': output, 'audio': {'on_missing': 'none'}}, p, b


def revision_targets(feedback, shot_ids):
    if feedback is None:
        return set(), None
    f = plain(feedback)
    if not isinstance(f, dict) or f.get('route_to') != 'creative':
        raise GenerationError('wrong_route', 'Creative accepts only route_to=creative feedback')
    requested = f.get('targets')
    if not isinstance(requested, list) or not requested or not isinstance(f.get('instructions'), str) or not f['instructions'].strip():
        raise GenerationError('ambiguous_targets', 'Provide explicit shot IDs and non-empty instructions; full reroll is not implicit')
    selected = set()
    for target in requested:
        # Nikolay's integration/textcheck emits text:<shot_id>; this is exact identity,
        # unlike geometry/exposure/product names, which remain ambiguous.
        sid = target.split(':', 1)[1] if isinstance(target, str) and target.startswith(('shot:', 'text:')) else target
        if not isinstance(sid, str) or sid not in shot_ids:
            raise GenerationError('ambiguous_targets', 'Feedback targets must be exact shot IDs, not check names or product labels')
        selected.add(sid)
    return selected, f
