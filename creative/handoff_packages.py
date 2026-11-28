"""Prepare media/JSON packets only. Batch video rendering belongs to rendering/."""

from copy import deepcopy
import json
from pathlib import Path
import shutil

from .compatibility import audit_core
from .config import check_no_credentials, invocation_options, load_config
from .integration import prepare
from .media import digest
from .plan_adapter import fingerprint, plain
from .provider import GenerationError, write_json
from .pipeline import validate_manifest


STARTERS = ('01-ep-133.md', '02-nike.md', '03-minor-figures.md', '04-granola.md')


def _source_plan(brief, brief_path, package, cfg, compatibility, plans_dir):
    from core.schemas import Plan
    from agent.planner import plan as upstream_plan
    source_candidates = []
    if plans_dir:
        candidate = Path(plans_dir).resolve() / f'{brief.brief_id}.json'
        if not candidate.is_file():
            raise GenerationError('team_plan_missing', 'Explicit plans directory does not contain this brief Plan')
        source_candidates.append(candidate)
    else:
        repository = brief_path.parent.parent
        source_candidates = [path for path in (repository / 'plans' / f'{brief.brief_id}.json',
                              repository / 'outputs' / brief.brief_id / 'plan.json') if path.is_file()]
    if len({digest(path) for path in source_candidates}) > 1:
        raise GenerationError('team_plan_ambiguous', 'Multiple different saved Plans exist for this brief; use --plans-dir')
    if source_candidates:
        path = source_candidates[0]
        result = Plan.model_validate_json(path.read_text(encoding='utf-8-sig'))
        provenance = {'kind': 'supplied_team_plan', 'source_path': str(path), 'source_sha256': digest(path)}
    else:
        inputs = fingerprint({'brief_sha256': digest(brief_path), 'seed': cfg['seed'],
                              'core_revision': compatibility['reviewed_revision']})
        old_source, old_provenance = package / 'plan.source.json', package / 'provenance.json'
        result = None
        if old_source.is_file() and old_provenance.is_file():
            previous = json.loads(old_provenance.read_text(encoding='utf-8'))
            if (previous.get('planner', {}).get('input_fingerprint') == inputs and
                    previous.get('planner', {}).get('saved_plan_sha256') == digest(old_source)):
                result = Plan.model_validate_json(old_source.read_text(encoding='utf-8'))
        if result is None:
            # Explicit offline=True prevents LLM calls even if FAL_KEY happens to exist.
            result = upstream_plan(brief=brief, seed=cfg['seed'], offline=True)
        provenance = {'kind': 'offline_template', 'function': 'agent.planner.plan', 'offline': True,
                      'seed': cfg['seed'], 'input_fingerprint': inputs,
                      'creative_selection': 'Template fixture; no LLM concept comparison or brand research'}
    if result.brief_id != brief.brief_id:
        raise GenerationError('team_plan_mismatch', 'Supplied Plan belongs to a different brief')
    return result, provenance


def _copy_handoff(result, package):
    source_root = Path(result['assets_path']).parent
    manifest = json.loads(Path(result['assets_path']).read_text(encoding='utf-8'))
    validate_manifest(manifest, source_root)
    for asset in manifest['assets']:
        source = (source_root / asset['uri']).resolve()
        target = package / asset['uri']
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or digest(target) != asset['sha256']:
            shutil.copyfile(source, target)
    validate_manifest(manifest, package)
    write_json(package / 'assets.json', manifest)
    board = json.loads(Path(result['storyboard_path']).read_text(encoding='utf-8'))
    write_json(package / 'storyboard.json', board)
    trace = json.loads(Path(result['generation_trace_path']).read_text(encoding='utf-8'))
    if trace.get('status') != 'prepared':
        raise GenerationError('handoff_incomplete', 'Generation trace does not confirm completed preparation')
    write_json(package / 'generation-trace.json', trace)
    return manifest, board


async def prepare_starters(*, out_dir, config=None, briefs_dir=None, plans_dir=None):
    """Create four packets using the existing generator, never an alternate renderer."""
    from agent.planner import read_brief
    cfg = load_config(config)
    if cfg['provider'] != 'mock':
        raise GenerationError('offline_required', 'Starter handoff preparation is explicitly offline/mock only')
    compatibility = audit_core()
    briefs_dir = Path(briefs_dir or Path(__file__).resolve().parents[1] / 'briefs').resolve()
    output = Path(out_dir).resolve()
    paths = [briefs_dir / name for name in STARTERS]
    if any(not path.is_file() for path in paths):
        raise GenerationError('brief_missing', 'The four original starter brief files must be present')
    # Validate every source before producing packets; no environment credential enters artifacts.
    for path in paths:
        check_no_credentials(path.read_text(encoding='utf-8'))
    check_no_credentials(cfg)
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / 'core-compatibility.json', compatibility)
    write_json(output / 'config.resolved.json', cfg)
    jobs, observations = [], []
    for brief_path in paths:
        brief = read_brief(brief_path)
        package = output / brief.brief_id
        package.mkdir(exist_ok=True)
        try:
            source_plan, planner_info = _source_plan(brief, brief_path, package, cfg, compatibility, plans_dir)
            check_no_credentials(plain(source_plan))
            arguments = invocation_options(cfg)
            result = await prepare(plan=source_plan, brief=brief, workdir=package / '.work', config={}, **arguments)
            manifest, board = _copy_handoff(result, package)
            # Read exactly the effective Plan used by the generator, including explicit overrides.
            effective_plan = json.loads(Path(result['state_path']).read_text(encoding='utf-8'))['plan']
            write_json(package / 'brief.json', plain(brief))
            shutil.copyfile(brief_path, package / 'brief.md')
            write_json(package / 'plan.source.json', plain(source_plan))
            write_json(package / 'plan.json', effective_plan)
            planner_info['saved_plan_sha256'] = digest(package / 'plan.source.json')
            provenance = {'brief_source': str(brief_path), 'brief_sha256': digest(brief_path),
                'planner': planner_info, 'core_revision': compatibility['reviewed_revision'],
                'config_sha256': fingerprint(cfg), 'provider': 'mock', 'fixture': True,
                'visual_material': 'Synthetic PNG test cards / small animated AVI fixtures, not AI video',
                'audio_material': 'Explicit configured roles use test tones, not generated music or speech',
                'audio_added_by_config': brief.brief_id in cfg['audio_overrides'] or '*' in cfg['audio_overrides'],
                'audio_fixture_declared': cfg['audio_fixture'], 'profile_label': cfg['profile_label'],
                'status': 'ready_for_rendering', 'acceptance': 'not_evaluated',
                'plan_sha256': digest(package / 'plan.json'),
                'assets_sha256': digest(package / 'assets.json'),
                'storyboard_sha256': digest(package / 'storyboard.json')}
            write_json(package / 'provenance.json', provenance)
            job = {'job_id': brief.brief_id, 'status': 'ready',
                   'storyboard_path': str(package / 'storyboard.json'), 'assets_path': str(package / 'assets.json'),
                   'out_dir': str(output / 'rendered' / brief.brief_id), 'timeout_s': cfg['render_timeout_s'],
                   **deepcopy(cfg['renderer']), 'provenance_path': str(package / 'provenance.json')}
            jobs.append(job)
            observations.append({'job_id': brief.brief_id, 'status': 'ready', 'cached': result['cached'],
                                 'assets': len(manifest['assets']), 'warnings': result['warnings']})
        except (GenerationError, ValueError, OSError) as error:
            jobs.append({'job_id': brief.brief_id, 'status': 'blocked', 'error': {'code': getattr(error, 'code', type(error).__name__)}})
            observations.append({'job_id': brief.brief_id, 'status': 'blocked', 'error': {'code': getattr(error, 'code', type(error).__name__)}})
    index = {'kind': 'creative.handoff', 'schema_version': '0.1', 'core_revision': compatibility['reviewed_revision'],
             'fixture': True, 'profile_label': cfg['profile_label'], 'jobs': jobs,
             'note': 'Creative-owned input index, not a renderer execution report or acceptance decision'}
    write_json(output / 'handoff-index.json', index)
    # Data-only adapter to rendering.batch JOB_KEYS; no rendering implementation here.
    renderer_keys = {'job_id', 'storyboard_path', 'assets_path', 'out_dir',
                     'output', 'typography', 'loudness', 'timeout_s'}
    renderer_jobs = [{key: value for key, value in job.items() if key in renderer_keys}
                     for job in jobs if job['status'] == 'ready']
    write_json(output / 'renderer-jobs.json', {'jobs': renderer_jobs})
    write_json(output / 'preparation-report.json', {'jobs': observations, 'ready': sum(j['status'] == 'ready' for j in jobs)})
    return index
