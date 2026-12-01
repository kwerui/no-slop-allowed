"""Run context: which run, deadline and provider gateway the current task belongs to.

Context variables propagate into asyncio tasks and into Core's sync-call threads (core.modules.call
copies the context), so modules reach the run's deadline and gateway without new parameters:

    from core.execution import current_deadline, current_gateway
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from .deadline import Deadline
    from .providers import ProviderGateway
    from .schemas import ProviderAttempt


@dataclass
class RunContext:
    run_id: str
    deadline: "Deadline"
    gateway: "ProviderGateway | None" = None
    on_attempt: Callable[["ProviderAttempt"], Any] | None = None   # trace recorder for this run
    unterminated: list[dict] = field(default_factory=list)          # abandoned sync work (cannot be killed)
    loop: Any = None                   # the run's event loop: lets worker threads use the gateway (SyncGateway)


_CTX: contextvars.ContextVar[RunContext | None] = contextvars.ContextVar("slon_run", default=None)


def current() -> RunContext | None:
    return _CTX.get()


def current_deadline() -> "Deadline | None":
    c = _CTX.get()
    return c.deadline if c else None


def current_gateway() -> "ProviderGateway | None":
    c = _CTX.get()
    return c.gateway if c else None


@contextmanager
def bind(ctx: RunContext):
    token = _CTX.set(ctx)
    try:
        yield ctx
    finally:
        _CTX.reset(token)
