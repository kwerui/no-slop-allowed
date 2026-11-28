"""Thin helpers kept for the CLI and older callers. New code: rendering.render_storyboard."""

from __future__ import annotations

import json
from pathlib import Path

from .api import _load_json_arg, render_storyboard
from .assets import AssetReport, load_assets
from .errors import CompileError
from .timeline import compile_timeline


def load_json(path, what: str) -> dict:
    return _load_json_arg(path, what)[0]


def compile_files(storyboard_path, assets_path, *, overrides=None, typography=None) -> tuple[dict, AssetReport]:
    report = load_assets(assets_path)
    if not report.ok:
        raise CompileError("assets failed validation", details=report.errors())
    storyboard = load_json(storyboard_path, "storyboard")
    return compile_timeline(storyboard, report, overrides=overrides, typography=typography), report


def run_all(storyboard_path, assets_path, out_dir, *, overrides=None, **kw) -> dict:
    """Full run; returns the render.json document."""
    art = render_storyboard(storyboard=storyboard_path, assets=assets_path, out_dir=out_dir, output=overrides, **kw)
    return json.loads(Path(art.reports["render"]).read_text(encoding="utf-8"))
