"""Core-facing adapter: consume its Plan, materialize media, delegate rendering."""

import asyncio
from contextlib import contextmanager
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import shutil
import time
from typing import get_args

from .media import digest, metadata
from .pipeline import validate_manifest
from .profiles import prepare_params
from .plan_adapter import adapt_plan, fingerprint, plain, revision_targets
from .provider import FalProvider, GenerationError, GenerationRequest, GenerationService, MockProvider, write_json
from .renderer_bridge import render_handoff, renderer_identity, text_options

_locks = {}


@contextmanager
def _writer_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    handle = (root / 'writer.lock').open('a+b')
    if handle.tell() == 0:
        handle.write(b'0')
        handle.flush()
    handle.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise GenerationError('writer_busy', 'Another creative writer owns this plan directory') from None
    try:
        yield
    finally:
        handle.close()


def _safe_log(value):
    secret = os.environ.get('FAL_KEY')
    serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if secret:
        serialized = serialized.replace(secret, '[REDACTED]')
    return json.loads(serialized)


def _copy_asset(asset, source_root, destination):
    source = (Path(source_root) / asset['uri']).resolve()
    if not source.is_relative_to(Path(source_root).resolve()) or not source.is_file() or digest(source) != asset['sha256']:
        raise GenerationError('parent_integrity', 'A reusable parent asset is missing or corrupted')
    target = destination / asset['uri']
    target.parent.mkdir(parents=True, exist_ok=True)
    if source != target.resolve():
        shutil.copyfile(source, target)
    return deepcopy(asset)


def _load_parent(parent, root, plan):
    if parent is None:
        return None, None
    parent = plain(parent)
    if parent.get('brief_id') != plan['brief_id'] or parent.get('plan_id') != plan['plan_id']:
        raise GenerationError('parent_mismatch', 'Parent belongs to another plan or brief')
    pointer = parent.get('params', {}).get('creative_manifest_uri')
    if not pointer:
        raise GenerationError('parent_manifest_missing', 'Parent has no creative manifest; external edits need an explicit shot mapping')
    path = Path(pointer).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise GenerationError('parent_manifest_missing', 'Parent creative manifest is unavailable in this workdir')
    state = json.loads(path.read_text(encoding='utf-8'))
    validate_manifest(state['assets'], path.parent)
    artifact = state['artifact']
    if not Path(parent['asset_uri']).is_file() or digest(parent['asset_uri']) != artifact['sha256']:
        raise GenerationError('parent_integrity', 'Parent cut differs from its creative state; refusing to silently discard external edits')
    return state, path.parent


def _audio_jobs(plan, storyboard):
    raw = plan.get('audio')
    if raw is None:
        return [], ['Unassigned shot audio cues are preserved; no role was inferred'] if any(s['audio_cue'] for s in storyboard['shots']) else []
    if not isinstance(raw, dict):
        raise GenerationError('audio_contract', 'Plan.audio must be an explicit object')
    if any(name in raw for name in ('sfx', 'ambience')):
        raise GenerationError('audio_contract', 'SFX/ambience need an agreed renderer contract extension')
    jobs = []
    music = raw.get('music')
    if music is not None:
        if not isinstance(music, dict):
            raise GenerationError('audio_contract', 'audio.music must be an object')
        jobs.append(('music', 'music', None, music))
    voices = raw.get('voiceover', [])
    if not isinstance(voices, list):
        raise GenerationError('audio_contract', 'audio.voiceover must be a list')
    shot_ids = {s['shot_id'] for s in storyboard['shots']}
    starts, cursor = {}, 0.0
    for shot in storyboard['shots']:
        starts[shot['shot_id']] = cursor
        cursor += shot['duration_s']
    for i, voice in enumerate(voices):
        if not isinstance(voice, dict) or voice.get('shot_id') not in shot_ids | {None}:
            raise GenerationError('audio_contract', 'Voiceover must reference a known shot or explicit start_s')
        spec = deepcopy(voice)
        spec.setdefault('start_s', starts.get(spec.get('shot_id'), 0))
        jobs.append((f'voiceover-{i}', 'voiceover', spec.get('shot_id'), spec))
    for _, role, _, spec in jobs:
        if not any(spec.get(name) for name in ('prompt', 'uri', 'asset_id')):
            raise GenerationError('audio_contract', 'Audio needs prompt, local uri or an existing asset_id')
        for name in ('start_s', 'source_in_s', 'duration_s', 'fade_in_s', 'fade_out_s'):
            if name in spec and (isinstance(spec[name], bool) or not isinstance(spec[name], (int, float)) or not math.isfinite(spec[name]) or spec[name] < 0):
                raise GenerationError('audio_contract', 'Audio timings must be finite non-negative seconds')
        if role == 'voiceover' and spec['start_s'] >= storyboard['duration_s']:
            raise GenerationError('audio_contract', 'Voiceover starts outside the timeline')
    storyboard['audio'] = {k: deepcopy(v) for k, v in raw.items() if k in ('ducking', 'on_missing')}
    storyboard['audio'].setdefault('on_missing', 'none')
    return jobs, []


async def render(*, plan, brief, feedback=None, parent=None, workdir, **kw):
    """Return a real core.schemas.Candidate. Mock by default; no alternate core schemas."""
    return await _execute(plan=plan, brief=brief, feedback=feedback, parent=parent, workdir=workdir, **kw)


async def prepare(*, plan, brief, workdir, **kw):
    """Materialize a handoff without invoking or requiring the rendering package."""
    return await _execute(plan=plan, brief=brief, workdir=workdir, prepare_only=True, **kw)


async def _execute(*, plan, brief, workdir, feedback=None, parent=None, prepare_only=False, **kw):
    config = kw.pop('config') if 'config' in kw else os.environ.get('SLON_CREATIVE_CONFIG')
    if config is not None:
        from .config import invocation_options, load_config
        kw = {**invocation_options(load_config(config)), **kw}
    try:
        from core.schemas import Candidate, ToolCall
    except ImportError as error:
        raise GenerationError('core_missing', 'Install core-agent contracts before invoking creative.render') from error
    supplied_plan = plain(plan)
    if 'seed' in kw:
        if isinstance(kw['seed'], bool) or not isinstance(kw['seed'], int) or kw['seed'] < 0:
            raise GenerationError('invalid_seed', 'Generation seed must be a non-negative integer')
        supplied_plan['seed'] = kw['seed']
    audio = kw.get('audio_overrides', {})
    override = audio.get(supplied_plan.get('brief_id'), audio.get('*'))
    if override is not None:
        supplied_plan['audio'] = deepcopy(override)
    output = {**kw.get('output_by_aspect', {}).get(supplied_plan.get('aspect_ratio'), {}),
              **kw.get('renderer_options', {}).get('output', {})}
    if output:
        kw['renderer_options'] = {**kw.get('renderer_options', {}), 'output': output}
        supplied_plan['output'] = {**supplied_plan.get('output', {}), **output}
    board, p, b = adapt_plan(supplied_plan, brief)
    secret = os.environ.get('FAL_KEY')
    if secret and secret in json.dumps([p, b], ensure_ascii=False):
        raise GenerationError('secret_in_input', 'A credential appears in the supplied Plan/Brief; refusing to persist or send it')
    selected, f = revision_targets(feedback, {s['shot_id'] for s in board['shots']})
    if feedback is not None and parent is None:
        raise GenerationError('parent_required', 'A targeted revision needs a parent Candidate')
    provider = kw.get('provider', os.environ.get('SLON_CREATIVE_PROVIDER', 'mock'))
    if provider not in ('mock', 'fal'):
        raise GenerationError('invalid_provider', 'provider must be mock or fal')
    profiles = kw.get('profiles', {})
    if isinstance(profiles, (str, Path)):
        profiles = json.loads(Path(profiles).read_text(encoding='utf-8'))
    if not isinstance(profiles, dict):
        raise GenerationError('profile_invalid', 'profiles must be an object or path')
    if provider == 'fal' and not profiles:
        profiles = json.loads((Path(__file__).parent / 'profiles/fal_verified.json').read_text(encoding='utf-8'))
    if provider == 'fal':
        budget = kw.get('budget_usd')
        if not kw.get('allow_paid') or isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget <= 0:
            raise GenerationError('paid_disabled', 'Live mode needs explicit allow_paid and an agreed positive budget_usd')
        if type(None) not in get_args(Candidate.model_fields['cost_usd'].annotation):
            raise GenerationError('cost_contract', 'Current core Candidate.cost_usd cannot represent unknown cost; coordinate a nullable cost contract before live generation')
    if not prepare_only and kw.get('renderer') is None:
        kw['renderer_options'] = text_options(board['shots'], kw.get('renderer_options'))
    kinds = tuple(kw.get('kinds', ('image', 'video')))
    if not kinds or len(set(kinds)) != len(kinds) or any(k not in ('image', 'video') for k in kinds):
        raise GenerationError('invalid_kinds', 'Visual kinds must be unique image/video tasks')
    concurrency, timeout_s = kw.get('concurrency', 2), kw.get('timeout_s', 180)
    if not isinstance(concurrency, int) or concurrency < 1 or not isinstance(timeout_s, (int, float)) or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise GenerationError('invalid_limits', 'Invalid concurrency/timeout_s')
    root = Path(workdir).resolve() / 'creative' / fingerprint([p['brief_id'], p['plan_id']])[:20]
    lock = _locks.setdefault(str(root), asyncio.Lock())
    async with lock:
        with _writer_lock(root):
            return await _render(Candidate, ToolCall, board, p, b, selected, f, parent, root,
                                 provider, profiles, kinds, concurrency, timeout_s, {**kw, 'prepare_only': prepare_only})


async def _render(Candidate, ToolCall, board, plan, brief, selected, feedback, parent, root,
                  provider, profiles, kinds, concurrency, timeout_s, options):
    started = time.monotonic()
    previous, previous_root = _load_parent(parent, root, plan)
    parent_data = plain(parent) if parent is not None else None
    round_index = parent_data['round'] + 1 if parent_data else 0
    audio_jobs, warnings = _audio_jobs(plan, board)
    source_shots = {shot['shot_id']: fingerprint(shot) for shot in board['shots']}
    configuration = fingerprint([provider, profiles, kinds, plan.get('seed'), board['output']])
    if previous:
        if previous.get('configuration') != configuration:
            raise GenerationError('untargeted_change', 'Generation configuration changed; start a new baseline explicitly')
        for sid, signature in source_shots.items():
            if sid not in selected and previous.get('source_shots', {}).get(sid) != signature:
                raise GenerationError('untargeted_change', 'An untargeted shot changed in the supplied Plan')
        if set(previous.get('source_shots', {})) != set(source_shots):
            raise GenerationError('untargeted_change', 'Shot topology changed; start a new baseline explicitly')
    prepare_only = options.get('prepare_only', False)
    identity = {'adapter': 'core-p0-v2', 'mode': 'prepare' if prepare_only else 'render',
                'board': board, 'plan': plan, 'provider': provider,
                'profiles': profiles, 'kinds': kinds, 'feedback': feedback,
                'parent_run': previous.get('run_id') if previous else None,
                'renderer_revision': 'handoff-only' if prepare_only else options.get('renderer_revision', renderer_identity(options.get('renderer'))),
                'renderer_options': options.get('renderer_options', {})}
    run_id = fingerprint(identity)[:24]
    directory = root / run_id
    directory.mkdir(exist_ok=True)
    state_path = directory / ('handoff-state.json' if prepare_only else 'creative-state.json')
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding='utf-8'))
        validate_manifest(state['assets'], directory)
        if prepare_only:
            return _prepared(directory, state, cached=True)
        if Path(state['artifact']['path']).is_file() and digest(state['artifact']['path']) == state['artifact']['sha256']:
            return _candidate(Candidate, ToolCall, plan, brief, parent_data, round_index, state_path,
                state['artifact'], state['jobs'], [{'tool': 'creative.cache', 'arguments': {'run_id': run_id},
                'result': {'cached': True}, 'duration_ms': 0, 'cost_usd': 0.0}], started, 0.0, state.get('warnings', warnings))
    manifest_path = directory / 'assets.json'
    manifest_path.unlink(missing_ok=True)
    journal = directory / 'integration-trace.json'
    calls, jobs = [], {}
    trace = {'run_id': run_id, 'status': 'running', 'tool_calls': calls, 'warnings': warnings}
    write_json(journal, trace)
    services = {}
    capacity = asyncio.Semaphore(concurrency)

    def service(role, task):
        if role not in services:
            adapter = MockProvider() if provider == 'mock' else FalProvider({task: profiles[role]}, allow_paid=True)
            services[role] = GenerationService(adapter, root / '.generation-cache', concurrency=concurrency,
                                               timeout_s=timeout_s, retries=options.get('retries', 2))
        return services[role]

    async def generate(name, role, task, prompt, sid, seconds, seed, inputs=None):
        params = {'width': board['output']['width'], 'height': board['output']['height'],
                  'duration_s': seconds, 'seed': seed}
        inputs = inputs or {}
        if provider == 'fal':
            profile = profiles.get(role)
            if not profile:
                raise GenerationError('profile_missing', f'Missing profile for {role}')
            params['aspect_ratio'] = board['aspect']
            params, model = prepare_params(profile, params), profile['model']
        else:
            model = f'mock/{task}-fixture-v1'
            if task == 'audio':
                params['fixture_tone_hz'] = 220 if role == 'music' else 440
        request = GenerationRequest(task, model, prompt, inputs=inputs, params=params)
        generation = service(role, task)
        key = generation.key(request)
        prior = previous.get('jobs', {}).get(name) if previous else None
        if prior and (sid is None or task == 'audio') and prior['fingerprint'] != key:
            raise GenerationError('untargeted_change', 'An untargeted shot/audio request changed; request an explicit revision target')
        if prior and ((sid is not None and sid not in selected and task != 'audio') or prior['fingerprint'] == key):
            assets = [_copy_asset(a, previous_root, directory) for a in prior['assets']]
            jobs[name] = {**deepcopy(prior), 'assets': assets, 'reused': True}
            calls.append({'tool': 'creative.reuse', 'arguments': {'job': name},
                          'result': {'asset_ids': [a['asset_id'] for a in assets]}, 'cost_usd': 0.0, 'duration_ms': 0})
            return assets
        async with capacity:
            result = await generation.generate(request)
        assets = []
        for index, item in enumerate(result['outputs']):
            asset_id = f"{name}-{index}-{item['sha256'][:12]}"
            target = directory / 'media' / (asset_id + Path(item['path']).suffix)
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(item['path'], target)
            record = {'asset_id': asset_id, 'shot_id': sid, 'kind': item['kind'],
                'uri': target.relative_to(directory).as_posix(), 'sha256': item['sha256'],
                **{field: item.get(field) for field in ('width', 'height', 'fps', 'duration_s')},
                'model': result['model'], 'seed': seed if provider == 'mock' else params.get('seed'),
                'fal_request_id': result.get('fal_request_id')}
            assets.append(record)
        cost = 0.0 if provider == 'mock' or result['cached'] else result.get('cost_usd')
        jobs[name] = {'fingerprint': key, 'assets': assets, 'reused': result['cached'], 'cost_usd': cost}
        calls.append({'tool': 'fal.queue' if provider == 'fal' else 'creative.mock',
            'arguments': {'job': name, 'task': task, 'model': model, 'prompt': prompt, 'seed': seed},
            'result': {'request_id': result.get('fal_request_id'), 'cached': result['cached'],
                       'asset_ids': [a['asset_id'] for a in assets]},
            'duration_ms': result['latency_ms'], 'cost_usd': cost})
        return assets

    async def shot_assets(index, shot):
        sid = shot['shot_id']
        prompt = shot['prompt']
        seed = int(plan.get('seed', 0)) + index
        if sid in selected:
            prompt += '\nTargeted revision: ' + feedback['instructions']
            seed = (seed + int(fingerprint(feedback)[:8], 16) + round_index) % (2 ** 31)
        result, image_path = [], None
        for kind in sorted(kinds, key=lambda k: k != 'image'):
            inputs = deepcopy(shot.get('inputs', {}))
            for input_name, uri in inputs.items():
                if not uri.startswith('https://'):
                    inputs[input_name] = str((Path(brief['path']).resolve().parent / uri).resolve())
            if kind == 'video' and (provider == 'mock' or 'image_uri' in profiles.get(kind, {}).get('input_fields', {})):
                if image_path:
                    inputs.setdefault('image_uri', image_path)
            produced = await generate(f'{sid}-{kind}', kind, kind, prompt, sid, shot['duration_s'], seed, inputs)
            result.extend(produced)
            if kind == 'image':
                image_path = str(directory / produced[0]['uri'])
        return result

    tasks = [asyncio.create_task(shot_assets(i, shot)) for i, shot in enumerate(board['shots'])]
    try:
        grouped = await asyncio.gather(*tasks)
        assets = [a for group in grouped for a in group]
        for name, role, sid, spec in audio_jobs:
            if spec.get('asset_id'):
                record = next((a for a in assets if a['asset_id'] == spec['asset_id'] and a['kind'] == 'audio'), None)
                if record is None:
                    raise GenerationError('audio_contract', 'Referenced audio asset_id is unavailable')
            elif spec.get('uri'):
                source = (Path(brief['path']).resolve().parent / spec['uri']).resolve()
                if not source.is_file():
                    raise GenerationError('audio_contract', 'Explicit audio URI must be an existing local file')
                sha = digest(source)
                target = directory / 'media' / f'{name}-{sha[:12]}{source.suffix}'
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(source, target)
                record = {'asset_id': f'{name}-{sha[:12]}', 'shot_id': sid, 'kind': 'audio',
                    'uri': target.relative_to(directory).as_posix(), 'sha256': sha, **metadata(target),
                    'model': None, 'seed': None, 'fal_request_id': None}
                assets.append(record)
            else:
                seconds = spec.get('duration_s', board['duration_s'] if role == 'music' else min(2, board['duration_s'] - spec['start_s']))
                produced = await generate(name, role, 'audio', spec['prompt'], sid, seconds, int(plan.get('seed', 0)))
                if len(produced) != 1:
                    raise GenerationError('audio_contract', 'Audio generation must produce exactly one file per cue')
                record = produced[0]
                assets.extend(produced)
            cue = {k: deepcopy(v) for k, v in spec.items() if k in ('source_in_s', 'start_s', 'gain_db', 'fade_in_s', 'fade_out_s', 'loop')}
            cue['asset_id'] = record['asset_id']
            if role == 'music':
                board['audio']['music'] = cue
            else:
                board['audio'].setdefault('voiceover', []).append(cue)
        manifest = {'schema_version': '0.1', 'brief_id': plan['brief_id'], 'assets': assets}
        validate_manifest(manifest, directory)
        write_json(directory / 'storyboard.json', board)
        write_json(manifest_path, manifest)
        if prepare_only:
            state = {'run_id': run_id, 'plan': plan, 'assets': manifest, 'jobs': jobs,
                     'configuration': configuration, 'source_shots': source_shots, 'warnings': warnings}
            trace.update(status='prepared', fixture=(provider == 'mock'))
            write_json(state_path, state)
            return _prepared(directory, state, cached=False)
        artifact = await render_handoff(directory / 'storyboard.json', manifest_path, directory / 'rendered',
            renderer=options.get('renderer'), timeout_s=options.get('render_timeout_s', timeout_s),
            options=options.get('renderer_options'))
        calls.extend(artifact['trace_fragment'])
        if any(shot['on_screen_text'] for shot in board['shots']) and not options.get('renderer_options', {}).get('typography'):
            warnings.append('on_screen_text is preserved; provide explicit renderer_options.typography.font_file to draw it')
        state = {'run_id': run_id, 'plan': plan, 'assets': manifest, 'jobs': jobs, 'artifact': artifact,
                 'configuration': configuration, 'source_shots': source_shots, 'warnings': warnings}
        write_json(state_path, state)
        costs = [call.get('cost_usd') for call in calls]
        cost = sum(costs) if all(value is not None for value in costs) else None
        candidate = _candidate(Candidate, ToolCall, plan, brief, parent_data, round_index, state_path,
                               artifact, jobs, calls, started, cost, warnings)
        trace.update(status='completed', candidate_id=candidate.candidate_id)
        return candidate
    except BaseException as error:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        trace.update(status='failed', error={'code': getattr(error, 'code', type(error).__name__)})
        raise
    finally:
        trace['tool_calls'] = _safe_log(calls)
        write_json(journal, trace)


def _prepared(directory, state, *, cached):
    return {'status': 'ready', 'cached': cached, 'fixture': all(a['model'] is None or a['model'].startswith('mock/') for a in state['assets']['assets']),
            'storyboard_path': str(directory / 'storyboard.json'), 'assets_path': str(directory / 'assets.json'),
            'generation_trace_path': str(directory / 'integration-trace.json'),
            'state_path': str(directory / 'handoff-state.json'), 'warnings': state['warnings']}


def _candidate(Candidate, ToolCall, plan, brief, parent, round_index, state_path, artifact, jobs, calls, started, cost, warnings):
    request_ids = sorted({a['fal_request_id'] for job in jobs.values() for a in job['assets'] if a.get('fal_request_id')})
    return Candidate(brief_id=plan['brief_id'], plan_id=plan['plan_id'],
        parent_id=parent['candidate_id'] if parent else None, round=round_index, kind='video',
        asset_uri=artifact['path'], duration_s=artifact['duration_s'], model='creative/provider-pipeline',
        prompt=plan.get('concept', ''), seed=plan.get('seed'), fal_request_ids=request_ids,
        cost_usd=cost, latency_ms=round((time.monotonic() - started) * 1000),
        params={'creative_manifest_uri': str(state_path), 'storyboard_uri': str(state_path.parent / 'storyboard.json'),
                'assets_uri': str(state_path.parent / 'assets.json'), 'warnings': warnings,
                'render_qc': artifact['qc'], 'render_reports': artifact.get('reports', {}),
                'render': artifact.get('render', {}),
                'render_timeout_forwarded': artifact.get('timeout_forwarded', False),
                'legacy_renderer': artifact.get('legacy_renderer', False)},
        tool_calls=[ToolCall(**entry) for entry in _safe_log(calls)], producer='creative')
