"""traces.json writer. Shape follows traces.example.json (brief, output_video, started_at, finished_at,
steps[] with id/name/model/inputs/prompt/tool_calls/outputs/duration_ms) plus our extra fields:
run_id, policy, lineage (every candidate with its reports and decision) and the final choice."""
from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .schemas import ToolCall, new_id, now_iso


def _plain(x: Any) -> Any:
    if isinstance(x, BaseModel):
        return x.model_dump(mode="json")
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x


class Step:
    def __init__(self, sid: str, name: str, inputs: dict, model: str | None, prompt: str | None):
        self.d: dict[str, Any] = {"id": sid, "name": name, "model": model, "inputs": _plain(inputs),
                                  "prompt": prompt, "tool_calls": [], "outputs": {}, "duration_ms": None,
                                  "started_at": now_iso()}

    def set(self, **kw):
        for k, v in kw.items():
            if k in ("model", "prompt"):
                self.d[k] = v
            else:
                self.d["outputs"][k] = _plain(v)

    def tool(self, call: ToolCall | dict):
        self.d["tool_calls"].append(_plain(call))


class Tracer:
    def __init__(self, brief_path: str, run_id: str | None = None):
        self.run_id = run_id or new_id("run")
        self.doc: dict[str, Any] = {"brief": brief_path, "output_video": None, "run_id": self.run_id,
                                    "started_at": now_iso(), "finished_at": None, "steps": [], "lineage": [],
                                    "final": None}
        self._n = 0
        self._lock = threading.Lock()

    @contextmanager
    def step(self, name: str, inputs: dict | None = None, model: str | None = None, prompt: str | None = None):
        with self._lock:
            self._n += 1
            s = Step(f"step-{self._n}", name, inputs or {}, model, prompt)
            self.doc["steps"].append(s.d)
        t0 = time.monotonic()
        try:
            yield s
        except Exception as e:
            s.d["error"] = f"{type(e).__name__}: {e}"
            raise
        finally:
            s.d["duration_ms"] = int((time.monotonic() - t0) * 1000)

    def note(self, **kw):
        self.doc.update({k: _plain(v) for k, v in kw.items()})

    def write(self, path: Path):
        self.doc["finished_at"] = now_iso()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_plain(self.doc), indent=2, ensure_ascii=False))
