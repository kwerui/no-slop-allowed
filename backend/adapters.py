"""Call existing owners' code. No segmentation, transforms or compositing algorithms."""

import asyncio
from functools import wraps
import importlib
import inspect
import json
from pathlib import Path

from .store import APIError


# Arguments each adapter kind MUST accept: dropping one would silently change what the adapter does
# (e.g. a decomposer that never sees the source hash cannot bind its masks to it) (BE-004).
ESSENTIAL = {'generation': ('context',), 'decomposition': ('source_sha256', 'workdir'),
             'compositor': ('context', 'manifest', 'workdir')}


def invoke(reference, *, kind=None, **kwargs):
    if not reference:
        raise APIError('adapter_unavailable', 'The responsible owner has not supplied an adapter', 409)
    try:
        module, name = reference.split(':', 1)
        function = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError, ValueError):
        raise APIError('adapter_unavailable', 'Configured owner module/callable is unavailable', 409) from None
    parameters = inspect.signature(function).parameters
    accepts_any = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values())
    required = [n for n, p in parameters.items() if p.default is inspect.Parameter.empty
                and p.kind in (inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    unmet = [n for n in required if n not in kwargs]
    unsupported = [n for n in ESSENTIAL.get(kind, ()) if not accepts_any and n not in parameters]
    if unmet or unsupported:
        raise APIError('adapter_contract_error', f'Adapter contract mismatch: needs {unmet or "-"}, '
                       f'does not accept {unsupported or "-"}', 409)
    if not accepts_any:
        kwargs = {key: value for key, value in kwargs.items() if key in parameters}
    result = function(**kwargs)
    if inspect.isawaitable(result):
        result = asyncio.run(result)
    if not isinstance(result, dict):
        raise APIError('adapter_contract', 'Owner adapter must return a JSON-compatible artifact description')
    return result


FINALIZE_RESERVE_S = 10.0      # registration, hashing and finish after Core returns (BE-003)
MIN_CORE_BUDGET_S = 20.0       # below this a Core run cannot finish one round: refuse, never pad (BE-003)


def execution_config(settings, *, budget_s):
    """The Backend's ExecutionConfig: built only from validated server settings, never from the server's
    SLON_* environment, and always a production run (no unpriced admission) (BE-001)."""
    from core.config import ConfigError, ExecutionConfig
    paid = bool(settings.get('allow_paid')) and bool(settings.get('generation_requires_paid', True))
    try:
        return ExecutionConfig(
            budget_s=budget_s, paid_authorized=paid,
            uploads_authorized=paid and bool(settings.get('uploads_authorized')),
            max_spend_usd=float(settings.get('job_budget_usd') or settings['budget_usd']) if paid else 0.0,
            max_call_usd=settings.get('max_call_usd') if paid else None,
            max_requests=settings.get('max_requests') if paid else None,
            purpose='production', planning_model=settings.get('planning_model') if paid else None,
            planning_endpoint=settings.get('planning_endpoint') or 'openrouter/router',
            offline_planner=not paid)
    except ConfigError as error:
        raise APIError('paid_not_authorized', f'Execution configuration rejected: {error}', 409) from None


def remaining_budget(job, *, now=None):
    """Seconds Core may use: what is left of this job's own deadline minus the finalize reserve (BE-003)."""
    import time
    started = job.get('started') or job.get('created')
    elapsed = max(0.0, (now if now is not None else time.time()) - started) if started else 0.0
    budget = float(job['timeout_s']) - elapsed - FINALIZE_RESERVE_S
    if budget < MIN_CORE_BUDGET_S:
        raise APIError('insufficient_time', f'Job has {max(budget, 0):.0f}s for Core after the finalize reserve; '
                       f'at least {MIN_CORE_BUDGET_S:.0f}s is needed', 409)
    return budget


def core_outcome(result, trace, params=None):
    """Completion is not acceptance: forward Core's own run state and verdict (BE-029)."""
    final = trace.get('final') if isinstance(trace.get('final'), dict) else {}
    evaluation = (params or {}).get('evaluation')
    cost = final.get('total_cost_usd', (trace.get('costs') or {}).get('estimated_usd'))
    return {'state': result.state, 'success': bool(result.success),
            'accepted': result.state == 'ACCEPTED' and bool(result.success), 'verdict': result.verdict,
            'decision_verdict': final.get('verdict'),
            'evaluation_verdict': evaluation.get('verdict') if isinstance(evaluation, dict) else None,
            'score': result.score, 'rounds': result.rounds, 'degraded': list(result.degraded),
            'estimated_cost_usd': cost}


def paid_journal_path(context):
    """The job's durable Gateway journal: the same file for every attempt of this job."""
    return context.store.root / 'jobs' / context.job_id / 'core' / '.provider-journal.jsonl'


def core_generation(*, context):
    """Use current Core through the one shared entry point (core.entry): the same configuration, gateway,
    modules and policy as the CLI. Progress describes actual calls, never estimated percentages."""
    from core import modules as core_modules
    from core.entry import PaidJournalAlreadyExists, PlannerUnconfigured, execute, prepare
    from core.modules import call
    from core.schemas import Brief

    budget_s = remaining_budget(context.job)
    cfg = execution_config(context.settings, budget_s=budget_s)
    project = context.store.project(context.project_id)
    source = context.workdir / 'brief.txt'
    text = project['brief']['text']
    requested = {key: project['brief'][key] for key in ('aspect', 'duration', 'url') if project['brief'].get(key) is not None}
    if requested:
        text += '\nUser-supplied output/reference options: ' + json.dumps(requested, ensure_ascii=False)
    source.write_text(text, encoding='utf-8')
    brief = Brief(brief_id=context.project_id, path=str(source), title=project['brief'].get('title', 'Commercial brief'),
                  text=text, url=project['brief'].get('url'),
                  reference_assets=context.references(), requested_options=project['brief'])
    try:
        modules = core_modules.load(allow_fallback=False)
    except core_modules.ModuleUnavailable:
        raise APIError('generation_unavailable', 'Core could not load a required production module', 409) from None
    if modules.sources.get('creative.render', '').startswith('stub.'):
        raise APIError('generation_unavailable', 'Core did not load a real Creative implementation', 409)
    # Keep paid evidence per job. A new Backend attempt has a different output directory and run id,
    # so it cannot safely reuse a previous attempt's approval as if it were a Core checkpoint resume.
    journal = paid_journal_path(context) if cfg.paid_authorized else None
    try:
        setup = prepare(cfg, modules=modules, journal=journal, require_live_planner=True)
    except PlannerUnconfigured as error:
        raise APIError('planner_unconfigured', str(error), 409) from None
    if cfg.paid_authorized and not cfg.uploads_authorized and not setup.gateway.has_journal():
        # Paid production is the single-pass line, which uploads each approved keyframe to its motion route.
        raise APIError('uploads_not_authorized', 'Paid production requires uploads_authorized for keyframe anchors', 409)

    def observed(function, stage):
        if function is None:
            return None
        @wraps(function)
        async def wrapped(**kwargs):
            context.progress(stage, 'running')
            result = await call(function, **kwargs)
            context.progress(stage, 'completed')
            return result
        return wrapped

    modules.render = observed(modules.render, 'generation')
    modules.measure_visual = observed(modules.measure_visual, 'visual_evaluation')
    modules.measure_semantic = observed(modules.measure_semantic, 'semantic_evaluation')
    modules.apply_visual = observed(modules.apply_visual, 'visual_edit')
    if hasattr(modules, 'repair_semantic'):
        modules.repair_semantic = observed(modules.repair_semantic, 'semantic_repair')
    try:
        result = asyncio.run(execute(brief, setup, context.workdir / 'core',
            planner=observed(setup.planner, 'planning'), require_new_journal=cfg.paid_authorized))
    except PaidJournalAlreadyExists as error:
        raise APIError('reconciliation_required', str(error), 409) from None
    if result.final_video is None:
        raise APIError('generation_failed', f'Core produced no final video (state {result.state})')
    trace = json.loads(result.trace_path.read_text(encoding='utf-8'))
    selected = next((item['candidate'] for item in trace.get('lineage', [])
                     if item['candidate']['candidate_id'] == (trace.get('final') or {}).get('candidate_id')), {})
    params = selected.get('params', {})
    outcome = core_outcome(result, trace, params)
    response = {'video_path': str(result.final_video), 'trace_path': str(result.trace_path), 'core': outcome,
                'provenance': {'generator': modules.sources.get('creative.render'), 'modules': modules.sources,
                               'fixture': any(value.startswith(('stub.', 'fixture.')) for value in modules.sources.values()),
                               'core_state': outcome['state'], 'core_accepted': outcome['accepted'],
                               'core_verdict': result.verdict, 'core_score': result.score,
                               'execution': {'budget_s': round(budget_s, 1), 'paid_authorized': cfg.paid_authorized,
                                             'purpose': cfg.purpose},
                               'reference_conditioning': 'Forwarded in Brief.reference_assets; support depends on planner/creative'}}
    directory = params.get('creative_dir')
    if result.state == 'DELIVERED_UNASSESSED':
        directory = result.trace_path.parent
        response['provenance']['generator'] = 'creative.single_pass'
        outcome['estimated_cost_usd'] = trace.get('spend', {}).get('estimated_usd')
    for name in ('storyboard', 'assets'):
        path = params.get(name + '_uri') or (str(Path(directory) / (name + '.json')) if directory else None)
        if path and Path(path).is_file():
            response[name + '_path'] = path
    return response


def media_info(path):
    from rendering.probe import ffprobe_json, summarize
    return summarize(ffprobe_json(Path(path), count_frames=True, timeout=60)).to_json()
