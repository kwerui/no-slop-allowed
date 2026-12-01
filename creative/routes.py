"""Documented candidate routes, not a model ranking or an implicit spending policy.

Schema inspected 2026-12-01. Acceptance of an input does not prove an action or
identity will succeed. Caller selects a route, authorizes transfer, and supplies
the A2 evaluator. Gateway owns lifecycle/admission and the run budget.
"""
from .production import ModelRoute


def reference_keyframe_route():
    return ModelRoute('fal-ai/flux-2/edit', 'keyframe',
        'https://fal.ai/models/fal-ai/flux-2/edit/api', 'image_urls', 4,
        arguments={'image_size': {'width':1280, 'height':720}, 'num_images':1,
                   'output_format':'png', 'enable_prompt_expansion':False}, requires_references=True)


def motion_comparison_routes():
    return {
        'kling-2.5-turbo': ModelRoute('fal-ai/kling-video/v2.5-turbo/pro/image-to-video', 'motion',
            'https://fal.ai/models/fal-ai/kling-video/v2.5-turbo/pro/image-to-video/api',
            'image_url', 1, arguments={'duration':'5'}, cost_estimate_usd=.35),
        'h3-max': ModelRoute('minimax/h3-max/image-to-video', 'motion',
            'https://fal.ai/models/minimax/h3-max/image-to-video/api',
            'image_url', 1, arguments={'duration':5, 'resolution':'768P',
                'prompt_expansion_mode':'disabled'}, cost_estimate_usd=.15)}
