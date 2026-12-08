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

import contextlib
import contextvars
import asyncio
import concurrent.futures
import enum
import hashlib
import json
import os
import random
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol, runtime_checkable

from . import execution
from .deadline import Deadline, DeadlineExceeded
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
    max_requests: int | None = None     # billable submissions + uploads admitted by this gateway (CORE-024)
    allow_unpriced: bool = False        # admit a call without a verified price at unknown_cost_usd (CORE-023)
    purpose: str = "production"         # production | diagnostic | test; allow_unpriced never in production

    def __post_init__(self):
        """Strict finite, non-negative values (CORE-026): NaN/inf/negative fail closed."""
        import math
        for name in ("max_total_usd", "max_call_usd", "unknown_cost_usd"):
            v = getattr(self, name)
            if v is None:
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise ValueError(f"SpendingPolicy.{name} must be a finite non-negative number, got {v!r}")
        if self.unknown_cost_usd <= 0:
            raise ValueError("SpendingPolicy.unknown_cost_usd must be > 0 (conservative)")
        if self.max_requests is not None and (isinstance(self.max_requests, bool)
                                              or not isinstance(self.max_requests, int) or self.max_requests < 0):
            raise ValueError("SpendingPolicy.max_requests must be a non-negative integer")
        if self.paid_authorized and self.max_total_usd is None:
            raise ValueError("paid authorization needs a finite max_total_usd")
        if self.purpose not in RUN_PURPOSES:
            raise ValueError(f"SpendingPolicy.purpose must be one of {RUN_PURPOSES}, got {self.purpose!r}")
        if self.allow_unpriced and self.purpose == "production":
            raise ValueError("allow_unpriced is only for explicitly diagnostic/test runs: production fails closed "
                             "when a verified cost bound is unavailable")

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
        req = _env_float("SLON_MAX_REQUESTS")
        if req is not None:
            kw["max_requests"] = int(req) if req == req and req >= 0 and req == int(req) else -1
        if _env_bool("SLON_ALLOW_UNPRICED"):
            kw["allow_unpriced"] = True
        purpose = os.environ.get("SLON_RUN_PURPOSE", "").strip().lower()
        if purpose:
            kw["purpose"] = purpose
        kw.update({k: v for k, v in override.items() if v is not None})
        if kw.get("max_total_usd") is None and not kw.get("paid_authorized"):
            kw["max_total_usd"] = 0.0
        return cls(**kw)

    def as_dict(self) -> dict:
        return {"paid_authorized": self.paid_authorized, "uploads_authorized": self.uploads_authorized,
                "max_total_usd": self.max_total_usd, "max_call_usd": self.max_call_usd,
                "unknown_cost_usd": self.unknown_cost_usd, "max_requests": self.max_requests,
                "allow_unpriced": self.allow_unpriced, "purpose": self.purpose}


RUN_PURPOSES = ("production", "diagnostic", "test")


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


_FRESH_MEASUREMENT = contextvars.ContextVar("fresh_measurement", default=None)


@contextlib.contextmanager
def fresh_measurement(identity: str):
    """A3: a deliberate, admitted re-measurement of the same bytes. Inside it, evaluator requests made through
    SyncGateway get a logical id that includes `identity`, so they are not answered by replaying the first
    (inconclusive) response, while repeating the same re-measurement after a restart replays it. Uploads keep
    their content-addressed dedup; OCR caching keys on the identity too (textcheck._ocr_cached)."""
    token = _FRESH_MEASUREMENT.set(str(identity))
    try:
        yield
    finally:
        _FRESH_MEASUREMENT.reset(token)


def fresh_measurement_scope() -> str | None:
    return _FRESH_MEASUREMENT.get()


def default_logical_id(run_id: str | None, operation: str, endpoint: str, arguments: dict) -> str:
    try:
        payload = json.dumps(arguments, sort_keys=True, default=str)
    except Exception:                     # noqa: BLE001
        payload = repr(arguments)
    h = hashlib.sha256(f"{run_id}|{operation}|{endpoint}|{payload}".encode()).hexdigest()[:16]
    return f"op_{h}"


# ── gateway ─────────────────────────────────────────────────────────────────────────────────────
def _file_digest(path, deadline=None) -> str | None:
    """Streaming SHA-256 of a local file, or None when it cannot be read (then nothing is cached)."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                if deadline is not None:
                    deadline.admit("upload.hash", min_s=0)
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


async def _upload_io(fn, deadline, **kwargs):
    from .modules import call
    limit = deadline.admit("upload.local_io", min_s=0)
    return await asyncio.wait_for(call(fn, deadline=deadline, **kwargs), limit)


def _copy_snapshot(path, snapshot, deadline):
    with open(path, "rb") as source, open(snapshot, "xb") as target:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            deadline.admit("upload.snapshot", min_s=0)
            target.write(chunk)


class ProviderGateway:
    def __init__(self, transport: ProviderTransport, *, limits: dict[str, int] | None = None,
                 default_limit: int = 4, cancel_timeout_s: float = 10.0, spending: SpendingPolicy | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep,
                 rng: Callable[[], float] = random.random, journal: str | Path | None = None,
                 defer_journal: bool = False, enforce_evaluator_admission: bool = False):
        self.transport = transport
        self.paid = bool(getattr(transport, "paid", True))
        self.spending = spending or SpendingPolicy()
        self.enforce_evaluator_admission = enforce_evaluator_admission
        self.limits = dict(limits or {})
        self.default_limit = default_limit
        self.cancel_timeout_s = cancel_timeout_s
        self._clock, self._sleep, self._rng = clock, sleep, rng
        self._sems: dict[str, asyncio.Semaphore] = {}
        self.attempts: list[ProviderAttempt] = []
        self.open_requests: dict[str, ProviderAttempt] = {}      # attempt_id -> in flight / unknown
        self._open_endpoint: dict[str, str] = {}
        self._logical: dict[str, ProviderAttempt] = {}           # logical_id -> latest attempt
        # Operator-authorised replacement attempts: logical_id -> extra attempts allowed.
        self.retry_grants: dict[str, int] = {}
        self._results: dict[str, tuple[dict, str | None]] = {}   # logical_id -> (output, actual_model)
        self._reservations: dict[str, float] = {}  # attempt ID -> admitted charge before a visible record
        self.inflight: dict[str, int] = {}
        self.max_inflight: dict[str, int] = {}
        self.admitted_requests = 0                                # billable submissions + uploads (CORE-024)
        self._uploaded: dict[str, str] = {}   # sha256 of uploaded bytes -> provider URL, this approval scope (CORE-002)
        self._flight_locks: dict[str, asyncio.Lock] = {}   # one in-flight check+submit per logical key (BUG-09)
        self.replay_only: tuple[str, ...] = ()   # operations ('x.' = prefix) served only from persisted answers
        # Operations explicitly admitted for new generation on resume (a targeted regeneration): their saved answers
        # are not offered as free replays of the stage, so admission quotes them; exact logical IDs still replay.
        self.regeneration_admitted: frozenset[str] = frozenset()
        self.journal = Path(journal) if journal else None         # restart-safe submission record (CORE-025)
        if not defer_journal:
            self.load_journal_if_present()

    def has_journal(self) -> bool:
        return self.journal is not None and (self.journal.exists() or self._emergency_path().exists())

    def load_journal_if_present(self) -> None:
        if self.has_journal():
            self._load_journal()

    # journal -----------------------------------------------------------------------------------
    def _load_journal(self) -> None:
        """Previous submissions of this approval scope: unknown/submitted/succeeded logical requests are
        never resubmitted after a restart; they are reconciled through the transport instead."""
        if self.journal.exists():
            self._recover_torn_tail()
        raw = self.journal.read_text(encoding="utf-8") if self.journal.exists() else ""
        entries = {}
        lines = raw.splitlines()
        for index, line in enumerate(lines):
            try:
                att = ProviderAttempt.model_validate_json(line)
            except ValueError as exc:
                if index == len(lines) - 1 and not raw.endswith("\n"):
                    break  # the last append may have been interrupted
                raise ValueError("Provider journal is corrupt; refusing paid restart") from exc
            entries[att.attempt_id] = att
        emergency = self._emergency_path()
        if emergency.exists():
            # This can contain the only durable copy of a provider request ID. Preserve the
            # original emergency evidence and append only records absent from the main ledger.
            recovered = {}
            for line in emergency.read_text(encoding="utf-8").splitlines():
                att = ProviderAttempt.model_validate_json(line)
                old = recovered.get(att.attempt_id) or entries.get(att.attempt_id)
                if old is not None:
                    identity = ("logical_id", "run_id", "operation", "endpoint", "endpoint_class", "attempt")
                    if any(getattr(att, k) != getattr(old, k) for k in identity) or (
                        att.provider_request_id and old.provider_request_id and att.provider_request_id != old.provider_request_id
                    ):
                        raise ValueError("Conflicting provider journal recovery evidence; refusing paid restart")
                    if old.state not in ("not_started", "submitted", "unknown"):
                        continue
                    if old.provider_request_id and not att.provider_request_id:
                        continue
                recovered[att.attempt_id] = att
            for aid, att in recovered.items():
                if entries.get(aid) != att:
                    self._journal(att)
                    entries[aid] = att
        self.attempts = list(entries.values())
        for att in sorted(self.attempts, key=lambda item: item.attempt):
            if att.endpoint_class != "upload":
                self._logical[att.logical_id] = att
                if att.state in ("submitted", "unknown"):
                    self.open_requests[att.attempt_id] = att
                    self._open_endpoint[att.attempt_id] = att.endpoint
                else:
                    self.open_requests.pop(att.attempt_id, None)
        latest = {a.attempt_id: a for a in self.attempts}
        self.admitted_requests = sum(1 for a in latest.values() if a.state not in (
            "not_started", "skipped_no_time", "skipped_unauthorized", "skipped_budget"))
        for att in latest.values():
            if att.state not in ("submitted", "unknown"):
                continue
            try:
                record = self._read_response(att)
            except (OSError, ValueError, TypeError):
                continue
            if record is not None and "output" in record:
                self._restore_response(att, record)

    def _recover_torn_tail(self) -> None:
        """An interrupted append leaves the last record without its newline (BUG-07). Before anything else is
        appended: a complete record only gets its newline back; a partial one is moved, byte for byte, to a new
        `<journal>.torn-<n>` evidence file (written durably first) and cut from the journal. Damage anywhere
        else is never touched here; loading still refuses it."""
        data = self.journal.read_bytes()
        if not data or data.endswith(b"\n"):
            return
        cut = data.rfind(b"\n") + 1
        tail = data[cut:]
        try:
            ProviderAttempt.model_validate_json(tail)
        except ValueError:
            n = 1
            while True:
                evidence = self.journal.with_name(f"{self.journal.name}.torn-{n}")
                try:
                    with open(evidence, "xb") as f:
                        f.write(tail)
                        f.flush()
                        os.fsync(f.fileno())
                    break
                except FileExistsError:
                    n += 1
            with open(self.journal, "r+b") as f:
                f.truncate(cut)
                f.flush()
                os.fsync(f.fileno())
        else:
            with open(self.journal, "ab") as f:
                f.write(b"\n")
                f.flush()
                os.fsync(f.fileno())

    def _journal(self, att: ProviderAttempt) -> None:
        if self.journal is None:
            return
        self.journal.parent.mkdir(parents=True, exist_ok=True)
        with open(self.journal, "a", encoding="utf-8") as f:
            f.write(att.model_dump_json() + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _emergency_path(self) -> Path:
        return self.journal.with_name(self.journal.name + ".emergency")

    def _response_path(self, att):
        if not self.paid or self.journal is None:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]+", att.attempt_id):
            raise ValueError("Invalid provider attempt ID")
        return self.journal.with_name(self.journal.name + ".responses") / (att.attempt_id + ".json")

    def _save_response(self, att, result=None, *, error=None, upload_digest=None):
        """Local transport envelope, kept separate from redacted traces and written before use."""
        path = self._response_path(att)
        if path is None:
            return
        from .fileops import publish, temp_beside
        record = {"version": 1, "attempt_id": att.attempt_id, "logical_id": att.logical_id,
                  "run_id": att.run_id, "request_id": att.provider_request_id,
                  "endpoint": att.endpoint, "operation": att.operation,
                  "upload_sha256": upload_digest}
        if error is None:
            record.update(output=result.output, actual_model=result.actual_model, cost_usd=result.cost_usd)
        else:
            source = error.__cause__ or error
            response = getattr(source, "response", None)
            record["transport_error"] = type(error).__name__
            if response is not None:
                record.update(http_status=response.status_code, body=response.text)
            elif isinstance(source, json.JSONDecodeError):
                record["body"] = source.doc
        tmp = temp_beside(path, suffix=".part")
        try:
            with tmp.open("w", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=True, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            publish(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def _read_response(self, att):
        path = self._response_path(att)
        if path is None or not path.exists():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError("Invalid saved provider response")
        expected = (1, att.attempt_id, att.logical_id, att.provider_request_id, att.endpoint, att.operation)
        actual = tuple(record.get(key) for key in ("version", "attempt_id", "logical_id", "request_id", "endpoint", "operation"))
        if actual != expected:
            raise ValueError("Provider response does not match its journal attempt")
        return record

    def _save_error_response(self, att, error):
        try:
            self._save_response(att, error=error)
        except (OSError, ValueError, TypeError):
            return False
        return True

    @property
    def _reserved_usd(self) -> float:
        # Once an attempt is visible in the ledger, charged_usd owns its cost.
        # Count queued/in-flight admissions that have not yet acquired a visible record only.
        recorded = {a.attempt_id for a in self.attempts}
        return sum(cost for aid, cost in self._reservations.items() if aid not in recorded)

    def spend_breakdown(self) -> dict:
        """Separate confirmed, estimated, unknown-outcome and reserved cost; blocked requests cost 0 (CORE-035)."""
        latest = {a.attempt_id: a for a in self.attempts}.values()
        out = {"confirmed_usd": 0.0, "estimated_usd": 0.0, "unknown_outcome_usd": 0.0,
               "reserved_usd": self._reserved_usd if self.paid else 0.0, "blocked_requests": 0,
               "admitted_requests": self.admitted_requests, "paid_transport": self.paid}
        for a in latest:
            if a.state in ("skipped_unauthorized", "skipped_budget", "skipped_no_time"):
                out["blocked_requests"] += 1
                continue
            if not self.paid:
                continue
            c = charged_usd(a, self.spending.unknown_cost_usd)
            if a.cost_confirmed_usd is not None:
                out["confirmed_usd"] += c
            elif a.state in ("unknown", "submitted") or (a.state in ("cancelled", "timeout")
                                                          and not a.cancel_confirmed):
                out["unknown_outcome_usd"] += c
            else:
                out["estimated_usd"] += c
        out["total_conservative_usd"] = round(out["confirmed_usd"] + out["estimated_usd"]
                                              + out["unknown_outcome_usd"] + out["reserved_usd"], 6)
        return out

    # public ------------------------------------------------------------------------------------
    def spent_usd(self) -> float:
        """Conservative spend so far (confirmed, estimated, unknown outcomes) plus admitted reservations."""
        if not self.paid:
            return 0.0
        latest = {a.attempt_id: a for a in self.attempts}
        return sum(charged_usd(a, self.spending.unknown_cost_usd) for a in latest.values()) + self._reserved_usd

    def _flight(self, key: str) -> asyncio.Lock:
        """Concurrent requests for one logical key run the idempotency check and submission one at a time, so
        a follower sees the leader's recorded outcome instead of passing the same check (BUG-09)."""
        lock = self._flight_locks.get(key)
        if lock is None:
            lock = self._flight_locks[key] = asyncio.Lock()
        return lock

    async def call(self, endpoint: str, arguments: dict, *, operation: str, logical_id: str | None = None,
                   deadline: Deadline | None = None, timeout_s: float | None = None,
                   reserve_s: float = 0.0, **kw) -> ProviderResult:
        ctx = execution.current()
        lid = logical_id or (default_logical_id(ctx.run_id if ctx else None, operation, endpoint, arguments)
                             if self.paid else new_id("op"))
        deadline = deadline or execution.current_deadline()
        lock = self._flight(lid)
        if lock.locked():
            limit = self._allowance(deadline, timeout_s, reserve_s)
            try:
                if limit is None:
                    await lock.acquire()
                else:
                    await asyncio.wait_for(lock.acquire(), limit)
            except asyncio.TimeoutError:
                return ProviderResult(status="unknown", error="Existing logical request still in flight")
        else:
            await lock.acquire()
        try:
            return await self._call(endpoint, arguments, operation=operation, logical_id=lid,
                                    deadline=deadline, timeout_s=timeout_s, reserve_s=reserve_s, **kw)
        finally:
            lock.release()

    async def _call(self, endpoint: str, arguments: dict, *, operation: str, deadline: Deadline | None = None,
                   timeout_s: float | None = None, reserve_s: float = 0.0, endpoint_class: str = "default",
                   requested_model: str | None = None, cost_estimate_usd: float | None = None,
                   retry: RetryPolicy = RetryPolicy(), logical_id: str | None = None) -> ProviderResult:
        ctx = execution.current()
        deadline = deadline or execution.current_deadline()
        run_id = ctx.run_id if ctx else None
        # Paid operations always get a *stable* logical id (CORE-025): an explicit one, or one derived from
        # run, operation, endpoint and arguments, so a repeat/restart never duplicates paid work.
        # Offline transports keep per-call ids unless the caller passes one.
        lid = logical_id or (default_logical_id(run_id, operation, endpoint, arguments) if self.paid
                             else new_id("op"))
        base = dict(logical_id=lid, run_id=run_id, operation=operation, endpoint=endpoint,
                    endpoint_class=endpoint_class, requested_model=requested_model,
                    cost_estimate_usd=cost_estimate_usd)
        refused = self._missing_evaluation_admission(base)
        if refused is not None:
            return self._result(refused, None, [refused])
        prior = await self._idempotent(lid, deadline, timeout_s, reserve_s)
        if prior is not None:
            return prior
        if self.paid and getattr(self, "journal_failure", None):
            att = ProviderAttempt(**base, state="skipped_unauthorized", ended_at=now_iso(),
                                  error="FINANCIAL PERSISTENCE FAILURE; no new paid submission: " + self.journal_failure)
            self.attempts.append(att)
            return self._result(att, None, [att])
        if any(operation == p or (p.endswith(".") and operation.startswith(p)) for p in self.replay_only):
            att = self._emit(ProviderAttempt(**base, state="skipped_unauthorized", ended_at=now_iso(),
                                             error="replay only: no persisted answer for this request; not submitted"))
            return self._result(att, None, [att])
        attempts: list[ProviderAttempt] = []
        last: ProviderAttempt | None = None
        output: dict | None = None
        # BUG-48: count actual attempts across repeated calls and journal restarts.
        # Refusals before transport entry do not consume this retry allowance.
        history = {a.attempt_id: a for a in self.attempts
                   if a.logical_id == lid and a.endpoint_class != "upload"}
        used = sum(a.state not in ("not_started", "skipped_no_time",
                                   "skipped_unauthorized", "skipped_budget")
                   for a in history.values())
        remaining = max(1, retry.max_attempts) + self.retry_grants.get(lid, 0) - used
        if remaining <= 0:
            return ProviderResult(status="skipped_budget",
                                  error="logical request attempt allowance exhausted")
        start_n = max((a.attempt for a in history.values()), default=0) + 1
        for n in range(start_n, start_n + remaining):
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
            charge = self._charge(base["cost_estimate_usd"])
            if self.paid:
                self.admitted_requests += 1
            aid = new_id("att")
            self._reservations[aid] = charge
            try:
                last, output = await self._attempt({**base, "attempt_id": aid}, n, arguments, allowance,
                                                   deadline=deadline, reserve_s=reserve_s)
            finally:
                self._reservations.pop(aid, None)
            attempts.append(last)
            if last.state == "failed" and last.retryable and n < start_n + remaining - 1:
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
                     timeout_s: float = 120.0, expected_sha256: str | None = None) -> ProviderResult:
        refused = self._missing_evaluation_admission(dict(logical_id=new_id("upl"), operation=operation,
                                                           endpoint="upload", endpoint_class="upload"))
        if refused is not None:
            return self._result(refused, None, [refused])
        parent = deadline or execution.current_deadline()
        budget = parent.child(timeout_s, name=operation) if parent else Deadline.after(timeout_s)
        if not self.spending.uploads_authorized:
            return await self._upload(path, operation=operation, deadline=budget, timeout_s=timeout_s)
        lock = None
        try:
            digest = await _upload_io(_file_digest, budget, path=path)
            if digest is None or (expected_sha256 is not None and digest != expected_sha256):
                raise ValueError("upload bytes do not match the expected hash; not transferred")
            flight = self._flight("upload:" + digest)
            await asyncio.wait_for(flight.acquire(), budget.admit(operation, min_s=0))
            lock = flight
            return await self._upload(path, operation=operation, deadline=budget, timeout_s=timeout_s,
                                      expected_sha256=digest)
        except (asyncio.TimeoutError, DeadlineExceeded, ValueError) as exc:
            state = "failed" if isinstance(exc, ValueError) else "skipped_no_time"
            att = self._emit(ProviderAttempt(logical_id=new_id("upl"), operation=operation, endpoint="upload",
                                             endpoint_class="upload", state=state, ended_at=now_iso(),
                                             error=redact(str(exc) or "upload allowance expired")))
            return self._result(att, None, [att])
        finally:
            if lock is not None:
                lock.release()

    async def _upload(self, path: str | Path, *, operation: str, deadline: Deadline | None = None,
                      timeout_s: float = 120.0, expected_sha256: str | None = None) -> ProviderResult:
        """Upload a local file to the provider (external exposure: needs uploads_authorized)."""
        ctx = execution.current()
        deadline = deadline or execution.current_deadline()
        digest = await _upload_io(_file_digest, deadline, path=path) if self.spending.uploads_authorized else None
        base = dict(logical_id="upload:" + digest if self.paid and digest else new_id("upl"),
                    run_id=ctx.run_id if ctx else None, operation=operation,
                    endpoint="upload", endpoint_class="upload")
        if not self.spending.uploads_authorized:
            att = self._emit(ProviderAttempt(**base, state="skipped_unauthorized", ended_at=now_iso(),
                                             error="uploading assets to an external provider is not authorized"))
            return self._result(att, None, [att])
        if digest is None or (expected_sha256 is not None and digest != expected_sha256):
            att = self._emit(ProviderAttempt(**base, state="failed", ended_at=now_iso(),
                                             error="upload source changed before transfer; not transferred"))
            return self._result(att, None, [att])
        if self.paid and getattr(self, "journal_failure", None):
            att = ProviderAttempt(**base, state="skipped_unauthorized", ended_at=now_iso(),
                                  error="FINANCIAL PERSISTENCE FAILURE; no new upload")
            self.attempts.append(att)
            return self._result(att, None, [att])
        if digest is not None and digest in self._uploaded:   # same bytes already uploaded in this scope (CORE-002)
            return ProviderResult(status="succeeded", output={"url": self._uploaded[digest], "reused": True,
                                                              "sha256": digest}, attempts=[])
        if self.paid and digest:
            prior = next((a for a in reversed(self.attempts) if a.logical_id == base["logical_id"]), None)
            if prior and prior.state in ("unknown", "succeeded"):
                try:
                    record = self._read_response(prior)
                    url = record["output"]["url"] if record and record.get("upload_sha256") == digest else None
                except (OSError, ValueError, KeyError, TypeError):
                    url = None
                if isinstance(url, str) and url:
                    self._uploaded[digest] = url
                    return ProviderResult(status="succeeded", output={"url": url, "reused": True, "sha256": digest},
                                          attempts=[prior])
                return ProviderResult(status="unknown", attempts=[prior], error="Earlier upload has no usable local response")
        if self.paid and self.spending.max_requests is not None \
                and self.admitted_requests >= self.spending.max_requests:
            att = self._emit(ProviderAttempt(**base, state="skipped_budget", ended_at=now_iso(),
                                             error=f"request limit {self.spending.max_requests} reached"))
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
        # Upload a private, hash-checked snapshot, never the mutable source pathname.
        # Keep the original basename for transports that infer the content type.
        try:
            parent = self.journal.parent if self.journal is not None else None
            if parent is not None:
                parent.mkdir(parents=True, exist_ok=True)
            temp = tempfile.TemporaryDirectory(prefix="unflat-upload-", dir=parent, ignore_cleanup_errors=True)
        except OSError as exc:
            att = self._emit(ProviderAttempt(**base, state="failed", ended_at=now_iso(),
                                             error=redact(f"upload snapshot unavailable: {exc}")))
            return self._result(att, None, [att])
        with temp as folder:
            snapshot = Path(folder) / Path(path).name
            try:
                await _upload_io(_copy_snapshot, deadline, path=path, snapshot=snapshot)
                if (await _upload_io(_file_digest, deadline, path=snapshot) != digest or
                        await _upload_io(_file_digest, deadline, path=path) != digest):
                    raise ValueError("upload snapshot does not match admitted bytes")
            except (OSError, ValueError) as exc:
                att = self._emit(ProviderAttempt(**base, state="failed", ended_at=now_iso(),
                                                 error=redact(str(exc))))
                return self._result(att, None, [att])
            allowance = self._allowance(deadline, timeout_s, 0.0)
            if allowance is not None and allowance <= 0:
                att = self._emit(ProviderAttempt(**base, state="skipped_no_time", ended_at=now_iso(),
                                                 error="no admissible time after preparing upload snapshot"))
                return self._result(att, None, [att])
            if self.paid and (getattr(self, "journal_failure", None) or (
                    self.spending.max_requests is not None and self.admitted_requests >= self.spending.max_requests)):
                health = getattr(self, "journal_failure", None)
                att = self._emit(ProviderAttempt(**base, state="skipped_unauthorized" if health else "skipped_budget",
                    ended_at=now_iso(), error="Financial journal unavailable" if health else "Request limit reached"))
                return self._result(att, None, [att])
            refused = self._final_cut(base, None)
            if refused is not None:
                return self._result(refused, None, [refused])
            if self.paid:
                # A crash inside the transport leaves a durable unknown outcome.
                # An upload has no provider ID with which to reconcile the request.
                base['attempt_id'] = new_id('att')
                try:
                    self._journal(ProviderAttempt(**base, state='unknown', error='upload in progress'))
                except OSError as exc:
                    self.journal_failure = f'upload journal persistence failed: {exc}'
                    att = ProviderAttempt(**base, state='skipped_unauthorized', ended_at=now_iso(),
                                          error='FINANCIAL PERSISTENCE FAILURE; upload not sent')
                    self.attempts.append(att)
                    return self._result(att, None, [att])
                allowance = deadline.clip()
                if not allowance:
                    att = self._emit(ProviderAttempt(**base, state="skipped_no_time", ended_at=now_iso(),
                        error="no admissible time after recording upload intent"), replace=True)
                    return self._result(att, None, [att])
                self.admitted_requests += 1
            t0 = self._clock()
            try:
                url = await asyncio.wait_for(up(str(snapshot)), allowance)
            except asyncio.TimeoutError:
                att = ProviderAttempt(**base, state="unknown", error="upload timed out")
            except asyncio.CancelledError:
                self._emit(ProviderAttempt(**base, state="unknown", error="upload cancelled", ended_at=now_iso()), replace=True)
                raise
            except Exception as e:                        # noqa: BLE001
                # Storage transports have no status lookup. An exception does not
                # prove the remote request was rejected before transfer.
                att = ProviderAttempt(**base, state="unknown" if self.paid else "failed",
                                      error=redact(f"{type(e).__name__}: {e}"))
                self._save_error_response(att, e)
            else:
                try:
                    verified = (await _upload_io(_file_digest, deadline, path=snapshot) == digest and
                                await _upload_io(_file_digest, deadline, path=path) == digest)
                except (asyncio.TimeoutError, DeadlineExceeded):
                    att = self._emit(ProviderAttempt(**base, state="unknown", ended_at=now_iso(),
                        error="upload completed but byte verification exceeded the allowance"), replace=True)
                    return self._result(att, None, [att])
                if not verified:
                    # BUG-26: the bytes the transport read are not the bytes hashed; the URL is never bound to the digest.
                    att = self._emit(ProviderAttempt(**base, state="unknown" if self.paid else "failed", ended_at=now_iso(),
                                                     duration_ms=int((self._clock() - t0) * 1000),
                                                     error="file changed during upload; transferred bytes unverified"),
                                     replace=True)
                    return self._result(att, None, [att])
                att = ProviderAttempt(**base, state="succeeded", output_refs=[str(url).split("?", 1)[0]])
                try:
                    self._save_response(att, TransportResult({"url": str(url)}), upload_digest=digest)
                except (OSError, ValueError, TypeError):
                    att = self._emit(att.model_copy(update={"state": "unknown", "ended_at": now_iso(),
                                                           "error": "Upload response could not be persisted"}), replace=True)
                    return self._result(att, None, [att])
                att = att.model_copy(update={"duration_ms": int((self._clock() - t0) * 1000), "ended_at": now_iso()})
                self._emit(att, replace=True)
                if digest is not None:                    # bytes verified unchanged across the transfer (BUG-26)
                    self._uploaded[digest] = str(url)
                return ProviderResult(status="succeeded", output={"url": str(url), "sha256": digest}, attempts=[att])
            att = self._emit(att.model_copy(update={"duration_ms": int((self._clock() - t0) * 1000),
                                                    "ended_at": now_iso()}), replace=True)
            return self._result(att, None, [att])

    def persisted_operations(self) -> set[str]:
        """Operations whose latest logical attempt succeeded with a locally saved response (replayable at $0)."""
        found = set()
        for att in self._logical.values():
            if att.state != "succeeded" or att.endpoint_class == "upload" or att.operation in self.regeneration_admitted:
                continue
            try:
                record = self._read_response(att)
            except (OSError, ValueError, TypeError):
                continue
            if record is not None and "output" in record:
                found.add(att.operation)
        return found

    async def reconcile_unresolved(self, deadline: Deadline | None = None, timeout_s: float = 30.0,
                                   states: tuple[str, ...] = ("submitted", "unknown")) -> list:
        """Settle submitted/unknown requests that carry a provider ID, from the saved response or the provider's
        status, before an admission decides on them (BUG-12). Never resubmits; what cannot be settled stays
        unresolved (and admission still refuses it). Returns the attempts that were examined. `states=("unknown",)`
        settles only finished-but-undecided calls and never waits on a request another task still has in flight."""
        latest = {a.attempt_id: a for a in self.attempts}
        pending = [a for a in latest.values() if a.state in states and a.provider_request_id
                   and a.endpoint_class != "upload" and self._logical.get(a.logical_id) is a]
        for att in pending:
            async with self._flight(att.logical_id):
                await self._idempotent(att.logical_id, deadline, timeout_s, 0.0)
        return pending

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

    PRE_SUBMISSION_ERRORS = ("ConnectError:", "ConnectTimeout:")
    AUTHENTICATION_REJECTIONS = (401, 403)

    def _never_accepted(self, a: ProviderAttempt) -> str | None:
        """Why a journaled attempt provably created no provider job and no charge, or None.

        * not_sent: the TLS handshake or TCP connect failed, so no HTTP request was sent;
        * rejected_at_authentication: the queue answered 401/403 to the submission (saved local response
          record, matched to this attempt) and returned no request ID, so no job was created."""
        if (a.state != "failed" or a.provider_request_id is not None or a.cost_confirmed_usd
                or a.cost_at_risk_usd):
            return None
        if str(a.error or "").startswith(self.PRE_SUBMISSION_ERRORS):
            return "not_sent"
        try:
            record = self._read_response(a)
        except (OSError, ValueError):
            return None
        if (record and record.get("request_id") is None and record.get("transport_error") == "FalClientHTTPError"
                and record.get("http_status") in self.AUTHENTICATION_REJECTIONS):
            return "rejected_at_authentication"
        return None

    def authorize_pre_submission_replacement(self, run_id: str | None, operation: str) -> dict:
        """Operator-authorised replacement of one request that the provider never accepted.

        Every journaled attempt of `operation` in `run_id` must be a failure that provably created no
        provider job: a connection/TLS failure before any HTTP request, or a 401/403 authentication rejection
        with no request ID. None may carry a request ID or a confirmed or at-risk charge. Grants exactly one
        more attempt of that same logical request, however many such failures it has; the replacement must
        carry the same arguments, otherwise its logical ID differs and the grant is unused."""
        history = [a for a in self.attempts if a.run_id == run_id and a.operation == operation
                   and a.endpoint_class != "upload"]
        final = {a.attempt_id: a for a in history}       # the journal keeps each attempt's latest state
        logical = {a.logical_id for a in final.values()}
        if not final or len(logical) != 1:
            raise ValueError(f"{operation}: no single journaled logical request to replace")
        evidence = []
        for a in final.values():
            reason = self._never_accepted(a)
            if reason is None:
                raise ValueError(f"{operation}: attempt {a.attempt_id} is not a confirmed pre-submission failure "
                                 f"(state={a.state}, request_id={a.provider_request_id})")
            evidence.append({"attempt_id": a.attempt_id, "state": a.state, "request_id": a.provider_request_id,
                             "classification": reason, "error": a.error, "cost_confirmed_usd": a.cost_confirmed_usd,
                             "cost_at_risk_usd": a.cost_at_risk_usd})
        lid = logical.pop()
        # remaining = max(1, max_attempts) + grant - used: with every used attempt never accepted, a grant equal to
        # the number of those failures leaves exactly one new attempt (the planner's policy is one attempt).
        self.retry_grants[lid] = len(final)
        return {"logical_id": lid, "operation": operation, "failed_attempts": len(final),
                "endpoint": next(iter(final.values())).endpoint, "evidence": evidence}

    # internals ---------------------------------------------------------------------------------
    def _charge(self, estimate: float | None) -> float:
        if not self.paid:
            return 0.0
        return estimate if estimate is not None else self.spending.unknown_cost_usd

    def _missing_evaluation_admission(self, base: dict) -> ProviderAttempt | None:
        if self.paid and self.enforce_evaluator_admission:
            from .final_cut import requires_allowance
            ctx = execution.current()
            if requires_allowance(self, base["operation"]) and (
                    ctx is None or ctx.gateway is not self or ctx.final_cut is None):
                return self._emit(ProviderAttempt(**base, state="skipped_budget", ended_at=now_iso(),
                    error="final-cut evaluation needs an admitted run allowance"))
        return None

    def _final_cut(self, base: dict, n: int | None) -> ProviderAttempt | None:
        """CR-031: inside an admitted final-cut stage every evaluator request is priced from the admitted table
        and counted against its family's allowance; beyond it (or on a route not admitted) it is refused, $0."""
        ctx = execution.current()
        allowance = ctx.final_cut if ctx is not None and ctx.gateway is self else None
        if allowance is None or not self.paid:
            return None
        route = base["endpoint"]
        reason = allowance.consume(base.get("operation"), route)
        if reason:
            extra = {} if n is None else {"attempt": n}
            return self._emit(ProviderAttempt(**base, **extra, state="skipped_budget", ended_at=now_iso(), error=reason))
        # The admitted price is authoritative even if an adapter supplies its own estimate.
        base["cost_estimate_usd"] = allowance.prices[route]
        return None

    def _authorize(self, base: dict, n: int) -> ProviderAttempt | None:
        if not self.paid:
            return None
        refused = self._final_cut(base, n)
        if refused is not None:
            return refused
        sp = self.spending
        if not sp.paid_authorized:
            return self._emit(ProviderAttempt(**base, attempt=n, state="skipped_unauthorized", ended_at=now_iso(),
                                              error="paid provider operations are not authorized "
                                                    "(--authorize-paid / SLON_PAID_AUTHORIZED=1)"))
        est = base["cost_estimate_usd"]
        if est is not None and (isinstance(est, bool) or not isinstance(est, (int, float))
                                or est != est or est in (float("inf"), float("-inf")) or est < 0):
            return self._emit(ProviderAttempt(**{**base, "cost_estimate_usd": None}, attempt=n,
                                              state="skipped_budget", ended_at=now_iso(),
                                              error=f"invalid cost estimate {est!r}: must be finite and >= 0"))
        if est is None and not sp.allow_unpriced:
            return self._emit(ProviderAttempt(**base, attempt=n, state="skipped_budget", ended_at=now_iso(),
                                              error="no verified cost bound for this request; refused (give a "
                                                    "verified cost_estimate_usd; unpriced admission exists only for "
                                                    "diagnostic/test runs)"))
        if sp.max_requests is not None and self.admitted_requests >= sp.max_requests:
            return self._emit(ProviderAttempt(**base, attempt=n, state="skipped_budget", ended_at=now_iso(),
                                              error=f"request limit {sp.max_requests} reached"))
        cost = self._charge(est)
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
        if prev.state in ("submitted", "unknown", "succeeded") and prev.provider_request_id:
            try:
                record = self._read_response(prev)
                if record is not None and "output" in record:
                    return self._restore_response(prev, record)
            except (OSError, ValueError, TypeError):
                return ProviderResult(status="unknown", request_id=prev.provider_request_id, attempts=[prev],
                                      error="Saved provider response unreadable or inconsistent; no resubmission")
        if prev.state not in ("submitted", "unknown", "succeeded"):
            return None                                   # definite outcome: a new attempt is allowed
        rid = prev.provider_request_id

        def wait(cap: float) -> float:
            """Time for the next provider operation, recomputed when it starts (BUG-08); 0 = none left."""
            left = self._allowance(deadline, timeout_s, reserve_s)
            return cap if left is None else min(left, cap)

        if rid and wait(10.0) > 0:                        # reconcile instead of resubmitting
            status = getattr(self.transport, "status", None)
            try:
                st = await asyncio.wait_for(status(prev.endpoint, rid), wait(10.0)) if status else None
                if prev.state == "succeeded":
                    st = "completed"                      # restored from the journal: fetch, never resubmit
                elif prev.state == "unknown" and st in ("queued", "running"):
                    # LV run4: a VLM call abandoned at its 60 s timeout was still running and finished 6 s later.
                    # No task waits on an unknown request any more, so settling waits for its own result, bounded
                    # by the deadline; still unfinished then, it stays unknown. Never resubmitted or cancelled.
                    st = None
                if st in ("completed", None) and wait(30.0) > 0:
                    try:
                        raw = await asyncio.wait_for(self.transport.result(prev.endpoint, rid), wait(30.0))
                    except ProviderJobFailed as e:
                        # The provider definitively refused the finished job's result (e.g. fal HTTP 499 after a
                        # timed-out call's cancel took effect): settled as failed exactly as the live result path
                        # records it. The cost stays at risk; nothing is resubmitted.
                        if not self._save_error_response(prev, e):
                            raise
                        att = self._emit(prev.model_copy(update={
                            "state": "failed", "ended_at": now_iso(),
                            "cost_at_risk_usd": prev.cost_at_risk_usd or self._charge(prev.cost_estimate_usd),
                            "error": redact((prev.error or "") + f"; reconciled: provider refused result ({e})")}),
                            replace=True)
                        self.open_requests.pop(att.attempt_id, None)
                        self._logical[lid] = att
                        return ProviderResult(status="failed", request_id=rid, error=att.error, attempts=[att])
                    res = raw if isinstance(raw, TransportResult) else TransportResult(output=raw)
                    self._save_response(prev, res)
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

    def _restore_response(self, prev, record):
        output = record["output"]
        att = self._emit(prev.model_copy(update={
            "state": "succeeded", "actual_model": record.get("actual_model"),
            "cost_confirmed_usd": record.get("cost_usd"), "cost_at_risk_usd": None,
            "output_refs": _output_refs(output), "ended_at": prev.ended_at or now_iso(), "error": None,
        }), replace=True) if prev.state != "succeeded" else prev
        self.open_requests.pop(att.attempt_id, None)
        if att.endpoint_class != "upload":
            self._logical[att.logical_id], self._results[att.logical_id] = att, (output, att.actual_model)
        return ProviderResult(status="succeeded", output=output, actual_model=att.actual_model,
                              request_id=att.provider_request_id, attempts=[att])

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
        try:
            self._journal(att)
        except OSError as exc:
            if self.paid:
                # BUG-44: a paid record (possibly holding the provider request id) is not durable. Stop admitting
                # paid work, keep the record in memory, and try an emergency copy next to the journal.
                self.journal_failure = f"journal persistence failed for {att.attempt_id} ({att.state}): {exc}"
                try:
                    with open(self._emergency_path(), "a", encoding="utf-8") as f:
                        f.write(att.model_dump_json() + chr(10)); f.flush(); os.fsync(f.fileno())
                except OSError:
                    pass
        ctx = execution.current()
        if ctx and ctx.on_attempt and (att.run_id is None or att.run_id == ctx.run_id):
            try:
                ctx.on_attempt(att)
            except Exception:                         # telemetry must never break the call
                pass
        return att

    async def _cancel(self, endpoint: str, request_id: str | None, allowance: float | None = None) -> CancelOutcome:
        if not request_id or not getattr(self.transport, "supports_cancel", False):
            return CancelOutcome.FAILED
        try:
            limit = self.cancel_timeout_s if allowance is None else min(self.cancel_timeout_s, allowance)
            if limit <= 0:
                return CancelOutcome.FAILED
            return _cancel_outcome(await asyncio.wait_for(self.transport.cancel(endpoint, request_id), limit))
        except BaseException as e:                    # noqa: BLE001 - includes a second cancellation
            if isinstance(e, asyncio.CancelledError):
                raise
            return CancelOutcome.FAILED

    async def _attempt(self, base: dict, n: int, arguments: dict, allowance: float | None,
                       *, deadline: Deadline | None, reserve_s: float
                       ) -> tuple[ProviderAttempt, dict | None]:
        t0 = self._clock()
        rec: dict[str, Any] = dict(base, attempt=n, state="not_started")
        cls = base["endpoint_class"]
        sem = self._sem(cls)
        at_risk = self._charge(base["cost_estimate_usd"]) or base["cost_estimate_usd"]

        def left() -> float | None:
            return None if allowance is None else max(0.0, allowance - (self._clock() - t0))

        def cancel_left() -> float | None:
            # A per-request poll may expire while its enclosing operation still has time for cancellation.
            return deadline.clip(self.cancel_timeout_s, reserve_s) if deadline is not None else None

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
            if self.paid and getattr(self, "journal_failure", None):
                return finish(state="skipped_unauthorized", error="FINANCIAL PERSISTENCE FAILURE; not sent"), None
            if self.paid:
                pending=ProviderAttempt(**{**rec, 'state':'unknown',
                    'cost_at_risk_usd':at_risk,'error':'submission in progress'})
                try:
                    self._journal(pending)
                except OSError as exc:
                    self.journal_failure = f"pending submission journal persistence failed: {exc}"
                    return finish(state="skipped_unauthorized",
                                  error="FINANCIAL PERSISTENCE FAILURE; not sent"), None
                self._logical[pending.logical_id]=pending
                if left() == 0.0:
                    # the durable record used the whole allowance: submit() is never entered, so this request
                    # was provably not sent; a definite outcome, not an unreconcilable unknown (CORE-025)
                    return finish(state="skipped_no_time",
                                  error="no allowance left to submit after the durable pending record; not sent"), None
            try:
                rid = await asyncio.wait_for(self.transport.submit(base["endpoint"], arguments), left())
            except asyncio.TimeoutError:
                # the submission may or may not have reached the provider; nothing to cancel by id
                return finish(state="unknown", cancel_confirmed=False, cost_at_risk_usd=at_risk,
                              error="submit timed out; remote state unknown"), None
            except TransientProviderError as e:
                saved = self._save_error_response(ProviderAttempt(**rec), e)
                return finish(state="failed" if saved else "unknown", retryable=saved, error=redact(e)), None
            except ProviderOutcomeUnknown as e:
                self._save_error_response(ProviderAttempt(**rec), e)
                return finish(state="unknown", cost_at_risk_usd=at_risk,
                              error=redact(f"submit outcome unknown: {e}")), None
            except asyncio.CancelledError:
                finish(state="unknown", cancel_requested=True, cancel_confirmed=False, cost_at_risk_usd=at_risk,
                       error="cancelled during submit")
                raise
            except Exception as e:                    # rejected before running (validation, auth, 4xx)
                saved = self._save_error_response(ProviderAttempt(**rec), e)
                return finish(state="failed" if saved else "unknown", error=redact(f"{type(e).__name__}: {e}")), None

            rec.update(provider_request_id=str(rid), state="submitted")
            self._emit(ProviderAttempt(**rec), replace=True)           # visible while in flight
            self.open_requests[rec["attempt_id"]] = ProviderAttempt(**rec)
            self._open_endpoint[rec["attempt_id"]] = base["endpoint"]
            self._logical[base["logical_id"]] = ProviderAttempt(**rec)
            try:
                raw = await asyncio.wait_for(self.transport.result(base["endpoint"], rid), left())
            except asyncio.TimeoutError:
                return finish(**cancelled(await self._cancel(base["endpoint"], rid, cancel_left()), caller=False)), None
            except asyncio.CancelledError:
                finish(**cancelled(await self._cancel(base["endpoint"], rid, cancel_left()), caller=True))
                raise
            except ProviderJobFailed as e:
                saved = self._save_error_response(ProviderAttempt(**rec), e)
                return finish(state="failed" if saved else "unknown", cost_at_risk_usd=at_risk, error=redact(e)), None
            except Exception as e:                    # noqa: BLE001 - polling failed: the job may still run
                self._save_error_response(ProviderAttempt(**rec), e)
                outcome = await self._cancel(base["endpoint"], rid, cancel_left())
                ok = outcome is CancelOutcome.CONFIRMED
                return finish(state="cancelled" if ok else "unknown", cancel_requested=True, cancel_confirmed=ok,
                              cost_at_risk_usd=None if ok else at_risk,
                              error=redact(f"result polling failed ({type(e).__name__}: {e}); "
                                           f"cancel {outcome.value}")), None
            res = raw if isinstance(raw, TransportResult) else TransportResult(output=raw)
            try:
                self._save_response(ProviderAttempt(**rec), res)
            except (OSError, ValueError, TypeError):
                return finish(state="unknown", cost_at_risk_usd=at_risk,
                              error="Provider response could not be persisted; no resubmission"), None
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
        scope = _FRESH_MEASUREMENT.get()
        if scope is not None and kw.get("logical_id") is None and kw.get("operation"):
            kw["logical_id"] = default_logical_id(self.ctx.run_id, kw["operation"] + ":remeasure:" + scope,
                                                  endpoint, arguments)
        return self._run(lambda: self.ctx.gateway.call(endpoint, arguments, **kw))

    def upload(self, path, **kw) -> ProviderResult:
        return self._run(lambda: self.ctx.gateway.upload(path, **kw))


class GatewayFalClient:
    """fal_client-shaped adapter (upload_file / subscribe) backed by the gateway, so existing evaluator
    code that expects a fal client is routed through authorization, spending and tracing."""

    def __init__(self, gw: SyncGateway, *, operation: str, endpoint_class: str, timeout_s: float = 120.0,
                 cost_estimate_usd: float | None = None, retry: RetryPolicy = RetryPolicy()):
        self.gw, self.operation, self.endpoint_class = gw, operation, endpoint_class
        self.timeout_s, self.cost_estimate_usd, self.retry = timeout_s, cost_estimate_usd, retry

    def upload_file(self, path) -> str:
        res = self.gw.upload(path, operation=f"{self.operation}:upload", timeout_s=self.timeout_s)
        if not res.ok:
            raise GatewayError(res)
        return res.output["url"]

    def subscribe(self, endpoint: str, arguments: dict | None = None, *, timeout_s: float | None = None,
                  **_ignored) -> dict:
        res = self.gw.call(endpoint, arguments or {}, operation=self.operation, endpoint_class=self.endpoint_class,
                           timeout_s=timeout_s or self.timeout_s, cost_estimate_usd=self.cost_estimate_usd,
                           retry=self.retry)
        if not res.ok:
            raise GatewayError(res)
        return res.output or {}


def require_gateway_fal_client(*, operation: str, endpoint_class: str, timeout_s: float = 120.0,
                               cost_estimate_usd: float | None = None, retry: RetryPolicy = RetryPolicy()) -> GatewayFalClient:
    client = gateway_fal_client(operation=operation, endpoint_class=endpoint_class, timeout_s=timeout_s,
                                cost_estimate_usd=cost_estimate_usd, retry=retry)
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
                       cost_estimate_usd: float | None = None, retry: RetryPolicy = RetryPolicy()) -> GatewayFalClient | None:
    gw = SyncGateway.current()
    return None if gw is None else GatewayFalClient(gw, operation=operation, endpoint_class=endpoint_class,
                                                    timeout_s=timeout_s, cost_estimate_usd=cost_estimate_usd, retry=retry)


# ── fal transport (no call is made at import time) ─────────────────────────────────────────────
def system_tls_context():
    """Verified TLS against the operating system's trust store.

    Python's default context loads the platform roots (on Windows the system ROOT and CA stores), where
    httpx would otherwise use only certifi's bundle. Certificate and hostname verification stay mandatory."""
    import ssl
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
        raise RuntimeError("TLS verification must stay enabled")
    return ctx


def fal_queue_client(tls=None):
    """fal_client's async queue API with system-store TLS and a single-attempt submission.

    The SDK retries a failed POST up to ten times and replays a failed connection to a backup domain; the
    gateway owns retries and journals each attempt, so submission is one HTTP request. Status, result and
    cancel are idempotent reads by request ID and keep the SDK's polling resilience."""
    import types
    import httpx
    from fal_client import client as fc
    tls = tls or system_tls_context()

    class Backup(fc.AsyncBackupDomainTransport):
        def __init__(self):
            self._client = httpx.AsyncClient(verify=tls, follow_redirects=False)

    class Tokens(fc.AsyncCDNTokenManager):
        async def _refresh_token(self):
            async with httpx.AsyncClient(verify=tls) as client:
                response = await client.post(self._url, headers=self._headers, json={})
                response.raise_for_status()
                data = response.json()
            from datetime import datetime
            return fc.CDNToken(token=data["token"], token_type=data["token_type"],
                               base_upload_url=data["base_url"], expires_at=datetime.fromisoformat(data["expires_at"]))

    class Client(fc.AsyncClient):
        @fc.async_cached_property(asyncio.Lock)
        async def _client(self):
            auth = await self._auth
            return httpx.AsyncClient(transport=Backup(), timeout=self.default_timeout,
                                     headers={"Authorization": auth.header_value, "User-Agent": fc.USER_AGENT})

        @fc.async_cached_property(asyncio.Lock)
        async def _submit_client(self):
            auth = await self._auth
            # No backup-domain replay and no transport retries: exactly one submission attempt.
            return httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(verify=tls, retries=0),
                                     timeout=self.default_timeout, follow_redirects=False,
                                     headers={"Authorization": auth.header_value, "User-Agent": fc.USER_AGENT})

        @fc.async_cached_property(asyncio.Lock)
        async def _token_manager(self):
            return Tokens(await self._auth)

        @contextlib.asynccontextmanager
        async def _cdn_client(self):
            async with httpx.AsyncClient(verify=tls, headers={"User-Agent": fc.USER_AGENT},
                                         timeout=self.default_timeout) as client:
                yield client

        async def submit(self, application, arguments, **unsupported):
            if unsupported:
                raise TypeError(f"unsupported submission options: {sorted(unsupported)}")
            headers: dict[str, str] = {}
            fc.add_fal_app_context_headers(headers)
            response = await fc._async_request(await self._submit_client, "POST", fc.QUEUE_URL_FORMAT + application,
                                               json=arguments, timeout=self.default_timeout, headers=headers)
            fc.handle_response_headers(response.headers)
            data = response.json()
            return fc.AsyncRequestHandle(request_id=data["request_id"], response_url=data["response_url"],
                                         status_url=data["status_url"], cancel_url=data["cancel_url"],
                                         client=await self._client)

    c = Client()
    return types.SimpleNamespace(submit_async=c.submit, result_async=c.result, status_async=c.status,
                                 cancel_async=c.cancel, upload_file_async=c.upload_file, sdk_client=c)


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
            self._client = fal_queue_client()         # lazy: importing core never needs fal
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
        # BUG-46: an unclassified local failure after submit_async started does not prove the provider rejected the
        # request (it may have been accepted before the response failed to decode): the outcome is unknown.
        return ProviderOutcomeUnknown(f"{name}: {e}")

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
