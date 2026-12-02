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
