"""Bounded subprocess execution (CORE-016, SEM-011, VIS-009, BE-010).

`run_bounded` is the one way core, semantic and vision start FFmpeg/ffprobe-style children:
  * stdout/stderr are drained concurrently (`communicate`), so a noisy child cannot deadlock on a full pipe;
  * the whole call has one absolute allowance: min(timeout_s, deadline remaining);
  * on expiry the process *tree* is killed (POSIX process group / Windows `taskkill /T`, itself bounded)
    and reaped with a bounded wait; a child that still cannot be reaped is reported, never hidden;
  * captured output is capped so a runaway child cannot exhaust memory.

Nothing is started when no time remains (`DeadlineExceeded`).
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from dataclasses import dataclass, field

from .deadline import Deadline, DeadlineExceeded

KILL_GRACE_S = 5.0
MAX_CAPTURE = 4 * 1024 * 1024


@dataclass
class ProcResult:
    args: list[str]
    returncode: int | None
    stdout: bytes = b""
    stderr: bytes = b""
    timed_out: bool = False
    reaped: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def text(self, which: str = "stderr", limit: int = 2000) -> str:
        return (self.stderr if which == "stderr" else self.stdout).decode("utf-8", "replace")[-limit:]


class ProcessFailed(RuntimeError):
    def __init__(self, result: ProcResult, what: str = "process"):
        state = "timed out" if result.timed_out else f"exit {result.returncode}"
        super().__init__(f"{what} {state}: {result.text()[-400:]}")
        self.result = result


def allowance(timeout_s: float | None, deadline: Deadline | None, operation: str = "process",
              min_s: float = 0.05) -> float:
    """min(timeout_s, deadline remaining); raises DeadlineExceeded when nothing admissible remains."""
    if timeout_s is not None:
        timeout_s = float(timeout_s)
        if timeout_s != timeout_s or timeout_s < 0:
            raise ValueError(f"{operation}: invalid timeout {timeout_s!r}")
    left = deadline.clip(timeout_s) if deadline is not None else timeout_s
    if left is None:
        raise ValueError(f"{operation}: an unbounded subprocess is not allowed (give timeout_s or deadline)")
    if left < min_s:
        raise DeadlineExceeded(operation, min_s, left)
    return left


def _kill_tree(p: subprocess.Popen, notes: list[str]) -> None:
    try:
        if os.name == "nt":
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                               timeout=KILL_GRACE_S)
            except (OSError, subprocess.TimeoutExpired) as e:
                notes.append(f"taskkill: {type(e).__name__}")
            p.kill()
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                p.kill()
    except ProcessLookupError:
        pass
    except OSError as e:                      # already gone or not ours
        notes.append(f"kill: {type(e).__name__}")


def run_bounded(args: list[str], *, timeout_s: float | None = None, deadline: Deadline | None = None,
                operation: str = "process", input: bytes | None = None, max_capture: int = MAX_CAPTURE,
                cwd: str | None = None, env: dict | None = None, check: bool = False) -> ProcResult:
    """Run `args` to completion within the allowance; kill and reap the process tree on expiry."""
    left = allowance(timeout_s, deadline, operation)
    kw: dict = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen([str(a) for a in args], stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env=env, **kw)
    res = ProcResult(args=[str(a) for a in args], returncode=None)
    try:
        out, err = p.communicate(input=input, timeout=left)
        res.returncode = p.returncode
    except subprocess.TimeoutExpired:
        res.timed_out = True
        _kill_tree(p, res.notes)
        try:
            out, err = p.communicate(timeout=KILL_GRACE_S)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
            res.reaped = False
            res.notes.append("child could not be reaped within the kill grace period")
        res.returncode = p.returncode
    except BaseException:
        _kill_tree(p, res.notes)
        try:
            p.wait(timeout=KILL_GRACE_S)
        except subprocess.TimeoutExpired:
            res.reaped = False
        raise
    res.stdout, res.stderr = (out or b"")[-max_capture:], (err or b"")[-max_capture:]
    if check and not res.ok:
        raise ProcessFailed(res, operation)
    return res


class BoundedWriter:
    """Stream bytes into a child's stdin under the same guarantees as `run_bounded` (SEM-010): one absolute
    allowance for the whole stream, stderr drained concurrently and capped, the process tree killed and
    reaped on expiry or error. Use as a context manager; `close()` returns the ProcResult."""

    def __init__(self, args: list[str], *, timeout_s: float | None = None, deadline: Deadline | None = None,
                 operation: str = "process", max_capture: int = MAX_CAPTURE):
        import threading
        import time as _time
        left = allowance(timeout_s, deadline, operation)
        self._time = _time
        self.end = _time.monotonic() + left
        self.operation = operation
        kw: dict = {}
        if os.name == "nt":
            kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kw["start_new_session"] = True
        self.p = subprocess.Popen([str(a) for a in args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, **kw)
        self.res = ProcResult(args=[str(a) for a in args], returncode=None)
        self._err = bytearray()
        self._cap = max_capture

        def drain():
            for chunk in iter(lambda: self.p.stderr.read(65536), b""):
                self._err += chunk
                if len(self._err) > self._cap:
                    del self._err[:-self._cap]
        self._drain = threading.Thread(target=drain, daemon=True)
        self._drain.start()
        self._timer = threading.Timer(left, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def _expire(self):
        if self.p.poll() is None:
            self.res.timed_out = True
            _kill_tree(self.p, self.res.notes)

    def write(self, data: bytes) -> None:
        if self.res.timed_out or self._time.monotonic() >= self.end:
            self._expire()
            raise ProcessFailed(self._finish(), self.operation + " (allowance exceeded)")
        try:
            self.p.stdin.write(data)
        except (BrokenPipeError, OSError):
            raise ProcessFailed(self._finish(), self.operation) from None

    def _finish(self) -> ProcResult:
        self._timer.cancel()
        try:
            self.p.wait(timeout=KILL_GRACE_S)
        except subprocess.TimeoutExpired:
            _kill_tree(self.p, self.res.notes)
            try:
                self.p.wait(timeout=KILL_GRACE_S)
            except subprocess.TimeoutExpired:
                self.res.reaped = False
        self._drain.join(timeout=KILL_GRACE_S)
        self.res.returncode = self.p.returncode
        self.res.stderr = bytes(self._err)
        return self.res

    def close(self, *, check: bool = True) -> ProcResult:
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=max(0.0, self.end - self._time.monotonic()))
        except subprocess.TimeoutExpired:
            self._expire()
        res = self._finish()
        if check and not res.ok:
            raise ProcessFailed(res, self.operation)
        return res

    def abort(self) -> ProcResult:
        _kill_tree(self.p, self.res.notes)
        try:
            self.p.stdin.close()
        except OSError:
            pass
        return self._finish()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None and self.p.poll() is None:
            self.abort()
        return False


PYTHON = sys.executable
