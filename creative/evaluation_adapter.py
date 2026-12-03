"""Bind production assets to Agent A's published evaluation callables (A2.1).

No competing quality policy or provider client. A owns Analyzers and final cut
acceptance. Missing perception stays NOT_VERIFIED in Core's returned report.
"""
from core.evaluation import evaluate_clip, evaluate_keyframe
from .media import offload


def asset_evaluator(analyzers):
    async def evaluate(*, asset, shot, plan, deadline):
        deadline.admit('creative.evaluate_asset',min_s=.1)
        common = dict(shot=shot, plan=plan, analyzers=analyzers)
        if asset.stage == 'motion':
            fn = evaluate_clip
            common.update(video_uri=asset.uri, keyframe_uri=getattr(asset,'keyframe_uri',None))
        else:
            fn = evaluate_keyframe
            common.update(image_uri=asset.uri)
        # The evaluator and its local probes must see the same admitted child
        # deadline as the tracked worker, not a separately captured parent.
        return await offload(fn, deadline=deadline, operation='creative.evaluate_asset',
                             pass_deadline=True, **common)
    from core.evaluation import EVALUATOR_VERSION
    evaluate.version = EVALUATOR_VERSION
    return evaluate
