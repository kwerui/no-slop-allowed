"""A bounded, cached provider boundary. Live queue submissions are never blindly retried."""

import asyncio
from dataclasses import asdict, dataclass, field
import hashlib
import inspect
import json
import math
import os
import re
from pathlib import Path
import time
from urllib.parse import urlparse

from .media import avi_fixture, digest, metadata, png_fixture, wav_fixture


class GenerationError(RuntimeError):
    def __init__(self, code, message, request_id=None):
        self.code, self.request_id = code, request_id
        super().__init__(message)


class RetryableError(GenerationError):
    pass


def write_json(path, data):
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


@dataclass(frozen=True)
class GenerationRequest:
    task: str
    model: str
    prompt: str
    inputs: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    idempotency_key: str | None = None

    def validate(self):
        if self.task not in ('image', 'video', 'audio', 'edit', 'inpaint'):
            raise GenerationError('invalid_request', 'Unsupported generation task')
        if not self.model or not isinstance(self.model, str) or not self.prompt or not isinstance(self.prompt, str):
            raise GenerationError('invalid_request', 'model and prompt must be non-empty strings')
        if not isinstance(self.inputs, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in self.inputs.items()):
            raise GenerationError('invalid_request', 'inputs must map names to URI strings')
        if self.task in ('edit', 'inpaint') and not all(self.inputs.get(k) for k in ('image_uri', 'mask_uri')):
            raise GenerationError('invalid_request', 'edit/inpaint require image_uri and mask_uri')
        if not isinstance(self.params, dict):
            raise GenerationError('invalid_request', 'params must be an object')
        for name in ('duration_s', 'width', 'height'):
            value = self.params.get(name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0):
                raise GenerationError('invalid_request', f'{name} must be finite and positive')
        json.dumps(asdict(self), allow_nan=False)


class MockProvider:
    """Synthetic test cards, silent WAV and animated AVI; not commercial media."""
    identity = 'mock-fixtures-v1'

    async def run(self, request, directory):
        identity = asdict(request)
        for name, uri in request.inputs.items():
            if not uri.startswith('https://'):
                identity['inputs'][name] = {'sha256': digest(uri)}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        seconds = request.params.get('duration_s', 1)
        if seconds > 300:
            raise GenerationError('invalid_request', 'Mock duration exceeds 300 seconds')
        if request.task == 'audio':
            path = directory / 'asset.wav'
            wav_fixture(path, seconds, request.params.get('fixture_tone_hz', 0))
            kind = 'audio'
        elif request.task == 'video':
            path = directory / 'asset.avi'
            avi_fixture(path, key, seconds)
            kind = 'video'
        else:
            path = directory / 'asset.png'
            width, height = request.params.get('width', 320), request.params.get('height', 180)
            if not isinstance(width, int) or not isinstance(height, int) or width * height > 4096 * 4096:
                raise GenerationError('invalid_request', 'Mock image dimensions must be integers and at most 4096x4096 pixels')
            png_fixture(path, key, width, height)
            kind = 'image'
        return {'fal_request_id': None, 'outputs': [{'path': str(path.resolve()), 'kind': kind}],
                'fixture': True}


class FalQueueClient:
    """One explicit POST; SDK helpers are used only for uploads and known request handles."""

    def __init__(self, key):
        from fal_client import AsyncClient
        self.sdk = AsyncClient(key=key, default_timeout=30)
        self.key = key

    async def submit(self, application, *, arguments):
        import httpx
        if not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+', application):
            raise GenerationError('profile_invalid', 'Model must be an owner/app[/path] endpoint ID')
        # fal-client 0.14.1 internally retries submit() transport errors. Do not use it here.
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            response = await client.post('https://queue.fal.run/' + application,
                                         headers={'Authorization': 'Key ' + self.key}, json=arguments)
            response.raise_for_status()
            result = response.json()
        return self.get_handle(application, result['request_id'])

    def get_handle(self, application, request_id):
        return self.sdk.get_handle(application, request_id)

    async def upload_file(self, path):
        return await self.sdk.upload_file(path)


class FalProvider:
    """Profiles map caller semantics to documented endpoint-specific payload/output fields."""

    def __init__(self, profiles, *, allow_paid=False, client=None):
        if not allow_paid:
            raise GenerationError('paid_disabled', 'Live fal calls require explicit --allow-paid')
        if not isinstance(profiles, dict) or any(not isinstance(p, dict) for p in profiles.values()):
            raise GenerationError('profile_invalid', 'Endpoint profiles must be an object of task profile objects')
        key = os.environ.get('FAL_KEY')
        if not key:
            raise GenerationError('missing_key', 'Set FAL_KEY in the environment for live fal calls')
        if client is None:
            try:
                import fal_client  # noqa: F401 — optional, checked only for live execution
            except ImportError as error:
                raise GenerationError('missing_dependency', 'Install creative/requirements-live.txt') from error
            client = FalQueueClient(key)
        self.client, self.profiles = client, profiles
        self.identity = 'fal-queue-v1-' + hashlib.sha256(json.dumps(profiles, sort_keys=True).encode()).hexdigest()

    async def run(self, request, directory):
        profile = self.profiles.get(request.task)
        if not isinstance(profile, dict) or profile.get('model') != request.model:
            raise GenerationError('profile_missing', 'Provide an endpoint profile for this task and model')
        checkpoint = directory / 'queue.json'
        saved = json.loads(checkpoint.read_text()) if checkpoint.exists() else {}
        request_id = saved.get('request_id')
        if saved.get('state') == 'submitting' and not request_id:
            raise GenerationError('submission_unknown', 'Submission outcome unknown; reconcile on fal before using a new cache directory')
        try:
            if not request_id:
                fields = profile.get('input_fields', {})
                if not isinstance(fields, dict) or not fields.get('prompt'):
                    raise GenerationError('profile_invalid', 'Profile input_fields must map prompt to its API field')
                payload = dict(profile.get('defaults', {}))
                payload.update(request.params)
                values = {'prompt': request.prompt, **request.inputs}
                if len(set(fields.values())) != len(fields):
                    raise GenerationError('profile_invalid', 'Input field mappings must be unique')
                for name, value in values.items():
                    if name not in fields:
                        raise GenerationError('profile_invalid', f'No endpoint mapping for {name}')
                    if name != 'prompt' and not value.startswith('https://'):
                        path = Path(value).resolve(strict=True)
                        value = await self.client.upload_file(str(path))
                    if fields[name] in request.params:
                        raise GenerationError('profile_invalid', 'params cannot override mapped prompt/input fields')
                    payload[fields[name]] = value
                write_json(checkpoint, {'state': 'submitting'})
                # POST retries are unsafe: a lost acknowledgement could create a second billable job.
                handle = await self.client.submit(request.model, arguments=payload)
                request_id = handle.request_id
                write_json(checkpoint, {'state': 'submitted', 'request_id': request_id})
            else:
                handle = self.client.get_handle(request.model, request_id)
                if inspect.isawaitable(handle):
                    handle = await handle
            result = saved.get('result')
            if result is None:
                result = await handle.get()
                write_json(checkpoint, {'state': 'completed', 'request_id': request_id, 'result': result})
            output = result
            for segment in profile.get('output_path', '').split('.'):
                if segment:
                    output = output[int(segment)] if isinstance(output, list) else output[segment]
            descriptors = output if isinstance(output, list) else [output]
            kind = 'image' if request.task in ('edit', 'inpaint') else request.task
            outputs = []
            for index, descriptor in enumerate(descriptors):
                url = descriptor if isinstance(descriptor, str) else descriptor['url']
                path = await self.download(url, directory, index)
                outputs.append({'path': str(path.resolve()), 'kind': kind})
            if not outputs:
                raise GenerationError('empty_result', 'Provider returned no media', request_id)
            return {'fal_request_id': request_id, 'outputs': outputs, 'fixture': False}
        except GenerationError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # Do not put exception strings, credentials, request payloads or signed URLs in logs.
            status = getattr(getattr(error, 'response', None), 'status_code', None)
            transient_transport = isinstance(error, (TimeoutError, ConnectionError))
            try:
                import httpx
                transient_transport = transient_transport or isinstance(error, httpx.TransportError)
            except ImportError:
                pass
            error_type = RetryableError if request_id and (status in (408, 429) or (status and status >= 500) or transient_transport) else GenerationError
            raise error_type('provider_error', f'fal operation failed ({type(error).__name__}, HTTP {status}); checkpoint retained', request_id) from None

    @staticmethod
    async def download(url, directory, index):
        import httpx
        parsed = urlparse(url)
        if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.password:
            raise GenerationError('invalid_output', 'Provider media must use an HTTPS URL without embedded credentials')
        suffix = Path(parsed.path).suffix.lower()
        if suffix not in ('.png', '.jpg', '.jpeg', '.webp', '.mp4', '.webm', '.mov', '.wav', '.mp3', '.ogg', '.flac'):
            suffix = '.bin'
        target = directory / f'asset-{index}{suffix}'
        temporary = target.with_suffix('.download')
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                async with client.stream('GET', url) as response:
                    response.raise_for_status()
                    size = 0
                    with temporary.open('wb') as stream:
                        async for block in response.aiter_bytes():
                            size += len(block)
                            if size > 250 * 1024 * 1024:
                                raise GenerationError('output_too_large', 'Media exceeds the 250 MiB per-file download limit')
                            stream.write(block)
            if not size:
                raise GenerationError('empty_result', 'Provider media download was empty')
            temporary.replace(target)
            return target
        finally:
            temporary.unlink(missing_ok=True)


class GenerationService:
    def __init__(self, provider, cache_dir, *, concurrency=2, timeout_s=180, retries=2, cache_ttl_s=86400):
        if (not isinstance(concurrency, int) or not isinstance(retries, int) or concurrency < 1
                or not math.isfinite(timeout_s) or timeout_s <= 0 or retries < 0
                or not math.isfinite(cache_ttl_s) or cache_ttl_s < 0):
            raise ValueError('Invalid generation limits')
        self.provider, self.cache = provider, Path(cache_dir).resolve()
        self.cache.mkdir(parents=True, exist_ok=True)
        self.semaphore = asyncio.Semaphore(concurrency)
        self.timeout_s, self.retries, self.cache_ttl_s = timeout_s, retries, cache_ttl_s
        self.locks = {}

    def key(self, request):
        request.validate()
        identity = asdict(request)
        for name, value in request.inputs.items():
            if value.startswith('https://'):
                # A remote URI may be mutable; successful results have a finite cache TTL.
                continue
            identity['inputs'][name] = {'sha256': digest(Path(value).resolve(strict=True))}
        return hashlib.sha256(json.dumps([self.provider.identity, identity], sort_keys=True, allow_nan=False).encode()).hexdigest()

    def journal(self, event):
        with (self.cache / 'requests.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + '\n')

    async def generate(self, request):
        key = self.key(request)
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock, self.semaphore:
            directory = self.cache / key
            directory.mkdir(exist_ok=True)
            # Across processes, fail safely instead of racing to submit duplicate paid work.
            guard = (directory / 'lock').open('a+b')
            guard.seek(0, 2)
            if guard.tell() == 0:
                guard.write(b'0')
                guard.flush()
            guard.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return await self._generate(request, key, directory)
            finally:
                guard.close()

    async def _generate(self, request, key, directory):
        cached = directory / 'result.json'
        if cached.exists():
            try:
                value = json.loads(cached.read_text(encoding='utf-8'))
                age = time.time() - value['created_at']
                valid = value['outputs'] and all(Path(o['path']).is_file() and digest(o['path']) == o['sha256'] for o in value['outputs'])
            except (ValueError, OSError, KeyError, TypeError):
                value, age, valid = {}, 0, False
            if valid and self.cache_ttl_s and age <= self.cache_ttl_s:
                self.journal({'job_id': key, 'event': 'cache_hit', 'fal_request_id': value.get('fal_request_id')})
                return {**value, 'cached': True}
            # Retain queue checkpoints on invalidation: retry must reuse the original paid job.
        started = time.monotonic()
        async with asyncio.timeout(self.timeout_s):
            try:
                for attempt in range(self.retries + 1):
                    self.journal({'job_id': key, 'event': 'attempt', 'attempt': attempt + 1, 'task': request.task, 'model': request.model})
                    try:
                        value = await self.provider.run(request, directory)
                        break
                    except RetryableError as error:
                        self.journal({'job_id': key, 'event': 'retryable_error', 'code': error.code, 'fal_request_id': error.request_id})
                        if attempt == self.retries:
                            raise
                        await asyncio.sleep(min(2 ** attempt, 8))
                outputs = []
                if not value.get('outputs'):
                    raise GenerationError('empty_result', 'Provider returned no materialized media')
                for output in value['outputs']:
                    path = Path(output['path'])
                    if not path.is_file() or not path.stat().st_size:
                        raise GenerationError('missing_media', 'Provider did not materialize an output file')
                    outputs.append({**output, 'sha256': digest(path), **metadata(path)})
                result = {**value, 'outputs': outputs, 'job_id': key, 'status': 'ok', 'model': request.model,
                          'seed': request.params.get('seed'), 'latency_ms': round((time.monotonic() - started) * 1000),
                          'cost_usd': None, 'created_at': time.time(), 'cached': False}
                write_json(cached, result)
                self.journal({'job_id': key, 'event': 'completed', 'fal_request_id': result.get('fal_request_id')})
                return result
            except BaseException as error:
                self.journal({'job_id': key, 'event': 'failed', 'code': getattr(error, 'code', type(error).__name__)})
                raise
