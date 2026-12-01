"""Provider lifecycle: authorization, spending limit, admission, bounded concurrency, timeouts, retries,
remote cancellation, idempotency and attempt records. One small gateway; no queue service, no broker
(EXE-006, EXE-007, EXE-010, EXE-013; Round 2: paid-operation authorization and spending limit).

The gateway decides *whether* a request may run and *how it is tracked*. It never chooses a model or a
creative fallback: callers pass the endpoint and decide what a non-success result means.

    gw = ProviderGateway(FalTransport(), limits={"video": 2}, spending=SpendingPolicy.from_env())
    res = await gw.call("fal-ai/x", {"prompt": p}, operation="creative.keyframe:s3",
                        endpoint_class="image", timeout_s=120, cost_estimate_usd=0.05)
    if not res.ok: ...   # failed | timeout | cancelled | unknown | skipped_no_time | skipped_unauthorized
                         # | skipped_budget

Outcome rules:
  * `failed` only for a *definite* outcome: submission rejected before it could run, or the provider
    reported the job failed (`ProviderJobFailed`). Anything ambiguous is `unknown` and stays open.
  * A remote cancel is *requested* unless the transport returns `CancelOutcome.CONFIRMED`; a requested
    cancel leaves the attempt `unknown` with its cost at risk.
  * An `unknown` or `submitted` logical request is never resubmitted (no duplicate paid retry); a repeat
    call reconciles it through `transport.status`/`result` when possible.
Outcomes are results, not exceptions. Only the caller's own cancellation propagates.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import enum
import hashlib
import json
import os
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol, runtime_checkable

from . import execution
from .deadline import Deadline
from .schemas import ProviderAttempt, new_id, now_iso

ResultStatus = Literal["succeeded", "failed", "timeout", "cancelled", "unknown", "skipped_no_time",
                       "skipped_unauthorized", "skipped_budget"]


class TransientProviderError(Exception):
    """Retryable failure where the request certainly did not start (connect error, 429, 503 on submit)."""


class ProviderJobFailed(Exception):
    """Definite remote failure: the provider reports the job failed or rejected it."""


class ProviderOutcomeUnknown(Exception):
    """The transport cannot tell whether the request reached or completed at the provider."""


class CancelOutcome(str, enum.Enum):
    CONFIRMED = "confirmed"      # provider states the job is cancelled / will not run
    REQUESTED = "requested"      # cancellation accepted for processing; completion not confirmed
    FAILED = "failed"            # refused or errored


@dataclass
class TransportResult:
    output: dict
    actual_model: str | None = None     # only what the provider reports
    cost_usd: float | None = None       # only a provider-confirmed cost


@runtime_checkable
class ProviderTransport(Protocol):
    supports_cancel: bool

    async def submit(self, endpoint: str, arguments: dict) -> str: ...

    async def result(self, endpoint: str, request_id: str) -> TransportResult | dict: ...

    async def cancel(self, endpoint: str, request_id: str) -> "bool | CancelOutcome": ...

    # optional: paid: bool (default True); async status(endpoint, rid) -> str; async upload(path) -> str


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 1               # 1 = no retry; only definite, retryable failures are retried
    base_backoff_s: float = 1.0
    max_backoff_s: float = 8.0


@dataclass
class ProviderResult:
    status: ResultStatus
    output: dict | None = None
    actual_model: str | None = None
    request_id: str | None = None
    error: str | None = None
    attempts: list[ProviderAttempt] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "succeeded"


# ── spending ────────────────────────────────────────────────────────────────────────────────────
def _env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _env_float(name: str) -> float | None:
    try:
        v = os.environ.get(name, "").strip()
        return float(v) if v else None
    except ValueError:
        return None


@dataclass(frozen=True)
class SpendingPolicy:
    """Explicit authorization for paid operations and uploads, and an enforceable USD limit.

    Default: nothing paid, nothing uploaded. Each paid call is charged against `max_total_usd` at its
    estimate (or `unknown_cost_usd` without one) until the provider confirms the real cost; attempts
    whose outcome is unknown stay charged (conservative)."""
    paid_authorized: bool = False
    uploads_authorized: bool = False
    max_total_usd: float | None = 0.0   # None = no limit (only with paid_authorized)
    max_call_usd: float | None = None
    unknown_cost_usd: float = 1.0

    @classmethod
    def from_env(cls, **override) -> "SpendingPolicy":
        """SLON_PAID_AUTHORIZED=1, SLON_UPLOADS_AUTHORIZED=1, SLON_MAX_SPEND_USD, SLON_MAX_CALL_USD,
        SLON_UNKNOWN_COST_USD. Explicit keyword overrides (CLI flags) win."""
        kw: dict[str, Any] = dict(paid_authorized=_env_bool("SLON_PAID_AUTHORIZED"),
                                  uploads_authorized=_env_bool("SLON_UPLOADS_AUTHORIZED"),
                                  max_total_usd=_env_float("SLON_MAX_SPEND_USD"),
                                  max_call_usd=_env_float("SLON_MAX_CALL_USD"))
        unk = _env_float("SLON_UNKNOWN_COST_USD")
        if unk is not None:
            kw["unknown_cost_usd"] = unk
        kw.update({k: v for k, v in override.items() if v is not None})
        if kw.get("max_total_usd") is None and not kw.get("paid_authorized"):
            kw["max_total_usd"] = 0.0
        return cls(**kw)

    def as_dict(self) -> dict:
        return {"paid_authorized": self.paid_authorized, "uploads_authorized": self.uploads_authorized,
                "max_total_usd": self.max_total_usd, "max_call_usd": self.max_call_usd,
                "unknown_cost_usd": self.unknown_cost_usd}


def charged_usd(a: ProviderAttempt, unknown_cost: float) -> float:
    """Conservative spend attributed to one attempt (uploads are not billed operations)."""
    if a.state in ("not_started", "skipped_no_time", "skipped_unauthorized", "skipped_budget"):
        return 0.0
    if a.endpoint_class == "upload":
        return 0.0
    if a.cost_confirmed_usd is not None:
        return a.cost_confirmed_usd
    if a.state == "failed" and not a.provider_request_id:       # rejected before submission
        return 0.0
    if a.state in ("cancelled", "timeout") and a.cancel_confirmed:
        return 0.0
    return a.cost_estimate_usd if a.cost_estimate_usd is not None else unknown_cost


# ── redaction ───────────────────────────────────────────────────────────────────────────────────
_REDACTIONS = [
    (re.compile(r"(?i)\b(bearer|key)\s+[A-Za-z0-9._:\-]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key|fal[_-]?key|token|secret|password|signature|sig|authorization|x-amz-[a-z-]+)"
                r"(\s*[=:]\s*)[^\s&,;'\"]+"), r"\1\2[REDACTED]"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[0-9a-f]{16,}\b", re.I), "[REDACTED]"),
    (re.compile(r"(https?://[^\s?#'\"]+)\?[^\s'\"]*"), r"\1?[REDACTED]"),
]


def redact(text: Any, limit: int = 500) -> str:
    s = str(text)
    for env in ("FAL_KEY", "GX10_TOKEN"):
        v = os.environ.get(env)
        if v and len(v) >= 8:
            s = s.replace(v, "[REDACTED]")
    for rx, rep in _REDACTIONS:
        s = rx.sub(rep, s)
    return s[:limit]


def _output_refs(output: Any) -> list[str]:
    refs: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "url" and isinstance(v, str):
                    refs.append(v.split("?", 1)[0])
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(output)
    return refs


def _cancel_outcome(v: Any) -> CancelOutcome:
    if isinstance(v, CancelOutcome):
        return v
    if v is True:                         # legacy bool transports: True means the provider confirmed
        return CancelOutcome.CONFIRMED
    try:
        return CancelOutcome(str(v))
    except ValueError:
        return CancelOutcome.FAILED


def default_logical_id(run_id: str | None, operation: str, endpoint: str, arguments: dict) -> str:
    try:
        payload = json.dumps(arguments, sort_keys=True, default=str)
    except Exception:                     # noqa: BLE001
        payload = repr(arguments)
    h = hashlib.sha256(f"{run_id}|{operation}|{endpoint}|{payload}".encode()).hexdigest()[:16]
    return f"op_{h}"


# ── gateway ─────────────────────────────────────────────────────────────────────────────────────
class ProviderGateway:
    def __init__(self, transport: ProviderTransport, *, limits: dict[str, int] | None = None,
                 default_limit: int = 4, cancel_timeout_s: float = 10.0, spending: SpendingPolicy | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep,
                 rng: Callable[[], float] = random.random):
        self.transport = transport
        self.paid = bool(getattr(transport, "paid", True))
        self.spending = spending or SpendingPolicy()
        self.limits = dict(limits or {})
        self.default_limit = default_limit
        self.cancel_timeout_s = cancel_timeout_s
        self._clock, self._sleep, self._rng = clock, sleep, rng
        self._sems: dict[str, asyncio.Semaphore] = {}
        self.attempts: list[ProviderAttempt] = []
        self.open_requests: dict[str, ProviderAttempt] = {}      # attempt_id -> in flight / unknown
        self._open_endpoint: dict[str, str] = {}
        self._logical: dict[str, ProviderAttempt] = {}           # logical_id -> latest attempt
        self._results: dict[str, tuple[dict, str | None]] = {}   # logical_id -> (output, actual_model)
        self._reserved_usd = 0.0                                  # admitted, not yet recorded
        self.inflight: dict[str, int] = {}
        self.max_inflight: dict[str, int] = {}

    # public ------------------------------------------------------------------------------------
    def spent_usd(self) -> float:
        """Conservative spend so far (confirmed, estimated, unknown outcomes) plus admitted reservations."""
        if not self.paid:
            return 0.0
        latest = {a.attempt_id: a for a in self.attempts}
        return sum(charged_usd(a, self.spending.unknown_cost_usd) for a in latest.values()) + self._reserved_usd

    async def call(self, endpoint: str, arguments: dict, *, operation: str, deadline: Deadline | None = None,
                   timeout_s: float | None = None, reserve_s: float = 0.0, endpoint_class: str = "default",
                   requested_model: str | None = None, cost_estimate_usd: float | None = None,
                   retry: RetryPolicy = RetryPolicy(), logical_id: str | None = None) -> ProviderResult:
        ctx = execution.current()
        deadline = deadline or (ctx.deadline if ctx else None)
        run_id = ctx.run_id if ctx else None
        lid = logical_id or new_id("op")    # pass a stable logical_id to make repeat calls idempotent
        base = dict(logical_id=lid, run_id=run_id, operation=operation, endpoint=endpoint,
                    endpoint_class=endpoint_class, requested_model=requested_model,
                    cost_estimate_usd=cost_estimate_usd)
        prior = await self._idempotent(lid, deadline, timeout_s, reserve_s)
        if prior is not None:
            return prior
        attempts: list[ProviderAttempt] = []
        last: ProviderAttempt | None = None
        output: dict | None = None
        start_n = (self._logical[lid].attempt + 1) if lid in self._logical else 1
        for n in range(start_n, start_n + max(1, retry.max_attempts)):
            denied = self._authorize(base, n)
            if denied is not None:
                last = denied
                attempts.append(last)
                break
            allowance = self._allowance(deadline, timeout_s, reserve_s)
            if allowance is not None and allowance <= 0:
                last = self._emit(ProviderAttempt(**base, attempt=n, state="skipped_no_time", ended_at=now_iso(),
                                                  error="no admissible time remaining before the deadline"))
                attempts.append(last)
                break
            charge = self._charge(cost_estimate_usd)
            self._reserved_usd += charge
            try:
                last, output = await self._attempt(base, n, arguments, allowance)
            finally:
                self._reserved_usd -= charge
            attempts.append(last)
            if last.state == "failed" and last.retryable and n < start_n + retry.max_attempts - 1:
                backoff = self._rng() * min(retry.max_backoff_s, retry.base_backoff_s * 2 ** (n - start_n))
                left = self._allowance(deadline, timeout_s, reserve_s)
                if left is None or left > backoff:
                    await self._sleep(backoff)
                    continue
            break
        assert last is not None
        self._logical[lid] = last
        if last.state == "succeeded" and output is not None:
            self._results[lid] = (output, last.actual_model)
        return self._result(last, output, attempts)

    async def upload(self, path: str | Path, *, operation: str, deadline: Deadline | None = None,
                     timeout_s: float = 120.0) -> ProviderResult:
        """Upload a local file to the provider (external exposure: needs uploads_authorized)."""
        ctx = execution.current()
        deadline = deadline or (ctx.deadline if ctx else None)
        base = dict(logical_id=new_id("upl"), run_id=ctx.run_id if ctx else None, operation=operation,
                    endpoint="upload", endpoint_class="upload")
        if not self.spending.uploads_authorized:
            att = self._emit(ProviderAttempt(**base, state="skipped_unauthorized", ended_at=now_iso(),
                                             error="uploading assets to an external provider is not authorized"))
            return self._result(att, None, [att])
        up = getattr(self.transport, "upload", None)
        if up is None:
            att = self._emit(ProviderAttempt(**base, state="failed", ended_at=now_iso(),
                                             error="transport has no upload"))
            return self._result(att, None, [att])
        allowance = self._allowance(deadline, timeout_s, 0.0)
        if allowance is not None and allowance <= 0:
            att = self._emit(ProviderAttempt(**base, state="skipped_no_time", ended_at=now_iso(),
                                             error="no admissible time remaining before the deadline"))
            return self._result(att, None, [att])
        t0 = self._clock()
        try:
            url = await asyncio.wait_for(up(str(path)), allowance)
        except asyncio.TimeoutError:
            att = ProviderAttempt(**base, state="unknown", error="upload timed out")
        except asyncio.CancelledError:
            self._emit(ProviderAttempt(**base, state="unknown", error="upload cancelled", ended_at=now_iso()))
            raise
        except Exception as e:                        # noqa: BLE001
            att = ProviderAttempt(**base, state="failed", error=redact(f"{type(e).__name__}: {e}"))
        else:
            att = ProviderAttempt(**base, state="succeeded", output_refs=[str(url).split("?", 1)[0]])
            att = att.model_copy(update={"duration_ms": int((self._clock() - t0) * 1000), "ended_at": now_iso()})
            self._emit(att)
            return ProviderResult(status="succeeded", output={"url": str(url)}, attempts=[att])
        att = self._emit(att.model_copy(update={"duration_ms": int((self._clock() - t0) * 1000),
                                                "ended_at": now_iso()}))
        return self._result(att, None, [att])

    async def cancel_open(self, run_id: str | None = None) -> list[ProviderAttempt]:
        """Request cancellation of every open (in flight or unknown) request, optionally only one run's.
        Only a CONFIRMED outcome closes it; a requested cancel stays open as unknown, cost at risk."""
        done = []
        for aid, att in list(self.open_requests.items()):
            if run_id is not None and att.run_id != run_id:
                continue
            ep = self._open_endpoint.get(aid, att.endpoint)
            outcome = await self._cancel(ep, att.provider_request_id)
            confirmed = outcome is CancelOutcome.CONFIRMED
            upd = att.model_copy(update={
                "state": "cancelled" if confirmed else "unknown", "cancel_requested": True,
                "cancel_confirmed": confirmed, "ended_at": att.ended_at or now_iso(),
                "cost_at_risk_usd": None if confirmed else self._charge(att.cost_estimate_usd),
                "error": (att.error or "") + ("" if confirmed else f"; cancel {outcome.value}, not confirmed")})
            if confirmed:
                self.open_requests.pop(aid, None)
            else:
                self.open_requests[aid] = upd
            self._logical[upd.logical_id] = upd
            done.append(self._emit(upd, replace=True))
        return done

    def attempts_for(self, run_id: str | None) -> list[ProviderAttempt]:
        return [a for a in self.attempts if a.run_id == run_id]

    # internals ---------------------------------------------------------------------------------
    def _charge(self, estimate: float | None) -> float:
        if not self.paid:
            return 0.0
        return estimate if estimate is not None else self.spending.unknown_cost_usd

    def _authorize(self, base: dict, n: int) -> ProviderAttempt | None:
        if not self.paid:
            return None
        sp = self.spending
        if not sp.paid_authorized:
            return self._emit(ProviderAttempt(**base, attempt=n, state="skipped_unauthorized", ended_at=now_iso(),
                                              error="paid provider operations are not authorized "
                                                    "(--authorize-paid / SLON_PAID_AUTHORIZED=1)"))
        cost = self._charge(base["cost_estimate_usd"])
        if sp.max_call_usd is not None and cost > sp.max_call_usd:
            return self._emit(ProviderAttempt(**base, attempt=n, state="skipped_budget", ended_at=now_iso(),
                                              error=f"call estimate ${cost:.2f} exceeds per-call limit "
                                                    f"${sp.max_call_usd:.2f}"))
        if sp.max_total_usd is not None and self.spent_usd() + cost > sp.max_total_usd + 1e-9:
            return self._emit(ProviderAttempt(**base, attempt=n, state="skipped_budget", ended_at=now_iso(),
                                              error=f"spending limit ${sp.max_total_usd:.2f} would be exceeded "
                                                    f"(committed ${self.spent_usd():.2f} + ${cost:.2f})"))
        return None

    async def _idempotent(self, lid: str, deadline, timeout_s, reserve_s) -> ProviderResult | None:
        """Never resubmit a logical request that succeeded or whose outcome is unknown."""
        prev = self._logical.get(lid)
        if prev is None:
            return None
        if prev.state == "succeeded" and lid in self._results:
            out, model = self._results[lid]
            return ProviderResult(status="succeeded", output=out, actual_model=model,
                                  request_id=prev.provider_request_id, attempts=[prev])
        if prev.state not in ("submitted", "unknown"):
            return None                                   # definite outcome: a new attempt is allowed
        rid = prev.provider_request_id
        if rid:                                           # reconcile instead of resubmitting
            allowance = self._allowance(deadline, timeout_s, reserve_s)
            status = getattr(self.transport, "status", None)
            try:
                st = await asyncio.wait_for(status(prev.endpoint, rid), min(allowance or 10.0, 10.0)) \
                    if status else None
                if st in ("completed", None) and (allowance is None or allowance > 0):
                    raw = await asyncio.wait_for(self.transport.result(prev.endpoint, rid),
                                                 min(allowance or 30.0, 30.0))
                    res = raw if isinstance(raw, TransportResult) else TransportResult(output=raw)
                    att = self._emit(prev.model_copy(update={
                        "state": "succeeded", "actual_model": res.actual_model, "cost_confirmed_usd": res.cost_usd,
                        "cost_at_risk_usd": None, "output_refs": _output_refs(res.output), "ended_at": now_iso(),
                        "error": (prev.error or "") + "; reconciled"}), replace=True)
                    self.open_requests.pop(att.attempt_id, None)
                    self._logical[lid], self._results[lid] = att, (res.output, res.actual_model)
                    return ProviderResult(status="succeeded", output=res.output, actual_model=res.actual_model,
                                          request_id=rid, attempts=[att])
                if st in ("failed", "cancelled"):
                    att = self._emit(prev.model_copy(update={
                        "state": "failed" if st == "failed" else "cancelled", "cancel_confirmed":
                        True if st == "cancelled" else prev.cancel_confirmed, "cost_at_risk_usd": None,
                        "ended_at": now_iso(), "error": (prev.error or "") + f"; reconciled: {st}"}), replace=True)
                    self.open_requests.pop(att.attempt_id, None)
                    self._logical[lid] = att
                    return None if st == "cancelled" else ProviderResult(
                        status="failed", request_id=rid, error=att.error, attempts=[att])
            except asyncio.CancelledError:
                raise
            except Exception:                             # noqa: BLE001 - still unknown
                pass
        return ProviderResult(status="unknown", request_id=rid, attempts=[prev],
                              error="an earlier attempt of this request has an unknown outcome; "
                                    "not resubmitting (duplicate paid work)")

    @staticmethod
    def _result(last: ProviderAttempt, output, attempts) -> ProviderResult:
        status = {"submitted": "unknown", "not_started": "failed"}.get(last.state, last.state)
        return ProviderResult(status=status, output=output if last.state == "succeeded" else None,  # type: ignore
                              actual_model=last.actual_model, request_id=last.provider_request_id,
                              error=last.error, attempts=attempts)

    def _sem(self, cls: str) -> asyncio.Semaphore:
        if cls not in self._sems:
            self._sems[cls] = asyncio.Semaphore(max(1, self.limits.get(cls, self.default_limit)))
        return self._sems[cls]

    @staticmethod
    def _allowance(deadline: Deadline | None, timeout_s: float | None, reserve_s: float) -> float | None:
        if deadline is not None:
            return deadline.clip(timeout_s, reserve_s)
        return None if timeout_s is None else max(0.0, timeout_s)

    def _emit(self, att: ProviderAttempt, replace: bool = False) -> ProviderAttempt:
        if replace:
            self.attempts = [a for a in self.attempts if a.attempt_id != att.attempt_id]
        self.attempts.append(att)
        ctx = execution.current()
        if ctx and ctx.on_attempt and (att.run_id is None or att.run_id == ctx.run_id):
            try:
                ctx.on_attempt(att)
            except Exception:                         # telemetry must never break the call
                pass
        return att

    async def _cancel(self, endpoint: str, request_id: str | None) -> CancelOutcome:
        if not request_id or not getattr(self.transport, "supports_cancel", False):
            return CancelOutcome.FAILED
        try:
            return _cancel_outcome(await asyncio.wait_for(self.transport.cancel(endpoint, request_id),
                                                          self.cancel_timeout_s))
        except BaseException as e:                    # noqa: BLE001 - includes a second cancellation
            if isinstance(e, asyncio.CancelledError):
                raise
            return CancelOutcome.FAILED

    async def _attempt(self, base: dict, n: int, arguments: dict, allowance: float | None
                       ) -> tuple[ProviderAttempt, dict | None]:
        t0 = self._clock()
        rec: dict[str, Any] = dict(base, attempt=n, attempt_id=new_id("att"), state="not_started")
        cls = base["endpoint_class"]
        sem = self._sem(cls)
        at_risk = self._charge(base["cost_estimate_usd"]) or base["cost_estimate_usd"]

        def left() -> float | None:
            return None if allowance is None else max(0.0, allowance - (self._clock() - t0))

        def finish(**kw) -> ProviderAttempt:
            rec.update(kw)
            rec["duration_ms"] = int((self._clock() - t0) * 1000)
            rec["ended_at"] = now_iso()
            att = ProviderAttempt(**rec)
            if att.state in ("submitted", "unknown") and att.provider_request_id:
                self.open_requests[att.attempt_id] = att
                self._open_endpoint[att.attempt_id] = base["endpoint"]
            else:
                self.open_requests.pop(att.attempt_id, None)
            self._logical[att.logical_id] = att
            return self._emit(att, replace=True)

        def cancelled(outcome: CancelOutcome, *, caller: bool) -> dict:
            ok = outcome is CancelOutcome.CONFIRMED
            note = {"confirmed": "remote cancel confirmed", "requested":
                    "remote cancel requested, NOT confirmed: request may still run",
                    "failed": "remote cancel failed/unsupported: request may still run"}[outcome.value]
            return dict(state=("cancelled" if caller else "timeout") if ok else "unknown", cancel_requested=True,
                        cancel_confirmed=ok, cost_at_risk_usd=None if ok else at_risk,
                        error=("cancelled by caller" if caller else "timed out") + "; " + note)

        try:
            await asyncio.wait_for(sem.acquire(), left())
        except asyncio.TimeoutError:
            return finish(state="skipped_no_time", queued_ms=int((self._clock() - t0) * 1000),
                          error=f"no '{cls}' concurrency slot within the allowance"), None
        rec["queued_ms"] = int((self._clock() - t0) * 1000)
        self.inflight[cls] = self.inflight.get(cls, 0) + 1
        self.max_inflight[cls] = max(self.max_inflight.get(cls, 0), self.inflight[cls])
        try:
            try:
                rid = await asyncio.wait_for(self.transport.submit(base["endpoint"], arguments), left())
            except asyncio.TimeoutError:
                # the submission may or may not have reached the provider; nothing to cancel by id
                return finish(state="unknown", cancel_confirmed=False, cost_at_risk_usd=at_risk,
                              error="submit timed out; remote state unknown"), None
            except TransientProviderError as e:
                return finish(state="failed", retryable=True, error=redact(e)), None
            except ProviderOutcomeUnknown as e:
                return finish(state="unknown", cost_at_risk_usd=at_risk,
                              error=redact(f"submit outcome unknown: {e}")), None
            except asyncio.CancelledError:
                finish(state="unknown", cancel_requested=True, cancel_confirmed=False, cost_at_risk_usd=at_risk,
                       error="cancelled during submit")
                raise
            except Exception as e:                    # rejected before running (validation, auth, 4xx)
                return finish(state="failed", error=redact(f"{type(e).__name__}: {e}")), None

            rec.update(provider_request_id=str(rid), state="submitted")
            self._emit(ProviderAttempt(**rec), replace=True)           # visible while in flight
            self.open_requests[rec["attempt_id"]] = ProviderAttempt(**rec)
            self._open_endpoint[rec["attempt_id"]] = base["endpoint"]
            self._logical[base["logical_id"]] = ProviderAttempt(**rec)
            try:
                raw = await asyncio.wait_for(self.transport.result(base["endpoint"], rid), left())
            except asyncio.TimeoutError:
                return finish(**cancelled(await self._cancel(base["endpoint"], rid), caller=False)), None
            except asyncio.CancelledError:
                finish(**cancelled(await asyncio.shield(self._cancel(base["endpoint"], rid)), caller=True))
                raise
            except ProviderJobFailed as e:
                return finish(state="failed", cost_at_risk_usd=at_risk, error=redact(e)), None
            except Exception as e:                    # noqa: BLE001 - polling failed: the job may still run
                outcome = await self._cancel(base["endpoint"], rid)
                ok = outcome is CancelOutcome.CONFIRMED
                return finish(state="cancelled" if ok else "unknown", cancel_requested=True, cancel_confirmed=ok,
                              cost_at_risk_usd=None if ok else at_risk,
                              error=redact(f"result polling failed ({type(e).__name__}: {e}); "
                                           f"cancel {outcome.value}")), None
            res = raw if isinstance(raw, TransportResult) else TransportResult(output=raw)
            return finish(state="succeeded", actual_model=res.actual_model, cost_confirmed_usd=res.cost_usd,
                          output_refs=_output_refs(res.output)), res.output
        finally:
            self.inflight[cls] -= 1
            sem.release()


# ── sync bridge for evaluators running on Core's worker threads ────────────────────────────────
class GatewayError(RuntimeError):
    def __init__(self, result: ProviderResult):
        super().__init__(f"provider call {result.status}: {result.error or ''}")
        self.result = result


class SyncGateway:
    """Blocking facade over the run's async gateway, for sync module code on a worker thread.

    The coroutine runs on the run's event loop (RunContext.loop) with the run context bound, so the
    deadline, spending limit, concurrency and trace recording all apply."""

    def __init__(self, ctx: "execution.RunContext"):
        if ctx.gateway is None or ctx.loop is None:
            raise RuntimeError("no provider gateway in this run context")
        self.ctx = ctx

    @classmethod
    def current(cls) -> "SyncGateway | None":
        ctx = execution.current()
        return cls(ctx) if ctx is not None and ctx.gateway is not None and ctx.loop is not None else None

    def _run(self, make):
        ctx = self.ctx
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        if on_loop:
            raise RuntimeError("SyncGateway used on an event-loop thread; await the gateway instead")

        async def go():
            with execution.bind(ctx):
                return await make()
        fut = asyncio.run_coroutine_threadsafe(go(), ctx.loop)
        left = ctx.deadline.remaining() if ctx.deadline is not None else None
        try:
            return fut.result(None if left is None else max(0.1, left + 5.0))
        except concurrent.futures.TimeoutError:
            fut.cancel()
            raise TimeoutError("gateway call outlived the run deadline")

    def call(self, endpoint: str, arguments: dict, **kw) -> ProviderResult:
        return self._run(lambda: self.ctx.gateway.call(endpoint, arguments, **kw))

    def upload(self, path, **kw) -> ProviderResult:
        return self._run(lambda: self.ctx.gateway.upload(path, **kw))


class GatewayFalClient:
    """fal_client-shaped adapter (upload_file / subscribe) backed by the gateway, so existing evaluator
    code that expects a fal client is routed through authorization, spending and tracing."""

    def __init__(self, gw: SyncGateway, *, operation: str, endpoint_class: str, timeout_s: float = 120.0,
                 cost_estimate_usd: float | None = None):
        self.gw, self.operation, self.endpoint_class = gw, operation, endpoint_class
        self.timeout_s, self.cost_estimate_usd = timeout_s, cost_estimate_usd

    def upload_file(self, path) -> str:
        res = self.gw.upload(path, operation=f"{self.operation}:upload", timeout_s=self.timeout_s)
        if not res.ok:
            raise GatewayError(res)
        return res.output["url"]

    def subscribe(self, endpoint: str, arguments: dict | None = None, *, timeout_s: float | None = None,
                  **_ignored) -> dict:
        res = self.gw.call(endpoint, arguments or {}, operation=self.operation, endpoint_class=self.endpoint_class,
                           timeout_s=timeout_s or self.timeout_s, cost_estimate_usd=self.cost_estimate_usd)
        if not res.ok:
            raise GatewayError(res)
        return res.output or {}


def require_gateway_fal_client(*, operation: str, endpoint_class: str, timeout_s: float = 120.0,
                               cost_estimate_usd: float | None = None) -> GatewayFalClient:
    client = gateway_fal_client(operation=operation, endpoint_class=endpoint_class, timeout_s=timeout_s,
                                cost_estimate_usd=cost_estimate_usd)
    if client is None:
        raise RuntimeError(f"{operation}: no provider gateway in this run context (direct provider calls are "
                           "disabled; paid calls need --authorize-paid)")
    return client


def remote_evaluation_available() -> bool:
    """True inside a run whose gateway can be reached from this (worker) thread. Whether a call is then
    allowed (paid authorization, upload authorization, spending limit) is decided by the gateway."""
    try:
        asyncio.get_running_loop()
        return False                                  # sync evaluators must run on a worker thread
    except RuntimeError:
        return SyncGateway.current() is not None


def gateway_fal_client(*, operation: str, endpoint_class: str, timeout_s: float = 120.0,
                       cost_estimate_usd: float | None = None) -> GatewayFalClient | None:
    gw = SyncGateway.current()
    return None if gw is None else GatewayFalClient(gw, operation=operation, endpoint_class=endpoint_class,
                                                    timeout_s=timeout_s, cost_estimate_usd=cost_estimate_usd)


# ── fal transport (no call is made at import time) ─────────────────────────────────────────────
class FalTransport:
    """fal queue API via fal_client>=1.0 (submit_async / result_async / status_async / cancel_async).

    fal's cancel endpoint answers 2xx when it *accepts* a cancellation request; that is not evidence the
    job stopped or was not billed, so cancel() returns CancelOutcome.REQUESTED, never CONFIRMED.
    """
    supports_cancel = True
    paid = True

    def __init__(self, client: Any = None):
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import fal_client                         # lazy: importing core never needs fal
            self._client = fal_client
        return self._client

    @staticmethod
    def _classify(e: Exception, *, phase: str) -> Exception:
        status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
        name = type(e).__name__
        mod = type(e).__module__
        if mod.startswith(("httpx", "httpcore")) or isinstance(e, (ConnectionError, OSError)):
            if name in ("ConnectError", "ConnectTimeout") or isinstance(e, ConnectionRefusedError):
                return TransientProviderError(f"{name}: {e}")          # never reached the provider
            return ProviderOutcomeUnknown(f"{name}: {e}")
        if isinstance(status, int):
            if status in (429, 503) and phase == "submit":
                return TransientProviderError(f"HTTP {status}: {e}")
            if status >= 500 or status in (404, 408, 429):
                return ProviderOutcomeUnknown(f"HTTP {status}: {e}")
            if 400 <= status < 500:
                return ProviderJobFailed(f"HTTP {status}: {e}") if phase == "result" else e
        return ProviderOutcomeUnknown(f"{name}: {e}") if phase == "result" else e

    async def submit(self, endpoint: str, arguments: dict) -> str:
        try:
            handle = await self.client.submit_async(endpoint, arguments=arguments)
        except asyncio.CancelledError:
            raise
        except Exception as e:                        # noqa: BLE001
            raise self._classify(e, phase="submit") from e
        return handle.request_id

    async def result(self, endpoint: str, request_id: str) -> TransportResult:
        try:
            return TransportResult(output=await self.client.result_async(endpoint, request_id))
        except asyncio.CancelledError:
            raise
        except Exception as e:                        # noqa: BLE001
            raise self._classify(e, phase="result") from e

    async def status(self, endpoint: str, request_id: str) -> str:
        st = await self.client.status_async(endpoint, request_id)
        name = type(st).__name__.lower()
        return {"queued": "queued", "inprogress": "running", "completed": "completed"}.get(name, "unknown")

    async def cancel(self, endpoint: str, request_id: str) -> CancelOutcome:
        try:
            await self.client.cancel_async(endpoint, request_id)
            return CancelOutcome.REQUESTED
        except asyncio.CancelledError:
            raise
        except Exception:                             # noqa: BLE001
            return CancelOutcome.FAILED

    async def upload(self, path: str) -> str:
        return await self.client.upload_file_async(path)
