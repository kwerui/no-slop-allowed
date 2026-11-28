"""Current integration: real core -> creative -> renderer -> revision -> package.

Generation/evaluators are explicit fixtures; OCR and network are disabled.
"""

import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from creative import render
from creative.compatibility import audit_core
from creative.provider import GenerationError
from creative.renderer_bridge import text_options


class TypographyTests(unittest.TestCase):
    def test_missing_explicit_font_is_a_blocker(self):
        with self.assertRaises(GenerationError) as caught:
            text_options([{'on_screen_text': 'Required words'}],
                         {'typography': {'font_file': 'absent-fixture-font.ttf'}})
        self.assertEqual(caught.exception.code, 'typography_font_missing')

    def test_no_captions_need_no_font(self):
        self.assertEqual(text_options([{'on_screen_text': ''}], {}), {})


class IntegrationBranchTests(unittest.IsolatedAsyncioTestCase):
    async def test_core_real_renderer_targeted_text_revision_and_cache(self):
        from core.modules import load
        from core.pipeline import run_brief
        from core.policy import Policy
        from core.schemas import Brief, Candidate, NextAction, Plan, SemanticReport, VisualCheck, VisualReport
        from rendering.tools import have_ffmpeg
        self.assertTrue(audit_core()['runtime_source_match'])
        if not have_ffmpeg():
            self.skipTest('FFmpeg/ffprobe are required')
        fixture = Path(__file__).resolve().parents[1] / 'fixtures/core_plan.json'
        plan = Plan.model_validate_json(fixture.read_text())
        brief = Brief(brief_id=plan.brief_id, path=str(fixture), title='Integration fixture',
                      text='Fictional sampler, fixture evaluation only')
        modules = load(stub={'vision', 'semantic'})
        self.assertIs(modules.render, render)

        def visual(*, candidate, **kw):
            return VisualReport(candidate_id=candidate.candidate_id, producer='fixture.visual',
                checks=[VisualCheck(name='text:s2', score=1 if candidate.round else .1,
                    severity='info' if candidate.round else 'fail', evidence='Fixture for exact OCR target routing')])

        def semantic(*, candidate, **kw):
            return SemanticReport(candidate_id=candidate.candidate_id, reference_id=brief.brief_id,
                                  brief_coverage=1, engagement=1, producer='fixture.semantic')

        modules.measure_visual, modules.measure_semantic = visual, semantic
        modules.sources.update({'vision.measure': 'fixture.visual', 'semantic.measure': 'fixture.semantic'})
        with tempfile.TemporaryDirectory(prefix='latest integration e2e ') as temporary:
            root = Path(temporary)
            config = root / 'creative-config.json'
            config.write_text(json.dumps({'provider': 'mock', 'renderer': {
                'output': {'width': 320, 'height': 180, 'fps': '30/1'},
                'loudness': {'target_lufs': -14, 'true_peak_dbtp': -1}}}))
            with (patch.dict(os.environ, {'SLON_CREATIVE_CONFIG': str(config), 'FAL_KEY': 'fixture-unused'}),
                  patch('core.pipeline.textcheck', None),
                  patch('creative.integration.FalProvider', side_effect=AssertionError('No paid calls')),
                  patch.object(socket, 'create_connection', side_effect=AssertionError('No network'))):
                result = await run_brief(brief, lambda **kw: plan, modules, root,
                                         policy=Policy(max_rounds=1), budget_s=120)
                trace = json.loads(result.trace_path.read_text())
                self.assertEqual(len(trace['lineage']), 2)
                first, second = [entry['candidate'] for entry in trace['lineage']]
                self.assertEqual(second['parent_id'], first['candidate_id'])
                self.assertEqual(second['round'], 1)
                self.assertEqual(result.verdict, 'accepted')
                self.assertTrue(result.final_video.is_file())
                self.assertEqual(second['producer'], 'creative')
                self.assertTrue(second['params']['render']['qc']['technical_pass'])
                self.assertTrue(second['params']['render']['render_id'])
                self.assertTrue(any(call['tool'] == 'ffmpeg' for call in second['tool_calls']))
                self.assertTrue(any(call['tool'] == 'creative.reuse' for call in second['tool_calls']))
                states = [json.loads(Path(c['params']['creative_manifest_uri']).read_text()) for c in (first, second)]
                s1 = lambda state: [(a['asset_id'], a['sha256']) for a in state['assets']['assets'] if a['shot_id'] == 's1']
                self.assertEqual(s1(states[0]), s1(states[1]))
                board = json.loads(Path(second['params']['storyboard_uri']).read_text())
                self.assertEqual(board['shots'][1]['on_screen_text'], plan.shots[1].on_screen_text)
                self.assertTrue(board['audio']['music']['asset_id'])
                self.assertTrue(board['audio']['voiceover'][0]['asset_id'])
                action = NextAction.model_validate(trace['lineage'][0]['decision']['next_action'])
                again = await render(plan=plan, brief=brief, workdir=root / brief.brief_id / 'work',
                                     parent=Candidate.model_validate(first), feedback=action)
                self.assertEqual(again.asset_uri, second['asset_uri'])
                self.assertEqual(again.tool_calls[0].tool, 'creative.cache')
                self.assertEqual(again.cost_usd, 0)
