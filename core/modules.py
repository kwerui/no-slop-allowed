"""Module contracts and loading.

Each owner ships a top-level package with these functions (sync or async, both work). Core always
calls them with keyword arguments, so accept **kw for anything you don't use: new arguments can then
be added without breaking you.

    creative.render(*, plan, brief, feedback=None, parent=None, workdir, **kw) -> Candidate
    vision.measure(*, candidate, plan, workdir, parent=None, **kw)            -> VisualReport
    vision.apply(*, candidate, report, action, plan, workdir, **kw)          -> Candidate   (optional)
    semantic.measure(*, candidate, plan, brief, workdir, parent=None, **kw)  -> SemanticReport
    semantic.repair(*, candidate, report, action, plan, brief, workdir, parent=None, **kw) -> Candidate (optional)

If a package isn't importable yet, core uses the stub below and says so in traces.json, so the whole
loop runs end to end from the first minute.
"""
from __future__ import annotations

import asyncio
import contextvars
import importlib
import inspect
import logging
import os
import random
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import execution
from .procs import ProcessFailed, run_bounded
from .schemas import (Brief, Candidate, NextAction, Plan, Preservation, SemanticReport, ToolCall, VisualCheck,
                      VisualReport)

log = logging.getLogger("core.modules")


UNTERMINATED: list[dict] = []        # process-wide record of abandoned sync calls (cannot be killed)
_ABANDONED: list[threading.Thread] = []
MAX_ABANDONED = int(os.environ.get("SLON_MAX_ABANDONED_THREADS", "8"))
# Active + abandoned sync worker threads alive at once, process-wide (CORE-015). Cancellation cannot stop
# a Python thread, so the bound must count threads that are still running, not only abandoned ones.
MAX_LIVE = int(os.environ.get("SLON_MAX_SYNC_THREADS", "32"))
_LIVE: set[threading.Thread] = set()
_LIVE_LOCK = threading.Lock()


class TooManyAbandonedCalls(RuntimeError):
    """Refuse new sync work while too many abandoned threads are still running (bounded resources)."""


def abandoned_alive() -> int:
    _ABANDONED[:] = [t for t in _ABANDONED if t.is_alive()]
    return len(_ABANDONED)


def live_threads() -> int:
    with _LIVE_LOCK:
        for t in [t for t in _LIVE if not t.is_alive()]:
            _LIVE.discard(t)
        return len(_LIVE)


class ModuleUnavailable(RuntimeError):
    """A production module is missing and stubs were not explicitly allowed (CORE-017)."""


async def call(fn: Callable, **kw) -> Any:
    """Await an async module function, or run a sync one on its OWN daemon thread.

    A dedicated thread (instead of the shared default executor) means a timed-out call can never occupy
    a slot that later work needs (EXE-009). Python cannot stop a running thread: if the awaiting task is
    cancelled while the thread is alive, the call is recorded as unterminated (here and in the run
    context), never reported as stopped. The run context is copied into the thread."""
    stage_deadline = kw.get("deadline") if hasattr(kw.get("deadline"), "end_monotonic") else None
    if inspect.iscoroutinefunction(fn):
        with execution.stage(stage_deadline):
            return await fn(**kw)
    if abandoned_alive() >= MAX_ABANDONED:
        raise TooManyAbandonedCalls(f"{len(_ABANDONED)} abandoned sync calls still running (limit {MAX_ABANDONED}); "
                                    "not starting another")
    if live_threads() >= MAX_LIVE:
        raise TooManyAbandonedCalls(f"{MAX_LIVE} sync worker threads already alive (active + abandoned); "
                                    "not starting another")
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    with execution.stage(stage_deadline):
        ctx = contextvars.copy_context()          # the thread inherits the stage deadline (CORE-014)
    name = getattr(fn, "__qualname__", None) or getattr(getattr(fn, "func", None), "__qualname__", None) or repr(fn)

    def deliver(ok: bool, value: Any):
        if not fut.done():
            fut.set_result(value) if ok else fut.set_exception(value)

    def runner():
        try:
            value, ok = ctx.run(fn, **kw), True
        except Exception as e:
            value, ok = e, False
        except BaseException as e:                  # SystemExit etc. cannot travel through a Future
            value, ok = RuntimeError(f"{type(e).__name__} in {name}"), False
        try:
            loop.call_soon_threadsafe(deliver, ok, value)
        except RuntimeError:                        # loop already closed: nobody is waiting any more
            pass

    th = threading.Thread(target=runner, name=f"slon-call:{name}", daemon=True)
    started = time.monotonic()
    with _LIVE_LOCK:
        _LIVE.add(th)
    th.start()
    try:
        return await fut
    except asyncio.CancelledError:
        if th.is_alive():
            rec = {"operation": name, "thread": th.name, "abandoned_after_s": round(time.monotonic() - started, 3),
                   "note": "sync call still running; Python cannot terminate it"}
            UNTERMINATED.append(rec)
            _ABANDONED.append(th)
            run = execution.current()
            if run is not None:
                run.unterminated.append(rec)
        raise


@dataclass
class Modules:
    render: Callable
    measure_visual: Callable | None
    apply_visual: Callable | None
    measure_semantic: Callable | None
    sources: dict[str, str]           # which implementation each slot uses (for traces.json)
    repair_semantic: Callable | None = None   # optional slot: callers that predate it keep working
    evaluate: Callable | None = None          # 2.1 mandatory evaluation; None = core.evaluation defaults
    analyzers: Any = None                     # core.evaluation.Analyzers; None = core.analyzers.default()


def _load(pkg: str, fn: str) -> Callable | None:
    try:
        m = importlib.import_module(pkg)
    except ModuleNotFoundError as e:
        if e.name != pkg:
            raise                     # the package exists but its own import is broken: say so loudly
        return None
    return getattr(m, fn, None)


def load(stub: set[str] | None = None, *, allow_fallback: bool = True) -> Modules:
    """stub = names forced to the stub ('creative', 'vision', 'semantic'), e.g. for tests.

    allow_fallback=False (production CLI/Backend): a required module that cannot be imported raises
    ModuleUnavailable instead of silently becoming a stub; only names in `stub` use stubs (CORE-017)."""
    stub = stub or set()
    src: dict[str, str] = {}
    missing: list[str] = []

    def pick(pkg, fn, fallback):
        real = None if pkg in stub else _load(pkg, fn)
        if real is None and fallback is not None and pkg not in stub and not allow_fallback:
            missing.append(f"{pkg}.{fn}")
        src[f"{pkg}.{fn}"] = f"{pkg}.{fn}" if real else (f"stub.{fn}" if fallback else "missing")
        return real or fallback

    mods = Modules(render=pick("creative", "render", stub_render),
                   measure_visual=pick("vision", "measure", stub_measure_visual),
                   apply_visual=pick("vision", "apply", None),
                   repair_semantic=pick("semantic", "repair", None),
                   measure_semantic=pick("semantic", "measure", stub_measure_semantic),
                   sources=src)
    if missing:
        raise ModuleUnavailable("production modules unavailable (no silent stub): " + ", ".join(missing))
    return mods


# ── stubs: honest placeholders, clearly marked in their output ──────────────────────────────────
def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%")[:80]


def stub_render(*, plan: Plan, brief: Brief, feedback: NextAction | None = None, parent: Candidate | None = None,
                workdir: Path, **kw) -> Candidate:
    """Title-card cut of the plan with ffmpeg (one card per shot). No fal calls, no cost."""
    rnd = 0 if parent is None else parent.round + 1
    out = Path(workdir) / f"stub-r{rnd}.mp4"
    w, h = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960)}[plan.aspect_ratio]
    parts = []
    for i, s in enumerate(plan.shots):
        p = Path(workdir) / f"stub-r{rnd}-{i}.mp4"
        txt = _esc(s.on_screen_text or s.description)
        src = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
               "-i", f"color=c=0x{(37 * (i + 1) + 40 * rnd) % 200 + 30:02x}2030:s={w}x{h}:d={s.duration_s}"]
        tail = ["-r", "24", "-pix_fmt", "yuv420p", str(p)]
        try:
            run_bounded(src + ["-vf", f"drawtext=text='{txt}':fontcolor=white:fontsize={h // 18}"
                                      f":x=(w-text_w)/2:y=(h-text_h)/2"] + tail, timeout_s=60,
                        deadline=execution.current_deadline(), operation="stub.card", check=True)
        except ProcessFailed as e:
            if e.result.timed_out:
                raise
            # some ffmpeg builds (e.g. Windows without fontconfig) crash in drawtext: plain colour card
            run_bounded(src + tail, timeout_s=60, deadline=execution.current_deadline(), operation="stub.card",
                        check=True)
        parts.append(p)
    lst = Path(workdir) / f"stub-r{rnd}.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    run_bounded(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name,
                 "-c", "copy", out.name], timeout_s=60, deadline=execution.current_deadline(),
                operation="stub.concat", cwd=str(workdir), check=True)
    return Candidate(brief_id=plan.brief_id, plan_id=plan.plan_id, parent_id=parent.candidate_id if parent else None,
                     round=rnd, asset_uri=str(out), duration_s=sum(s.duration_s for s in plan.shots),
                     model="stub/ffmpeg-title-cards", prompt=feedback.instructions if feedback else plan.concept,
                     producer="stub.creative",
                     tool_calls=[ToolCall(tool="ffmpeg", arguments={"shots": len(plan.shots)}, result={"path": str(out)})])


def _rng(candidate: Candidate, salt: str) -> random.Random:
    return random.Random(f"{candidate.candidate_id}/{salt}")


def stub_measure_visual(*, candidate: Candidate, plan: Plan, workdir: Path, **kw) -> VisualReport:
    """Probes the file with ffprobe (real) and invents the rest (marked). Improves a bit per round."""
    r = _rng(candidate, "v")
    ok = Path(candidate.asset_uri).exists() if not candidate.asset_uri.startswith("http") else True
    probe = {}
    if ok and shutil.which("ffprobe") and not candidate.asset_uri.startswith("http"):
        out = run_bounded(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                           candidate.asset_uri], timeout_s=30, deadline=execution.current_deadline(),
                          operation="stub.ffprobe")
        probe["duration_s"] = float(out.stdout.decode().strip() or 0) if out.ok else None
    base = 0.55 + 0.1 * candidate.round
    checks = [VisualCheck(name=n, score=min(1.0, round(base + r.uniform(-0.1, 0.15), 3)), severity="info",
                          evidence="STUB score, not measured") for n in ("composition", "exposure", "stability")]
    checks.append(VisualCheck(name="geometry", score=1.0 if ok else 0.0, severity="info" if ok else "fail",
                              evidence=f"file readable={ok} {probe}"))
    return VisualReport(candidate_id=candidate.candidate_id, checks=checks, producer="stub.vision")


def stub_measure_semantic(*, candidate: Candidate, plan: Plan, brief: Brief, workdir: Path, **kw) -> SemanticReport:
    r = _rng(candidate, "s")
    base = 0.55 + 0.1 * candidate.round
    pres = [Preservation(element=e, score=min(1.0, round(base + r.uniform(0, 0.25), 3)), status="kept",
                         evidence="STUB") for e in plan.must_keep]
    return SemanticReport(candidate_id=candidate.candidate_id, reference_id=brief.brief_id,
                          brief_coverage=min(1.0, round(base + r.uniform(0, 0.2), 3)), preservation=pres,
                          engagement=min(1.0, round(base + r.uniform(-0.05, 0.2), 3)),
                          notes="STUB semantic report", producer="stub.semantic")
