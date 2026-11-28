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
import importlib
import inspect
import logging
import random
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .schemas import (Brief, Candidate, NextAction, Plan, Preservation, SemanticReport, ToolCall, VisualCheck,
                      VisualReport)

log = logging.getLogger("core.modules")


async def call(fn: Callable, **kw) -> Any:
    if inspect.iscoroutinefunction(fn):
        return await fn(**kw)
    return await asyncio.to_thread(fn, **kw)


@dataclass
class Modules:
    render: Callable
    measure_visual: Callable | None
    apply_visual: Callable | None
    measure_semantic: Callable | None
    sources: dict[str, str]           # which implementation each slot uses (for traces.json)
    repair_semantic: Callable | None = None   # optional slot: callers that predate it keep working


def _load(pkg: str, fn: str) -> Callable | None:
    try:
        m = importlib.import_module(pkg)
    except ModuleNotFoundError as e:
        if e.name != pkg:
            raise                     # the package exists but its own import is broken: say so loudly
        return None
    return getattr(m, fn, None)


def load(stub: set[str] | None = None) -> Modules:
    """stub = names forced to the stub ('creative', 'vision', 'semantic'), e.g. for tests."""
    stub = stub or set()
    src: dict[str, str] = {}

    def pick(pkg, fn, fallback):
        real = None if pkg in stub else _load(pkg, fn)
        src[f"{pkg}.{fn}"] = f"{pkg}.{fn}" if real else (f"stub.{fn}" if fallback else "missing")
        return real or fallback

    return Modules(render=pick("creative", "render", stub_render),
                   measure_visual=pick("vision", "measure", stub_measure_visual),
                   apply_visual=pick("vision", "apply", None),
                   repair_semantic=pick("semantic", "repair", None),
                   measure_semantic=pick("semantic", "measure", stub_measure_semantic),
                   sources=src)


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
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", f"color=c=0x{(37 * (i + 1) + 40 * rnd) % 200 + 30:02x}2030:s={w}x{h}:d={s.duration_s}",
                        "-vf", f"drawtext=text='{txt}':fontcolor=white:fontsize={h // 18}:x=(w-text_w)/2:y=(h-text_h)/2",
                        "-r", "24", "-pix_fmt", "yuv420p", str(p)], check=True)
        parts.append(p)
    lst = Path(workdir) / f"stub-r{rnd}.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name,
                    "-c", "copy", out.name], check=True, cwd=workdir)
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
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              candidate.asset_uri], capture_output=True, text=True)
        probe["duration_s"] = float(out.stdout.strip() or 0)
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
