"""Contract tests against installed core-agent; fake renderer unless explicitly testing FFmpeg."""

import asyncio
from copy import deepcopy
import importlib.util
import functools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from creative import render
from creative.media import digest
from creative.plan_adapter import adapt_plan
from creative.profiles import prepare_params
from creative.provider import GenerationError, MockProvider

try:
    from core.schemas import Brief, Candidate, NextAction, Plan
    HAS_CORE = True
except ImportError:
    HAS_CORE = False


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/core_plan.json'


class FakeRenderer:
    def __init__(self, *, failed_qc=False, broken=False):
        self.calls = []
        self.failed_qc, self.broken = failed_qc, broken

    def __call__(self, *, storyboard_path, assets_path, out_dir, timeout_s):
        board = json.loads(storyboard_path.read_text())
        manifest = json.loads(assets_path.read_text())
        self.calls.append((board, manifest, timeout_s))
        if self.broken:
            raise RuntimeError('fixture renderer failure')
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / 'final.mp4'
        path.write_bytes(b'fake-renderer-contract-fixture:' + json.dumps(manifest, sort_keys=True).encode())
        report = {'uri': 'final.mp4', 'sha256': digest(path), 'duration_s': board['duration_s'],
                  'fps': '30/1', 'qc': {'technical_pass': not self.failed_qc, 'decision': 'pending_core'}}
        return {**report, 'trace_fragment': [{'tool': 'fixture.renderer', 'arguments': {},
                    'result': {'sha256': report['sha256']}, 'cost_usd': 0.0, 'duration_ms': 1}]}


@unittest.skipUnless(HAS_CORE, 'Install core-agent on PYTHONPATH for integration tests')
class CoreIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='core creative path with spaces ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = Plan.model_validate_json(FIXTURE.read_text())
        self.brief = Brief(brief_id=self.plan.brief_id, path=str(FIXTURE), title='Example portable sampler',
                           text='A fictional portable sampler with pads and a speaker.')
        self.renderer = FakeRenderer()

    async def call(self, **kw):
        values = dict(plan=self.plan, brief=self.brief, workdir=self.root, renderer=self.renderer)
        values.update(kw)
        return await render(**values)

    def state(self, candidate):
        path = Path(candidate.params['creative_manifest_uri'])
        return json.loads(path.read_text()), path.parent

    def feedback(self, *targets):
        return NextAction(route_to='creative', targets=list(targets), instructions='Improve only the selected shot')

    async def test_core_load_discovers_real_render(self):
        from core.modules import load
        modules = load(stub={'vision', 'semantic'})
        self.assertIs(modules.render, render)
        self.assertEqual(modules.sources['creative.render'], 'creative.render')

    async def test_core_loop_records_real_candidate_lineage_and_calls(self):
        from core.modules import Modules
        from core.pipeline import run_brief
        from core.policy import Policy
        from core.schemas import Preservation, SemanticReport, VisualCheck, VisualReport
        def visual(*, candidate, **kw):
            return VisualReport(candidate_id=candidate.candidate_id,
                checks=[VisualCheck(name='composition', score=1, evidence='Contract-test fixture')], producer='fixture')
        def semantic(*, candidate, **kw):
            return SemanticReport(candidate_id=candidate.candidate_id, reference_id=self.plan.brief_id,
                brief_coverage=1, engagement=1, preservation=[Preservation(element='product', score=1, status='kept')], producer='fixture')
        modules = Modules(render=functools.partial(render, renderer=self.renderer), measure_visual=visual,
            apply_visual=None, measure_semantic=semantic, sources={'creative.render': 'creative.render',
                'vision.measure': 'fixture', 'semantic.measure': 'fixture'})
        # Current core has an optional live OCR integration; this is an explicitly offline test.
        with patch('core.pipeline.textcheck', None, create=True):
            result = await run_brief(self.brief, lambda **kw: self.plan, modules, self.root,
                                     policy=Policy(max_rounds=0), budget_s=30)
        trace = json.loads(result.trace_path.read_text())
        self.assertTrue(result.final_video.is_file())
        self.assertEqual(trace['lineage'][0]['candidate']['producer'], 'creative')
        self.assertEqual(trace['lineage'][0]['candidate']['plan_id'], self.plan.plan_id)
        step = next(s for s in trace['steps'] if s['name'] == 'render')
        self.assertTrue(any(call['tool'] == 'fixture.renderer' for call in step['tool_calls']))

    async def test_plan_to_candidate_preserves_text_audio_and_identity(self):
        original = self.plan.model_dump(mode='json')
        candidate = await self.call()
        self.assertIsInstance(candidate, Candidate)
        self.assertEqual(candidate.brief_id, self.plan.brief_id)
        self.assertEqual(candidate.plan_id, self.plan.plan_id)
        self.assertIsNone(candidate.parent_id)
        self.assertEqual(candidate.round, 0)
        self.assertEqual(candidate.cost_usd, 0)
        self.assertEqual(self.plan.model_dump(mode='json'), original)
        board, assets, forwarded_timeout = self.renderer.calls[0]
        self.assertEqual(board['shots'][1]['on_screen_text'], self.plan.shots[1].on_screen_text)
        self.assertEqual(board['shots'][0]['camera'], self.plan.shots[0].camera)
        self.assertEqual(board['must_keep'], self.plan.must_keep)
        self.assertEqual(board['audio']['voiceover'][0]['start_s'], 2)
        audio_ids = {a['asset_id'] for a in assets['assets'] if a['kind'] == 'audio'}
        self.assertIn(board['audio']['music']['asset_id'], audio_ids)
        self.assertIn(board['audio']['voiceover'][0]['asset_id'], audio_ids)
        self.assertTrue(all(not Path(a['uri']).is_absolute() for a in assets['assets']))
        self.assertTrue(any(c.tool == 'fixture.renderer' for c in candidate.tool_calls))
        self.assertEqual(forwarded_timeout, 180)

    async def test_repeat_and_targeted_revisions_reuse_untouched_shots(self):
        original = MockProvider.run
        invocations = []
        async def counted(instance, request, directory):
            invocations.append(request)
            return await original(instance, request, directory)
        with patch.object(MockProvider, 'run', counted):
            baseline = await self.call()
            before = len(invocations)
            repeated = await self.call()
            self.assertEqual(len(invocations), before)
            self.assertEqual(len(self.renderer.calls), 1)
            first = await self.call(parent=baseline, feedback=self.feedback('s2'))
            self.assertEqual(len(invocations) - before, 2)
            before = len(invocations)
            second = await self.call(parent=first, feedback=self.feedback('shot:s1'))
            self.assertEqual(len(invocations) - before, 2)
        self.assertEqual(first.parent_id, baseline.candidate_id)
        self.assertEqual(second.parent_id, first.candidate_id)
        self.assertEqual(second.round, 2)
        base, _ = self.state(baseline)
        revised, _ = self.state(first)
        next_revision, _ = self.state(second)
        for job in ('s1-image', 's1-video', 'music', 'voiceover-0'):
            self.assertEqual(base['jobs'][job]['assets'], revised['jobs'][job]['assets'])
        for job in ('s2-image', 's2-video'):
            self.assertNotEqual(base['jobs'][job]['assets'], revised['jobs'][job]['assets'])
            self.assertEqual(revised['jobs'][job]['assets'], next_revision['jobs'][job]['assets'])
        self.assertEqual(repeated.asset_uri, baseline.asset_uri)

    async def test_unknown_and_empty_targets_never_generate(self):
        parent = await self.call()
        for targets in ([], ['exposure'], ['s1', 'unknown']):
            with self.subTest(targets=targets), patch.object(MockProvider, 'run') as generate:
                with self.assertRaises(GenerationError) as error:
                    await self.call(parent=parent, feedback=self.feedback(*targets))
                self.assertEqual(error.exception.code, 'ambiguous_targets')
                generate.assert_not_called()

    async def test_revision_requires_parent_and_correct_route(self):
        with self.assertRaises(GenerationError) as error:
            await self.call(feedback=self.feedback('s1'))
        self.assertEqual(error.exception.code, 'parent_required')
        feedback = NextAction(route_to='semantic', targets=['s1'], instructions='edit')
        with self.assertRaises(GenerationError) as error:
            await self.call(feedback=feedback)
        self.assertEqual(error.exception.code, 'wrong_route')

    async def test_untargeted_plan_change_rejected(self):
        parent = await self.call()
        altered = self.plan.model_copy(deep=True)
        altered.shots[0] = altered.shots[0].model_copy(update={'description': 'An unrelated new scene'})
        with self.assertRaises(GenerationError) as error:
            await self.call(plan=altered, parent=parent, feedback=self.feedback('s2'))
        self.assertEqual(error.exception.code, 'untargeted_change')

    async def test_corrupt_parent_asset_rejected(self):
        parent = await self.call()
        state, directory = self.state(parent)
        (directory / state['assets']['assets'][0]['uri']).write_bytes(b'corrupt')
        with self.assertRaises((GenerationError, ValueError)):
            await self.call(parent=parent, feedback=self.feedback('s2'))

    async def test_external_parent_without_manifest_is_explicit_blocker(self):
        parent = await self.call()
        parent = parent.model_copy(update={'params': {}, 'producer': 'vision'})
        with self.assertRaises(GenerationError) as error:
            await self.call(parent=parent, feedback=self.feedback('s2'))
        self.assertEqual(error.exception.code, 'parent_manifest_missing')

    async def test_qc_failure_never_returns_candidate(self):
        with self.assertRaises(GenerationError) as error:
            await self.call(renderer=FakeRenderer(failed_qc=True))
        self.assertEqual(error.exception.code, 'technical_qc_failed')
        traces = list(self.root.rglob('integration-trace.json'))
        self.assertEqual(json.loads(traces[0].read_text())['status'], 'failed')

    async def test_renderer_failure_can_retry_without_regeneration(self):
        with self.assertRaises(GenerationError) as error:
            await self.call(renderer=FakeRenderer(broken=True))
        self.assertEqual(error.exception.code, 'renderer_failed')
        with patch.object(MockProvider, 'run', side_effect=AssertionError('Cached media must be reused')):
            result = await self.call()
        self.assertTrue(Path(result.asset_uri).is_file())

    async def test_untyped_audio_cues_are_not_guessed(self):
        data = self.plan.model_dump(mode='json')
        del data['audio']
        result = await self.call(plan=Plan.model_validate(data))
        board, assets, _ = self.renderer.calls[0]
        self.assertEqual(board['shots'][0]['audio_cue'], 'Instrumental bed')
        self.assertNotIn('music', board['audio'])
        self.assertFalse(any(a['kind'] == 'audio' for a in assets['assets']))
        self.assertTrue(result.params['warnings'])

    async def test_bad_audio_timing_and_sfx_rejected(self):
        for audio in ({'voiceover': [{'prompt': 'Hello', 'start_s': -1}]}, {'sfx': []}):
            with self.subTest(audio=audio):
                plan = self.plan.model_copy(update={'audio': audio})
                with self.assertRaises(GenerationError) as error:
                    await self.call(plan=plan)
                self.assertEqual(error.exception.code, 'audio_contract')

    async def test_live_mode_requires_budget_and_nullable_cost_contract(self):
        with patch('creative.integration.FalProvider') as provider:
            with self.assertRaises(GenerationError) as error:
                await self.call(provider='fal')
            self.assertEqual(error.exception.code, 'paid_disabled')
            with self.assertRaises(GenerationError) as error:
                await self.call(provider='fal', allow_paid=True, budget_usd=1)
            self.assertEqual(error.exception.code, 'cost_contract')
            provider.assert_not_called()

    async def test_environment_credential_in_input_is_not_written(self):
        key = 'fixture-secret-not-real'
        brief = self.brief.model_copy(update={'text': key})
        with patch.dict('os.environ', {'FAL_KEY': key}), self.assertRaises(GenerationError) as error:
            await self.call(brief=brief)
        self.assertEqual(error.exception.code, 'secret_in_input')
        self.assertFalse(list(self.root.rglob('*.json')))

    async def test_async_renderer_contract(self):
        async def renderer(**kwargs):
            return self.renderer(**kwargs)
        candidate = await self.call(renderer=renderer)
        self.assertIsInstance(candidate, Candidate)

    async def test_public_renderer_parameter_names_and_options(self):
        seen = {}
        def public_renderer(*, storyboard, assets, out_dir, timeout_s, typography=None, loudness=None):
            seen.update(typography=typography, loudness=loudness)
            return self.renderer(storyboard_path=storyboard, assets_path=assets, out_dir=out_dir, timeout_s=timeout_s)
        options = {'typography': {'font_file': 'fixture.ttf'}, 'loudness': {'target_lufs': -16, 'true_peak_dbtp': -1}}
        await self.call(renderer=public_renderer, renderer_options=options)
        self.assertEqual(seen, options)

    async def test_provider_request_ids_reach_candidate_and_trace(self):
        original = MockProvider.run
        async def recorded(instance, request, directory):
            result = await original(instance, request, directory)
            result['fal_request_id'] = 'fixture-provider-request'
            return result
        with patch.object(MockProvider, 'run', recorded):
            candidate = await self.call()
        self.assertEqual(candidate.fal_request_ids, ['fixture-provider-request'])
        self.assertTrue(any(call.result.get('request_id') == 'fixture-provider-request' for call in candidate.tool_calls))


class ProfileTests(unittest.TestCase):
    def test_verified_profiles_derive_only_documented_fields(self):
        path = FIXTURE.parents[1] / 'profiles/fal_verified.json'
        profiles = json.loads(path.read_text())
        context = {'seed': 42, 'duration_s': 2.1, 'width': 320, 'height': 180, 'aspect_ratio': '16:9'}
        image = prepare_params(profiles['image'], context)
        self.assertEqual(image['image_size'], 'landscape_16_9')
        video = prepare_params(profiles['video'], context)
        self.assertEqual(video['num_frames'], 57)
        self.assertEqual(video['frame_rate'], 24)
        self.assertEqual(prepare_params(profiles['video'], {**context, 'duration_s': 20})['num_frames'], 121)
        wan = json.loads((FIXTURE.parents[1] / 'profiles/fal_wan.json').read_text())
        self.assertEqual(prepare_params(wan['video'], context)['num_frames'], 53)
        music = prepare_params(profiles['music'], context)
        self.assertEqual(music['seconds_total'], 3)
        self.assertNotIn('seed', music)
        voice = prepare_params(profiles['voiceover'], context)
        self.assertNotIn('duration_s', voice)
        with self.assertRaises(GenerationError):
            prepare_params(wan['video'], {**context, 'duration_s': 20})


@unittest.skipUnless(HAS_CORE and importlib.util.find_spec('rendering'), 'Separate core and rendering modules are required')
class RealRendererIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_plan_to_encoded_video_with_audio_and_qc(self):
        from rendering.tools import have_ffmpeg
        if not have_ffmpeg():
            self.skipTest('FFmpeg/ffprobe are not installed')
        with tempfile.TemporaryDirectory(prefix='creative ffmpeg integration ') as directory:
            plan = Plan.model_validate_json(FIXTURE.read_text())
            brief = Brief(brief_id=plan.brief_id, path=str(FIXTURE), title='Fixture sampler', text='Fictional fixture product')
            candidate = await render(plan=plan, brief=brief, workdir=directory)
            self.assertIsInstance(candidate, Candidate)
            state = json.loads(Path(candidate.params['creative_manifest_uri']).read_text())
            artifact = state['artifact']
            self.assertTrue(artifact['qc']['technical_pass'])
            self.assertEqual(artifact['report']['codec']['audio'], 'aac')
            self.assertEqual(artifact['report']['audio_mode'], 'mix')
            self.assertEqual(artifact['report']['frames'], 120)
            self.assertAlmostEqual(artifact['duration_s'], 4, places=3)
            self.assertEqual(artifact['sha256'], digest(candidate.asset_uri))
            if not artifact['legacy_renderer']:
                self.assertTrue(candidate.params['render_timeout_forwarded'])
                self.assertTrue(any(call.tool == 'ffmpeg' for call in candidate.tool_calls))
                self.assertTrue(any(call.tool == 'ffprobe' for call in candidate.tool_calls))


if __name__ == '__main__':
    unittest.main()
