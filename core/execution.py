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
    final_cut: Any = None              # admitted final-cut evaluation allowance while that stage runs (core.final_cut)
    retained_resume_assets: dict = field(default_factory=dict)


_CTX: contextvars.ContextVar[RunContext | None] = contextvars.ContextVar("slon_run", default=None)
# The deadline of the stage currently executing (CORE-014). Nested consumers that ask for "the deadline"
# get the stage's child scope, never the whole run's, so they cannot spend the export/measure reserve.
_STAGE: contextvars.ContextVar["Deadline | None"] = contextvars.ContextVar("slon_stage_deadline", default=None)


def current() -> RunContext | None:
    return _CTX.get()


def current_deadline() -> "Deadline | None":
    st = _STAGE.get()
    if st is not None:
        return st
    c = _CTX.get()
    return c.deadline if c else None


@contextmanager
def stage(deadline: "Deadline | None"):
    """Bind a stage's child deadline for everything called inside (tasks and sync threads inherit it)."""
    if deadline is None:
        yield None
        return
    outer = current_deadline()
    if outer is not None and deadline.end_monotonic > outer.end_monotonic:
        deadline = outer                                    # a stage can never outlive its parent
    token = _STAGE.set(deadline)
    try:
        yield deadline
    finally:
        _STAGE.reset(token)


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
