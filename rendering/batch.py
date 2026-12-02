"""Sequential batch runner over the public ``render_storyboard`` API, plus the offline-preview profile.

Input: a JSON list of jobs (or ``{"jobs": [...]}``); each job::

    {"job_id": "01-ep-133",
     "storyboard_path": "...", "assets_path": "...", "out_dir": "...",
     "profile": "offline-preview", "aspect": "16:9",          # optional, see offline_preview_profile()
     "output": {"width": 320, "height": 180, "fps": "30/1"},  # explicit, overrides the profile
     "typography": {"font_file": "..."} | null,
     "loudness": {"target_lufs": ..., "true_peak_dbtp": ...} | null,
     "timeout_s": 180}

Relative paths resolve against the jobs file folder. Output: ``batch_report.json`` (rewritten after every
job, so a crash never loses finished results). One failing job never stops the others.

Statuses: ``rendered`` (technical QC passed) · ``qc_failed`` (rendered, a technical check failed) ·
``blocked_missing_inputs`` (exact missing paths listed; nothing rendered) · ``error`` · ``timeout``.
Acceptance is core's: every job carries ``decision: "pending_core"``.
"""

from __future__ import annotations

import json
import os
import re
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from .api import render_storyboard
from .errors import ManifestError, RenderingError, RenderTimeout
from .render import write_json

BATCH_SCHEMA = "rendering.batch_report/0.1"
JOB_KEYS = {"job_id", "storyboard_path", "assets_path", "out_dir", "profile", "aspect", "output",
            "typography", "loudness", "timeout_s", "note"}

# --- offline-preview profile -------------------------------------------------------------------------

PREVIEW_PROFILE = "offline-preview"
PREVIEW_SIZES = {"16:9": (320, 180), "9:16": (180, 320), "1:1": (256, 256), "4:5": (256, 320)}
PREVIEW_FPS = "30/1"
PREVIEW_NOTE = ("offline-preview: small, fast local preview for checking timing/text/audio placement. "
                "Size, FPS, font and loudness here are NOT the team's agreed final delivery requirements "
                "(those are open questions for core).")


class ProfileError(ManifestError):
    code = "invalid_profile"


def offline_preview_profile(aspect: str = "16:9", *, width: int | None = None, height: int | None = None,
                            fps: str | None = None, fit: str | None = None, font_file: str | None = None,
                            text: bool = False, loudness: dict | None = None) -> dict:
    """Settings for an offline preview render. Every value is visible in the result and overridable.

    ``text=True`` means captions / end cards are wanted: then ``font_file`` must be given explicitly
    (no font is assumed). ``loudness`` is passed through unchanged (None = no normalisation).
    """
    if width is None or height is None:
        if aspect not in PREVIEW_SIZES:
            raise ProfileError(f"offline-preview: unknown aspect {aspect!r}; give width and height explicitly",
                               details={"known_aspects": sorted(PREVIEW_SIZES)})
        dw, dh = PREVIEW_SIZES[aspect]
        width, height = width or dw, height or dh
    output = {"width": int(width), "height": int(height), "fps": fps or PREVIEW_FPS}
    if fit:
        output["fit"] = fit
    if font_file:
        if not Path(font_file).is_file():
            raise ProfileError(f"offline-preview: font_file not found: {font_file}", details={"font_file": str(font_file)})
        typography = {"font_file": str(font_file)}
    elif text:
        raise ProfileError("offline-preview: text was requested but no font_file was given "
                           "(pass an explicit .ttf/.otf; none is assumed)")
    else:
        typography = None
    return {"profile": PREVIEW_PROFILE, "final": False, "note": PREVIEW_NOTE, "aspect": aspect,
            "output": output, "typography": typography, "loudness": loudness}


# --- helpers -----------------------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _resolve(base: Path, p) -> Path:
    expanded=os.path.expandvars(str(p))
    if re.search(r'\$\{[A-Za-z_][A-Za-z0-9_]*\}|\$[A-Za-z_][A-Za-z0-9_]*|%[A-Za-z_][A-Za-z0-9_]*%',expanded):
        raise ProfileError('Unconfigured environment variable in batch path: '+str(p))
    q = Path(expanded).expanduser()
    return (q if q.is_absolute() else base / q).resolve()


def _media_paths(assets_path: Path) -> tuple[list[Path], list[str]]:
    """Local media files referenced by assets.json (for the missing-input pre-check). Problems with the
    manifest itself are returned as messages; the full validation is done by render_storyboard."""
    try:
        doc = json.loads(assets_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], [f"assets.json is not valid JSON: {exc}"]
    items = doc.get("assets") if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        return [], ["assets.json has no 'assets' list"]
    paths = []
    for it in items:
        uri = it.get("uri") if isinstance(it, dict) else None
        if not isinstance(uri, str) or not uri:
            continue
        u = urlparse(uri)
        if u.scheme in ("http", "https"):
            continue  # rejected later by validation with a clear error
        if u.scheme == "file":
            raw = unquote(u.path)
            if len(raw) > 2 and raw[0] == "/" and raw[2] == ":":
                raw = raw[1:]
            paths.append(Path(raw))
        else:
            q = Path(uri)
            paths.append(q if q.is_absolute() else (assets_path.parent / q))
    return [p.resolve() for p in paths], []


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _error(code: str, message: str, details=None, **extra) -> dict:
    e = {"code": code, "message": message, "details": details}
    e.update(extra)
    return e


def _settings(job: dict, sb_aspect: str | None = None) -> dict:
    """Effective render settings for one job: profile defaults, then explicit job values on top.
    The preview aspect is the job's ``aspect``, else the storyboard's, else 16:9."""
    prof = None
    if job.get("profile") is not None:
        if job["profile"] != PREVIEW_PROFILE:
            raise ProfileError(f"unknown profile {job['profile']!r} (known: {PREVIEW_PROFILE!r})")
        out = job.get("output") or {}
        typo = job.get("typography")
        prof = offline_preview_profile(job.get("aspect") or sb_aspect or "16:9", width=out.get("width"), height=out.get("height"),
                                       fps=out.get("fps"), fit=out.get("fit"),
                                       font_file=(typo or {}).get("font_file"), text=typo is not None,
                                       loudness=job.get("loudness"))
        output = prof["output"] | {k: v for k, v in out.items() if k not in prof["output"]}
        typography = None if typo is None else dict(typo) | (prof["typography"] or {})
    else:
        output = job.get("output")
        typography = job.get("typography")
    return {"profile": prof and {k: prof[k] for k in ("profile", "final", "note", "aspect")},
            "output": output, "typography": typography, "loudness": job.get("loudness"),
            "timeout_s": job.get("timeout_s")}


# --- one job -----------------------------------------------------------------------------------------

def _storyboard_aspect(sb: Path) -> str | None:
    try:
        a = json.loads(sb.read_text(encoding="utf-8")).get("aspect")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return None
    return a if isinstance(a, str) else None


def run_job(job: dict, *, base_dir: Path, out_base: Path | None = None, render=render_storyboard) -> dict:
    t0 = time.perf_counter()
    res = {"job_id": job.get("job_id") if isinstance(job, dict) else None, "status": "error",
           "decision": "pending_core", "technical_pass": None, "video_path": None, "sha256": None,
           "reports": None, "warnings": [], "failed_checks": [], "missing_inputs": [], "error": None,
           "settings": None, "artifact": None, "started_at": _now()}

    def done(status, **kw):
        res.update(kw, status=status, duration_ms=int((time.perf_counter() - t0) * 1000))
        return res

    if not isinstance(job, dict):
        return done("error", error=_error("invalid_job", "job must be a JSON object"))
    missing_keys = [k for k in ("job_id", "storyboard_path", "assets_path", "out_dir") if not job.get(k)]
    if missing_keys:
        return done("error", error=_error("invalid_job", f"job is missing {', '.join(missing_keys)}",
                                          {"missing_keys": missing_keys}))
    unknown = sorted(set(job) - JOB_KEYS)
    if unknown:
        res["warnings"].append(f"job fields ignored: {', '.join(unknown)}")

    try:
        sb = _resolve(base_dir, job["storyboard_path"])
        assets = _resolve(base_dir, job["assets_path"])
        out_dir = _resolve(out_base or base_dir, job["out_dir"])
        res["inputs"] = {"storyboard_path": str(sb), "assets_path": str(assets), "out_dir": str(out_dir)}
        effective=dict(job)
        if isinstance(job.get('typography'),dict) and job['typography'].get('font_file'):
            effective['typography']={**job['typography'],'font_file':str(_resolve(base_dir,job['typography']['font_file']))}
        res["settings"] = settings = _settings(effective, _storyboard_aspect(sb) if sb.is_file() else None)

        # 1. inputs present? (exact paths, so the producer knows what to deliver)
        missing = [str(p) for p in (sb, assets) if not p.is_file()]
        if assets.is_file():
            media, problems = _media_paths(assets)
            if problems:
                return done("error", error=_error("invalid_manifest", problems[0], problems))
            missing += [str(p) for p in media if not p.is_file()]
        if missing:
            return done("blocked_missing_inputs", missing_inputs=missing,
                        error=_error("missing_inputs", f"{len(missing)} input file(s) missing", missing))

        # 2. never overwrite sources or earlier results
        for src in {sb.parent, assets.parent}:
            if out_dir == src or _inside(src, out_dir):
                return done("error", error=_error("unsafe_out_dir", "out_dir would contain the source inputs",
                                                  {"out_dir": str(out_dir), "source_dir": str(src)}))
        if out_dir.exists() and any(out_dir.iterdir()):
            return done("error", error=_error("out_dir_not_empty",
                                              "out_dir already has files; refusing to overwrite earlier results",
                                              {"out_dir": str(out_dir)}))

        # 3. render through the public API only
        art = render(storyboard=sb, assets=assets, out_dir=out_dir, timeout_s=settings["timeout_s"],
                     output=settings["output"], loudness=settings["loudness"], typography=settings["typography"])
        d = art.to_dict()
        qc = d["qc"]
        warnings = res["warnings"] + list(d.get("warnings") or []) + list(qc.get("warnings") or [])
        return done("rendered" if qc["technical_pass"] else "qc_failed",
                    technical_pass=bool(qc["technical_pass"]), video_path=d["video_path"], sha256=d["sha256"],
                    reports=d["reports"], warnings=warnings, failed_checks=qc.get("failed_checks") or [],
                    decision=qc.get("decision", "pending_core"),
                    artifact={k: d.get(k) for k in ("render_id", "timeline_id", "brief_id", "duration_s",
                                                    "expected_duration_s", "frames", "width", "height", "fps",
                                                    "video_codec", "audio_codec", "audio_mode", "size_bytes")}
                    | {"loudness": qc.get("loudness")})
    except RenderTimeout as exc:
        return done("timeout", error=exc.to_dict())
    except RenderingError as exc:
        return done("error", error=exc.to_dict())
    except Exception as exc:  # keep the batch going; report what happened
        tb = traceback.extract_tb(exc.__traceback__)
        where = f"{Path(tb[-1].filename).name}:{tb[-1].lineno}" if tb else None
        return done("error", error=_error("internal_error", f"{type(exc).__name__}: {exc}", {"where": where}))


# --- batch -------------------------------------------------------------------------------------------

def load_jobs(path) -> tuple[list, Path]:
    path = Path(path).resolve()
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot read jobs file {path.name}: {exc}") from exc
    jobs = doc.get("jobs") if isinstance(doc, dict) else doc
    if not isinstance(jobs, list):
        raise ManifestError("jobs file must be a JSON list of jobs or {\"jobs\": [...]}")
    return jobs, path.parent


def run_batch(jobs: list, *, report_path, base_dir=None, out_base=None, render=render_storyboard) -> dict:
    """Run jobs one after another; write ``report_path`` after each job. Returns the report dict.

    Input paths resolve against ``base_dir`` (default: the report folder); relative ``out_dir`` against
    ``out_base`` when given (so the same jobs file can be re-run into a fresh folder)."""
    report_path = Path(report_path).resolve()
    base_dir = Path(base_dir or report_path.parent).resolve()
    out_base = Path(out_base).resolve() if out_base else None
    t0 = time.perf_counter()
    report = {"schema": BATCH_SCHEMA, "started_at": _now(), "base_dir": str(base_dir),
              "out_base": str(out_base) if out_base else None, "finished_at": None, "duration_ms": None,
              "decision": "pending_core",
              "note": "technical rendering results only; acceptance and creative judgement belong to core",
              "summary": {}, "jobs": []}
    seen_ids, seen_out = set(), set()
    for job in jobs:
        jid = job.get("job_id") if isinstance(job, dict) else None
        out = _resolve(out_base or base_dir, job["out_dir"]) if isinstance(job, dict) and job.get("out_dir") else None
        if jid in seen_ids or (out is not None and out in seen_out):
            r = {"job_id": jid, "status": "error", "decision": "pending_core", "technical_pass": None,
                 "video_path": None, "sha256": None, "reports": None, "warnings": [], "missing_inputs": [],
                 "duration_ms": 0, "error": _error("duplicate_job", "job_id or out_dir already used in this batch",
                                                   {"job_id": jid, "out_dir": str(out) if out else None})}
        else:
            r = run_job(job, base_dir=base_dir, out_base=out_base, render=render)
        seen_ids.add(jid)
        if out is not None:
            seen_out.add(out)
        report["jobs"].append(r)
        _finish(report, t0)
        write_json(report_path, report)
    _finish(report, t0)
    write_json(report_path, report)
    return report


def _finish(report: dict, t0: float) -> None:
    counts: dict[str, int] = {}
    for j in report["jobs"]:
        counts[j["status"]] = counts.get(j["status"], 0) + 1
    report["summary"] = {"total": len(report["jobs"]), **counts}
    report["finished_at"] = _now()
    report["duration_ms"] = int((time.perf_counter() - t0) * 1000)
