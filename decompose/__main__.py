"""CLI: python -m decompose {run,edit,undo,redo,export,serve,watch} ...

run    --input VIDEO|RENDER_DIR --out DIR [--fal-budget USD]   automatic decomposition
edit   --project DIR --op '{"op":"move","layer_id":"obj-..","dx":120}'
undo / redo --project DIR
export --project DIR [--out DIR] [--font-file F]
serve  --project DIR [--port 8765]                               HTTP API for the editor
watch  --root DIR [--interval 5] [--once]                        decompose every new render automatically
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .api import apply, export_current, project_view, serve, step
from .discover import FalDiscoverer, LocalDiscoverer
from .pipeline import auto_decompose


def _summary(p: dict) -> dict:
    return {"project_id": p["project_id"], "layers": [{k: l.get(k) for k in ("layer_id", "kind", "name", "role", "z")}
                                                      for l in p["layers"]],
            "text_tracks": len(p["tracks"]["text"]), "audio_tracks": [t["role"] for t in p["tracks"]["audio"]],
            "background": p["layers"][0]["reconstruction"]}


def watch(root: Path, interval: float, once: bool) -> int:
    done: set[Path] = set()
    while True:
        for rj in sorted(Path(root).rglob("render.json")):
            d = rj.parent
            if "decomposition" in d.parts or d in done or (d / "decomposition").exists():
                done.add(d)
                continue
            done.add(d)
            try:
                p = auto_decompose(d)
                print(json.dumps({"render_dir": str(d), **_summary(p)}), flush=True)
            except Exception as exc:  # one bad render must not stop the watcher
                print(json.dumps({"render_dir": str(d), "error": f"{type(exc).__name__}: {exc}"}), flush=True)
        if once:
            return 0
        time.sleep(interval)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m decompose", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--input", required=True)
    r.add_argument("--out")
    r.add_argument("--max-side", type=int, default=960)
    r.add_argument("--no-previews", action="store_true")
    r.add_argument("--fal-budget", type=float, help="opt-in paid discovery (VLM + SAM-3) within this USD budget")
    for name in ("edit", "undo", "redo", "export", "serve"):
        s = sub.add_parser(name)
        s.add_argument("--project", required=True)
        if name == "edit":
            s.add_argument("--op", required=True)
        if name == "export":
            s.add_argument("--out")
            s.add_argument("--font-file")
        if name == "serve":
            s.add_argument("--port", type=int, default=8765)
    w = sub.add_parser("watch")
    w.add_argument("--root", required=True)
    w.add_argument("--interval", type=float, default=5)
    w.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "run":
        disc = FalDiscoverer(budget_usd=a.fal_budget) if a.fal_budget else LocalDiscoverer()
        p = auto_decompose(a.input, a.out, discoverer=disc, max_side=a.max_side, previews=not a.no_previews)
        print(json.dumps(_summary(p), indent=2))
        return 0
    if a.cmd == "edit":
        v = apply(Path(a.project), json.loads(a.op))
    elif a.cmd in ("undo", "redo"):
        v = step(Path(a.project), a.cmd)
    elif a.cmd == "export":
        print(json.dumps({k: v for k, v in export_current(Path(a.project), a.out, font_file=a.font_file).items()
                          if k != "artifact"}, indent=2))
        return 0
    elif a.cmd == "serve":
        srv = serve(Path(a.project), port=a.port)
        print(f"serving {a.project} on http://127.0.0.1:{a.port}/api/project", flush=True)
        srv.serve_forever()
        return 0
    else:
        return watch(Path(a.root), a.interval, a.once)
    print(json.dumps({"revision": v["project"]["revision"], "cursor": v["project"]["edits"]["cursor"],
                      "can_undo": v["can_undo"], "can_redo": v["can_redo"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
