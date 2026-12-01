"""traces.json writer. Shape follows traces.example.json (brief, output_video, started_at, finished_at,
steps[] with id/name/model/inputs/prompt/tool_calls/outputs/duration_ms) plus our extra fields:
run_id, policy, lineage (every candidate with its reports and decision) and the final choice.

2.0 additions (docs/recovery/SHARED_CONTRACTS.md §7): contract_version, state, success, degraded,
deadline, budgets, run_env, attempts, costs, resources, failure. The trace is created at run start and
rewritten atomically (temp file + os.replace) after every stage, so a crash leaves the last complete
checkpoint, never a half-written file (EXE-005, EXE-014)."""
from __future__ import annotations

import json
import re
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .schemas import CONTRACT_VERSION, SUCCESS_STATES, ProviderAttempt, ToolCall, new_id, now_iso


def _plain(x: Any) -> Any:
    if isinstance(x, BaseModel):
        return x.model_dump(mode="json")
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x


SECRET_KEYS = re.compile(r"(?i)^(api[_-]?key|fal[_-]?key|gx10[_-]?token|token|access[_-]?token|secret|password|"
                         r"authorization|cookie|x-api-key|signature)$")


def scrub(x: Any) -> Any:
    """Shared redaction for everything written to traces (CORE-037): secret-named keys, known secret env
    values, bearer/key tokens and signed-URL query strings. Ids and paths stay readable."""
    from .providers import redact
    if isinstance(x, dict):
        return {k: ("[REDACTED]" if isinstance(k, str) and SECRET_KEYS.match(k) and v not in (None, "")
                    else scrub(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [scrub(v) for v in x]
    if isinstance(x, str) and x:
        return redact(x, limit=max(len(x) + 64, 500))
    return x


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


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

    def fail(self, message: str, status: str = "failed"):
        """Record a handled failure on this step (the step itself did not raise)."""
        self.d["error"] = message
        self.d["status"] = status
        self.d["outputs"]["error"] = message

    def tool(self, call: ToolCall | dict):
        self.d["tool_calls"].append(_plain(call))


class Tracer:
    def __init__(self, brief_path: str, run_id: str | None = None, path: Path | None = None):
        self.run_id = run_id or new_id("run")
        self.path = Path(path) if path else None
        self.doc: dict[str, Any] = {"brief": brief_path, "output_video": None, "run_id": self.run_id,
                                    "started_at": now_iso(), "finished_at": None, "steps": [], "lineage": [],
                                    "final": None, "contract_version": CONTRACT_VERSION, "state": "RUNNING",
                                    "success": False, "degraded": [], "attempts": [], "failure": None,
                                    "costs": None, "resources": {"unterminated_operations": []}}
        self._attempt_index: dict[str, int] = {}
        self._n = 0
        self._lock = threading.RLock()

    @contextmanager
    def step(self, name: str, inputs: dict | None = None, model: str | None = None, prompt: str | None = None):
        with self._lock:
            self._n += 1
            s = Step(f"step-{self._n}", name, inputs or {}, model, prompt)
            self.doc["steps"].append(s.d)
        t0 = time.monotonic()
        try:
            yield s
        except BaseException as e:                       # includes cancellation: the step must say so
            s.d["error"] = f"{type(e).__name__}: {e}"
            s.d["status"] = "failed" if isinstance(e, Exception) else "interrupted"
            raise
        finally:
            s.d["duration_ms"] = int((time.monotonic() - t0) * 1000)

    def note(self, **kw):
        with self._lock:
            self.doc.update({k: _plain(v) for k, v in kw.items()})

    def degrade(self, flag: str):
        with self._lock:
            if flag not in self.doc["degraded"]:
                self.doc["degraded"].append(flag)

    def record_attempt(self, att: ProviderAttempt):
        """Insert or update one provider attempt (keyed by attempt_id); never drops a record."""
        with self._lock:
            d = _plain(att)
            i = self._attempt_index.get(att.attempt_id)
            if i is None:
                self._attempt_index[att.attempt_id] = len(self.doc["attempts"])
                self.doc["attempts"].append(d)
            else:
                self.doc["attempts"][i] = d

    def costs(self) -> dict:
        """Run cost from every recorded call, not only candidates (EXE-010).

        estimated_usd: per step max(sum of tool-call costs, candidate.cost_usd), plus gateway attempts not
        already referenced by a step tool call. confirmed_usd: provider-confirmed attempt costs only.
        at_risk_usd: submitted requests whose cancellation/outcome is unknown."""
        with self._lock:
            referenced: set[str] = set()
            est = 0.0
            for st in self.doc["steps"]:
                calls = st.get("tool_calls") or []
                tc_cost = sum(float(tc.get("cost_usd") or 0) for tc in calls)
                referenced.update(tc["attempt_id"] for tc in calls if tc.get("attempt_id"))
                cand = (st.get("outputs") or {}).get("candidate")
                cand_cost = float(cand.get("cost_usd") or 0) if isinstance(cand, dict) else 0.0
                est += max(tc_cost, cand_cost)
            confirmed = at_risk = 0.0
            for a in self.doc["attempts"]:
                c = a.get("cost_confirmed_usd")
                confirmed += float(c or 0)
                at_risk += float(a.get("cost_at_risk_usd") or 0)
                if a["attempt_id"] not in referenced and a.get("state") not in (
                        "skipped_no_time", "not_started", "skipped_unauthorized", "skipped_budget"):
                    est += float(c if c is not None else (a.get("cost_estimate_usd") or 0))
            return {"estimated_usd": round(est, 4), "confirmed_usd": round(confirmed, 4),
                    "at_risk_usd": round(at_risk, 4)}

    def finish(self, state: str, failure: dict | None = None, **extra):
        with self._lock:
            self.doc["state"] = state
            self.doc["success"] = state in SUCCESS_STATES
            if failure:
                self.doc["failure"] = _plain(failure)
            self.doc["costs"] = self.costs()
            self.doc.update({k: _plain(v) for k, v in extra.items()})
            if isinstance(self.doc.get("final"), dict):
                self.doc["final"].update(state=state, success=self.doc["success"],
                                         degraded=list(self.doc["degraded"]),
                                         total_cost_usd=self.doc["costs"]["estimated_usd"])

    def checkpoint(self) -> Path | None:
        if self.path is None:
            return None
        self.write(self.path)
        return self.path

    def write(self, path: Path):
        with self._lock:
            # finished_at is terminal only (CORE-036): a running checkpoint records checkpointed_at.
            if self.doc.get("state") in (None, "RUNNING"):
                self.doc["finished_at"] = None
            elif self.doc.get("finished_at") is None:
                self.doc["finished_at"] = now_iso()
            self.doc["checkpointed_at"] = now_iso()
            text = json.dumps(scrub(_plain(self.doc)), indent=2, ensure_ascii=False)
        atomic_write_text(Path(path), text)
