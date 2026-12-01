"""Bind production assets to Agent A's published evaluation callables (A2.1).

No competing quality policy or provider client. A owns Analyzers and final cut
acceptance. Missing perception stays NOT_VERIFIED in Core's returned report.
"""
import asyncio
from functools import partial
from core.evaluation import evaluate_clip, evaluate_keyframe


def asset_evaluator(analyzers):
    async def evaluate(*, asset, shot, plan, deadline):
        deadline.admit('creative.evaluate_asset',min_s=.1)
        common = dict(shot=shot,plan=plan,deadline=deadline,analyzers=analyzers)
        if asset.stage == 'motion':
            call = partial(evaluate_clip,video_uri=asset.uri,
                           keyframe_uri=getattr(asset,'keyframe_uri',None),**common)
        else:
            call = partial(evaluate_keyframe,image_uri=asset.uri,**common)
        # Core evaluators are synchronous; their bounded local probes run off the event loop.
        # A owns analyzer lifecycle. No second deadline, scheduler or remote retry is created.
        return await asyncio.to_thread(call)
    from core.evaluation import EVALUATOR_VERSION
    evaluate.version = EVALUATOR_VERSION
    return evaluate
