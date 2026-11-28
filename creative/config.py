"""Explicit JSON configuration for creative; credentials never belong in configuration."""

from copy import deepcopy
import json
import math
import os
from pathlib import Path

from .provider import GenerationError

DEFAULTS = {'provider': 'mock', 'profiles': {}, 'kinds': ['image', 'video'], 'seed': 0,
            'concurrency': 2, 'timeout_s': 180, 'render_timeout_s': 180, 'retries': 2,
            'allow_paid': False, 'budget_usd': None, 'renderer': {}, 'audio_overrides': {},
            'audio_fixture': False, 'profile_label': 'explicit-preview-not-final-delivery',
            'output_by_aspect': {}}
FORBIDDEN = {'fal_key', 'api_key', 'apikey', 'authorization', 'access_token', 'password', 'secret', 'token'}


def check_no_credentials(value):
    if isinstance(value, dict):
        if any(str(key).lower() in FORBIDDEN for key in value):
            raise GenerationError('config_secret', 'Credentials are not accepted in configuration; use the environment')
        for item in value.values():
            check_no_credentials(item)
    elif isinstance(value, list):
        for item in value:
            check_no_credentials(item)
    elif isinstance(value, str):
        key = os.environ.get('FAL_KEY')
        if (key and key in value) or value.startswith(('fal_sk_', 'sk-proj-')):
            raise GenerationError('config_secret', 'Credential-like configuration value refused')


def _positive(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def load_config(source=None, *, base_dir=None, validate_authorization=True):
    """Paths resolve against config file, or explicit base_dir for in-memory configurations."""
    base = Path(base_dir or '.').resolve()
    if source is None:
        raw = {}
    elif isinstance(source, (str, Path)):
        path = Path(source).resolve()
        base = path.parent
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
    else:
        raw = deepcopy(source)
    if not isinstance(raw, dict) or set(raw) - set(DEFAULTS):
        raise GenerationError('config_invalid', 'Unknown configuration fields or non-object configuration')
    check_no_credentials(raw)
    cfg = {**deepcopy(DEFAULTS), **raw}
    if cfg['provider'] not in ('mock', 'fal'):
        raise GenerationError('config_invalid', 'provider must be mock or fal')
    if (not isinstance(cfg['kinds'], list) or not cfg['kinds'] or
            any(k not in ('image', 'video') for k in cfg['kinds']) or len(set(cfg['kinds'])) != len(cfg['kinds'])):
        raise GenerationError('config_invalid', 'kinds must be unique image/video tasks')
    for field in ('seed', 'concurrency', 'retries'):
        if isinstance(cfg[field], bool) or not isinstance(cfg[field], int) or cfg[field] < (1 if field == 'concurrency' else 0):
            raise GenerationError('config_invalid', f'{field} has an invalid integer value')
    for field in ('timeout_s', 'render_timeout_s'):
        if not _positive(cfg[field]):
            raise GenerationError('config_invalid', f'{field} must be finite and positive')
    if not isinstance(cfg['allow_paid'], bool) or not isinstance(cfg['audio_fixture'], bool):
        raise GenerationError('config_invalid', 'allow_paid/audio_fixture must be booleans')
    if cfg['budget_usd'] is not None and not _positive(cfg['budget_usd']):
        raise GenerationError('config_invalid', 'budget_usd must be null or finite and positive')
    if validate_authorization and cfg['provider'] == 'fal' and (not cfg['allow_paid'] or cfg['budget_usd'] is None):
        raise GenerationError('paid_disabled', 'fal needs explicit allow_paid and a positive agreed budget_usd')
    if isinstance(cfg['profiles'], str):
        cfg['profiles'] = json.loads((base / cfg['profiles']).read_text(encoding='utf-8-sig'))
    if not isinstance(cfg['profiles'], dict):
        raise GenerationError('config_invalid', 'profiles must be an object or JSON file path')
    if cfg['provider'] == 'fal' and not cfg['profiles']:
        cfg['profiles'] = json.loads((Path(__file__).parent / 'profiles/fal_verified.json').read_text(encoding='utf-8'))
    check_no_credentials(cfg['profiles'])
    renderer = cfg['renderer']
    if (not isinstance(cfg['output_by_aspect'], dict) or
            set(cfg['output_by_aspect']) - {'16:9', '9:16', '1:1'}):
        raise GenerationError('config_invalid', 'output_by_aspect must map supported aspect ratios to output settings')
    for aspect, output in cfg['output_by_aspect'].items():
        if not isinstance(output, dict) or set(output) - {'width', 'height', 'fps', 'fit', 'background'}:
            raise GenerationError('config_invalid', 'Invalid output_by_aspect settings')
        for name in ('width', 'height'):
            value = output.get(name)
            if isinstance(value, bool) or not isinstance(value, int) or value % 2 or not 16 <= value <= 4096:
                raise GenerationError('config_invalid', 'Aspect output requires even width/height in [16,4096]')
        width, height = map(int, aspect.split(':'))
        if not math.isclose(output['width'] / output['height'], width / height, abs_tol=.015):
            raise GenerationError('config_invalid', 'Aspect output dimensions conflict with their aspect ratio')
    if not isinstance(renderer, dict) or set(renderer) - {'output', 'typography', 'loudness'}:
        raise GenerationError('config_invalid', 'renderer supports output, typography and loudness only')
    for field in renderer:
        if not isinstance(renderer[field], dict):
            raise GenerationError('config_invalid', f'renderer.{field} must be an object')
    if 'output' in renderer:
        output = renderer['output']
        if set(output) - {'width', 'height', 'fps', 'fit', 'background'}:
            raise GenerationError('config_invalid', 'Unknown renderer.output field')
        for name in ('width', 'height'):
            if name in output and (isinstance(output[name], bool) or not isinstance(output[name], int) or output[name] % 2 or not 16 <= output[name] <= 4096):
                raise GenerationError('config_invalid', 'Output dimensions must be even integers in [16,4096]')
    if 'typography' in renderer:
        font = renderer['typography'].get('font_file')
        if not isinstance(font, str) or not font:
            raise GenerationError('config_invalid', 'Explicit typography.font_file is required')
        font_path = (base / font).resolve()
        if not font_path.is_file():
            raise GenerationError('config_invalid', 'Configured typography font does not exist')
        renderer['typography']['font_file'] = str(font_path)
    if 'loudness' in renderer:
        loud = renderer['loudness']
        if any(name not in loud or isinstance(loud[name], bool) or not isinstance(loud[name], (int, float)) or not math.isfinite(loud[name]) for name in ('target_lufs', 'true_peak_dbtp')):
            raise GenerationError('config_invalid', 'Loudness requires explicit finite target_lufs and true_peak_dbtp')
    if not isinstance(cfg['audio_overrides'], dict) or any(not isinstance(v, dict) for v in cfg['audio_overrides'].values()):
        raise GenerationError('config_invalid', 'audio_overrides maps brief_id (or *) to explicit audio objects')
    for audio in cfg['audio_overrides'].values():
        if set(audio) - {'music', 'voiceover', 'ducking', 'on_missing'}:
            raise GenerationError('config_invalid', 'Unsupported audio override field; SFX/ambience need agreement')
        cues = ([audio['music']] if isinstance(audio.get('music'), dict) else [])
        if isinstance(audio.get('voiceover'), list):
            cues += [cue for cue in audio['voiceover'] if isinstance(cue, dict)]
        for cue in cues:
            if isinstance(cue.get('uri'), str):
                cue['uri'] = str((base / cue['uri']).resolve())
    if not isinstance(cfg['profile_label'], str) or not cfg['profile_label']:
        raise GenerationError('config_invalid', 'profile_label must be non-empty text')
    return cfg


def invocation_options(cfg):
    result = {field: deepcopy(cfg[field]) for field in
              ('provider', 'profiles', 'kinds', 'seed', 'concurrency', 'timeout_s', 'render_timeout_s',
               'retries', 'allow_paid', 'budget_usd', 'output_by_aspect')}
    result['renderer_options'] = deepcopy(cfg['renderer'])
    result['audio_overrides'] = deepcopy(cfg['audio_overrides'])
    return result
