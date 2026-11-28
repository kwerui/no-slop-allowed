"""Small deterministic P0 planner. Supplied facts remain separate from direction."""

import json
import math
import re
from pathlib import Path


class BriefError(ValueError):
    pass


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise BriefError(f'{name} must be non-empty text')
    return value.strip()


def identifier(value, name):
    value = text(value, name)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', value):
        raise BriefError(f'{name} must contain only letters, digits, underscores or hyphens')
    return value


def duration(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= 300:
        raise BriefError(f'{name} must be a finite number in (0, 300] seconds')
    return float(value)


def strings(value, name):
    if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
        raise BriefError(f'{name} must be a list of non-empty strings')
    return list(value)


def parse_brief(path: Path):
    """JSON is the structured interface; starter Markdown has explicit P0 defaults."""
    content = path.read_text(encoding='utf-8-sig')
    if path.suffix.lower() == '.json':
        try:
            brief = json.loads(content)
        except json.JSONDecodeError as error:
            raise BriefError('Brief is not valid JSON') from error
    else:
        lines = content.strip().splitlines()
        heading = next((line.lstrip('# ').strip() for line in lines if line.startswith('# ')), path.stem)
        description = '\n'.join(line for line in lines if not line.startswith(('#', 'URL:'))).strip()
        brief = {'brief_id': path.stem, 'product': heading, 'description': description,
                 'objective': 'Promote the supplied product', 'duration_s': 12, 'aspect': '16:9',
                 'planning_defaults': 'Markdown import: 12 seconds, 16:9, three shots; no URL retrieval'}
    if not isinstance(brief, dict):
        raise BriefError('Brief must be a JSON object')
    brief = dict(brief)
    brief['brief_id'] = identifier(brief.get('brief_id'), 'brief_id')
    brief['product'] = text(brief.get('product'), 'product')
    brief['objective'] = text(brief.get('objective'), 'objective')
    brief['duration_s'] = duration(brief.get('duration_s'), 'duration_s')
    if brief.get('aspect') not in ('16:9', '9:16', '1:1'):
        raise BriefError('aspect must be 16:9, 9:16 or 1:1')
    for name in ('description', 'audience', 'tone'):
        brief[name] = text(brief.get(name, 'unspecified'), name)
    for name in ('must_include', 'must_avoid'):
        brief[name] = strings(brief.get(name, []), name)
    return brief


def plan_storyboard(brief):
    """Validate explicit shot direction or plan hook/detail/end-card shots."""
    supplied = brief.get('shots')
    if supplied is not None and (not isinstance(supplied, list) or not supplied or len(supplied) > 24):
        raise BriefError('shots must contain between 1 and 24 shot objects')
    if supplied is None:
        intents = [('hook', 'Introduce the product in a clear contextual composition', 'wide, static'),
                   ('detail', 'Show a product detail grounded only in the supplied description', 'close-up, slow push-in'),
                   ('resolve', 'Conclude with a clean product hero composition and space for an end card', 'medium, static')]
        seconds = brief['duration_s'] / 3
        supplied = [{'shot_id': name, 'duration_s': seconds, 'description': description,
                     'camera': camera, 'audio_cue': 'Optional instrumental underscore',
                     'protect_hints': ['product identity', 'supplied brand facts']}
                    for name, description, camera in intents]
    shots = []
    for item in supplied:
        if not isinstance(item, dict):
            raise BriefError('Each shot must be an object')
        shot = {'shot_id': identifier(item.get('shot_id'), 'shot_id'),
                'duration_s': duration(item.get('duration_s'), 'shot duration_s'),
                'description': text(item.get('description'), 'shot description'),
                'camera': text(item.get('camera', 'static'), 'camera'),
                'audio_cue': text(item.get('audio_cue', 'none'), 'audio_cue'),
                'protect_hints': strings(item.get('protect_hints', []), 'protect_hints')}
        shot['prompt'] = text(item.get('prompt', (
            f"Product: {brief['product']}. Supplied description: {brief['description']}. "
            f"Objective: {brief['objective']}. Audience: {brief['audience']}. Tone: {brief['tone']}. "
            f"Shot: {shot['description']}. Camera: {shot['camera']}. "
            f"Must include: {json.dumps(brief['must_include'], ensure_ascii=False)}. "
            f"Avoid: {json.dumps(brief['must_avoid'], ensure_ascii=False)}. "
            'Do not invent product features or unsupported claims. Leave typography to post-production.'
        )), 'prompt')
        if item.get('inputs') is not None:
            if not isinstance(item['inputs'], dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in item['inputs'].items()):
                raise BriefError('shot inputs must map field names to URI strings')
            shot['inputs'] = dict(item['inputs'])
        shots.append(shot)
    if len({s['shot_id'] for s in shots}) != len(shots):
        raise BriefError('shot_id values must be unique')
    if not math.isclose(sum(s['duration_s'] for s in shots), brief['duration_s'], abs_tol=1e-6):
        raise BriefError('Shot durations must sum to brief duration_s')
    width, height = {'16:9': (320, 180), '9:16': (180, 320), '1:1': (256, 256)}[brief['aspect']]
    return {'schema_version': '0.1', 'brief_id': brief['brief_id'], 'aspect': brief['aspect'],
            'duration_s': brief['duration_s'], 'planner': 'deterministic-p0-v1', 'shots': shots,
            'output': {'width': width, 'height': height, 'fps': '30/1', 'fit': 'contain', 'background': 'black'}}
