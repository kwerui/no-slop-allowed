"""Targeted Recovery regressions: real worker scheduling, no inference.

Run on the full checkout with pytest tests/test_recovery_media_deadlines.py -q.
"""
import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.deadline import Deadline
from core import modules, procs
from creative import media, evaluation_adapter


def test_cr008_worker_receives_operation_cap(monkeypatch):
    seen = []
    def fake_run(args, *, deadline, **kwargs):
        seen.append(deadline.remaining())
        return procs.ProcResult(args=args, returncode=0, stdout=b"ok")
    monkeypatch.setattr(procs, "run_bounded", fake_run)
    assert asyncio.run(media.process(["ffprobe"], 0.5, deadline=Deadline.after(30))) == b"ok"
    assert 0 < seen[0] <= 0.5


def test_cr008_path_resolution_does_not_block_loop(tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    source.write_bytes(b"fixture")
    dest = tmp_path / "out.png"
    original = Path.resolve
    main = threading.get_ident()
    seen = []
    def checked_resolve(self, *args, **kwargs):
        if self == source:
            seen.append(threading.get_ident())
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", checked_resolve)
    asyncio.run(media.materialize(str(source), dest, deadline=Deadline.after(5),
                                  allowed_local_roots=(tmp_path,)))
    assert seen and all(ident != main for ident in seen)
    assert dest.read_bytes() == source.read_bytes()


def test_cr008_media_stat_runs_off_loop(tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    source.write_bytes(b"fixture")
    main = threading.get_ident()
    seen = []
    original = Path.stat
    def checked_stat(self, *args, **kwargs):
        if self == source:
            seen.append(threading.get_ident())
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, "stat", checked_stat)
    async def stop_after_stat(*args, **kwargs):
        raise RuntimeError("probe boundary")
    monkeypatch.setattr(media, "process", stop_after_stat)
    with pytest.raises(RuntimeError, match="probe boundary"):
        asyncio.run(media.inspect_media(source, "image", deadline=Deadline.after(5)))
    assert seen and all(ident != main for ident in seen)


def test_cr003_cancelled_evaluator_counts_against_worker_limit(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    seen = []
    def blocking_evaluator(*, deadline, **kwargs):
        seen.append(deadline)
        started.set()
        try:
            release.wait(5)
        finally:
            finished.set()
    monkeypatch.setattr(evaluation_adapter, "evaluate_keyframe", blocking_evaluator)
    monkeypatch.setattr(modules, "MAX_LIVE", 1)
    monkeypatch.setattr(modules, "MAX_ABANDONED", 8)
    evaluator = evaluation_adapter.asset_evaluator(None)
    async def scenario():
        parent = Deadline.after(10)
        args = dict(asset=SimpleNamespace(stage="keyframe", uri="fixture.png"),
                    shot=None, plan=None, deadline=parent)
        task = asyncio.create_task(evaluator(**args))
        try:
            # Yield rather than calling Event.wait on the event-loop thread.
            for _ in range(200):
                if started.is_set():
                    break
                await asyncio.sleep(.005)
            assert started.is_set()
            assert seen[0] is not parent
            assert seen[0].end_monotonic <= parent.end_monotonic + .001
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert modules.abandoned_alive() >= 1
            with pytest.raises(modules.TooManyAbandonedCalls):
                await evaluator(**args)
        finally:
            if not task.done():
                task.cancel()
            release.set()
            for _ in range(200):
                if finished.is_set() and modules.live_threads() == 0:
                    break
                await asyncio.sleep(.005)
    asyncio.run(scenario())
    assert finished.is_set()


def test_cr003_reference_edit_audio_synthesis_runs_off_the_event_loop(tmp_path, monkeypatch):
    """CR-003 residual: offline reference-edit preparation synthesised its score on the event-loop thread.
    It must run on a Core-tracked worker (core.modules.call), so the loop stays responsive and the thread
    is counted against the shared worker caps."""
    from creative import reference_edit

    class Stop(Exception):
        pass

    loop_thread, seen = [], []

    async def no_process(*args, **kwargs):
        loop_thread.append(threading.get_ident())
        return b""

    def fake_audio(path):
        seen.append(threading.get_ident())

    def stop(*args, **kwargs):
        raise Stop
    monkeypatch.setattr(reference_edit, "process", no_process)
    monkeypatch.setattr(reference_edit, "compose_audio", fake_audio)
    monkeypatch.setattr(reference_edit, "read_brief", stop)
    with pytest.raises(Stop):
        asyncio.run(reference_edit.build(tmp_path / "out"))
    assert seen and loop_thread and seen[0] != loop_thread[0]

def test_materialize_retries_only_transient_get(tmp_path, monkeypatch):
    from core import fetch
    calls = []
    def get(url, dst, *, deadline, **kwargs):
        calls.append((url, deadline))
        if len(calls) == 1:
            raise fetch.TransientFetchError("interrupted connection")
        Path(dst).write_bytes(b"recovered")
    monkeypatch.setattr(fetch, "fetch", get)
    dest = tmp_path / "motion.mp4"
    asyncio.run(media.materialize("https://fal.media/result.mp4", dest,
                                  deadline=Deadline.after(5), allowed_hosts=("fal.media",)))
    assert dest.read_bytes() == b"recovered"
    assert len(calls) == 2 and calls[0] == calls[1]


def test_materialize_does_not_retry_permanent_failure(tmp_path, monkeypatch):
    from core import fetch
    calls = []
    def get(*args, **kwargs):
        calls.append(1)
        raise fetch.FetchError("disallowed destination")
    monkeypatch.setattr(fetch, "fetch", get)
    dest = tmp_path / "motion.mp4"
    with pytest.raises(fetch.FetchError):
        asyncio.run(media.materialize("https://fal.media/result.mp4", dest,
                                      deadline=Deadline.after(5), allowed_hosts=("fal.media",)))
    assert len(calls) == 1 and not dest.exists()


def test_truncated_download_is_not_published(tmp_path):
    import io
    from core.fetch import fetch, TransientFetchError
    class Response(io.BytesIO):
        headers = {"Content-Length": "100"}
        def geturl(self):
            return "https://fal.media/result.mp4"
    class Opener:
        def open(self, *args, **kwargs):
            return Response(b"short")
    dest = tmp_path / "motion.mp4"
    dest.write_bytes(b"previous verified bytes")
    with pytest.raises(TransientFetchError, match="Content-Length"):
        fetch("https://fal.media/result.mp4", dest, opener=Opener(), deadline=Deadline.after(5))
    assert dest.read_bytes() == b"previous verified bytes"
    assert list(tmp_path.iterdir()) == [dest]
