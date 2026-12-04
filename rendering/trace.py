"""Trace fragment + caller-supplied deadline for one render.

The fragment uses the step shape of traces.example.json
(id, name, model, inputs, prompt, tool_calls, outputs, duration_ms) and tool calls shaped like
core's ToolCall (tool, arguments, result, duration_ms, cost_usd), so the caller can merge it
without importing the renderer. No secrets: argv only, media paths reduced to file names,
no environment, no stderr except a short tail on failure.
"""

from __future__ import annotations

import contextvars
import math
import os
import time
from contextlib import contextmanager
from pathlib import Path

from .errors import RenderTimeout

_current: contextvars.ContextVar["Trace | None"] = contextvars.ContextVar("rendering_trace", default=None)


def redact_argv(args: list[str]) -> list[str]:
    out = []
    for i, a in enumerate(args):
        if a.startswith("file:"):
            out.append("file:" + Path(a[5:]).name)
        elif i == 0:
            out.append(Path(a).stem)
        elif os.path.isabs(a):
            out.append(Path(a).name)
        else:
            out.append(a)
    return out


def _scrub(line: str) -> str:
    home = os.path.expanduser("~")
    return line.replace(home, "~") if home and home != "~" else line


class Trace:
    def __init__(self, timeout_s: float | None = None):
        if timeout_s is not None and (isinstance(timeout_s,bool) or not isinstance(timeout_s,(int,float)) or not math.isfinite(timeout_s) or timeout_s < 0):
            raise ValueError('render timeout must be finite and nonnegative, or None')
        self.started = time.monotonic()
        self.deadline = self.started + timeout_s if timeout_s is not None else None
        self.steps: list[dict] = []
        self._step: dict | None = None

    def remaining(self) -> float | None:
        return None if self.deadline is None else self.deadline - time.monotonic()

    def effective_timeout(self, wanted: float | None) -> float | None:
        if wanted is not None and (not math.isfinite(wanted) or wanted < 0):
            raise ValueError('operation timeout must be finite and nonnegative, or None')
        if wanted == 0:
            raise RenderTimeout('operation allowance is exhausted')
        rem = self.remaining()
        if rem is None:
            return wanted
        if rem <= 0:
            raise RenderTimeout("render deadline exceeded before the next ffmpeg/ffprobe call")
        return rem if wanted is None else min(wanted, rem)

    @contextmanager
    def step(self, name: str, **inputs):
        step = {"id": f"rendering-{len(self.steps) + 1}", "name": f"rendering.{name}", "model": None,
                "inputs": inputs, "prompt": None, "tool_calls": [], "outputs": {}, "duration_ms": None}
        self.steps.append(step)
        prev, self._step = self._step, step
        t0 = time.monotonic()
        try:
            yield step
            step["status"] = "ok"
        except Exception as exc:
            step["status"] = "error"
            step["error"] = {"code": getattr(exc, "code", type(exc).__name__), "message": _scrub(str(exc))[:500]}
            raise
        finally:
            step["duration_ms"] = int((time.monotonic() - t0) * 1000)
            self._step = prev

    def tool_call(self, args: list[str], returncode: int | None, duration_ms: int, stderr: str = ""):
        call = {"tool": Path(args[0]).stem.lower() if args else "?",
                "arguments": {"argv": redact_argv(args)},
                "result": {"returncode": returncode},
                "duration_ms": duration_ms, "cost_usd": 0.0}
        if returncode != 0:
            call["result"]["stderr_tail"] = [_scrub(ln) for ln in (stderr or "").splitlines()[-8:]]
        target = self._step if self._step is not None else self._orphan_step()
        target["tool_calls"].append(call)

    def _orphan_step(self) -> dict:
        if not self.steps or self.steps[-1]["name"] != "rendering.misc":
            self.steps.append({"id": f"rendering-{len(self.steps) + 1}", "name": "rendering.misc", "model": None,
                               "inputs": {}, "prompt": None, "tool_calls": [], "outputs": {}, "duration_ms": 0})
        return self.steps[-1]

    def fragment(self) -> dict:
        return {"stage": "rendering", "duration_ms": int((time.monotonic() - self.started) * 1000),
                "steps": self.steps}


def current() -> Trace | None:
    return _current.get()


@contextmanager
def activate(trace: Trace, *, failure_path: Path | None = None):
    token = _current.set(trace)
    try:
        yield trace
    except Exception:
        if failure_path is not None:
            from .render import write_json
            try:
                write_json(failure_path, trace.fragment())
            except OSError:
                pass  # Reporting must preserve the original failure.
        raise
    finally:
        _current.reset(token)


@contextmanager
def step(name: str, **inputs):
    tr = current()
    if tr is None:
        yield {}
        return
    with tr.step(name, **inputs) as s:
        yield s
