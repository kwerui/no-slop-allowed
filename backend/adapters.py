"""Call existing owners' code. No segmentation, transforms or compositing algorithms."""

import asyncio
from functools import wraps
import importlib
import inspect
import json
from pathlib import Path

from .store import APIError


def invoke(reference, **kwargs):
    if not reference:
        raise APIError('adapter_unavailable', 'The responsible owner has not supplied an adapter', 409)
    try:
        module, name = reference.split(':', 1)
        function = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError, ValueError):
        raise APIError('adapter_unavailable', 'Configured owner module/callable is unavailable', 409) from None
    parameters = inspect.signature(function).parameters
    if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        kwargs = {key: value for key, value in kwargs.items() if key in parameters}
    result = function(**kwargs)
    if inspect.isawaitable(result):
        result = asyncio.run(result)
    if not isinstance(result, dict):
        raise APIError('adapter_contract', 'Owner adapter must return a JSON-compatible artifact description')
    return result


def core_generation(*, context):
    """Use current Core and creative; progress describes actual calls, never estimated percentages."""
    from agent.planner import plan as planner
    from core.modules import call, load
    from core.pipeline import run_brief
    from core.policy import Policy
    from core.schemas import Brief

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
    modules = load()
    if modules.sources.get('creative.render', '').startswith('stub.'):
        raise APIError('generation_unavailable', 'Core did not load a real Creative implementation', 409)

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
    result = asyncio.run(run_brief(brief, observed(planner, 'planning'), modules, context.workdir / 'core',
                                  policy=Policy(), budget_s=max(10, context.job['timeout_s'] - 5)))
    if result.final_video is None:
        raise APIError('generation_failed', 'Core produced no final video')
    trace = json.loads(result.trace_path.read_text(encoding='utf-8'))
    selected = next((item['candidate'] for item in trace.get('lineage', [])
                     if item['candidate']['candidate_id'] == (trace.get('final') or {}).get('candidate_id')), {})
    params = selected.get('params', {})
    response = {'video_path': str(result.final_video), 'trace_path': str(result.trace_path),
                'provenance': {'generator': modules.sources.get('creative.render'), 'modules': modules.sources,
                               'fixture': any(value.startswith(('stub.', 'fixture.')) for value in modules.sources.values()),
                               'core_verdict': result.verdict, 'core_score': result.score,
                               'reference_conditioning': 'Forwarded in Brief.reference_assets; support depends on planner/creative'}}
    directory = params.get('creative_dir')
    for name in ('storyboard', 'assets'):
        path = params.get(name + '_uri') or (str(Path(directory) / (name + '.json')) if directory else None)
        if path and Path(path).is_file():
            response[name + '_path'] = path
    return response


def media_info(path):
    from rendering.probe import ffprobe_json, summarize
    return summarize(ffprobe_json(Path(path), count_frames=True, timeout=60)).to_json()
