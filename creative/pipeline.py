"""Brief -> storyboard -> materialized baseline manifest. No renderer imports."""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import time

from .media import digest
from .planning import parse_brief, plan_storyboard
from .provider import FalProvider, GenerationError, GenerationRequest, GenerationService, MockProvider, write_json


def now():
    return datetime.now(timezone.utc).isoformat()


def set_field(target, path, value):
    parts = path.split('.')
    for part in parts[:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = value


async def run_pipeline(brief_path, output_dir, *, provider='mock', profiles=None, allow_paid=False,
                       kinds=('image', 'audio'), seed=0, concurrency=2, timeout_s=180, retries=2):
    brief_path, output_dir = Path(brief_path).resolve(), Path(output_dir).resolve()
    brief = parse_brief(brief_path)
    storyboard = plan_storyboard(brief)
    if not kinds or any(k not in ('image', 'video', 'audio') for k in kinds) or len(set(kinds)) != len(kinds):
        raise ValueError('kinds must contain unique image, video or audio tasks')
    if provider not in ('mock', 'fal'):
        raise ValueError('provider must be mock or fal')
    profiles = profiles or {}
    adapter = MockProvider() if provider == 'mock' else FalProvider(profiles, allow_paid=allow_paid)
    for kind in kinds:
        if provider == 'fal' and not profiles.get(kind, {}).get('model'):
            raise GenerationError('profile_missing', f'Endpoint profile missing for {kind}')
    output_dir.mkdir(parents=True, exist_ok=True)
    asset_dir = output_dir / 'media'
    asset_dir.mkdir(exist_ok=True)
    service = GenerationService(adapter, output_dir / '.creative-cache', concurrency=concurrency,
                                timeout_s=timeout_s, retries=retries)
    started = now()
    traces = {'brief': str(brief_path), 'output_video': None, 'started_at': started,
              'finished_at': None, 'status': 'running', 'steps': [],
              'scope': 'creative baselines only; rendering creates final video'}
    write_json(output_dir / 'brief.normalized.json', brief)
    write_json(output_dir / 'storyboard.json', storyboard)
    # Remove the success marker before work, so a failed rerun cannot expose a stale manifest.
    manifest_path = output_dir / 'assets.json'
    manifest_path.unlink(missing_ok=True)
    write_json(output_dir / 'traces.json', traces)
    width, height = {'16:9': (320, 180), '9:16': (180, 320), '1:1': (256, 256)}[brief['aspect']]

    async def generate_shot(shot):
        assets, image = [], None
        # Produce a still first when an I2V profile consumes image_uri.
        order = sorted(kinds, key=lambda kind: kind != 'image')
        for kind in order:
            params = {'seed': seed, 'duration_s': shot['duration_s'], 'width': width, 'height': height}
            inputs = dict(shot.get('inputs', {}))
            for name, uri in inputs.items():
                if not uri.startswith('https://'):
                    inputs[name] = str((brief_path.parent / uri).resolve())
            if provider == 'fal':
                profile = profiles[kind]
                model = profile['model']
                # Explicit model mapping, including nested fields; no guessed API parameters.
                mapped = dict(profile.get('params', {}))
                for name, field in profile.get('parameter_fields', {}).items():
                    if name not in params or not isinstance(field, str) or not field:
                        raise GenerationError('profile_invalid', 'Unsupported dynamic parameter mapping')
                    set_field(mapped, field, params[name])
                params = mapped
                fields = profile.get('input_fields', {})
                if kind == 'video' and 'image_uri' in fields and 'image_uri' not in inputs:
                    if image is None:
                        raise GenerationError('missing_input', 'I2V profile requires image generation or an explicit shot image_uri')
                    inputs['image_uri'] = image
                if any(name not in fields for name in inputs):
                    raise GenerationError('profile_invalid', f'Shot reference input is unsupported by the {kind} profile')
            else:
                model = f'mock/{kind}-fixture-v1'
            request = GenerationRequest(task=kind, model=model, prompt=shot['audio_cue'] if kind == 'audio' else shot['prompt'],
                                        inputs=inputs, params=params)
            began = time.monotonic()
            result = await service.generate(request)
            produced = []
            for index, item in enumerate(result['outputs']):
                source = Path(item['path'])
                asset_id = f"{shot['shot_id']}-{kind}-{index}-{item['sha256'][:12]}"
                target = asset_dir / (asset_id + source.suffix)
                temporary = target.with_suffix('.tmp')
                shutil.copyfile(source, temporary)
                temporary.replace(target)
                if digest(target) != item['sha256']:
                    raise GenerationError('integrity_failed', 'Copied media hash does not match provider output')
                record = {'asset_id': asset_id, 'shot_id': shot['shot_id'], 'kind': item['kind'],
                          'uri': target.relative_to(output_dir).as_posix(), 'sha256': item['sha256'],
                          **{name: item.get(name) for name in ('width', 'height', 'fps', 'duration_s')},
                          'model': result['model'], 'seed': seed if provider == 'mock' else params.get('seed'),
                          'fal_request_id': result.get('fal_request_id')}
                produced.append(record)
                assets.append(record)
            if kind == 'image' and produced:
                image = str(output_dir / produced[0]['uri'])
            traces['steps'].append({'id': f"{shot['shot_id']}-{kind}", 'name': 'generate_baseline',
                 'model': model, 'inputs': {'shot_id': shot['shot_id'], 'kind': kind},
                 'prompt': request.prompt, 'tool_calls': [{'tool': provider, 'arguments': {'job_id': result['job_id']},
                    'result': {'fal_request_id': result.get('fal_request_id'), 'cached': result['cached']}}],
                 'outputs': {'asset_ids': [a['asset_id'] for a in produced]},
                 'duration_ms': round((time.monotonic() - began) * 1000)})
        return assets

    tasks = [asyncio.create_task(generate_shot(shot)) for shot in storyboard['shots']]
    try:
        grouped = await asyncio.gather(*tasks)
        manifest = {'schema_version': '0.1', 'brief_id': brief['brief_id'], 'assets': [asset for group in grouped for asset in group]}
        validate_manifest(manifest, output_dir)
        write_json(manifest_path, manifest)
        traces.update(status='completed', finished_at=now(), fixture=(provider == 'mock'))
        return manifest
    except BaseException as error:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        traces.update(status='failed', finished_at=now(), error={'code': getattr(error, 'code', type(error).__name__)})
        raise
    finally:
        traces['steps'].sort(key=lambda step: step['id'])
        write_json(output_dir / 'traces.json', traces)


def validate_manifest(manifest, directory):
    root = Path(directory).resolve()
    if manifest.get('schema_version') != '0.1' or not manifest.get('assets'):
        raise ValueError('Invalid or empty assets manifest')
    ids = set()
    for asset in manifest['assets']:
        if asset['asset_id'] in ids:
            raise ValueError('Duplicate asset_id')
        ids.add(asset['asset_id'])
        path = (root / asset['uri']).resolve()
        if not path.is_relative_to(root) or not path.is_file() or digest(path) != asset['sha256']:
            raise ValueError('Missing, escaped or corrupted manifest asset')
    return True
