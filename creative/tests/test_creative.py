import asyncio
import copy
import importlib.util
import json
import os
from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave

from creative.media import digest, metadata
from creative.pipeline import run_pipeline, validate_manifest
from creative.planning import BriefError, parse_brief, plan_storyboard
from creative.provider import FalProvider, FalQueueClient, GenerationError, GenerationRequest, GenerationService, MockProvider, RetryableError


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/brief.json'


class PlanningTests(unittest.TestCase):
    def test_storyboard_has_handoff_fields_and_preserves_constraints(self):
        brief = parse_brief(FIXTURE)
        board = plan_storyboard(brief)
        self.assertEqual(sum(s['duration_s'] for s in board['shots']), 6)
        self.assertEqual(len(board['shots']), 3)
        for shot in board['shots']:
            self.assertTrue({'shot_id', 'duration_s', 'description', 'prompt', 'camera', 'audio_cue', 'protect_hints'} <= shot.keys())
            self.assertIn('Unsupported performance claims', shot['prompt'])
        self.assertEqual(board['output']['width'], 320)
        self.assertEqual(board['output']['height'], 180)

    def test_explicit_shots_and_duration_validation(self):
        brief = parse_brief(FIXTURE)
        brief['shots'] = [{'shot_id': 'hero', 'duration_s': 6, 'description': 'Hero shot', 'prompt': 'Exact supplied direction'}]
        self.assertEqual(plan_storyboard(brief)['shots'][0]['prompt'], 'Exact supplied direction')
        brief['shots'][0]['duration_s'] = 5
        with self.assertRaises(BriefError):
            plan_storyboard(brief)

    def test_duplicate_and_path_ids_rejected(self):
        brief = parse_brief(FIXTURE)
        brief['shots'] = [{'shot_id': '../escape', 'duration_s': 6, 'description': 'bad'}]
        with self.assertRaises(BriefError):
            plan_storyboard(brief)
        brief['shots'] = [{'shot_id': 'x', 'duration_s': 3, 'description': 'shot'}] * 2
        with self.assertRaises(BriefError):
            plan_storyboard(brief)

    def test_invalid_json_fields(self):
        for name, value in [('duration_s', float('nan')), ('duration_s', True), ('aspect', '99:1'), ('must_avoid', 'not a list')]:
            with self.subTest(name=name, value=value), tempfile.TemporaryDirectory() as directory:
                brief = json.loads(FIXTURE.read_text())
                brief[name] = value
                path = Path(directory) / 'brief.json'
                path.write_text(json.dumps(brief))
                with self.assertRaises(BriefError):
                    parse_brief(path)

    def test_markdown_import_no_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'hidden.md'
            path.write_text('# Real Product\n\nURL: https://example.invalid\n\nOnly supplied description.')
            brief = parse_brief(path)
            self.assertEqual(brief['product'], 'Real Product')
            self.assertEqual(plan_storyboard(brief)['duration_s'], 12)
            self.assertNotIn('URL:', brief['description'])


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_offline_run_repeat_cache_and_handoff(self):
        with tempfile.TemporaryDirectory(prefix='creative path with spaces ') as directory:
            output = Path(directory)
            with patch.object(socket, 'create_connection', side_effect=AssertionError('Network prohibited')):
                first = await run_pipeline(FIXTURE, output, kinds=('image', 'video', 'audio'))
                second = await run_pipeline(FIXTURE, output, kinds=('image', 'video', 'audio'))
            self.assertEqual(first, second)
            self.assertEqual(len(first['assets']), 9)
            self.assertTrue(validate_manifest(first, output))
            fields = {'asset_id', 'shot_id', 'kind', 'uri', 'sha256', 'width', 'height', 'fps', 'duration_s', 'model', 'seed', 'fal_request_id'}
            for asset in first['assets']:
                self.assertEqual(set(asset), fields)
                path = output / asset['uri']
                self.assertEqual(digest(path), asset['sha256'])
                self.assertIsNone(asset['fal_request_id'])
                if asset['kind'] == 'image':
                    self.assertEqual((asset['width'], asset['height']), (320, 180))
                    self.assertIsNone(asset['duration_s'])
                elif asset['kind'] == 'audio':
                    with wave.open(str(path)) as stream:
                        self.assertEqual(stream.getnframes(), 16000)
                else:
                    self.assertEqual((asset['width'], asset['height'], asset['fps'], asset['duration_s']), (32, 32, 2, 2))
                    data = path.read_bytes()
                    self.assertEqual(struct.unpack_from('<I', data, 4)[0], len(data) - 8)
            traces = json.loads((output / 'traces.json').read_text())
            self.assertEqual(traces['status'], 'completed')
            self.assertEqual(len(traces['steps']), 9)
            self.assertTrue(all(step['tool_calls'][0]['result']['cached'] for step in traces['steps']))
            self.assertIsNone(traces['output_video'])

    async def test_corrupted_cache_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            first = await run_pipeline(FIXTURE, output, kinds=('image',))
            cached_file = next((output / '.creative-cache').glob('*/asset.png'))
            cached_file.write_bytes(b'broken')
            second = await run_pipeline(FIXTURE, output, kinds=('image',))
            self.assertEqual(first, second)
            self.assertTrue(validate_manifest(second, output))

    async def test_failed_rerun_removes_stale_success_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            await run_pipeline(FIXTURE, output)
            with patch.object(MockProvider, 'run', side_effect=GenerationError('fixture_failure', 'Expected failure')):
                with self.assertRaises(GenerationError):
                    await run_pipeline(FIXTURE, output, seed=99)
            self.assertFalse((output / 'assets.json').exists())
            self.assertEqual(json.loads((output / 'traces.json').read_text())['status'], 'failed')

    async def test_corrupt_cache_json_can_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            first = await run_pipeline(FIXTURE, output, kinds=('image',))
            next((output / '.creative-cache').glob('*/result.json')).write_text('{broken')
            second = await run_pipeline(FIXTURE, output, kinds=('image',))
            self.assertEqual(first, second)

    async def test_path_escape_and_corruption_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = await run_pipeline(FIXTURE, output, kinds=('image',))
            altered = copy.deepcopy(manifest)
            altered['assets'][0]['uri'] = '../escape.png'
            with self.assertRaises(ValueError):
                validate_manifest(altered, output)
            (output / manifest['assets'][0]['uri']).write_bytes(b'corruption')
            with self.assertRaises(ValueError):
                validate_manifest(manifest, output)

    async def test_live_disabled_before_network(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(GenerationError) as context:
                await run_pipeline(FIXTURE, directory, provider='fal')
            self.assertEqual(context.exception.code, 'paid_disabled')


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def request(self, **kwargs):
        return GenerationRequest('image', 'mock/image', 'a fixture', **kwargs)

    async def test_concurrent_identical_requests_are_coalesced(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = MockProvider()
            original = provider.run
            calls = []
            async def counted(request, path):
                calls.append(request)
                await asyncio.sleep(.01)
                return await original(request, path)
            provider.run = counted
            service = GenerationService(provider, directory)
            results = await asyncio.gather(*(service.generate(self.request()) for _ in range(4)))
            self.assertEqual(len(calls), 1)
            self.assertEqual(sum(r['cached'] for r in results), 3)

    async def test_bounded_concurrency(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = MockProvider()
            original = provider.run
            active, peak = 0, 0
            async def counted(request, path):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(.02)
                try:
                    return await original(request, path)
                finally:
                    active -= 1
            provider.run = counted
            service = GenerationService(provider, directory, concurrency=2)
            await asyncio.gather(*(service.generate(self.request(params={'seed': i})) for i in range(5)))
            self.assertEqual(peak, 2)

    async def test_retry_budget_and_permanent_error(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = MockProvider()
            calls = 0
            async def broken(request, path):
                nonlocal calls
                calls += 1
                raise RetryableError('transient', 'Expected transient error')
            provider.run = broken
            service = GenerationService(provider, directory, retries=1)
            with self.assertRaises(RetryableError):
                await service.generate(self.request())
            self.assertEqual(calls, 2)
            calls = 0
            async def permanent(request, path):
                nonlocal calls
                calls += 1
                raise GenerationError('invalid_input', 'No retry expected')
            provider.run = permanent
            with self.assertRaises(GenerationError):
                await service.generate(self.request(params={'seed': 2}))
            self.assertEqual(calls, 1)

    async def test_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = MockProvider()
            async def delayed(request, path):
                await asyncio.sleep(10)
            provider.run = delayed
            service = GenerationService(provider, directory, timeout_s=.02)
            with self.assertRaises(TimeoutError):
                await service.generate(self.request())
            self.assertFalse(list(Path(directory).glob('*/result.json')))

    async def test_local_input_content_participates_in_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'reference.png'
            path.write_bytes(b'first')
            service = GenerationService(MockProvider(), Path(directory) / 'cache')
            request = self.request(inputs={'image_uri': str(path)})
            first = service.key(request)
            path.write_bytes(b'second')
            self.assertNotEqual(first, service.key(request))

    async def test_edit_contract(self):
        with self.assertRaises(GenerationError):
            GenerationRequest('inpaint', 'configured-model', 'edit').validate()


class FalAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_environment_key(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(GenerationError) as context:
            FalProvider({}, allow_paid=True)
        self.assertEqual(context.exception.code, 'missing_key')

    async def test_resume_after_poll_failure_never_resubmits(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'FAL_KEY': 'fixture-not-a-real-key'}):
            path = Path(directory)
            class Handle:
                request_id = 'fixture-request-id'
                polls = 0
                async def get(self):
                    self.polls += 1
                    if self.polls == 1:
                        raise ConnectionError('SECRET SHOULD NOT BE LOGGED')
                    return {'images': [{'url': 'https://example.invalid/fixture.png'}]}
            class Client:
                submits = 0
                handle = Handle()
                async def submit(self, application, *, arguments):
                    self.submits += 1
                    self.payload = arguments
                    return self.handle
                async def get_handle(self, application, request_id):
                    assert request_id == self.handle.request_id
                    return self.handle
            client = Client()
            provider = FalProvider({'image': {'model': 'test/endpoint', 'input_fields': {'prompt': 'prompt'}, 'output_path': 'images'}}, allow_paid=True, client=client)
            async def download(url, folder, index):
                from creative.media import png_fixture
                target = folder / 'download.png'
                png_fixture(target, 'aabbcc', 32, 32)
                return target
            provider.download = download
            request = GenerationRequest('image', 'test/endpoint', 'fixture prompt')
            with self.assertRaises(RetryableError) as context:
                await provider.run(request, path)
            self.assertNotIn('SECRET', str(context.exception))
            result = await provider.run(request, path)
            self.assertEqual(client.submits, 1)
            self.assertEqual(result['fal_request_id'], 'fixture-request-id')
            self.assertEqual(client.payload, {'prompt': 'fixture prompt'})

    async def test_ambiguous_submission_blocks_new_post(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'FAL_KEY': 'fixture-not-a-real-key'}):
            path = Path(directory)
            class Client:
                submits = 0
                async def submit(self, *_args, **_kwargs):
                    self.submits += 1
                    raise ConnectionError('lost POST response')
            client = Client()
            provider = FalProvider({'image': {'model': 'test/endpoint', 'input_fields': {'prompt': 'prompt'}}}, allow_paid=True, client=client)
            request = GenerationRequest('image', 'test/endpoint', 'fixture prompt')
            with self.assertRaises(GenerationError):
                await provider.run(request, path)
            with self.assertRaises(GenerationError) as context:
                await provider.run(request, path)
            self.assertEqual(context.exception.code, 'submission_unknown')
            self.assertEqual(client.submits, 1)


@unittest.skipUnless(importlib.util.find_spec('fal_client'), 'Optional live SDK is not installed')
class InstalledSDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_sync_get_handle_works_with_installed_sdk(self):
        client = FalQueueClient('fixture-not-a-real-key')
        handle = client.get_handle('test/endpoint/path', 'fixture-request-id')
        self.assertEqual(handle.request_id, 'fixture-request-id')
        await client.sdk._client.aclose()

    async def test_submission_transport_failure_is_not_retried_by_sdk(self):
        import httpx
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'FAL_KEY': 'fixture-not-a-real-key'}):
            provider = FalProvider({'image': {'model': 'test/endpoint', 'input_fields': {'prompt': 'prompt'}}}, allow_paid=True)
            request = GenerationRequest('image', 'test/endpoint', 'fixture prompt')
            with patch.object(httpx.AsyncClient, 'post', side_effect=httpx.ConnectError('lost response')) as post:
                with self.assertRaises(GenerationError):
                    await provider.run(request, Path(directory))
                with self.assertRaises(GenerationError) as context:
                    await provider.run(request, Path(directory))
                self.assertEqual(context.exception.code, 'submission_unknown')
                self.assertEqual(post.call_count, 1)


if __name__ == '__main__':
    unittest.main()
