"""End-to-end orchestration and render.json."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from .assets import AssetReport, load_assets, sha256_file
from .errors import CompileError, ManifestError
from .qc import run_qc
from .render import redact_args, render_video, write_json
from .timeline import compile_timeline, dump_timeline
from .tools import ffmpeg_version


def load_json(path: Path | str, what: str) -> dict:
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ManifestError(f"{what} not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{what} is not valid JSON: {exc}") from exc


def compile_files(storyboard_path, assets_path, *, overrides=None) -> tuple[dict, AssetReport]:
    report = load_assets(assets_path)
    if not report.ok:
        raise CompileError("assets failed validation", details=report.errors())
    storyboard = load_json(storyboard_path, "storyboard")
    return compile_timeline(storyboard, report, overrides=overrides), report


def render_timeline(timeline: dict, out_dir: Path | str, *, name: str = "final.mp4") -> dict:
    out_dir = Path(out_dir).resolve()
    out_path = out_dir / name
    args = render_video(timeline, out_path)
    qc = run_qc(out_path, timeline)
    sha = sha256_file(out_path)
    probe = qc["measurements"]["probe"]
    w, h = timeline["canvas"]["width"], timeline["canvas"]["height"]
    render = {
        "schema_version": SCHEMA_VERSION,
        "render_id": "rn_" + hashlib.sha256(f"{timeline['timeline_id']}:{sha}".encode()).hexdigest()[:20],
        "timeline_id": timeline["timeline_id"],
        "brief_id": timeline.get("brief_id"),
        "uri": name,
        "sha256": sha,
        "size_bytes": out_path.stat().st_size,
        "duration_s": probe["duration_s"],
        "expected_duration_s": timeline["duration_s"],
        "frames": probe["nb_frames"],
        "resolution": {"width": w, "height": h},
        "fps": timeline["fps"],
        "codec": {"container": "mp4", "video": probe["video_codec"],
                  "audio": probe["audio_codec"] if probe["has_audio"] else None},
        "audio_mode": timeline["audio"]["mode"],
        "qc": qc,
        "renderer": {"name": "rendering", "version": __version__, "ffmpeg": ffmpeg_version(),
                     "argv": redact_args(args)},
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    write_json(out_dir / "render.json", render)
    return render


def run_all(storyboard_path, assets_path, out_dir, *, overrides=None) -> dict:
    out_dir = Path(out_dir).resolve()
    report = load_assets(assets_path)
    write_json(out_dir / "asset_report.json", report.to_json())
    if not report.ok:
        raise CompileError("assets failed validation", details=report.errors())
    storyboard = load_json(storyboard_path, "storyboard")
    timeline = compile_timeline(storyboard, report, overrides=overrides)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "timeline.json").write_text(dump_timeline(timeline), encoding="utf-8")
    return render_timeline(timeline, out_dir)
