"""Loading and validating assets.json.

Checks per asset: required fields, file exists, SHA-256, decodability and actual
metadata (ffprobe). Actual metadata always wins over declared values; mismatches are
reported as warnings so core can see them.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from . import SCHEMA_VERSION
from .errors import ManifestError, ProbeError
from .probe import MediaInfo, decode_errors, probe
from .probe_cache import AssetChangedDuringProbe, probe_source
from .rational import fmt_decimal, fps_str, to_fraction
from .tools import have_ffmpeg

KINDS = ("image", "video", "audio")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]+://")


@dataclass
class ResolvedAsset:
    asset_id: str
    kind: str
    uri: str
    path: Path
    shot_id: str | None = None
    sha256: str | None = None
    width: int | None = None
    height: int | None = None
    fps: Fraction | None = None
    duration: Fraction | None = None
    has_video: bool = False
    has_audio: bool = False
    audio_duration: Fraction | None = None
    audio_video_start_delta: Fraction | None = None
    probed: bool = False
    extra: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "asset_id": self.asset_id,
            "shot_id": self.shot_id,
            "kind": self.kind,
            "uri": self.uri,
            "path": str(self.path),
            "sha256": self.sha256,
            "width": self.width,
            "height": self.height,
            "fps": fps_str(self.fps) if self.fps else None,
            "duration_s": fmt_decimal(self.duration) if self.duration is not None else None,
            "has_video": self.has_video,
            "has_audio": self.has_audio,
            "probed": self.probed,
            "probe_reused": self.extra.get('probe_reused', False),
            "color_policy": self.extra.get('color_policy'),
        }


@dataclass
class AssetReport:
    manifest_path: Path | None
    brief_id: str | None
    assets: dict[str, ResolvedAsset]
    order: list[str]
    issues: list[dict]

    @property
    def ok(self) -> bool:
        return not any(i["level"] == "error" for i in self.issues)

    def errors(self) -> list[dict]:
        return [i for i in self.issues if i["level"] == "error"]

    def to_json(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "manifest": str(self.manifest_path) if self.manifest_path else None,
            "brief_id": self.brief_id,
            "ok": self.ok,
            "issues": self.issues,
            "assets": [self.assets[a].to_json() for a in self.order if a in self.assets],
        }


def resolve_uri(uri: str, base_dir: Path) -> Path:
    """Local paths are relative to the manifest directory; file:// URIs are absolute."""
    if uri.lower().startswith("file://"):
        parsed = urlparse(uri)
        raw = url2pathname(unquote(parsed.path))
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            raw = f"//{parsed.netloc}{raw}"
        return Path(raw).resolve()
    if _SCHEME.match(uri):
        raise ManifestError(
            f"unsupported URI scheme in {uri!r}: P0 renders local files only "
            "(remote assets must be downloaded by the producing agent)"
        )
    p = Path(uri)
    if not p.is_absolute():
        p = base_dir / p
    return p.resolve()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _issue(issues, level, code, message, asset_id=None, **extra):
    item = {"level": level, "code": code, "asset_id": asset_id, "message": message}
    item.update(extra)
    issues.append(item)


def _declared_number(value, cast):
    if value is None:
        return None
    try:
        return cast(value)
    except Exception:  # noqa: BLE001 - reported by caller as invalid
        raise ValueError(value)


def validate_assets(
    manifest: dict,
    base_dir: Path,
    *,
    manifest_path: Path | None = None,
    use_probe: bool | None = None,
    decode: bool = True,
) -> AssetReport:
    issues: list[dict] = []
    if not isinstance(manifest, dict):
        raise ManifestError("assets manifest must be a JSON object")
    if str(manifest.get("schema_version")) != SCHEMA_VERSION:
        _issue(issues, "warning", "schema_version",
               f"assets.json schema_version {manifest.get('schema_version')!r}, renderer expects {SCHEMA_VERSION!r}")
    entries = manifest.get("assets")
    if not isinstance(entries, list):
        raise ManifestError("assets manifest needs an 'assets' list")
    if use_probe is None:
        use_probe = have_ffmpeg()
    if not use_probe:
        _issue(issues, "warning", "not_probed",
               "ffmpeg/ffprobe unavailable: metadata is taken from the manifest and not verified")

    assets: dict[str, ResolvedAsset] = {}
    order: list[str] = []
    # One validation invocation only: same checker implementation and measured source bytes.
    probe_cache = {}
    for idx, raw in enumerate(entries):
        if not isinstance(raw, dict):
            _issue(issues, "error", "invalid_entry", f"assets[{idx}] is not an object")
            continue
        aid = raw.get("asset_id")
        if not isinstance(aid, str) or not aid:
            _issue(issues, "error", "missing_field", f"assets[{idx}] has no asset_id")
            continue
        if aid in assets:
            _issue(issues, "error", "duplicate_asset_id", f"duplicate asset_id {aid!r}", aid)
            continue
        kind = raw.get("kind")
        if kind not in KINDS:
            _issue(issues, "error", "invalid_kind", f"kind must be one of {KINDS}, got {kind!r}", aid)
            continue
        uri = raw.get("uri")
        if not isinstance(uri, str) or not uri:
            _issue(issues, "error", "missing_field", "asset has no uri", aid)
            continue
        try:
            path = resolve_uri(uri, base_dir)
        except ManifestError as exc:
            _issue(issues, "error", "unsupported_uri", str(exc), aid)
            continue

        asset = ResolvedAsset(asset_id=aid, kind=kind, uri=uri, path=path,
                              shot_id=raw.get("shot_id"),
                              extra={k: raw.get(k) for k in ("model", "seed", "fal_request_id", "motion_graphic") if k in raw})
        try:
            asset.width = _declared_number(raw.get("width"), int)
            asset.height = _declared_number(raw.get("height"), int)
            asset.fps = to_fraction(raw["fps"]) if raw.get("fps") is not None else None
            asset.duration = to_fraction(raw["duration_s"]) if raw.get("duration_s") is not None else None
        except Exception:  # noqa: BLE001
            _issue(issues, "warning", "invalid_declared_metadata",
                   "declared width/height/fps/duration_s could not be parsed; ignored", aid)
            asset.width = asset.height = asset.fps = asset.duration = None
        declared = (asset.width, asset.height, asset.fps, asset.duration)
        asset.has_video = kind in ("image", "video")
        asset.has_audio = kind == "audio"
        assets[aid] = asset
        order.append(aid)

        if not path.is_file():
            _issue(issues, "error", "missing_file", f"file not found: {path}", aid)
            continue

        actual_sha = sha256_file(path)
        declared_sha = raw.get("sha256")
        if declared_sha:
            if str(declared_sha).lower() != actual_sha:
                _issue(issues, "error", "sha256_mismatch", "file content does not match declared sha256", aid,
                       expected=str(declared_sha).lower(), actual=actual_sha)
        else:
            _issue(issues, "warning", "sha256_not_declared", "sha256 missing in manifest; computed locally", aid)
        asset.sha256 = actual_sha

        if not use_probe:
            continue
        try:
            info, errs, reused = probe_source(
                path, actual_sha, cache=probe_cache, probe=probe, decode_errors=decode_errors,
                hash_file=sha256_file, decode=decode)
        except AssetChangedDuringProbe as exc:
            _issue(issues, "error", "asset_changed_during_verification", str(exc), aid)
            continue
        except ProbeError as exc:
            _issue(issues, "error", "probe_failed", str(exc), aid)
            continue
        asset.probed = True
        asset.extra['probe_reused'] = reused
        asset.extra['pix_fmt'] = info.pix_fmt
        if info.noncanonical_display_geometry:
            asset.extra['noncanonical_display_geometry']=True
        if info.has_video:
            from .color import input_policy
            try:
                asset.extra['color_policy']=input_policy(info,asset.kind)
                if asset.extra['color_policy']['state']=='ASSUMED_SDR_UNTAGGED':
                    _issue(issues,'warning','color_profile_assumed',asset.extra['color_policy']['limitation'],aid)
            except ValueError as exc:
                _issue(issues,'error','unsupported_color_profile',str(exc),aid)
        _check_kind(info, asset, issues)
        _merge_actual(info, asset, declared, issues)
        if errs:
            _issue(issues, "error", "decode_failed", "file does not decode cleanly", aid, ffmpeg=errs[:10])

    return AssetReport(manifest_path=manifest_path, brief_id=manifest.get("brief_id"),
                       assets=assets, order=order, issues=issues)


def _check_kind(info: MediaInfo, asset: ResolvedAsset, issues):
    aid = asset.asset_id
    if asset.kind == "image" and not (info.has_video and info.is_still):
        _issue(issues, "error", "kind_mismatch", "declared image but file is not a still picture", aid)
    if asset.kind == "video":
        if not info.has_video or info.is_still:
            _issue(issues, "error", "kind_mismatch", "declared video but file has no moving video stream", aid)
        elif not info.duration:
            _issue(issues, "error", "unknown_duration", "video duration could not be determined", aid)
    if asset.kind == "audio":
        if not info.has_audio:
            _issue(issues, "error", "kind_mismatch", "declared audio but file has no audio stream", aid)
        elif not info.duration:
            _issue(issues, "error", "unknown_duration", "audio duration could not be determined", aid)


def _merge_actual(info: MediaInfo, asset: ResolvedAsset, declared, issues):
    aid = asset.asset_id
    d_w, d_h, d_fps, d_dur = declared
    if asset.kind in ("image", "video"):
        if d_w is not None and d_w != info.width or d_h is not None and d_h != info.height:
            _issue(issues, "warning", "metadata_mismatch",
                   f"declared {d_w}x{d_h}, actual {info.width}x{info.height}", aid)
        asset.width, asset.height = info.width, info.height
    if asset.kind == "video":
        if d_fps is not None and info.fps and d_fps != info.fps and abs(d_fps - info.fps) > Fraction(1, 100):
            _issue(issues, "warning", "metadata_mismatch",
                   f"declared fps {fps_str(d_fps)}, actual {fps_str(info.fps)}", aid)
        asset.fps = info.fps
    if asset.kind in ("video", "audio"):
        tol = (1 / info.fps) if info.fps else Fraction(1, 20)
        if d_dur is not None and info.duration is not None and abs(d_dur - info.duration) > tol:
            _issue(issues, "warning", "metadata_mismatch",
                   f"declared duration {fmt_decimal(d_dur)}s, actual {fmt_decimal(info.duration)}s", aid)
        asset.duration = info.duration
    asset.has_video = info.has_video
    asset.has_audio = info.has_audio
    asset.audio_duration = info.audio_duration
    asset.audio_video_start_delta = info.audio_video_start_delta


def load_assets(path: Path | str, **kwargs) -> AssetReport:
    path = Path(path).resolve()
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ManifestError(f"assets manifest not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"assets manifest is not valid JSON: {exc}") from exc
    return validate_assets(manifest, path.parent, manifest_path=path, **kwargs)
