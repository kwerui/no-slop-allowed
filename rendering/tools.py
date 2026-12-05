"""Locating and running FFmpeg/ffprobe safely.

Safety rules:
* subprocess is always called with an argv list and shell=False;
* media paths are passed as separate argv items prefixed with ``file:`` so FFmpeg
  never interprets them as options (leading '-') or other protocols;
* brief text / storyboard text never reaches the command line: filtergraphs are built
  only from numbers and labels the renderer generates itself.
"""

from __future__ import annotations

import os
import math
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from .errors import RenderTimeout, ToolNotFound


def _winget_candidates(name: str):
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return
    base = Path(local) / "Microsoft" / "WinGet"
    yield base / "Links" / f"{name}.exe"
    packages = base / "Packages"
    if packages.is_dir():
        for pkg in sorted(packages.glob("Gyan.FFmpeg*")):
            yield from sorted(pkg.glob(f"*/bin/{name}.exe"))


def find_tool(name: str) -> str | None:
    """Find ffmpeg/ffprobe: $FFMPEG/$FFPROBE, then PATH, then WinGet install dirs."""
    env = os.environ.get(name.upper())
    if env and Path(env).is_file():
        return env
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        for cand in _winget_candidates(name):
            if cand.is_file():
                return str(cand)
    return None


def require_tool(name: str) -> str:
    path = find_tool(name)
    if not path:
        raise ToolNotFound(
            f"{name} not found: install FFmpeg or set ${name.upper()} to the binary path"
        )
    return path


def preflight_renderer() -> None:
    """Check both executables before accepting an expensive production workload."""
    from .errors import RenderFailed
    for name in ("ffmpeg", "ffprobe"):
        res = run([require_tool(name), "-hide_banner", "-version"], timeout=10, record=False)
        if res.returncode != 0 or not res.stdout.strip():
            raise RenderFailed(f"{name} is not executable or did not return version information")


def have_ffmpeg() -> bool:
    return bool(find_tool("ffmpeg") and find_tool("ffprobe"))


def run(args: list[str], *, timeout: float | None = None, cwd: str | Path | None = None,
        record: bool = True) -> subprocess.CompletedProcess:
    """Run argv (never a shell). Honours the active render deadline and records a trace entry."""
    from . import trace as _trace  # local import: trace imports errors only
    from core import procs
    from core.deadline import DeadlineExceeded
    from core.execution import current_deadline

    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise TypeError("run() takes an argv list of strings")
    if timeout is not None and (isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or timeout<0):
        raise ValueError('tool timeout must be finite and nonnegative')
    tr = _trace.current()
    if tr is not None:
        timeout = tr.effective_timeout(timeout)
    t0 = time.monotonic()
    try:
        bounded = procs.run_bounded(args,timeout_s=timeout if timeout is not None else 900,
            deadline=current_deadline(),operation='rendering.'+Path(args[0]).stem,
            cwd=str(cwd) if cwd else None)
        if bounded.timed_out or not bounded.reaped:
            note='; unreaped process tree reported' if not bounded.reaped else ''
            raise RenderTimeout(f'{Path(args[0]).stem} exceeded its allowance{note}')
        res=subprocess.CompletedProcess(args,bounded.returncode,
            bounded.stdout.decode('utf-8','replace'),bounded.stderr.decode('utf-8','replace'))
    except (DeadlineExceeded,RenderTimeout) as exc:
        if tr is not None and record:
            tr.tool_call(args, None, int((time.monotonic() - t0) * 1000), "timeout")
        if isinstance(exc,RenderTimeout):raise
        raise RenderTimeout(f'{Path(args[0]).stem} has no admissible render allowance') from exc
    if tr is not None and record:
        tr.tool_call(args, res.returncode, int((time.monotonic() - t0) * 1000), res.stderr)
    return res


def media_arg(path: Path | str) -> str:
    """Absolute path forced through FFmpeg's file protocol."""
    return "file:" + str(Path(path).resolve())


def ffmpeg_version() -> str | None:
    exe = find_tool("ffmpeg")
    if not exe:
        return None
    res = run([exe, "-hide_banner", "-version"], timeout=30, record=False)
    first = (res.stdout or "").splitlines()
    return first[0].strip() if first else None


@lru_cache(maxsize=None)
def _filters(exe: str) -> frozenset[str]:
    res = run([exe, "-hide_banner", "-filters"], timeout=30, record=False)
    names = set()
    for line in (res.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 3 and len(parts[0]) <= 4 and "->" in parts[2]:
            names.add(parts[1])
    return frozenset(names)


def has_ffmpeg_filters(*names: str) -> bool:
    return all(has_filter(n) for n in names)


def has_filter(name: str) -> bool:
    """Whether this FFmpeg build has a filter (e.g. drawtext needs libfreetype)."""
    exe = find_tool("ffmpeg")
    return bool(exe) and name in _filters(exe)
