import asyncio
from copy import deepcopy
import json
import importlib.util
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from creative.config import invocation_options, load_config
from creative.handoff_packages import prepare_starters, STARTERS
from creative.media import digest
from creative.provider import GenerationError, MockProvider

try:
    from core.schemas import Brief, NextAction, Plan, Preservation, SemanticReport, VisualCheck, VisualReport
    HAS_CORE = True
except ImportError:
    HAS_CORE = False

ROOT = Path(__file__).resolve().parents[2]
PREVIEW = {'provider': 'mock', 'seed': 7, 'renderer': {'output': {'width': 64, 'height': 36, 'fps': '30/1'}},
           'audio_fixture': True, 'audio_overrides': {'*': {'music': {'prompt': 'Fixture music tone'},
               'voiceover': [{'prompt': 'Exact fixture words.', 'shot_id': 's2', 'start_s': 3, 'duration_s': 1}]}}}


class ConfigTests(unittest.TestCase):
    def test_default_mock_does_not_follow_environment_key(self):
        with patch.dict(os.environ, {'FAL_KEY': 'fixture-not-real'}):
            cfg = load_config()
        self.assertEqual(cfg['provider'], 'mock')
        self.assertFalse(cfg['allow_paid'])
        self.assertIsNone(cfg['budget_usd'])

    def test_config_paths_and_audio_are_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'font.ttf').write_bytes(b'test-path-only')
            (root / 'profiles.json').write_text('{}')
            path = root / 'config.json'
            path.write_text(json.dumps({'profiles': 'profiles.json', 'renderer': {'typography': {'font_file': 'font.ttf'}},
                                        'audio_overrides': PREVIEW['audio_overrides']}))
            cfg = load_config(path)
            self.assertEqual(cfg['renderer']['typography']['font_file'], str(root / 'font.ttf'))
            self.assertEqual(cfg['profiles'], {})
            self.assertEqual(invocation_options(cfg)['audio_overrides'], PREVIEW['audio_overrides'])

    def test_invalid_limits_and_unknown_fields_rejected(self):
        cases = [{'concurrency': 0}, {'timeout_s': float('nan')}, {'retries': -1}, {'seed': True},
                 {'kinds': ['image', 'image']}, {'budget_usd': -1}, {'surprise': True},
                 {'renderer': {'loudness': {'target_lufs': -16}}}, {'renderer': {'output': {'width': 31}}},
                 {'audio_overrides': {'*': {'sfx': []}}}, {'allow_paid': 'yes'}]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(GenerationError):
                load_config(value)

    def test_credentials_never_accepted_in_config(self):
        for value in ({'FAL_KEY': 'x'}, {'profiles': {'image': {'authorization': 'x'}}},
                      {'profile_label': 'fal_sk_not-real'}):
            with self.subTest(value=value), self.assertRaises(GenerationError) as error:
                load_config(value)
            self.assertNotIn('not-real', str(error.exception))

    def test_live_config_needs_explicit_authorization(self):
        with self.assertRaises(GenerationError):
            load_config({'provider': 'fal'})
        cfg = load_config({'provider': 'fal', 'allow_paid': True, 'budget_usd': 1})
        self.assertEqual(cfg['budget_usd'], 1)


@unittest.skipUnless(HAS_CORE, 'Install the reviewed core-agent test dependency')
class HandoffTests(unittest.IsolatedAsyncioTestCase):
    async def test_four_packets_repeat_without_network_planning_or_generation(self):
        from creative.compatibility import audit_core
        from creative.pipeline import validate_manifest
        self.assertTrue(audit_core()['runtime_source_match'])
        with tempfile.TemporaryDirectory(prefix='four handoff packets ') as directory:
            output = Path(directory)
            with (patch.dict(os.environ, {'FAL_KEY': 'fixture-not-a-real-key', 'SLON_CREATIVE_CONFIG': 'nonexistent-ambient-config.json'}),
                  patch.object(socket, 'create_connection', side_effect=AssertionError('No network')),
                  patch('creative.integration.renderer_identity', side_effect=AssertionError('No renderer'))):
                first = await prepare_starters(out_dir=output, config=PREVIEW, briefs_dir=ROOT / 'briefs')
            self.assertEqual(len(first['jobs']), 4)
            hashes = {}
            for job in first['jobs']:
                self.assertEqual(job['status'], 'ready')
                package = output / job['job_id']
                manifest = json.loads((package / 'assets.json').read_text())
                self.assertTrue(validate_manifest(manifest, package))
                board = json.loads((package / 'storyboard.json').read_text())
                self.assertEqual(len(board['shots']), 4)
                self.assertEqual(board['audio']['voiceover'][0]['start_s'], 3)
                self.assertEqual(board['output']['width'], 64)
                self.assertTrue((package / 'brief.md').is_file())
                provenance = json.loads((package / 'provenance.json').read_text())
                self.assertEqual(provenance['planner']['kind'], 'offline_template')
                self.assertTrue(provenance['fixture'])
                for name in ('plan.source.json', 'plan.json', 'assets.json', 'storyboard.json', 'provenance.json'):
                    hashes[str(package / name)] = digest(package / name)
            with (patch('agent.planner.plan', side_effect=AssertionError('Saved plan must be reused')),
                  patch.object(MockProvider, 'run', side_effect=AssertionError('Cache must be reused'))):
                second = await prepare_starters(out_dir=output, config=PREVIEW, briefs_dir=ROOT / 'briefs')
            self.assertEqual(first, second)
            self.assertTrue(all(digest(path) == sha for path, sha in hashes.items()))
            observations = json.loads((output / 'preparation-report.json').read_text())
            self.assertTrue(all(job['cached'] for job in observations['jobs']))
            # Exercise agent 2's public batch input validation without encoding video.
            # integration currently includes rendering 0.2, before the optional batch CLI.
            if importlib.util.find_spec('rendering.batch') is None:
                return
            from rendering.batch import JOB_KEYS, load_jobs, run_job
            jobs, base = load_jobs(output / 'renderer-jobs.json')
            self.assertEqual(len(jobs), 4)
            for job in jobs:
                self.assertLessEqual(set(job), JOB_KEYS)
                calls = []
                def stop_before_encoding(**kwargs):
                    calls.append(kwargs)
                    raise RuntimeError('fixture: stop before encoding')
                result = run_job(job, base_dir=base, render=stop_before_encoding)
                self.assertEqual(len(calls), 1, result)
                self.assertEqual(calls[0]['output'], PREVIEW['renderer']['output'])
                self.assertEqual(result['status'], 'error')
                self.assertIn('fixture: stop before encoding', result['error']['message'])

    async def test_supplied_plans_take_precedence_and_wrong_brief_is_blocked(self):
        from agent.planner import read_brief, plan
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'out'
            plans = Path(directory) / 'plans'
            plans.mkdir()
            for name in STARTERS:
                brief = read_brief(ROOT / 'briefs' / name)
                value = plan(brief=brief, seed=99, offline=True)
                (plans / f'{brief.brief_id}.json').write_text(value.model_dump_json())
            with patch('agent.planner.plan', side_effect=AssertionError('Must consume supplied plan')):
                index = await prepare_starters(out_dir=output, config=PREVIEW, briefs_dir=ROOT / 'briefs', plans_dir=plans)
            self.assertTrue(all(job['status'] == 'ready' for job in index['jobs']))
            provenance = json.loads((output / '01-ep-133/provenance.json').read_text())
            self.assertEqual(provenance['planner']['kind'], 'supplied_team_plan')
            self.assertEqual(json.loads((output / '01-ep-133/plan.source.json').read_text())['seed'], 99)
            bad = json.loads((plans / '02-nike.json').read_text())
            bad['brief_id'] = 'other'
            (plans / '02-nike.json').write_text(json.dumps(bad))
            index = await prepare_starters(out_dir=output, config=PREVIEW, briefs_dir=ROOT / 'briefs', plans_dir=plans)
            self.assertEqual(next(job for job in index['jobs'] if job['job_id'] == '02-nike')['error']['code'], 'team_plan_mismatch')

    async def test_prepare_rejects_live_even_with_approved_config(self):
        with tempfile.TemporaryDirectory() as directory, patch('creative.integration.FalProvider') as provider:
            with self.assertRaises(GenerationError) as error:
                await prepare_starters(out_dir=directory, config={'provider': 'fal', 'allow_paid': True, 'budget_usd': 1})
            self.assertEqual(error.exception.code, 'offline_required')
            provider.assert_not_called()

    async def test_core_render_consumes_environment_config_without_mutating_plan(self):
        from creative import render
        from test_core_integration import FakeRenderer
        plan = Plan.model_validate_json((ROOT / 'creative/fixtures/core_plan.json').read_text())
        brief = Brief(brief_id=plan.brief_id, path='fixture.md', title='Fixture', text='Supplied fixture facts')
        seen = {}
        fake = FakeRenderer()
        def renderer(*, storyboard, assets, out_dir, timeout_s, output):
            seen.update(output=output, board=json.loads(storyboard.read_text()))
            return fake(storyboard_path=storyboard, assets_path=assets, out_dir=out_dir, timeout_s=timeout_s)
        with tempfile.TemporaryDirectory() as directory:
            cfg = Path(directory) / 'config.json'
            cfg.write_text(json.dumps(PREVIEW))
            before = plan.model_dump(mode='json')
            with patch.dict(os.environ, {'SLON_CREATIVE_CONFIG': str(cfg)}):
                candidate = await render(plan=plan, brief=brief, workdir=Path(directory) / 'work', renderer=renderer)
            self.assertEqual(candidate.seed, 7)
            self.assertEqual(seen['output']['width'], 64)
            self.assertEqual(seen['board']['output']['width'], 64)
            self.assertEqual(plan.model_dump(mode='json'), before)
            self.assertEqual(seen['board']['audio']['voiceover'][0]['start_s'], 3)

    async def test_actual_policy_check_targets_are_reported_as_blocker(self):
        from core.policy import Policy, decide
        from creative import render
        from test_core_integration import FakeRenderer
        value = Plan.model_validate_json((ROOT / 'creative/fixtures/core_plan.json').read_text())
        brief = Brief(brief_id=value.brief_id, path='fixture.md', title='Fixture', text='Fixture supplied facts')
        with tempfile.TemporaryDirectory() as directory:
            parent = await render(plan=value, brief=brief, workdir=directory, renderer=FakeRenderer())
            visual = VisualReport(candidate_id=parent.candidate_id,
                checks=[VisualCheck(name='geometry', score=.1, severity='fail')])
            semantic = SemanticReport(candidate_id=parent.candidate_id, reference_id=value.brief_id,
                brief_coverage=1, preservation=[Preservation(element='product', score=1, status='kept')], engagement=1)
            action = decide(Policy(), value, parent.candidate_id, visual, semantic, can_revise=True).next_action
            self.assertIn('geometry', action.targets)
            with self.assertRaises(GenerationError) as error:
                await render(plan=value, brief=brief, parent=parent, feedback=action, workdir=directory, renderer=FakeRenderer())
            self.assertEqual(error.exception.code, 'ambiguous_targets')


if __name__ == '__main__':
    unittest.main()
