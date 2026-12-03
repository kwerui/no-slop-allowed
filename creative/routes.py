"""Documented candidate routes, not a model ranking or an implicit spending policy.

Schema inspected 2026-12-01. Acceptance of an input does not prove an action or
identity will succeed. Caller selects a route, authorizes transfer, and supplies
the A2 evaluator. Gateway owns lifecycle/admission and the run budget.
"""
from .production import ModelRoute
import os


def image_dimensions(aspect='16:9'):
    width,height={'16:9':(1280,720),'9:16':(720,1280),'1:1':(1024,1024)}[aspect]
    return {'width':width,'height':height}


def route_duration_s(arguments):
    """Requested clip length of a motion route in seconds, from any documented encoding (5, 5.0, "5", "6s").
    Raises ValueError when absent or not a positive finite number."""
    import math
    value=arguments['duration'] if isinstance(arguments,dict) and 'duration' in arguments else None
    if isinstance(value,str) and value.endswith('s'):value=value[:-1]
    if isinstance(value,bool) or value is None:raise ValueError('route has no explicit duration')
    seconds=float(value)
    if not math.isfinite(seconds) or seconds<=0:raise ValueError('route duration must be positive and finite')
    return seconds


def delivery_output(configuration, aspect='16:9'):
    """The delivery canvas: the operator-approved `production_output` of the creative configuration
    ({width, height, fps}), else the historical default (image_dimensions at 24 fps). It must match the plan's
    aspect ratio; an invalid entry raises rather than silently delivering another format."""
    out=configuration.get('production_output') if isinstance(configuration,dict) else None
    if out is None:return {**image_dimensions(aspect),'fps':'24/1'}
    from fractions import Fraction
    from rendering.rational import parse_fps
    if (not isinstance(out,dict) or set(out)-{'width','height','fps'}
            or any(type(out.get(k)) is not int or not 16<=out[k]<=3840 or out[k]%2 for k in ('width','height'))
            or not isinstance(out.get('fps'),str) or not 1<=parse_fps(out['fps'])<=60):
        raise ValueError('production_output must be {width, height: even ints 16..3840, fps: "N/D" 1..60}')
    base=image_dimensions(aspect)
    if Fraction(out['width'],out['height'])!=Fraction(base['width'],base['height']):
        raise ValueError('production_output does not match the plan aspect ratio '+aspect)
    return dict(out)


def reference_keyframe_route(aspect='16:9'):
    return ModelRoute('fal-ai/flux-2/edit', 'keyframe',
        'https://fal.ai/models/fal-ai/flux-2/edit/api', 'image_urls', 4,
        arguments={'image_size': image_dimensions(aspect), 'num_images':1,
                   'output_format':'png', 'enable_prompt_expansion':False}, requires_references=True)


def text_keyframe_route(aspect='16:9'):
    return ModelRoute('fal-ai/flux-2','keyframe','https://fal.ai/models/fal-ai/flux-2/api',
        arguments={'image_size':image_dimensions(aspect),'num_images':1,
                   'output_format':'png','enable_prompt_expansion':False}, cost_estimate_usd=.024)


def motion_comparison_routes():
    return {
        'kling-2.5-turbo': ModelRoute('fal-ai/kling-video/v2.5-turbo/pro/image-to-video', 'motion',
            'https://fal.ai/models/fal-ai/kling-video/v2.5-turbo/pro/image-to-video/api',
            'image_url', 1, arguments={'duration':'5'}, cost_estimate_usd=.35),
        'h3-max': ModelRoute('minimax/h3-max/image-to-video', 'motion',
            'https://fal.ai/models/minimax/h3-max/image-to-video/api',
            'image_url', 1, arguments={'duration':5, 'resolution':'768P',
                'prompt_expansion_mode':'disabled'}, cost_estimate_usd=None)}


def configured_routes(plan):
    """Non-interactive configuration; motion route must be explicitly selected.

    Selecting an API route is not qualification of its creative/action quality.
    Planning preflight and A2 checks still apply before material enters an edit.
    """
    routes = {}
    for shot in plan.shots:
        if shot.modality in {'generated_still','generated_video'} and shot.reference_ids:
            routes[shot.shot_id+':keyframe'] = reference_keyframe_route(plan.aspect_ratio)
        elif shot.modality in {'generated_still','generated_video'} and not shot.identity_ids:
            routes[shot.shot_id+':keyframe'] = text_keyframe_route(plan.aspect_ratio)
    selected = os.environ.get('SLON_MOTION_ROUTE')
    if selected:
        candidates = motion_comparison_routes()
        if selected not in candidates:
            raise ValueError('Unknown configured motion route')
        routes['motion'] = candidates[selected]
    return routes
