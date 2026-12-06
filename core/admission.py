"""Shared production admission (SHARED_CONTRACTS §16): CR-019, AG-006/CR-006/CR-031 and conservative exposure.

Three read-only building blocks that B's production path and the Backend consume instead of duplicating Core policy:

* `evaluator_fingerprint()` – the authoritative evaluator configuration (versions, analyzer endpoints/models,
  thresholds, checker-implementation hashes) and one sha256 over all of it. `mandatory_inventory(plan)` binds
  the plan's mandatory evidence inventory to that fingerprint (CR-019 / G3 cache key).
* `admit_creative_config(path)` – admission of the approved creative/pricing configuration that travels through
  the existing `SLON_CREATIVE_CONFIG` channel; the record carries the exact bytes' sha256 so a worker can refuse
  a swapped file (`verify_admitted`).
* `exposure_bound(items, ...)` – conservative request/USD exposure for generation, uploads, evaluation
  sub-requests and retries. Any item without a verified price makes the USD bound unknown, and unknown financial
  exposure is never admissible for live (paid) execution. Nothing here invents a price.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable

ADMISSION_CONTRACT = "unflat-admission/1"
MAX_CONFIG_BYTES = 512 * 1024                 # same bound as creative.config.read_configuration
EXPOSURE_KINDS = ("generation", "upload", "evaluation", "planning", "research", "other")
PRICE_PROVENANCE_FIELDS = ("endpoint", "unit", "source")

# Modules whose code decides mandatory checks, thresholds and verdicts; their bytes are part of the identity.
_CHECKER_MODULES = ("core/evaluation.py", "core/requirements.py", "core/analyzers.py", "core/policy.py",
                    "core/clip_checks.py", "core/vlm_contract.py", "core/artistic.py", "vision/vlm_critic.py",
                    "semantic/multimodal.py", "vision/engine.py", "vision/physics.py", "semantic/protection.py",
                    "textcheck/__init__.py", "textcheck/surface.py", "core/clip_checks.py",
                    "core/temporal_events.py", "core/temporal_dependency.py", "creative/continuity.py",
                    "semantic/fal_sam.py", "creative/surface_direction.py", "rendering/rhythm/progression.py",
                    "creative/evaluation_adapter.py", "creative/shot_direction.py", "creative/foreground_audio.py", "creative/production.py", "core/pipeline.py")


class AdmissionError(ValueError):
    pass


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _module_hashes() -> dict[str, str | None]:
    root = Path(__file__).resolve().parent.parent
    out = {}
    for rel in _CHECKER_MODULES:
        p = root / rel
        out[rel] = _sha(p.read_bytes()) if p.is_file() else None
    return out


def evaluator_configuration() -> dict:
    """Authoritative evaluator configuration, read from the code that enforces it (no copies of thresholds)."""
    from . import analyzers, evaluation, requirements
    from .policy import POLICY_VERSION, Policy
    from .schemas import CONTRACT_VERSION, SCHEMA_VERSION
    return {
        "contract": ADMISSION_CONTRACT,
        "schema_version": SCHEMA_VERSION,
        "contract_version": CONTRACT_VERSION,
        "evaluator_version": evaluation.EVALUATOR_VERSION,
        "policy_version": POLICY_VERSION,
        "policy": asdict(Policy()),
        "analyzers": {
            "vlm": {"endpoint": analyzers.VLM_ENDPOINT, "model": analyzers.VLM_MODEL,
                    "system_prompt_sha256": _sha(analyzers.SYSTEM.encode("utf-8"))},
            "ocr": {"endpoint": analyzers.OCR_ENDPOINT},
        },
        "thresholds": {
            "aspect_tolerance": evaluation.ASPECT_TOLERANCE,
            "duration_tolerance_s": evaluation.DURATION_TOLERANCE_S,
            "min_analyzer_s": evaluation.MIN_ANALYZER_S,
            "aspects": evaluation.ASPECTS,
            "generative_modalities": list(requirements.GENERATIVE),
        },
        "confidence_calibration": "heuristic_uncalibrated",          # VIS-013: orderings, not probabilities
        "checker_module_sha256": _module_hashes(),
    }


def evaluator_fingerprint() -> dict:
    cfg = evaluator_configuration()
    return {"fingerprint": _sha(_canonical(cfg)), "configuration": cfg}


def mandatory_inventory(plan, brief=None, *, evaluator_fp=None) -> dict:
    """The plan's mandatory evidence inventory bound to the evaluator fingerprint (cache key for B's G3 reuse).
    A cached asset evaluation is reusable only when `inventory_fingerprint` is identical."""
    from .evaluation import plan_hash
    from .requirements import expected_inventory, inventory
    items = [r.model_dump(mode="json") if hasattr(r, "model_dump") else r for r in inventory(plan, brief)]
    expected = expected_inventory(plan)
    fp = evaluator_fp if evaluator_fp is not None else evaluator_fingerprint()["fingerprint"]
    body = {"evaluator_fingerprint": fp, "plan_sha256": plan_hash(plan), "expected": expected,
            "requirements": items}
    return {**body, "inventory_fingerprint": _sha(_canonical(body))}


# ── AG-006 / CR-006 / CR-031: configuration admission ─────────────────────────────────────────────

def _price_entries(data: dict) -> list[tuple[str, Any]]:
    """Price-like entries B may declare: `pricing` (mapping or list). Others are passed through unchanged."""
    pricing = data.get("pricing")
    if pricing is None:
        return []
    if isinstance(pricing, dict):
        return list(pricing.items())
    if isinstance(pricing, list):
        return [(str(i), e) for i, e in enumerate(pricing)]
    raise AdmissionError("pricing must be an object or a list")


def _verified_price(entry: Any) -> tuple[float | None, list[str]]:
    if not isinstance(entry, dict):
        return None, ["entry is not an object"]
    gaps = [f"missing {k}" for k in PRICE_PROVENANCE_FIELDS if not str(entry.get(k) or "").strip()]
    usd = entry.get("usd", entry.get("usd_per_unit"))
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or usd < 0:
        gaps.append("no finite non-negative usd")
        usd = None
    return (float(usd) if not gaps else None), gaps


def admit_creative_config(path: str | Path | None, *, purpose: str = "production") -> dict:
    """Admit the approved creative configuration. Structural errors raise; unverified prices are recorded, never
    filled in, and make `live_pricing_complete` false (live admission then blocks on that route)."""
    if path is None:
        return {"contract": ADMISSION_CONTRACT, "path": None, "sha256": None, "admitted": True,
                "prices": {}, "unverified_prices": {}, "live_pricing_complete": False, "purpose": purpose}
    p = Path(path).resolve()
    if not p.is_file():
        raise AdmissionError(f"creative configuration not found: {p}")
    raw = p.read_bytes()
    if len(raw) > MAX_CONFIG_BYTES:
        raise AdmissionError("creative configuration exceeds 512 KiB")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise AdmissionError(f"creative configuration is not UTF-8 JSON: {e}") from e
    if not isinstance(data, dict):
        raise AdmissionError("creative configuration must be an object")
    prices, unverified = {}, {}
    for key, entry in _price_entries(data):
        usd, gaps = _verified_price(entry)
        if usd is None:
            unverified[key] = gaps
        else:
            prices[key] = {"usd": usd, **{k: entry[k] for k in PRICE_PROVENANCE_FIELDS}}
    return {"contract": ADMISSION_CONTRACT, "path": str(p), "sha256": _sha(raw), "admitted": True,
            "prices": prices, "unverified_prices": unverified,
            "live_pricing_complete": bool(prices) and not unverified, "purpose": purpose}


def verify_admitted(path: str | Path, expected_sha256: str) -> None:
    """Refuse a configuration whose bytes differ from the admitted ones (no silent swap between admission and use)."""
    actual = _sha(Path(path).resolve().read_bytes())
    if actual != expected_sha256:
        raise AdmissionError("creative configuration changed after admission "
                             f"(admitted {expected_sha256[:12]}, found {actual[:12]})")


# ── Conservative request / USD exposure ──────────────────────────────────────────────────────────

def exposure_bound(items: Iterable[dict], *, max_attempts: int = 1, prices: dict | None = None) -> dict:
    """Upper bound of provider requests and USD for a planned run.

    Each item: {kind, route, count, [usd_each], [max_attempts], [subrequests]}. `usd_each` may come from the
    item or from admitted `prices[route]`. Every attempt (retries included) of every request, upload and
    evaluation sub-request counts. An item without a verified price leaves `usd_bound` None; `live_admissible`
    is then False with the blocking routes listed. Prices are never defaulted."""
    prices = prices or {}
    req_total, usd_total, unknown, rows = 0, 0.0, [], []
    max_call = 0.0
    for i, it in enumerate(items):
        kind = it.get("kind")
        if kind not in EXPOSURE_KINDS:
            raise AdmissionError(f"exposure item {i}: kind must be one of {EXPOSURE_KINDS}")
        count, attempts, sub = it.get("count", 1), it.get("max_attempts", max_attempts), it.get("subrequests", 1)
        for name, v in (("count", count), ("max_attempts", attempts), ("subrequests", sub)):
            if isinstance(v, bool) or not isinstance(v, int) or v < (0 if name == "count" else 1):
                raise AdmissionError(f"exposure item {i}: {name} must be an integer")
        requests = count * attempts * sub
        usd = it.get("usd_each")
        if usd is None and isinstance(prices.get(it.get("route")), dict):
            usd = prices[it["route"]].get("usd")
        ok = not isinstance(usd, bool) and isinstance(usd, (int, float)) and math.isfinite(usd) and usd >= 0
        row_usd = round(float(usd) * requests, 6) if ok else None
        if row_usd is None:
            unknown.append(f"{kind}:{it.get('route')}")
        else:
            usd_total += row_usd
            if requests:
                max_call = max(max_call, float(usd))
        req_total += requests
        rows.append({"kind": kind, "route": it.get("route"), "requests": requests, "usd_bound": row_usd})
    usd_bound = None if unknown else round(usd_total, 6)
    return {"contract": ADMISSION_CONTRACT, "requests_bound": req_total, "usd_bound": usd_bound,
            "max_call_usd": None if unknown else max_call,
            "unknown_price_routes": unknown, "items": rows, "live_admissible": usd_bound is not None}


def admit_live(exposure: dict, config) -> dict:
    """Live (paid) admission against an ExecutionConfig: unknown exposure, a request bound above max_requests or a
    USD bound above max_spend_usd all block. Returns {admitted, reasons}."""
    reasons = []
    if not getattr(config, "paid_authorized", False):
        reasons.append("paid execution is not authorized")
    if exposure.get("usd_bound") is None:
        reasons.append("unknown financial exposure: " + ", ".join(exposure.get("unknown_price_routes") or ["?"]))
    elif exposure["usd_bound"] > float(getattr(config, "max_spend_usd", 0.0)):
        reasons.append(f"USD bound {exposure['usd_bound']} exceeds max_spend_usd {config.max_spend_usd}")
    call_cap = getattr(config, "max_call_usd", None)
    max_call = exposure.get("max_call_usd")
    if call_cap is not None and max_call is not None and max_call > call_cap:
        reasons.append(f"per-call bound {max_call} exceeds max_call_usd {call_cap}")
    cap = getattr(config, "max_requests", None)
    if cap is None or exposure.get("requests_bound", 0) > cap:
        reasons.append(f"request bound {exposure.get('requests_bound')} exceeds max_requests {cap}")
    return {"admitted": not reasons, "reasons": reasons}
