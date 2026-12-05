"""Composite an edited project and export it through rendering.render_storyboard.

Compositing rule (guarantees that an un-edited project reproduces the source exactly):
  out = source frame
  out[R] = clean plate, where R = removal masks of the CHANGED object layers
  then, in z order: unchanged visible layers repaint their source pixels; changed visible layers are
  drawn with their transform / replacement.
A hidden or replaced background starts from black / the replacement instead, with every visible object
drawn on top.
"""

from __future__ import annotations

import json
import os
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from rendering import render_storyboard

from .background import removal_masks
from .media import read_video, sha256_file, write_video
from .project import is_changed, load_masks, materialize

SYSTEM_FONTS = [os.environ.get("SLON_FONT", ""), "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]


class ProjectMedia:
    """Lazy-loaded frames/masks of one project directory (work resolution)."""

    def __init__(self, project_dir: Path, project: dict):
        self.dir, self.p = Path(project_dir), project
        self._src = self._plate = None
        self._masks: dict[str, np.ndarray] = {}
        self._repl: dict[str, np.ndarray] = {}

    def _path(self, uri: str) -> Path:
        q = Path(uri)
        return q if q.is_absolute() else self.dir / q

    @property
    def source(self) -> np.ndarray:
        if self._src is None:
            w = self.p["work"]
            self._src, _ = read_video(self._path(self.p["source"]["decompose_input_uri"]), max_side=w["max_side"])
        return self._src

    @property
    def plate(self) -> np.ndarray:
        if self._plate is None:
            bg = next(l for l in self.p["layers"] if l["kind"] == "background")
            self._plate, _ = read_video(self._path(bg["media"]["plate_uri"]), max_side=self.p["work"]["max_side"])
        return self._plate

    def masks(self, layer: dict) -> np.ndarray:
        lid = layer["layer_id"]
        if lid not in self._masks:
            self._masks[lid] = load_masks(self.dir / "masks" / layer["masks"]["uri"])
        return self._masks[lid]

    def replacement(self, uri: str, size: tuple[int, int], frames: int) -> np.ndarray:
        """(T, H, W, 4) RGBA of a replacement image/video, resized to ``size`` (cover)."""
        key = f"{uri}|{size}"
        if key not in self._repl:
            path = self._path(uri)
            if not path.is_file():
                raise FileNotFoundError(f"replacement asset not found: {path}")
            img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if img is not None:
                if img.ndim == 2:
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
                elif img.shape[2] == 3:
                    img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
                rgba = cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)[None]
            else:
                vid, _ = read_video(path, max_side=max(size))
                rgba = np.concatenate([vid, np.full(vid.shape[:3] + (1,), 255, np.uint8)], axis=3)
            self._repl[key] = rgba
        return self._repl[key]


def _fit(rgba: np.ndarray, box: tuple[int, int, int, int], canvas: tuple[int, int], fit: str) -> np.ndarray:
    x, y, w, h = box
    ih, iw = rgba.shape[:2]
    s = (min if fit == "contain" else max)(w / iw, h / ih)
    nw, nh = max(1, round(iw * s)), max(1, round(ih * s))
    small = cv2.resize(rgba, (nw, nh), interpolation=cv2.INTER_AREA)
    out = np.zeros((canvas[1], canvas[0], 4), np.uint8)
    ox, oy = x + (w - nw) // 2, y + (h - nh) // 2
    x0, y0, x1, y1 = max(ox, 0), max(oy, 0), min(ox + nw, canvas[0]), min(oy + nh, canvas[1])
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = small[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    return out


def _over(dst: np.ndarray, rgb: np.ndarray, alpha: np.ndarray) -> None:
    a = alpha.astype(np.float32)[..., None] / 255.0
    np.copyto(dst, (rgb.astype(np.float32) * a + dst.astype(np.float32) * (1 - a) + 0.5).astype(np.uint8))


def _draw_changed(out, layer, t, media: ProjectMedia, src_frame, px_scale):
    m = media.masks(layer)[t]
    if not m.any():
        return
    h, w = m.shape
    ys, xs = np.nonzero(m)
    box = (int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))
    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
    if layer.get("replacement"):
        r = media.replacement(layer["replacement"]["asset_uri"], (box[2], box[3]), len(media.source))
        rgba = _fit(r[min(t, len(r) - 1)], box, (w, h), layer["replacement"].get("fit", "contain"))
        rgb, alpha = rgba[..., :3], rgba[..., 3]
    else:
        rgb = src_frame
        alpha = cv2.GaussianBlur(m.astype(np.uint8) * 255, (3, 3), 0)
        alpha[m] = 255
    tr = layer["transform"]
    M = cv2.getRotationMatrix2D((cx, cy), -tr["rotation_deg"], tr["scale"])
    M[0, 2] += tr["dx"] * px_scale
    M[1, 2] += tr["dy"] * px_scale
    identity = np.allclose(M, [[1, 0, 0], [0, 1, 0]])
    if not identity:
        rgb = cv2.warpAffine(rgb, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        alpha = cv2.warpAffine(alpha, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    _over(out, rgb, alpha)


def composite(project_dir: Path, project: dict | None = None, *, cursor: int | None = None,
              media: ProjectMedia | None = None) -> np.ndarray:
    from .project import load_project
    project = project or load_project(project_dir)
    media = media or ProjectMedia(project_dir, project)
    state = materialize(project, cursor)
    src = media.source
    t_count = len(src)
    px_scale = project["work"]["width"] / project["source"]["width"]   # transforms are in source pixels
    bg = next(l for l in state["layers"] if l["kind"] == "background")
    objs = [l for l in state["layers"] if l["kind"] == "object"]
    changed = [l for l in objs if is_changed(l)]
    bg_changed = is_changed(bg)
    if not changed and not bg_changed:
        return src.copy()
    dilate = project["decomposition"]["background"]["dilate_px"]
    if not objs and not bg_changed:
        return src.copy()
    R = removal_masks([media.masks(l) for l in changed], dilate) if changed and not bg_changed else None
    out = np.empty_like(src)
    for t in range(t_count):
        if bg_changed:
            if bg.get("visible", True) and bg.get("replacement"):
                h, w = src.shape[1:3]
                r = media.replacement(bg["replacement"]["asset_uri"], (w, h), t_count)
                frame = _fit(r[min(t, len(r) - 1)], (0, 0, w, h), (w, h), "cover")[..., :3]
            elif bg.get("visible", True):
                frame = media.plate[t].copy()
            else:
                frame = np.zeros_like(src[t])
        else:
            frame = src[t].copy()
            if R is not None:
                frame[R[t]] = media.plate[t][R[t]]
        for l in objs:
            if l.get("deleted") or not l.get("visible", True):
                continue
            if is_changed(l):
                _draw_changed(frame, l, t, media, src[t], px_scale)
            elif bg_changed or R is not None:
                m = media.masks(l)[t]
                frame[m] = src[t][m]
        out[t] = frame
    return out


def _font(explicit: str | None) -> str | None:
    for f in [explicit or ""] + SYSTEM_FONTS:
        if f and Path(f).is_file():
            return f
    return None


def export(project_dir: Path, out_dir: Path, *, project: dict | None = None, font_file: str | None = None,
           loudness: dict | None = None, timeout_s: float | None = 600) -> dict:
    """Composite the current edit state and render the final MP4 (text + audio tracks re-applied) with
    rendering.render_storyboard. Returns a summary with the RenderArtifact dict."""
    from .project import load_project
    project_dir, out_dir = Path(project_dir).resolve(), Path(out_dir).resolve()
    project = project or load_project(project_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"export out_dir not empty: {out_dir}")
    out_dir.mkdir(parents=True)
    media = ProjectMedia(project_dir, project)
    frames = composite(project_dir, project, media=media)
    fps = Fraction(project["canvas"]["fps"])
    visual = write_video(out_dir / "edited_visual.mp4", frames, fps, crf=10)
    state = materialize(project)
    t_count = len(frames)

    def sec(ticks):
        return float(Fraction(ticks) / fps)

    assets = [{"asset_id": "edited", "kind": "video", "uri": visual.name, "sha256": sha256_file(visual)}]
    texts = [t for t in state["tracks"]["text"] if t.get("visible", True)]
    bounds = sorted({0, t_count} | {min(max(0, t[k]), t_count) for t in texts for k in ("start_frame", "end_frame")})
    shots = []
    for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
        if b <= a:
            continue
        shot = {"shot_id": f"seg{i:02d}", "duration_s": sec(b) - sec(a), "asset_id": "edited",
                "source_in_s": sec(a), "fit": "cover"}
        cover = [t for t in texts if t["start_frame"] <= a and t["end_frame"] >= b]
        if cover:
            shot["on_screen_text"] = cover[0]["text"]
            shot["text_position"] = "center" if cover[0].get("role") == "end_card" else cover[0].get("position") or "bottom"
        shots.append(shot)
    audio: dict = {"on_missing": "silence"}
    for tr in state["tracks"]["audio"]:
        if tr.get("muted") or not tr.get("visible", True):
            continue
        path = Path(tr["asset_uri"])
        path = path if path.is_absolute() else project_dir / path
        aid = tr["track_id"]
        assets.append({"asset_id": aid, "kind": "audio", "uri": path.as_uri(), "sha256": tr["sha256"]})
        if tr["role"] in ("music", "original"):
            if "music" in audio:
                continue  # one bed track in rendering 0.x
            audio["music"] = {"asset_id": aid, **tr.get("params", {})}
        elif tr["role"] == "voiceover":
            audio.setdefault("voiceover", []).append({"asset_id": aid, **tr.get("params", {})})
    if project["tracks"].get("ducking") and "voiceover" in audio:
        audio["ducking"] = project["tracks"]["ducking"]
    sb = {"brief_id": project["source"].get("brief_id"), "storyboard_id": f"{project['project_id']}-r{project['revision']}",
          "output": {"width": project["source"]["width"], "height": project["source"]["height"],
                     "fps": project["canvas"]["fps"], "fit": "cover"},
          "shots": shots, "audio": audio}
    (out_dir / "storyboard.json").write_text(json.dumps(sb, indent=1), encoding="utf-8")
    (out_dir / "assets.json").write_text(json.dumps({"schema": "0.1", "assets": assets}, indent=1), encoding="utf-8")
    font = _font(font_file)
    art = render_storyboard(storyboard=out_dir / "storyboard.json", assets=out_dir / "assets.json",
                            out_dir=out_dir / "render", timeout_s=timeout_s, loudness=loudness,
                            typography={"font_file": font} if (texts and font) else None)
    d = art.to_dict()
    summary = {"project_id": project["project_id"], "revision": project["revision"], "cursor": project["edits"]["cursor"],
               "edited_visual": str(visual), "final_video": d["video_path"], "sha256": d["sha256"],
               "technical_pass": d["qc"]["technical_pass"], "failed_checks": d["qc"]["failed_checks"],
               "decision": "pending_core", "artifact": d}
    (out_dir / "export.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return summary
