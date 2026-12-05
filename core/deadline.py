"""One authoritative run deadline (monotonic clock) and the stage budgets derived from it.

Every controlled operation asks the deadline for its allowance *immediately before* it starts:

    allowance = deadline.clip(cap_s=budgets.render_cap, reserve_s=budgets.measure_reserve + budgets.package_reserve)
    if allowance < budgets.render_min:   # not admissible: do not start, record why
        ...

Nothing is ever granted past the absolute deadline, timeouts are never reused from an earlier
computation, and there is no minimum floor that could push work past the end (EXE-001..004, EXE-011).

The wall clock is used only at the edge: ``SLON_DEADLINE_EPOCH`` (unix seconds) lets a supervisor
impose one absolute end on every brief it runs; internally everything is monotonic.
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

Clock = Callable[[], float]


class DeadlineExceeded(Exception):
    """Raised when an operation is not admissible because too little time remains."""

    def __init__(self, operation: str, needed_s: float, remaining_s: float):
        super().__init__(f"{operation}: needs {needed_s:.1f}s, {remaining_s:.1f}s remaining")
        self.operation, self.needed_s, self.remaining_s = operation, needed_s, remaining_s


def _seconds(name: str, v, *, allow_inf: bool = False) -> float:
    """Finite, non-negative seconds (CORE-010): NaN, negative, bool and non-numbers are refused."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name} must be a number of seconds, got {type(v).__name__}")
    v = float(v)
    if math.isnan(v) or v < 0 or (math.isinf(v) and not allow_inf):
        raise ValueError(f"{name} must be finite and >= 0, got {v}")
    return v


class Deadline:
    """Absolute end time on a monotonic clock. Immutable; children are never later than their parent."""

    __slots__ = ("_end", "_clock", "budget_s", "name")

    def __init__(self, end_monotonic: float, *, clock: Clock = time.monotonic, budget_s: float | None = None,
                 name: str = "run"):
        self._end = float(end_monotonic)
        self._clock = clock
        self.budget_s = budget_s
        self.name = name

    # construction ------------------------------------------------------------------------------
    @classmethod
    def after(cls, budget_s: float, *, clock: Clock = time.monotonic, name: str = "run") -> "Deadline":
        budget_s = _seconds("budget_s", budget_s)
        return cls(clock() + budget_s, clock=clock, budget_s=budget_s, name=name)

    @classmethod
    def from_env(cls, budget_s: float, *, clock: Clock = time.monotonic, wall: Clock = time.time,
                 env: dict | None = None) -> "Deadline":
        """min(now + budget_s, SLON_DEADLINE_EPOCH) — the earlier end always wins."""
        env = os.environ if env is None else env
        budget_s = _seconds("budget_s", budget_s)
        end = clock() + budget_s
        epoch = env.get("SLON_DEADLINE_EPOCH", "").strip()
        if epoch:
            try:
                e = float(epoch)
            except ValueError:
                raise ValueError(f"SLON_DEADLINE_EPOCH={epoch!r} is not a number") from None
            if not math.isfinite(e):
                raise ValueError(f"SLON_DEADLINE_EPOCH must be finite, got {epoch!r}")
            end = min(end, clock() + (e - wall()))
        return cls(end, clock=clock, budget_s=float(budget_s))

    def child(self, cap_s: float, *, reserve_s: float = 0.0, name: str = "child") -> "Deadline":
        """A sub-deadline for one stage: at most cap_s from now and never past parent minus reserve."""
        _seconds("cap_s", cap_s, allow_inf=True)
        _seconds("reserve_s", reserve_s)
        now = self._clock()
        return Deadline(min(now + cap_s, self._end - reserve_s), clock=self._clock, budget_s=cap_s, name=name)

    # queries -----------------------------------------------------------------------------------
    @property
    def end_monotonic(self) -> float:
        return self._end

    def now(self) -> float:
        return self._clock()

    def remaining(self) -> float:
        return self._end - self._clock()

    def expired(self) -> bool:
        return self.remaining() <= 0

    def clip(self, cap_s: float | None = None, reserve_s: float = 0.0) -> float:
        """Allowance for an operation starting now: max(0, min(cap_s, remaining - reserve_s))."""
        if reserve_s != reserve_s or (cap_s is not None and cap_s != cap_s):
            return 0.0                                          # NaN never grants time
        left = self.remaining() - max(0.0, reserve_s)
        if cap_s is not None and not math.isinf(cap_s):
            left = min(left, cap_s)
        return max(0.0, left)

    def admit(self, operation: str, *, min_s: float, cap_s: float | None = None, reserve_s: float = 0.0) -> float:
        """Allowance if at least min_s fits after the reserve, else DeadlineExceeded (do not start)."""
        allowance = self.clip(cap_s, reserve_s)
        if allowance <= 0 or allowance < min_s:
            raise DeadlineExceeded(operation, min_s + reserve_s, self.remaining())
        return allowance

    def snapshot(self) -> dict:
        return {"name": self.name, "budget_s": self.budget_s, "remaining_s": round(self.remaining(), 3)}

    def __repr__(self) -> str:
        return f"Deadline({self.name}, remaining={self.remaining():.1f}s)"


@dataclass(frozen=True)
class StageBudgets:
    """Caps (max seconds per operation), minimums (do not start below) and reserves (held back for
    what must still happen after). Defaults suit a 15-20 min hidden-brief run; all are traced."""

    plan_cap: float = 240.0             # LLM planning (historical: 523 s + 685 s calls)
    plan_fallback_cap: float = 15.0     # deterministic template plan
    render_cap: float | None = None     # None = whatever the deadline allows after reserves
    render_min: float = 60.0            # do not start a render with less than this
    measure_cap: float = 150.0          # one shared allowance for all evaluators of a candidate
    measure_min: float = 10.0
    measure_reserve: float = 60.0       # held back from production so the candidate can be measured
    package_reserve: float = 30.0       # held back for export + trace
    repair_caps: dict[str, float] = field(default_factory=lambda: {
        "vision.apply": 120.0, "semantic.repair": 240.0, "creative.render": float("inf")})
    repair_min: dict[str, float] = field(default_factory=lambda: {
        "vision.apply": 20.0, "semantic.repair": 30.0, "creative.render": 60.0})
    round_margin: float = 1.2           # a revision starts only if remaining > slowest_round * margin + reserves

    REFERENCE_BUDGET_S = 900.0

    def scaled(self, budget_s: float) -> "StageBudgets":
        """Shrink reserves and minimums proportionally for budgets below 15 min (caps are limits, not
        reservations, and stay as they are). A 120 s test run must not reserve 150 s it does not have."""
        f = min(1.0, max(0.0, budget_s) / self.REFERENCE_BUDGET_S)
        if f >= 1.0:
            return self
        return StageBudgets(
            plan_cap=self.plan_cap, plan_fallback_cap=self.plan_fallback_cap, render_cap=self.render_cap,
            render_min=self.render_min * f, measure_cap=self.measure_cap, measure_min=self.measure_min * f,
            # Publishing the cut and trace has fixed filesystem overhead even
            # when the content deadline is short. Keep up to 10% for that work.
            measure_reserve=self.measure_reserve * f, package_reserve=min(self.package_reserve, budget_s * .1),
            repair_caps=dict(self.repair_caps), repair_min={k: v * f for k, v in self.repair_min.items()},
            round_margin=self.round_margin)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["repair_caps"] = {k: (None if math.isinf(v) else v) for k, v in self.repair_caps.items()}
        return d
