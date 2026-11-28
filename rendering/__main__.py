"""CLI: python -m rendering {check,validate,compile,render,run} ...

Exit codes: 0 ok, 2 invalid input, 3 ffmpeg missing, 4 render failed,
5 rendered but technical QC failed (render.json is still written).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .assets import load_assets
from .errors import RenderingError
from .pipeline import compile_files, load_json, render_timeline, run_all
from .render import write_json
from .timeline import dump_timeline
from .tools import ffmpeg_version, find_tool


def _overrides(a) -> dict:
    return {k: v for k, v in {"width": a.width, "height": a.height, "fps": a.fps}.items() if v is not None}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m rendering", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="report ffmpeg/ffprobe availability")
    v = sub.add_parser("validate", help="validate assets.json")
    v.add_argument("--assets", required=True)
    v.add_argument("--out")
    v.add_argument("--no-decode", action="store_true", help="skip full decode check")
    for name in ("compile", "run"):
        c = sub.add_parser(name, help="storyboard+assets -> timeline" + (" -> mp4" if name == "run" else ""))
        c.add_argument("--storyboard", required=True)
        c.add_argument("--assets", required=True)
        c.add_argument("--out" if name == "compile" else "--out-dir", required=True)
        c.add_argument("--width", type=int)
        c.add_argument("--height", type=int)
        c.add_argument("--fps")
    r = sub.add_parser("render", help="timeline.json -> final.mp4 + render.json")
    r.add_argument("--timeline", required=True)
    r.add_argument("--out-dir", required=True)
    a = p.parse_args(argv)

    try:
        if a.cmd == "check":
            info = {"ffmpeg": find_tool("ffmpeg"), "ffprobe": find_tool("ffprobe"), "version": ffmpeg_version()}
            print(json.dumps(info, indent=2))
            return 0 if info["ffmpeg"] and info["ffprobe"] else 3
        if a.cmd == "validate":
            rep = load_assets(a.assets, decode=not a.no_decode)
            data = rep.to_json()
            if a.out:
                write_json(Path(a.out), data)
            print(json.dumps(data, indent=2, ensure_ascii=False))
            return 0 if rep.ok else 2
        if a.cmd == "compile":
            tl, _ = compile_files(a.storyboard, a.assets, overrides=_overrides(a))
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(dump_timeline(tl), encoding="utf-8")
            print(json.dumps({"timeline_id": tl["timeline_id"], "duration_s": tl["duration_s"],
                              "warnings": tl["warnings"]}, indent=2, ensure_ascii=False))
            return 0
        if a.cmd == "render":
            res = render_timeline(load_json(a.timeline, "timeline"), a.out_dir)
        else:
            res = run_all(a.storyboard, a.assets, a.out_dir, overrides=_overrides(a))
        print(json.dumps({k: res[k] for k in ("render_id", "timeline_id", "uri", "sha256", "duration_s",
                                              "resolution", "fps", "codec")}
                         | {"technical_pass": res["qc"]["technical_pass"], "qc_warnings": res["qc"]["warnings"]},
                         indent=2, ensure_ascii=False))
        return 0 if res["qc"]["technical_pass"] else 5
    except RenderingError as exc:
        print(json.dumps({"error": exc.to_dict()}, indent=2, ensure_ascii=False), file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
