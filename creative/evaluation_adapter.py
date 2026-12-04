"""Bind production assets to Agent A's published evaluation callables (A2.1).

No competing quality policy or provider client. A owns Analyzers and final cut
acceptance. Missing perception stays NOT_VERIFIED in Core's returned report.
"""
from core.evaluation import evaluate_clip, evaluate_keyframe
from .media import offload


def require_known_outcomes(gateway):
    latest={attempt.attempt_id:attempt for attempt in gateway.attempts}
    if any(attempt.state=='unknown' for attempt in latest.values()):
        raise ValueError('Reconcile unresolved provider attempts before another paid production request')


def admitted_analyzers(gateway, admission):
    """Use the exact shared run gateway and the prices from production admission."""
    from core.analyzers import GatewayVLM, OCR_ENDPOINT, VLM_ENDPOINT
    from core.evaluation import Analyzers
    from core.final_cut import admitted_assets
    from core.providers import SyncGateway
    sync=SyncGateway.current()
    if sync.ctx.gateway is not gateway:
        raise ValueError('Production evaluator must use the admitted run Gateway')
    prices=admission['evaluation_prices']

    class ProductionSyncGateway(SyncGateway):
        def call(self, endpoint, arguments, **kw):
            require_known_outcomes(self.ctx.gateway)
            with admitted_assets(self.ctx.gateway):
                return super().call(endpoint,arguments,**kw)

        def upload(self, path, **kw):
            require_known_outcomes(self.ctx.gateway)
            with admitted_assets(self.ctx.gateway):
                return super().upload(path,**kw)

    vlm=GatewayVLM(ProductionSyncGateway(sync.ctx),cost_estimate_usd=prices.get(VLM_ENDPOINT),
                   ocr_cost_estimate_usd=prices.get(OCR_ENDPOINT))
    return Analyzers(ocr=vlm.ocr,inspect_image=vlm.inspect_image,
                     inspect_frames=vlm.inspect_frames,identity=vlm.identity)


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
