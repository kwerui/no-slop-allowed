"""Bind production assets to Agent A's published evaluation callables (A2.1).

No competing quality policy or provider client. A owns Analyzers and final cut
acceptance. Missing perception stays NOT_VERIFIED in Core's returned report.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from core.evaluation import evaluate_clip, evaluate_keyframe
from .media import offload


ASSET_MEASUREMENT_ATTEMPTS = 2
_remeasurement = ContextVar("asset_remeasurement", default=None)


@contextmanager
def asset_remeasurement(identity):
    """One separately identifiable, replayable evidence acquisition."""
    token = _remeasurement.set(identity)
    try:
        yield
    finally:
        _remeasurement.reset(token)


def _unknown(gateway):
    latest={attempt.attempt_id:attempt for attempt in gateway.attempts}
    return [attempt for attempt in latest.values() if attempt.state=='unknown']


def require_known_outcomes(gateway, settle=None):
    """No paid evaluator request while an earlier outcome is unknown. `settle` first tries the Gateway's own
    reconciliation (saved response or provider status/result; never a resubmission); what stays unknown stops."""
    if _unknown(gateway) and settle is not None:
        settle()
    if _unknown(gateway):
        raise ValueError('Reconcile unresolved provider attempts before another paid production request')


async def settle_unknown(gateway, deadline=None):
    """Async callers: let the Gateway settle finished-but-undecided calls before the outcome guard."""
    if _unknown(gateway):
        await gateway.reconcile_unresolved(deadline, states=("unknown",))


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
            gw = self.ctx.gateway
            require_known_outcomes(gw, settle=lambda: self._run(
                lambda: gw.reconcile_unresolved(self.ctx.deadline, states=("unknown",))))
            scope = _remeasurement.get()
            if scope is not None:
                from core.providers import default_logical_id
                # Keep the operation name and admitted endpoint unchanged.
                # A fresh measurement must not replay the first inconclusive
                # response; repeating the recovery after restart must replay it.
                if kw.get("logical_id") is not None:
                    raise ValueError("unexpected explicit logical ID in asset remeasurement")
                kw["logical_id"] = default_logical_id(
                    self.ctx.run_id, kw["operation"] + ":remeasure:" + scope,
                    endpoint, arguments)
            with admitted_assets(self.ctx.gateway):
                return super().call(endpoint,arguments,**kw)

        def upload(self, path, **kw):
            gw = self.ctx.gateway
            require_known_outcomes(gw, settle=lambda: self._run(
                lambda: gw.reconcile_unresolved(self.ctx.deadline, states=("unknown",))))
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
