"""Stable callable interface of the renderer (the only thing callers should import).

    from rendering import render_storyboard, RenderingError

    artifact = render_storyboard(storyboard="run/storyboard.json", assets="run/assets.json",
                                 out_dir="run/render", timeout_s=300)
    artifact.to_dict()   # plain JSON-serialisable dict

The renderer consumes Core's bounded I/O helpers and never builds a Candidate: the caller does that
from the returned dict. Acceptance is not decided here: qc.decision is always "pending_core".
Errors raise RenderingError subclasses with .code / .to_dict(); no partial artifact is returned.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from . import trace as _trace
from .assets import load_assets, sha256_file, validate_assets
from .errors import CompileError, ManifestError
from .loudness import LoudnessTarget, normalize_loudness
from .qc import run_qc
from .render import render_video, write_json
from .timeline import compile_timeline, dump_timeline,timeline_id,visual_timeline_id
from .tools import ffmpeg_version, require_tool

ARTIFACT_SCHEMA = "rendering.artifact/0.1"


@dataclass(frozen=True)
class RenderArtifact:
    render_id: str
    timeline_id: str
    brief_id: str | None
    video_path: str
    sha256: str
    size_bytes: int
    duration_s: float
    expected_duration_s: float
    frames: int | None
    width: int
    height: int
    fps: str
    video_codec: str | None
    audio_codec: str | None
    audio_mode: str
    reports: dict
    qc: dict
    trace: dict
    warnings: list = field(default_factory=list)
    schema: str = ARTIFACT_SCHEMA
    status: str = "rendered"

    def to_dict(self) -> dict:
        return asdict(self)


def _load_json_arg(value, what: str):
    if isinstance(value, dict):
        return value, None
    path = Path(value).resolve()
    try:
        return json.loads(path.read_text(encoding="utf-8")), path
    except FileNotFoundError as exc:
        raise ManifestError(f"{what} not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{what} is not valid JSON: {exc}") from exc


def _qc_summary(qc: dict) -> dict:
    return {k: qc[k] for k in ("technical_pass", "decision", "note", "warnings", "loudness") if k in qc} | {
        "failed_checks": [c["name"] for c in qc["checks"] if not c["passed"]]}


def _progression_reports(video, timeline, out_dir, tr, *, clip_reports=()):
    """Measurement failure is not an encoding failure or evidence of a PASS.

    Keep the technically checked video available to Core. No report is
    advertised unless this invocation completed its analysis and publication.
    """
    try:
        with tr.step("visual_progression") as st:
            from .rhythm.progression import evaluate
            evidence_path = out_dir / "visual-progression.json"
            result = evaluate(video, timeline, clip_reports=clip_reports)
            physical, semantic = result["physical_status"], result["semantic_status"]
            if physical not in {"PASS", "FAIL", "NOT_VERIFIED"} or semantic not in {"PASS", "FAIL", "NOT_VERIFIED"}:
                raise ValueError("invalid visual progression verdict")
            write_json(evidence_path, result)
            reports = {"visual_progression": str(evidence_path),
                       "visual_progression_sha256": sha256_file(evidence_path)}
            st["outputs"] = {"physical_status": physical, "semantic_status": semantic}
            return reports
    except Exception:
        # The trace step records the original failure. Do not reuse a previous
        # report from this directory or invent measurements for the new video.
        return {}


def render_storyboard(*, storyboard, assets, out_dir, assets_base_dir=None, timeout_s: float | None = None,
                      output: dict | None = None, loudness: dict | None = None, typography: dict | None = None,
                      video_name: str = "final.mp4",preserve_video_from: dict | None = None, progression_evidence=(),
                      single_pass: bool = False) -> RenderArtifact:
    """storyboard.json + assets.json -> final MP4 + reports.

    storyboard / assets: path to the JSON file or an already-loaded dict. Relative asset URIs resolve
    against the assets.json directory (or ``assets_base_dir`` when ``assets`` is a dict).
    output: optional {width, height, fps, fit} overriding storyboard.output (final delivery spec).
    loudness: optional {target_lufs, true_peak_dbtp, lra?, tolerance_lu?, true_peak_tolerance_db?};
      when given and the video has audio, two-pass loudnorm is applied and QC checks the targets.
    typography: optional {font_file, ...}; enables on_screen_text / end cards (see README).
    timeout_s: wall-clock budget for this call; every ffmpeg/ffprobe call is bounded by what is left.
    preserve_video_from: exact parent {uri, sha256, timeline, timeline_id} for audio-only repair.
      Visual intent and measured stream geometry/timing must match; video packets are copied.
    """
    out_dir = Path(out_dir).resolve()
    if preserve_video_from is not None:
        if not isinstance(preserve_video_from,dict) or not isinstance(preserve_video_from.get('uri'),str):
            raise CompileError('Audio repair requires an explicit parent video')
        if Path(preserve_video_from['uri']).resolve().is_relative_to(out_dir):
            raise CompileError('Audio repair output cannot contain or overwrite the parent video/reports')
    out_dir.mkdir(parents=True, exist_ok=True)
    tr = _trace.Trace(timeout_s)
    with _trace.activate(tr, failure_path=out_dir / "render_failure.json"):
        require_tool("ffmpeg")
        require_tool("ffprobe")
        target = LoudnessTarget.from_dict(loudness) if loudness is not None else None

        with tr.step("validate_assets") as st:
            manifest, manifest_path = _load_json_arg(assets, "assets manifest")
            if manifest_path is not None:
                base = manifest_path.parent
            elif assets_base_dir is not None:
                base = Path(assets_base_dir).resolve()
            else:
                raise ManifestError("assets_base_dir is required when assets is passed as a dict")
            report = validate_assets(manifest, base, manifest_path=manifest_path)
            asset_report_path = out_dir / "asset_report.json"
            write_json(asset_report_path, report.to_json())
            st["outputs"] = {"ok": report.ok, "assets": len(report.order),
                             "errors": len(report.errors()), "report": asset_report_path.name}
            if not report.ok:
                raise CompileError("assets failed validation", details=report.errors())

        with tr.step("compile_timeline") as st:
            sb, _ = _load_json_arg(storyboard, "storyboard")
            timeline = compile_timeline(sb, report, overrides=output, typography=typography, technical_handles=single_pass)
            timeline_path = out_dir / "timeline.json"
            timeline_path.write_text(dump_timeline(timeline), encoding="utf-8")
            st["outputs"] = {"timeline_id": timeline["timeline_id"], "duration_ticks": timeline["duration_ticks"],
                             "fps": timeline["fps"], "audio_mode": timeline["audio"]["mode"],
                             "clips": len(timeline["video_track"]), "warnings": timeline["warnings"]}

        video_path = out_dir / video_name
        copy_video=None
        if preserve_video_from is not None:
            from .probe import probe
            source=Path(preserve_video_from['uri']).resolve()
            previous=preserve_video_from['timeline']
            if not preserve_video_from.get('sha256') or sha256_file(source)!=preserve_video_from['sha256']:
                raise CompileError('Audio repair parent hash differs from the protected video')
            if timeline_id(previous)!=preserve_video_from['timeline_id'] or previous.get('timeline_id')!=preserve_video_from['timeline_id']:
                raise CompileError('Audio repair parent timeline integrity failed')
            if visual_timeline_id(previous)!=visual_timeline_id(timeline):
                raise CompileError('Audio-only repair cannot change visual intent')
            measured=probe(source,count_frames=True)
            from .rational import parse_fps,ticks_to_seconds
            fps=parse_fps(timeline['fps'])
            if (measured.video_codec!='h264' or measured.nb_frames!=timeline['duration_ticks'] or measured.fps!=fps or
                (measured.width,measured.height)!=(timeline['canvas']['width'],timeline['canvas']['height']) or
                measured.duration is None or abs(measured.duration-ticks_to_seconds(timeline['duration_ticks'],fps))>1/fps):
                raise CompileError('Audio repair parent visual timing/geometry is not verified')
            copy_video=source
        with tr.step("encode", codec="h264+aac" if timeline["audio"]["mode"] != "none" else "h264") as st:
            enc = render_video(timeline, video_path,copy_video_from=copy_video)
            st["outputs"] = {"file": video_path.name, "size_bytes": video_path.stat().st_size,
                             "text_layout": enc["text_layout"],"video_packets_copied":copy_video is not None}

        loud_info = None
        if target is not None:
            with tr.step("loudness_normalize", **target.to_dict()) as st:
                loud_info = normalize_loudness(video_path, timeline, target)
                st["outputs"] = loud_info

        with tr.step("technical_qc") as st:
            qc = run_qc(video_path, timeline, loudness=target, text_layout=enc["text_layout"])
            if loud_info is not None:
                qc["loudness"]["normalization"] = loud_info
            qc_path = out_dir / "qc_report.json"
            write_json(qc_path, qc)
            st["outputs"] = _qc_summary(qc)

        surface_report = out_dir / "environmental-text.json"
        surface_rows = any(clip.get("environmental_text") for clip in timeline["video_track"]) or any(
            layer.get("environmental_text") for layer in timeline.get("editor_layers", []))
        surface_ready = surface_rows and copy_video is None
        if surface_rows and copy_video is not None:
            prior = preserve_video_from.get("environmental_tracking")
            if prior and Path(prior["path"]).is_file() and sha256_file(Path(prior["path"])) == prior["sha256"]:
                write_json(surface_report, json.loads(Path(prior["path"]).read_text(encoding="utf-8")))
                surface_ready = True
        surface_evidence = {"environmental_tracking": str(surface_report),
                            "environmental_tracking_sha256": sha256_file(surface_report)} if (
                                surface_ready and surface_report.is_file()) else {}
        progression_reports = {}
        if timeline.get("visual_rhythm"):
            # Single-pass: the same measurement is a diagnostic report only. Nothing reads it as a gate, and the
            # export is published whatever it says (no rejection, regeneration or repair).
            progression_reports = _progression_reports(video_path, timeline, out_dir, tr,
                                                       clip_reports=progression_evidence)
        # Version metadata is diagnostic. A late subprocess timeout here
        # must not invalidate an already measured, technically valid cut.
        try:
            version = ffmpeg_version()
        except Exception:
            version = None
        sha = sha256_file(video_path)
        probe = qc["measurements"]["probe"]
        render_id = "rn_" + hashlib.sha256(f"{timeline['timeline_id']}:{sha}".encode()).hexdigest()[:20]
        render_doc = {
            "schema_version": SCHEMA_VERSION,
            "render_id": render_id,
            "timeline_id": timeline["timeline_id"],
            "brief_id": timeline.get("brief_id"),
            "uri": video_path.name,
            "sha256": sha,
            "size_bytes": video_path.stat().st_size,
            "duration_s": probe["duration_s"],
            "expected_duration_s": timeline["duration_s"],
            "frames": probe["nb_frames"],
            "resolution": {"width": timeline["canvas"]["width"], "height": timeline["canvas"]["height"]},
            "fps": timeline["fps"],
            "codec": {"container": "mp4", "video": probe["video_codec"],
                      "audio": probe["audio_codec"] if probe["has_audio"] else None},
            "audio_mode": timeline["audio"]["mode"],
            "qc": qc,
            "reports": {"timeline": timeline_path.name, "qc": qc_path.name, "assets": asset_report_path.name,
                        "trace": "trace_fragment.json", **surface_evidence, **progression_reports},
            "renderer": {"name": "rendering", "version": __version__, "ffmpeg": version},
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        render_path = out_dir / "render.json"
        write_json(render_path, render_doc)

    fragment = tr.fragment()
    trace_path = out_dir / "trace_fragment.json"
    write_json(trace_path, fragment)
    return RenderArtifact(
        render_id=render_id,
        timeline_id=timeline["timeline_id"],
        brief_id=timeline.get("brief_id"),
        video_path=str(video_path),
        sha256=sha,
        size_bytes=render_doc["size_bytes"],
        duration_s=float(probe["duration_s"]),
        expected_duration_s=float(timeline["duration_s"]),
        frames=probe["nb_frames"],
        width=timeline["canvas"]["width"],
        height=timeline["canvas"]["height"],
        fps=timeline["fps"],
        video_codec=probe["video_codec"],
        audio_codec=render_doc["codec"]["audio"],
        audio_mode=timeline["audio"]["mode"],
        reports={"render": str(render_path), "timeline": str(timeline_path), "qc": str(qc_path),
                 "assets": str(asset_report_path), "trace": str(trace_path), **surface_evidence, **progression_reports},
        qc=_qc_summary(qc),
        trace=fragment,
        warnings=list(timeline["warnings"]) + (
            ["Visual progression measurement unavailable; Core must not certify progression."]
            if timeline.get("visual_rhythm") and not progression_reports else []),
    )


def verify_saved_timeline(tl: dict) -> None:
    """BUG-34: a saved timeline is rendered only if its content still matches its id and every referenced asset
    file still has the recorded bytes."""
    from .timeline import timeline_id
    if not isinstance(tl, dict) or tl.get("timeline_id") != timeline_id(tl):
        raise CompileError("timeline.json content does not match its timeline_id (edited or corrupted)")
    def refs(obj):
        if isinstance(obj, dict):
            if isinstance(obj.get("path"), str) and isinstance(obj.get("sha256"), str):
                yield obj
            for v in obj.values():
                yield from refs(v)
        elif isinstance(obj, list):
            for v in obj:
                yield from refs(v)
    for ref in refs(tl):
        p = Path(ref["path"])
        if not p.is_file() or sha256_file(p) != ref["sha256"]:
            raise CompileError("timeline asset missing or changed since compile: " + str(ref.get("asset_id") or p.name))


def render_timeline_file(*, timeline, out_dir, timeout_s=None, loudness=None, video_name="final.mp4") -> dict:
    """Re-render an existing timeline.json (CLI `render`) and remeasure its physical progression.

    A saved timeline alone does not carry verified semantic clip reports. Do not reuse
    prior semantic conclusions for newly delivered bytes; Core may evaluate them separately.
    """
    tl, _ = _load_json_arg(timeline, "timeline")
    verify_saved_timeline(tl)
    out_dir = Path(out_dir).resolve()
    target = LoudnessTarget.from_dict(loudness) if loudness is not None else None
    tr = _trace.Trace(timeout_s)
    with _trace.activate(tr, failure_path=out_dir / "render_failure.json"):
        video = out_dir / video_name
        enc = render_video(tl, video)
        if target is not None:
            normalize_loudness(video, tl, target)
        qc = run_qc(video, tl, loudness=target, text_layout=enc["text_layout"])
        progression_reports = {}
        if tl.get("visual_rhythm"):
            progression_reports = _progression_reports(video, tl, out_dir, tr)
    sha = sha256_file(video)
    doc = {"schema_version": SCHEMA_VERSION, "timeline_id": tl["timeline_id"], "uri": video.name, "sha256": sha,
           "render_id": "rn_" + hashlib.sha256(f"{tl['timeline_id']}:{sha}".encode()).hexdigest()[:20],
           "duration_s": qc["measurements"]["probe"]["duration_s"], "fps": tl["fps"],
           "resolution": {"width": tl["canvas"]["width"], "height": tl["canvas"]["height"]},
           "codec": {"container": "mp4", "video": qc["measurements"]["probe"]["video_codec"],
                     "audio": qc["measurements"]["probe"]["audio_codec"]},
           "qc": qc, "trace": tr.fragment()}
    if progression_reports:
        doc["reports"] = progression_reports
    elif tl.get("visual_rhythm"):
        doc["warnings"] = ["Visual progression measurement unavailable; Core must not certify progression."]
    write_json(out_dir / "render.json", doc)
    return doc


def load_assets_report(path):
    return load_assets(path)
