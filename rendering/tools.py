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
import shutil
import subprocess
from pathlib import Path

from .errors import ToolNotFound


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


def have_ffmpeg() -> bool:
    return bool(find_tool("ffmpeg") and find_tool("ffprobe"))


def run(args: list[str], *, timeout: float | None = None) -> subprocess.CompletedProcess:
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise TypeError("run() takes an argv list of strings")
    return subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        timeout=timeout,
    )


def media_arg(path: Path | str) -> str:
    """Absolute path forced through FFmpeg's file protocol."""
    return "file:" + str(Path(path).resolve())


def ffmpeg_version() -> str | None:
    exe = find_tool("ffmpeg")
    if not exe:
        return None
    res = run([exe, "-hide_banner", "-version"], timeout=30)
    first = (res.stdout or "").splitlines()
    return first[0].strip() if first else None
