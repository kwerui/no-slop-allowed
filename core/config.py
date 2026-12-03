"""One validated execution configuration shared by the CLI and the Backend (AG-001..004, BE-001..003, CORE-010/026).

Resolve it once, before any work, then pass it down; never re-read flags or environment deeper in the stack.
It carries no credential values (provider keys stay in the environment of the transport), so
`manifest()` can go into traces.json.

    cfg = ExecutionConfig.resolve(budget_s=900, max_spend_usd=3, paid_authorized=True, max_requests=12,
                                  planning_model="anthropic/claude-sonnet-5.5")
    gateway = ProviderGateway(FalTransport(), spending=cfg.spending(), limits=cfg.provider_limits)
    deadline = cfg.deadline()                      # absolute, monotonic
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import asdict, dataclass, field
from typing import Any

from .deadline import Deadline

MAX_BUDGET_S = 24 * 3600.0
MAX_ROUNDS = 10
MAX_CONCURRENT_RUNS = 32


class ConfigError(ValueError):
    """Invalid execution configuration; nothing has been scheduled."""


def finite(name: str, v: Any, *, lo: float | None = None, hi: float | None = None, lo_open: bool = False,
           allow_none: bool = False) -> float | None:
    """Strict finite number check (NaN, +-inf, bool and strings refused)."""
    if v is None:
        if allow_none:
            return None
        raise ConfigError(f"{name} is required")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ConfigError(f"{name} must be a number, got {type(v).__name__}")
    v = float(v)
    if not math.isfinite(v):
        raise ConfigError(f"{name} must be finite, got {v}")
    if lo is not None and (v <= lo if lo_open else v < lo):
        raise ConfigError(f"{name} must be {'>' if lo_open else '>='} {lo}, got {v}")
    if hi is not None and v > hi:
        raise ConfigError(f"{name} must be <= {hi}, got {v}")
    return v


def _env_bool(env, name):
    return str(env.get(name, "")).strip().lower() in ("1", "true", "yes", "on")


def _env_num(env, name):
    s = str(env.get(name, "")).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        raise ConfigError(f"{name}={s!r} is not a number") from None


@dataclass(frozen=True)
class ExecutionConfig:
    budget_s: float = 900.0
    max_rounds: int | None = None
    candidates: int = 1                      # eligible full-cut candidates to compare (quality-first)
    max_concurrent_runs: int = 4
    # financial / transfer authorization (defaults: nothing paid, nothing uploaded)
    paid_authorized: bool = False
    uploads_authorized: bool = False
    max_spend_usd: float = 0.0
    max_call_usd: float | None = None
    max_requests: int | None = None          # billable submissions + uploads; None only when not authorized
    allow_unpriced: bool = False             # admit calls with no verified price at unknown_cost_usd
    purpose: str = "production"              # production | diagnostic | test (allow_unpriced: never production)
    unknown_cost_usd: float = 1.0
    # routes
    planning_model: str | None = None
    planning_endpoint: str = "openrouter/router"
    offline_planner: bool = False
    stub: tuple[str, ...] = ()
    provider_limits: dict[str, int] = field(default_factory=lambda: {
        "video": 2, "image": 4, "audio": 2, "llm": 2, "vlm": 2, "ocr": 2})
    seed: int | None = None
    # HAPE (unflat.prompt/1): limits, never authorization. Disabled by default; paid calls still need the caps above.
    hape_enabled: bool = False
    hape_max_prompt_revisions: int = 1          # prompt-only corrections per stage before the stage blocks
    hape_max_prompt_repairs_per_shot: int = 2   # evidence-backed patches per shot
    hape_max_output_tokens: int = 1200

    def __post_init__(self):
        finite("budget_s", self.budget_s, lo=0, lo_open=True, hi=MAX_BUDGET_S)
        if self.max_rounds is not None and (isinstance(self.max_rounds, bool) or not isinstance(self.max_rounds, int)
                                            or not 0 <= self.max_rounds <= MAX_ROUNDS):
            raise ConfigError(f"max_rounds must be an integer in 0..{MAX_ROUNDS}, got {self.max_rounds!r}")
        if isinstance(self.candidates, bool) or not isinstance(self.candidates, int) or not 1 <= self.candidates <= MAX_ROUNDS:
            raise ConfigError(f"candidates must be an integer in 1..{MAX_ROUNDS}, got {self.candidates!r}")
        if self.max_rounds is not None and self.candidates - 1 > self.max_rounds:
            raise ConfigError("candidates needs max_rounds >= candidates - 1 (each extra candidate is one round)")
        if not isinstance(self.max_concurrent_runs, int) or not 1 <= self.max_concurrent_runs <= MAX_CONCURRENT_RUNS:
            raise ConfigError(f"max_concurrent_runs must be 1..{MAX_CONCURRENT_RUNS}")
        finite("max_spend_usd", self.max_spend_usd, lo=0)
        finite("max_call_usd", self.max_call_usd, lo=0, allow_none=True)
        finite("unknown_cost_usd", self.unknown_cost_usd, lo=0, lo_open=True)
        if self.max_requests is not None and (isinstance(self.max_requests, bool)
                                              or not isinstance(self.max_requests, int) or self.max_requests < 0):
            raise ConfigError("max_requests must be a non-negative integer")
        if self.paid_authorized:
            if self.max_spend_usd <= 0:
                raise ConfigError("paid authorization needs a positive max_spend_usd")
            if self.max_requests is None:
                raise ConfigError("paid authorization needs max_requests (a bounded number of billable requests)")
        if self.purpose not in ("production", "diagnostic", "test"):
            raise ConfigError(f"purpose must be production, diagnostic or test, got {self.purpose!r}")
        if self.allow_unpriced and self.purpose == "production":
            raise ConfigError("allow_unpriced needs an explicit diagnostic/test run (--diagnostic / "
                              "SLON_RUN_PURPOSE=diagnostic); production fails closed without verified cost bounds")
        for name, lo, hi in (("hape_max_prompt_revisions", 0, 3), ("hape_max_prompt_repairs_per_shot", 0, 5),
                             ("hape_max_output_tokens", 64, 8192)):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise ConfigError(f"{name} must be an integer in {lo}..{hi}")
        if not isinstance(self.hape_enabled, bool):
            raise ConfigError("hape_enabled must be a boolean")
        for k, v in self.provider_limits.items():
            if not isinstance(v, int) or v < 1:
                raise ConfigError(f"provider limit {k} must be a positive integer")

    # construction ------------------------------------------------------------------------------
    @classmethod
    def resolve(cls, env: dict | None = None, **flags) -> "ExecutionConfig":
        """Environment (SLON_*) first, explicit flags (not None) win."""
        env = os.environ if env is None else env
        kw: dict[str, Any] = {
            "paid_authorized": _env_bool(env, "SLON_PAID_AUTHORIZED"),
            "uploads_authorized": _env_bool(env, "SLON_UPLOADS_AUTHORIZED"),
            "allow_unpriced": _env_bool(env, "SLON_ALLOW_UNPRICED"),
            "planning_model": env.get("SLON_PLANNING_MODEL") or None,
        }
        if str(env.get("SLON_RUN_PURPOSE", "")).strip():
            kw["purpose"] = str(env["SLON_RUN_PURPOSE"]).strip().lower()
        for key, name in (("max_spend_usd", "SLON_MAX_SPEND_USD"), ("max_call_usd", "SLON_MAX_CALL_USD"),
                          ("unknown_cost_usd", "SLON_UNKNOWN_COST_USD")):
            v = _env_num(env, name)
            if v is not None:
                kw[key] = v
        v = _env_num(env, "SLON_MAX_REQUESTS")
        if v is not None:
            if v != int(v):
                raise ConfigError("SLON_MAX_REQUESTS must be an integer")
            kw["max_requests"] = int(v)
        limits = dict(cls.__dataclass_fields__["provider_limits"].default_factory())
        for part in str(env.get("SLON_PROVIDER_LIMITS", "")).split(","):
            k, _, val = part.partition("=")
            if k.strip() and val.strip().isdigit():
                limits[k.strip()] = max(1, int(val))
        kw["provider_limits"] = limits
        kw.update({k: v for k, v in flags.items() if v is not None})
        if "stub" in kw and isinstance(kw["stub"], str):
            kw["stub"] = tuple(s for s in kw["stub"].split(",") if s)
        if "max_spend_usd" in kw and kw["max_spend_usd"] is None:
            kw.pop("max_spend_usd")
        return cls(**kw)

    # derived -----------------------------------------------------------------------------------
    def spending(self):
        from .providers import SpendingPolicy
        return SpendingPolicy(paid_authorized=self.paid_authorized, uploads_authorized=self.uploads_authorized,
                              max_total_usd=self.max_spend_usd, max_call_usd=self.max_call_usd,
                              unknown_cost_usd=self.unknown_cost_usd, max_requests=self.max_requests,
                              allow_unpriced=self.allow_unpriced, purpose=self.purpose)

    def deadline(self, *, env: dict | None = None) -> Deadline:
        return Deadline.from_env(self.budget_s, env=env)

    def manifest(self) -> dict:
        d = asdict(self)
        d["stub"] = list(self.stub)
        d["config_hash"] = hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:16]
        return d
