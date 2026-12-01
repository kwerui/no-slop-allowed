"""Provider lifecycle: admission, bounded concurrency, timeouts, retries, remote cancellation and
attempt records. One small gateway; no queue service, no broker (EXE-006, EXE-007, EXE-010, EXE-013).

The gateway decides *whether* a request may run and *how it is tracked*. It never chooses a model or a
creative fallback: callers (Agent B) pass the endpoint and decide what a non-success result means.

    gw = ProviderGateway(FalTransport(), limits={"video": 2, "image": 4, "llm": 2})
    res = await gw.call("fal-ai/x", {"prompt": p}, operation="creative.keyframe:s3",
                        endpoint_class="image", timeout_s=120, cost_estimate_usd=0.05)
    if not res.ok: ...   # status: failed | timeout | cancelled | unknown | skipped_no_time

Outcomes are results, not exceptions. Only the caller's own cancellation propagates (after recording
and a remote cancel attempt).
"""
from __future__ import annotations

import asyncio
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Protocol, runtime_checkable

from . import execution
from .deadline import Deadline
from .schemas import ProviderAttempt, new_id, now_iso

ResultStatus = Literal["succeeded", "failed", "timeout", "cancelled", "unknown", "skipped_no_time"]


class TransientProviderError(Exception):
    """Retryable failure raised by a transport (connection error, 429, 5xx)."""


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

    async def cancel(self, endpoint: str, request_id: str) -> bool: ...


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 1               # 1 = no retry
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


# ── gateway ─────────────────────────────────────────────────────────────────────────────────────
class ProviderGateway:
    def __init__(self, transport: ProviderTransport, *, limits: dict[str, int] | None = None,
                 default_limit: int = 4, cancel_timeout_s: float = 10.0,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep,
                 rng: Callable[[], float] = random.random):
        self.transport = transport
        self.limits = dict(limits or {})
        self.default_limit = default_limit
        self.cancel_timeout_s = cancel_timeout_s
        self._clock, self._sleep, self._rng = clock, sleep, rng
        self._sems: dict[str, asyncio.Semaphore] = {}
        self.attempts: list[ProviderAttempt] = []
        self.open_requests: dict[str, ProviderAttempt] = {}      # attempt_id -> in flight / unknown
        self._open_endpoint: dict[str, str] = {}
        self.inflight: dict[str, int] = {}
        self.max_inflight: dict[str, int] = {}

    # public ------------------------------------------------------------------------------------
    async def call(self, endpoint: str, arguments: dict, *, operation: str, deadline: Deadline | None = None,
                   timeout_s: float | None = None, reserve_s: float = 0.0, endpoint_class: str = "default",
                   requested_model: str | None = None, cost_estimate_usd: float | None = None,
                   retry: RetryPolicy = RetryPolicy(), logical_id: str | None = None) -> ProviderResult:
        ctx = execution.current()
        deadline = deadline or (ctx.deadline if ctx else None)
        base = dict(logical_id=logical_id or new_id("op"), run_id=ctx.run_id if ctx else None, operation=operation,
                    endpoint=endpoint, endpoint_class=endpoint_class, requested_model=requested_model,
                    cost_estimate_usd=cost_estimate_usd)
        attempts: list[ProviderAttempt] = []
        last: ProviderAttempt | None = None
        output: dict | None = None
        for n in range(1, max(1, retry.max_attempts) + 1):
            allowance = self._allowance(deadline, timeout_s, reserve_s)
            if allowance is not None and allowance <= 0:
                last = self._emit(ProviderAttempt(**base, attempt=n, state="skipped_no_time", ended_at=now_iso(),
                                                  error="no admissible time remaining before the deadline"))
                attempts.append(last)
                break
            last, output = await self._attempt(base, n, arguments, allowance)
            attempts.append(last)
            if last.state == "failed" and last.retryable and n < retry.max_attempts:
                backoff = self._rng() * min(retry.max_backoff_s, retry.base_backoff_s * 2 ** (n - 1))
                left = self._allowance(deadline, timeout_s, reserve_s)
                if left is None or left > backoff:
                    await self._sleep(backoff)
                    continue
            break
        assert last is not None
        status: ResultStatus = "failed" if last.state == "not_started" else last.state   # type: ignore[assignment]
        return ProviderResult(status=status, output=output if last.state == "succeeded" else None,
                              actual_model=last.actual_model, request_id=last.provider_request_id,
                              error=last.error, attempts=attempts)

    async def cancel_open(self, run_id: str | None = None) -> list[ProviderAttempt]:
        """Try to cancel every open (in flight or unknown) request, optionally only one run's."""
        done = []
        for aid, att in list(self.open_requests.items()):
            if run_id is not None and att.run_id != run_id:
                continue
            ep = self._open_endpoint.get(aid, att.endpoint)
            confirmed = await self._cancel(ep, att.provider_request_id)
            state = "cancelled" if confirmed else "unknown"
            upd = att.model_copy(update={"state": state, "cancel_requested": True, "cancel_confirmed": confirmed,
                                         "ended_at": att.ended_at or now_iso(),
                                         "cost_at_risk_usd": None if confirmed else att.cost_estimate_usd})
            if confirmed:
                self.open_requests.pop(aid, None)
            else:
                self.open_requests[aid] = upd
            done.append(self._emit(upd, replace=True))
        return done

    def attempts_for(self, run_id: str | None) -> list[ProviderAttempt]:
        return [a for a in self.attempts if a.run_id == run_id]

    # internals ---------------------------------------------------------------------------------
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

    async def _cancel(self, endpoint: str, request_id: str | None) -> bool:
        if not request_id or not getattr(self.transport, "supports_cancel", False):
            return False
        try:
            return bool(await asyncio.wait_for(self.transport.cancel(endpoint, request_id), self.cancel_timeout_s))
        except BaseException as e:                    # noqa: BLE001 - includes a second cancellation
            if isinstance(e, asyncio.CancelledError):
                raise
            return False

    async def _attempt(self, base: dict, n: int, arguments: dict, allowance: float | None
                       ) -> tuple[ProviderAttempt, dict | None]:
        t0 = self._clock()
        rec: dict[str, Any] = dict(base, attempt=n, attempt_id=new_id("att"), state="not_started")
        cls = base["endpoint_class"]
        sem = self._sem(cls)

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
            return self._emit(att, replace=True)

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
                return finish(state="unknown", cancel_confirmed=False, cost_at_risk_usd=base["cost_estimate_usd"],
                              error="submit timed out; remote state unknown"), None
            except TransientProviderError as e:
                return finish(state="failed", retryable=True, error=redact(e)), None
            except asyncio.CancelledError:
                finish(state="unknown", cancel_requested=True, cancel_confirmed=False,
                       cost_at_risk_usd=base["cost_estimate_usd"], error="cancelled during submit")
                raise
            except Exception as e:
                return finish(state="failed", error=redact(f"{type(e).__name__}: {e}")), None

            rec.update(provider_request_id=str(rid), state="submitted")
            self._emit(ProviderAttempt(**rec), replace=True)           # visible while in flight
            self.open_requests[rec["attempt_id"]] = ProviderAttempt(**rec)
            self._open_endpoint[rec["attempt_id"]] = base["endpoint"]
            try:
                raw = await asyncio.wait_for(self.transport.result(base["endpoint"], rid), left())
            except asyncio.TimeoutError:
                ok = await self._cancel(base["endpoint"], rid)
                return finish(state="timeout" if ok else "unknown", cancel_requested=True, cancel_confirmed=ok,
                              cost_at_risk_usd=None if ok else base["cost_estimate_usd"],
                              error="timed out" + ("; remote cancel confirmed" if ok else
                                                   "; remote cancel NOT confirmed, request may still run")), None
            except asyncio.CancelledError:
                ok = await asyncio.shield(self._cancel(base["endpoint"], rid))
                finish(state="cancelled" if ok else "unknown", cancel_requested=True, cancel_confirmed=ok,
                       cost_at_risk_usd=None if ok else base["cost_estimate_usd"], error="cancelled by caller")
                raise
            except TransientProviderError as e:
                # polling failed; the job may still run: cancel, and only retry if that was confirmed
                ok = await self._cancel(base["endpoint"], rid)
                return finish(state="failed" if ok else "unknown", retryable=ok, cancel_requested=True,
                              cancel_confirmed=ok, cost_at_risk_usd=None if ok else base["cost_estimate_usd"],
                              error=redact(e)), None
            except Exception as e:
                return finish(state="failed", error=redact(f"{type(e).__name__}: {e}")), None
            res = raw if isinstance(raw, TransportResult) else TransportResult(output=raw)
            return finish(state="succeeded", actual_model=res.actual_model, cost_confirmed_usd=res.cost_usd,
                          output_refs=_output_refs(res.output)), res.output
        finally:
            self.inflight[cls] -= 1
            sem.release()


# ── fal transport (adapter migration is Round 2; no call is made at import time) ───────────────
class FalTransport:
    """fal queue API via fal_client>=1.0 (submit_async / result_async / cancel_async).

    cancel() returns True when fal accepts the cancellation (HTTP 2xx). That confirms the request was
    cancelled *before completion*; it is not a billing statement. A 400 (already completed) returns False.
    """
    supports_cancel = True

    def __init__(self, client: Any = None):
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import fal_client                         # lazy: importing core never needs fal
            self._client = fal_client
        return self._client

    async def _wrap(self, coro):
        try:
            return await coro
        except asyncio.CancelledError:
            raise
        except Exception as e:
            status = getattr(e, "status_code", None)
            transport = type(e).__module__.startswith(("httpx", "httpcore")) or isinstance(e, (ConnectionError, OSError))
            if transport or status == 429 or (isinstance(status, int) and status >= 500):
                raise TransientProviderError(f"{type(e).__name__}: {e}") from e
            raise

    async def submit(self, endpoint: str, arguments: dict) -> str:
        handle = await self._wrap(self.client.submit_async(endpoint, arguments=arguments))
        return handle.request_id

    async def result(self, endpoint: str, request_id: str) -> TransportResult:
        return TransportResult(output=await self._wrap(self.client.result_async(endpoint, request_id)))

    async def cancel(self, endpoint: str, request_id: str) -> bool:
        try:
            await self.client.cancel_async(endpoint, request_id)
            return True
        except asyncio.CancelledError:
            raise
        except Exception:
            return False
