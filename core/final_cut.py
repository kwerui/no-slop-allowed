"""Final-cut evaluation pricing and request admission (CR-031, Core part).

Creative admits generation and asset-level evaluation (creative.route_selection.validate_paid_routes). The
evaluators that judge the delivered cut run afterwards in Core: Vision (measure_visual), Semantic
(measure_semantic), OCR (textcheck), Core's clip checks for motion assets without a report, and the advisory
artistic VLM review (core.artistic.review_final_cut; on unless SLON_ARTISTIC_REVIEW=0). This module gives them ONE bounded, priced and admitted request topology per round:

- `items(plan, candidate)`: the conservative per-round ceiling for every evaluator family, priced from the SAME
  admitted, evaluator-fingerprint-bound configuration prices Creative uses (`admitted_prices`); an unpriced route
  leaves the exposure unknown, which blocks;
- `admit(...)`: the exposure must fit what is left of the run's USD/request caps (core.admission.admit_live);
- `stage(allowance)`: while the round's measure/evaluate stage runs, the ProviderGateway prices each evaluator
  request from the admitted table and counts it against its family's admitted allowance. A request beyond its
  family's allowance, or to a route that was not admitted (e.g. Vision's optional MoGe geometry), is refused
  before transfer at $0. The production Gateway requires the stage even when an adapter provides a price.
  Creative's separate pre-admitted asset checks retain their existing prices and request identities.

No engine is added and no evaluator's logic changes; the counts below are read from the evaluators' code.
"""
from __future__ import annotations

import contextlib
from contextvars import ContextVar
from collections import Counter
from dataclasses import dataclass, field
from types import SimpleNamespace

from . import execution

VISION_VLM_REQUESTS = 2     # vision.engine: shot-slop critic, contact-sheet critic only as its fallback
VISION_UPLOADS = 2          # one contact sheet per critic
SEMANTIC_UPLOADS = 1 + 6    # semantic.multimodal: contact sheet + MAX_DETAILS detail frames in ONE VLM request
FAMILIES = ("vision", "semantic", "textcheck", "eval")
_asset_gateway = ContextVar("admitted_asset_gateway", default=None)


@contextlib.contextmanager
def admitted_assets(gateway):
    """Bind the already-admitted Creative asset evaluator to this gateway and worker call."""
    token = _asset_gateway.set(gateway)
    try:
        yield
    finally:
        _asset_gateway.reset(token)


def requires_allowance(gateway, operation: str) -> bool:
    name = operation.split(":", 1)[0]
    ctx = execution.current()
    if (name in {"eval.upload", "eval.vlm", "eval.ocr"} and _asset_gateway.get() is gateway
            and ctx is not None and ctx.gateway is gateway):
        return False
    return name.startswith("eval.") or name in {
        "vision.remote", "vision.vlm_critic", "vision.moge", "semantic.vlm", "textcheck.ocr",
    }


class FinalCutNotAdmitted(RuntimeError):
    """The round's final-cut evaluation exposure is unknown or exceeds what is left of the run caps."""


def family(operation: str | None) -> str:
    """Evaluator family of a Gateway operation: 'semantic.vlm:upload' -> 'semantic', 'eval.artistic' -> 'eval'."""
    return (operation or "").split(":", 1)[0].split(".", 1)[0]


def _ocr_frames(plan) -> int:
    """textcheck: one uncached midpoint read per shot with on-screen text (measure) plus the cached overlay
    sample plan of the evaluation (read_text, at most SLON_MAX_OCR_FRAMES)."""
    try:
        import textcheck
        from .requirements import ocr_sample_plan
        sampled = len(ocr_sample_plan(plan, textcheck.max_ocr_frames(), detailed=True)[0])
    except ImportError:
        return 0
    return sum(1 for s in plan.shots if s.on_screen_text.strip()) + sampled


def _clip_items(plan, candidate) -> list[dict]:
    """Core default_evaluate re-checks a motion asset only when the candidate carries no report for its shot."""
    if candidate is None:
        return []
    from .analyzers import OCR_ENDPOINT, VLM_ENDPOINT
    from .clip_checks import IDENTITY_MAX_SAMPLES
    params = candidate.params or {}
    have = {(r.get("shot_ids") or [None])[0] for r in [*(params.get("clip_reports") or []),
                                                       *(params.get("shot_reports") or [])] if isinstance(r, dict)}
    shots = {s.shot_id: s for s in plan.shots}
    motions = [len(shots[a.shot_id].reference_ids or []) for a in candidate.assets or []
               if a.stage == "motion" and a.shot_id in shots and a.shot_id not in have]
    if not motions:
        return []
    from creative.experiments.pilot_exposure import asset_items
    return asset_items(keyframes=[], motions=motions, identity_samples=IDENTITY_MAX_SAMPLES, frame_samples=6,
                       vlm_endpoint=VLM_ENDPOINT, ocr_endpoint=OCR_ENDPOINT)


def items(plan, candidate=None) -> list[dict]:
    """Per-round request ceiling of every final-cut evaluator, tagged with its family and `scope: final_cut`."""
    from .analyzers import OCR_ENDPOINT, VLM_ENDPOINT
    out = [
        {"family": "vision", "kind": "evaluation", "route": VLM_ENDPOINT, "count": VISION_VLM_REQUESTS},
        {"family": "vision", "kind": "upload", "route": "upload", "count": VISION_UPLOADS},
        {"family": "semantic", "kind": "evaluation", "route": VLM_ENDPOINT, "count": 1},
        {"family": "semantic", "kind": "upload", "route": "upload", "count": SEMANTIC_UPLOADS},
    ]
    n = _ocr_frames(plan)
    if n:
        out += [{"family": "textcheck", "kind": "evaluation", "route": OCR_ENDPOINT, "count": n},
                {"family": "textcheck", "kind": "upload", "route": "upload", "count": n}]
    out += [{**it, "family": "eval"} for it in _clip_items(plan, candidate)]
    # BUG-01: one image inspection of the delivered frame per generative shot whose unexpected-text read must be
    # corroborated (core.evaluation.corroborate_cut_text); counted whether or not OCR later reads anything.
    from .requirements import GENERATIVE
    corroborations = sum(s.modality in GENERATIVE for s in plan.shots) if n else 0
    if corroborations:
        out += [{"family": "eval", "kind": "evaluation", "route": VLM_ENDPOINT, "count": corroborations},
                {"family": "eval", "kind": "upload", "route": "upload", "count": corroborations}]
    from .requirements import subject_ending
    endings = sum(subject_ending(shot) for shot in plan.shots)
    if endings:
        out += [{"family": "eval", "kind": "evaluation", "route": VLM_ENDPOINT, "count": endings},
                {"family": "eval", "kind": "upload", "route": "upload", "count": endings}]
    if artistic_review_enabled():                    # advisory artistic VLM review of the cut (core.artistic)
        from .artistic import final_cut_review_items
        out += final_cut_review_items()
    return [{**it, "scope": "final_cut"} for it in out if it["count"]]


def artistic_review_enabled() -> bool:
    """Quality-first default: the artistic VLM review runs (and is priced) unless SLON_ARTISTIC_REVIEW=0."""
    import os
    return os.environ.get("SLON_ARTISTIC_REVIEW", "1").strip() != "0"


def admitted_prices() -> dict[str, float]:
    """Evaluation prices from the admitted creative configuration, bound to the current evaluator fingerprint
    (the same entries Creative's admission accepts). {} when there is no admitted, verified price."""
    try:
        from creative.route_selection import admitted_evaluation_prices
        return admitted_evaluation_prices()[0]
    except Exception:                                   # noqa: BLE001 - no admitted configuration = no prices
        return {}


@dataclass
class Allowance:
    prices: dict[str, float]
    remaining: dict[tuple[str, str], int]
    exposure: dict
    refused: list[str] = field(default_factory=list)

    def consume(self, operation: str | None, route: str) -> str | None:
        """Count one request of `operation`'s family on `route`; the refusal reason when it is not admitted."""
        key = (family(operation), route)
        if self.remaining.get(key, 0) <= 0:
            reason = (f"final-cut evaluation allowance exhausted or not admitted for {key[0]} {route}; "
                      "refused before transfer")
            self.refused.append(reason)
            return reason
        self.remaining[key] -= 1
        return None


def admit(plan, gateway, prices: dict[str, float], *, candidate=None) -> Allowance:
    """Admit one round of final-cut evaluation against what is LEFT of the run's caps."""
    from .admission import admit_live, exposure_bound
    its = [{**it, "usd_each": prices.get(it["route"])} for it in items(plan, candidate)]
    exposure = exposure_bound(its)
    policy = gateway.spending
    cap, requests = policy.max_total_usd, policy.max_requests
    limits = SimpleNamespace(paid_authorized=policy.paid_authorized,
                             max_spend_usd=max(0.0, cap - gateway.spent_usd()) if cap is not None else 0.0,
                             max_requests=max(0, requests - gateway.admitted_requests) if requests is not None else None,
                             max_call_usd=policy.max_call_usd)
    decision = admit_live(exposure, limits)
    reasons = list(decision["reasons"])
    if not policy.uploads_authorized:
        reasons.append("final-cut evaluation transfers frames; uploads are not authorized")
    if reasons:
        raise FinalCutNotAdmitted("final-cut evaluation not admitted: " + "; ".join(reasons))
    remaining = Counter()
    for it in its:
        remaining[(it["family"], it["route"])] += it["count"]
    return Allowance(prices={r: p for r, p in prices.items() if p is not None}, remaining=dict(remaining),
                     exposure=exposure)


@contextlib.contextmanager
def stage(allowance: Allowance | None):
    """Bind `allowance` to the current run for the final-cut measure/evaluate stage (None: no change)."""
    ctx = execution.current()
    if allowance is None or ctx is None:
        yield
        return
    previous, ctx.final_cut = ctx.final_cut, allowance
    try:
        yield
    finally:
        ctx.final_cut = previous


def current() -> Allowance | None:
    ctx = execution.current()
    return getattr(ctx, "final_cut", None) if ctx is not None else None


def price(route: str) -> float | None:
    """Admitted price of `route` during an admitted final-cut stage, else None (unpriced: production refuses)."""
    allowance = current()
    return allowance.prices.get(route) if allowance is not None else None
