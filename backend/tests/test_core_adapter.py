"""Use real current Core with explicitly labelled fixture callables, no paid models."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.adapters import core_generation
from backend.service import DEFAULTS
from backend.store import Store
from backend.worker import Context

ROOT = Path(__file__).resolve().parents[2]


class CoreAdapterTests(unittest.TestCase):
    def test_existing_core_records_observed_calls_and_forwarded_references(self):
        from core.modules import Modules
        from core.schemas import Candidate, Plan, SemanticReport, Shot, VisualCheck, VisualReport
        seen = {}
        def planner(*, brief, **kw):
            seen['brief'] = brief
            return Plan(brief_id=brief.brief_id, concept='Fixture concept, not real LLM selection', format='fixture',
                        duration_s=1, shots=[Shot(shot_id='s1', duration_s=1, description='Fixture input')])
        def renderer(*, plan, brief, **kw):
            return Candidate(brief_id=brief.brief_id, plan_id=plan.plan_id,
                asset_uri=str(ROOT / 'outputs/semantic-demo/original.mp4'), producer='fixture.creative')
        def visual(*, candidate, **kw):
            return VisualReport(candidate_id=candidate.candidate_id, producer='fixture.visual',
                                checks=[VisualCheck(name='fixture', score=1)])
        def semantic(*, candidate, brief, **kw):
            return SemanticReport(candidate_id=candidate.candidate_id, reference_id=brief.brief_id,
                                  brief_coverage=1, engagement=1, producer='fixture.semantic')
        modules = Modules(render=renderer, measure_visual=visual, apply_visual=None, measure_semantic=semantic,
            sources={'creative.render': 'fixture.creative', 'vision.measure': 'fixture.visual', 'semantic.measure': 'fixture.semantic'})
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            project = store.create_project({'text': 'Original commercial brief', 'aspect': '9:16', 'duration': '12'})
            reference = store.register_file(project['id'], ROOT / 'outputs/semantic-demo/original.mp4', metadata={'role': 'reference'})
            job_id = store.enqueue(project['id'], {'kind': 'generate', 'timeout_s': 60})
            lease = store.claim(job_id)
            context = Context(directory, job_id, lease, DEFAULTS)
            with patch('core.modules.load', return_value=modules), patch('agent.planner.plan', planner), patch('core.pipeline.textcheck', None):
                result = core_generation(context=context)
            self.assertTrue(Path(result['video_path']).is_file())
            self.assertTrue(Path(result['trace_path']).is_file())
            self.assertEqual(seen['brief'].reference_assets[0]['asset_id'], reference['id'])
            self.assertIn('9:16', seen['brief'].text)
            self.assertIn('12', seen['brief'].text)
            self.assertTrue(result['provenance']['fixture'])
            stages = {event['stage'] for event in store.events(job_id)}
            self.assertTrue({'planning', 'generation', 'visual_evaluation', 'semantic_evaluation'} <= stages)
