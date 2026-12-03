"""The structured-HAPE renderer wrapper must accept every keyword the Core pipeline passes to a renderer
(reproduced: the live LV run failed round 0 with `with_hape() got an unexpected keyword argument 'deadline'`)."""
import asyncio
import inspect
from types import SimpleNamespace

import pytest


def test_with_hape_accepts_and_forwards_the_pipeline_deadline(monkeypatch):
    import creative.production as production
    import creative.prompt_engine.session as session
    import core.execution as execution
    from agent.cli import configure_structured_hape
    seen = {}

    async def fake_render(**kw):
        seen.update(kw)
        return "candidate"
    monkeypatch.setattr(production, "render", fake_render)
    monkeypatch.setattr(session.HapeSession, "open", classmethod(lambda cls, **kw: "session"))
    monkeypatch.setattr(execution, "current", lambda: SimpleNamespace(run_id="run-1"))
    setup = SimpleNamespace(config=None, modules=SimpleNamespace(render=fake_render, sources={}))
    configure_structured_hape(setup)
    wrapped = setup.modules.render
    from core.pipeline import _declares
    assert _declares(wrapped, "replicate_id") and _declares(wrapped, "evidence") and _declares(wrapped, "deadline")
    out = asyncio.run(wrapped(plan="p", brief="b", workdir="w", feedback=None, parent=None, deadline="D",
                              replicate_id="c2"))
    assert out == "candidate" and seen["deadline"] == "D" and seen["hape"] == "session" and seen["replicate_id"] == "c2"
