"""LTX payload/config verification with injected transport, never real fal calls."""

import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from creative.config import load_config
from creative.preflight import inspect_config
from creative.profiles import prepare_params
from creative.provider import FalProvider, GenerationError, GenerationRequest

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'config/live.json'


class LiveConfigTests(unittest.TestCase):
    def test_template_is_complete_but_never_authorizes_spend(self):
        cfg = load_config(LIVE, validate_authorization=False)
        self.assertEqual(cfg['profiles']['video']['model'], 'fal-ai/ltx-video-13b-distilled/image-to-video')
        self.assertEqual(set(cfg['profiles']), {'image', 'video', 'music', 'voiceover'})
        self.assertEqual(cfg['output_by_aspect']['9:16']['height'], 1920)
        self.assertEqual(cfg['renderer']['loudness']['target_lufs'], -14)
        self.assertFalse(cfg['audio_fixture'])
        self.assertEqual(cfg['audio_overrides']['*']['voiceover'], [])
        with self.assertRaises(GenerationError) as caught:
            load_config(LIVE)
        self.assertEqual(caught.exception.code, 'paid_disabled')

    def test_preflight_makes_no_calls_and_lists_cost_and_approval_blockers(self):
        with (patch.dict(os.environ, {'FAL_KEY': 'fixture-unused'}),
              patch.object(socket, 'create_connection', side_effect=AssertionError('No network')),
              patch('creative.integration.FalProvider', side_effect=AssertionError('No provider'))):
            result = inspect_config(LIVE)
        self.assertFalse(result['ready'])
        self.assertTrue({'cost_contract', 'paid_disabled'} <= {b['code'] for b in result['blockers']})
        self.assertEqual(result['paid_calls'], 0)
        self.assertNotIn('fixture-unused', json.dumps(result))

    def test_alternative_profile_is_explicit_and_valid(self):
        cfg = load_config({'provider': 'fal', 'allow_paid': True, 'budget_usd': 1,
                           'profiles': str(ROOT / 'profiles/fal_wan.json')})
        self.assertEqual(cfg['profiles']['video']['model'], 'fal-ai/wan/v2.2-5b/image-to-video')
        self.assertEqual(load_config({'provider': 'fal', 'allow_paid': True, 'budget_usd': 1})['profiles']['video']['model'],
                         'fal-ai/ltx-video-13b-distilled/image-to-video')

    def test_aspect_dimension_mismatch_is_rejected(self):
        with self.assertRaises(GenerationError):
            load_config({'output_by_aspect': {'9:16': {'width': 1920, 'height': 1080}}})


class LivePayloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_ltx_queue_payload_and_resume_with_injected_transport(self):
        cfg = load_config(LIVE, validate_authorization=False)
        profile = cfg['profiles']['video']
        seen, uploads = [], []
        class Handle:
            request_id = 'fixture-ltx-request'
            async def get(self):
                return {'video': {'url': 'https://fixture.invalid/test.mp4'}}
        class Client:
            async def upload_file(self, path):
                uploads.append(path)
                return 'https://fixture.invalid/keyframe.png'
            async def submit(self, model, *, arguments):
                seen.append((model, arguments))
                return Handle()
            def get_handle(self, model, request_id):
                self_request = Handle()
                assert self_request.request_id == request_id
                return self_request
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / 'image.png'
            image.write_bytes(b'fixture input: upload is mocked')
            params = prepare_params(profile, {'duration_s': 6, 'seed': 42, 'aspect_ratio': '9:16'})
            request = GenerationRequest('video', profile['model'], 'Exact shot prompt; typography added separately',
                                        inputs={'image_uri': str(image)}, params=params)
            async def download(url, directory, index):
                path = directory / 'fixture.mp4'
                path.write_bytes(b'fixture output: download is mocked')
                return path
            with patch.dict(os.environ, {'FAL_KEY': 'fixture-unused'}), patch.object(FalProvider, 'download', staticmethod(download)):
                provider = FalProvider({'video': profile}, allow_paid=True, client=Client())
                first = await provider.run(request, root)
                second = await provider.run(request, root)
            self.assertEqual(len(seen), 1)
            self.assertEqual(len(uploads), 1)
            self.assertEqual(first['fal_request_id'], second['fal_request_id'])
            self.assertEqual(seen[0][1]['num_frames'], 121)
            self.assertEqual(seen[0][1]['frame_rate'], 24)
            self.assertEqual(seen[0][1]['aspect_ratio'], '9:16')
            self.assertIn('image_url', seen[0][1])
            self.assertNotIn('frames_per_second', seen[0][1])
            self.assertFalse(seen[0][1]['enable_prompt_expansion'])

    async def test_portrait_output_is_selected_without_changing_plan(self):
        from core.schemas import Brief, Plan
        from creative import render
        from test_core_integration import FakeRenderer
        cfg = load_config(LIVE, validate_authorization=False)
        cfg.update(provider='mock', profiles={})
        value = json.loads((ROOT / 'fixtures/core_plan.json').read_text())
        value['aspect_ratio'] = '9:16'
        plan = Plan.model_validate(value)
        brief = Brief(brief_id=plan.brief_id, path='fixture.md', title='Fixture', text='Fixture only')
        seen = {}
        fake = FakeRenderer()
        def renderer(*, storyboard, assets, out_dir, timeout_s, output, loudness):
            seen.update(output=output, board=json.loads(storyboard.read_text()))
            return fake(storyboard_path=storyboard, assets_path=assets, out_dir=out_dir, timeout_s=timeout_s)
        with tempfile.TemporaryDirectory() as temporary:
            await render(plan=plan, brief=brief, workdir=temporary, config=cfg, renderer=renderer)
        self.assertEqual(seen['output']['width'], 1080)
        self.assertEqual(seen['board']['output']['height'], 1920)
        self.assertNotIn('output', plan.model_dump())
