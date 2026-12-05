"""Stable Python + HTTP API for the editor (frontend) over one project directory.

HTTP (stdlib, local only, ``python -m decompose serve --project DIR``):
  GET  /api/project            manifest + effective state + undo/redo availability
  POST /api/ops                {"op": ...} -> new state      (400 + {"error"} if invalid; nothing recorded)
  POST /api/undo | /api/redo   -> new state
  POST /api/export             {"out_dir"?: str} -> export summary (final MP4 + QC)
  GET  /media/<path>           project files (plate, masks, RLE, cut-out previews, exports)
"""

from __future__ import annotations

import json
import mimetypes
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .compose import export
from .project import EditError, edit, load_project, materialize, redo, save_project, undo

_LOCK = threading.Lock()


def project_view(project_dir: Path) -> dict:
    p = load_project(project_dir)
    e = p["edits"]
    return {"project": p, "state": materialize(p), "can_undo": e["cursor"] > 0,
            "can_redo": e["cursor"] < len(e["history"])}


def apply(project_dir: Path, op: dict) -> dict:
    with _LOCK:
        p = load_project(project_dir)
        edit(p, op)
        save_project(project_dir, p)
    return project_view(project_dir)


def step(project_dir: Path, direction: str) -> dict:
    with _LOCK:
        p = load_project(project_dir)
        (undo if direction == "undo" else redo)(p)
        save_project(project_dir, p)
    return project_view(project_dir)


def export_current(project_dir: Path, out_dir: str | None = None, **kw) -> dict:
    p = load_project(project_dir)
    out = Path(out_dir) if out_dir else Path(project_dir) / "exports" / f"r{p['revision']:04d}-{int(time.time())}"
    return export(project_dir, out, project=p, **kw)


def serve(project_dir: Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    project_dir = Path(project_dir).resolve()

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

        def do_OPTIONS(self):
            self._send(204, b"")

        def do_GET(self):
            path = unquote(urlparse(self.path).path)
            if path == "/api/project":
                return self._send(200, project_view(project_dir))
            if path.startswith("/media/"):
                f = (project_dir / path[len("/media/"):]).resolve()
                if project_dir not in f.parents or not f.is_file():
                    return self._send(404, {"error": "not found"})
                return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if path == "/api/ops":
                    return self._send(200, apply(project_dir, body))
                if path in ("/api/undo", "/api/redo"):
                    return self._send(200, step(project_dir, path.rsplit("/", 1)[1]))
                if path == "/api/export":
                    return self._send(200, export_current(project_dir, body.get("out_dir")))
                self._send(404, {"error": "not found"})
            except (EditError, json.JSONDecodeError, FileExistsError, FileNotFoundError) as exc:
                self._send(400, {"error": {"code": type(exc).__name__, "message": str(exc)}})

    return ThreadingHTTPServer((host, port), H)
