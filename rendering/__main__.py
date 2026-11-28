"""CLI: python -m rendering {check,validate,compile,render,run,batch} ...

Exit codes: 0 ok, 2 invalid input, 3 ffmpeg/feature missing, 4 render failed,
5 rendered but a technical QC check failed (reports are still written), 6 timeout.
batch: 0 if every job is "rendered", else 5 (details per job in batch_report.json).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api import render_storyboard, render_timeline_file
from .assets import load_assets
from .batch import load_jobs, run_batch
from .errors import RenderingError
from .pipeline import compile_files
from .render import write_json
from .timeline import dump_timeline
from .tools import ffmpeg_version, find_tool, has_filter


def _overrides(a) -> dict:
    return {k: v for k, v in {"width": a.width, "height": a.height, "fps": a.fps}.items() if v is not None}


def _loudness(a) -> dict | None:
    if a.target_lufs is None and a.true_peak is None:
        return None
    return {"target_lufs": a.target_lufs, "true_peak_dbtp": a.true_peak, "lra": a.lra}


def _typography(a) -> dict | None:
    return {"font_file": a.font_file} if a.font_file else None


def _add_render_opts(p):
    p.add_argument("--timeout", type=float, help="wall-clock budget in seconds for the whole call")
    p.add_argument("--target-lufs", type=float, help="enable two-pass loudnorm to this integrated LUFS")
    p.add_argument("--true-peak", type=float, help="true-peak ceiling in dBTP (required with --target-lufs)")
    p.add_argument("--lra", type=float, help="loudness range target (default: keep measured LRA)")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m rendering", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="report ffmpeg/ffprobe/drawtext availability")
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
        c.add_argument("--font-file", help="enable on_screen_text / end cards with this .ttf/.otf")
        if name == "run":
            _add_render_opts(c)
    b = sub.add_parser("batch", help="run a JSON list of jobs sequentially -> batch_report.json")
    b.add_argument("--jobs", required=True, help="jobs JSON (list or {\"jobs\": [...]}); relative paths resolve against it")
    b.add_argument("--report", required=True, help="where to write batch_report.json (rewritten after each job)")
    b.add_argument("--out-base", help="resolve relative job out_dir against this folder (default: jobs file folder)")
    r = sub.add_parser("render", help="timeline.json -> final.mp4 + render.json")
    r.add_argument("--timeline", required=True)
    r.add_argument("--out-dir", required=True)
    _add_render_opts(r)
    a = p.parse_args(argv)

    try:
        if a.cmd == "check":
            info = {"ffmpeg": find_tool("ffmpeg"), "ffprobe": find_tool("ffprobe"), "version": ffmpeg_version(),
                    "filters": {f: has_filter(f) for f in ("drawtext", "bbox", "loudnorm", "ebur128")}}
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
            tl, _ = compile_files(a.storyboard, a.assets, overrides=_overrides(a), typography=_typography(a))
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(dump_timeline(tl), encoding="utf-8")
            print(json.dumps({"timeline_id": tl["timeline_id"], "duration_s": tl["duration_s"],
                              "warnings": tl["warnings"]}, indent=2, ensure_ascii=False))
            return 0
        if a.cmd == "batch":
            jobs, base = load_jobs(a.jobs)
            rep = run_batch(jobs, report_path=a.report, base_dir=base, out_base=a.out_base)
            print(json.dumps({"report": str(Path(a.report).resolve()), "summary": rep["summary"],
                              "jobs": [{k: j.get(k) for k in ("job_id", "status", "technical_pass", "video_path")}
                                       for j in rep["jobs"]]}, indent=2, ensure_ascii=False))
            return 0 if all(j["status"] == "rendered" for j in rep["jobs"]) else 5
        if a.cmd == "render":
            doc = render_timeline_file(timeline=a.timeline, out_dir=a.out_dir, timeout_s=a.timeout,
                                       loudness=_loudness(a))
            print(json.dumps({k: doc[k] for k in ("render_id", "timeline_id", "uri", "sha256", "duration_s")}
                             | {"technical_pass": doc["qc"]["technical_pass"]}, indent=2))
            return 0 if doc["qc"]["technical_pass"] else 5
        art = render_storyboard(storyboard=a.storyboard, assets=a.assets, out_dir=a.out_dir,
                                output=_overrides(a) or None, timeout_s=a.timeout, loudness=_loudness(a),
                                typography=_typography(a))
        d = art.to_dict()
        d.pop("trace")
        print(json.dumps(d, indent=2, ensure_ascii=False))
        return 0 if art.qc["technical_pass"] else 5
    except RenderingError as exc:
        print(json.dumps({"error": exc.to_dict()}, indent=2, ensure_ascii=False), file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
