"""Only integration glue. Video assembly and technical QC belong to rendering/."""

import asyncio
import inspect
import json
import os
from pathlib import Path
import time

from .media import digest
from .provider import GenerationError


def text_options(shots, options):
    """Reuse integration's font discovery; never silently drop planned captions."""
    options = dict(options or {})
    if not any(shot.get('on_screen_text', '').strip() for shot in shots):
        return options
    typography = dict(options.get('typography') or {})
    explicit = typography.get('font_file') or os.environ.get('SLON_FONT')
    candidates = [explicit] if explicit else [
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/System/Library/Fonts/Supplemental/Arial Bold.ttf',
        '/Library/Fonts/Arial Bold.ttf',
        'C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/arial.ttf']
    font = next((str(Path(path).resolve()) for path in candidates if path and Path(path).is_file()), None)
    if font is None:
        raise GenerationError('typography_font_missing', 'Plan contains on_screen_text: configure an existing typography.font_file or SLON_FONT')
    options['typography'] = {**typography, 'font_file': font}
    return options


def renderer_identity(renderer=None):
    if renderer is not None:
        return getattr(renderer, '__qualname__', type(renderer).__qualname__)
    try:
        import rendering
        return 'rendering/' + rendering.__version__
    except ImportError as error:
        raise GenerationError('renderer_missing', 'Install the rendering package or supply renderer=') from error


async def render_handoff(storyboard_path, assets_path, out_dir, *, renderer=None, timeout_s=180, options=None):
    legacy = False
    if renderer is None:
        try:
            import rendering
            renderer = getattr(rendering, 'render_storyboard', None)
            if renderer is None:
                from rendering.pipeline import run_all
                renderer, legacy = run_all, True
        except ImportError as error:
            raise GenerationError('renderer_missing', 'Install the rendering module on PYTHONPATH or supply renderer= callable') from error
    signature = inspect.signature(renderer)
    if 'storyboard' in signature.parameters:
        kwargs = {'storyboard': Path(storyboard_path), 'assets': Path(assets_path), 'out_dir': Path(out_dir)}
    else:
        kwargs = {'storyboard_path': Path(storyboard_path), 'assets_path': Path(assets_path), 'out_dir': Path(out_dir)}
    options = options or {}
    if any(key not in ('output', 'typography', 'loudness') for key in options):
        raise GenerationError('renderer_contract', 'Only explicit output/typography/loudness renderer options are supported')
    for key, value in options.items():
        if key not in signature.parameters:
            raise GenerationError('renderer_contract', f'Renderer does not support requested {key}')
        kwargs[key] = value
    if 'timeout_s' in signature.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values()):
        kwargs['timeout_s'] = timeout_s
    started = time.monotonic()
    try:
        if inspect.iscoroutinefunction(renderer):
            result = await renderer(**kwargs)
        else:
            result = await asyncio.to_thread(renderer, **kwargs)
            if inspect.isawaitable(result):
                result = await result
    except GenerationError:
        raise
    except Exception as error:
        raise GenerationError('renderer_failed', f'Renderer failed ({type(error).__name__}); inspect its local reports') from None
    if hasattr(result, 'to_dict'):
        result = result.to_dict()
    elif hasattr(result, 'model_dump'):
        result = result.model_dump(mode='json')
    if not isinstance(result, dict):
        raise GenerationError('renderer_contract', 'Renderer must return a JSON-compatible artifact object')
    # Current published run_all returns render.json directly. A future adapter may wrap it.
    root = Path(out_dir).resolve()
    report = result.get('render', result)
    report_path = result.get('reports', {}).get('render')
    if report_path:
        report_path = Path(report_path).resolve()
        if not report_path.is_relative_to(root) or not report_path.is_file():
            raise GenerationError('renderer_contract', 'Render report is outside the requested output directory or missing')
        report = json.loads(report_path.read_text(encoding='utf-8'))
    qc = result.get('qc', report.get('qc', {}))
    if not isinstance(qc, dict) or qc.get('technical_pass') is not True:
        raise GenerationError('technical_qc_failed', 'Renderer has not confirmed final encoded-media technical QC')
    raw_path = result.get('path') or result.get('video_path') or report.get('uri')
    if not isinstance(raw_path, (str, Path)):
        raise GenerationError('renderer_contract', 'Renderer did not return the final local media path')
    path = Path(raw_path)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
        raise GenerationError('renderer_contract', 'Rendered media is missing or outside the requested output directory')
    sha = digest(path)
    if report.get('sha256') != sha:
        raise GenerationError('renderer_integrity', 'Final video SHA-256 does not match the render report')
    try:
        seconds = float(report['duration_s'])
        expected = json.loads(Path(storyboard_path).read_text(encoding='utf-8'))['duration_s']
        from fractions import Fraction
        fps = float(Fraction(str(report['fps'])))
        if fps <= 0 or abs(seconds - expected) > 1 / fps + 1e-6:
            raise ValueError()
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        raise GenerationError('renderer_contract', 'Rendered duration/FPS do not match the storyboard') from None
    fragment = result.get('trace', {})
    trace = result.get('trace_fragment')
    if trace is None and isinstance(fragment, dict) and isinstance(fragment.get('steps'), list):
        trace = [call for step in fragment['steps'] for call in step.get('tool_calls', [])]
    if trace is None:
        trace = [{'tool': 'rendering.run_all',
        'arguments': {'storyboard_path': str(storyboard_path), 'assets_path': str(assets_path)},
        'result': {'path': str(path), 'sha256': sha, 'qc': qc},
        'duration_ms': round((time.monotonic() - started) * 1000), 'cost_usd': 0.0}]
    if not isinstance(trace, list) or any(not isinstance(item, dict) for item in trace):
        raise GenerationError('renderer_contract', 'trace_fragment must be a list of tool-call objects')
    return {'path': str(path), 'sha256': sha, 'duration_s': seconds, 'qc': qc,
            'render': {key: result.get(key) for key in ('render_id', 'timeline_id', 'sha256', 'width', 'height', 'fps')} | {'qc': qc},
            'report': report, 'trace_fragment': trace, 'trace_document': fragment, 'reports': result.get('reports', {}),
            'legacy_renderer': legacy,
            'timeout_forwarded': 'timeout_s' in kwargs}
