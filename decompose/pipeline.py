"""Generated video -> editable layer project, fully automatic.

Entry points:
  decompose_video(video, out_dir)          any local MP4; its audio becomes an independent track
  decompose_render(render_dir, out_dir)    a rendering/ output (timeline.json): decomposes a TEXT-FREE,
                                           audio-free re-render of the same timeline, and keeps captions,
                                           music and VO as separate tracks
  auto_decompose(obj, out_dir)             hook for "after generation": accepts a RenderArtifact dict,
                                           a Candidate (or its dict), a render dir or a video path
"""

from __future__ import annotations

import copy
import json
import time
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from rendering.api import render_timeline_file

from .background import reconstruct
from .discover import Discovery, LocalDiscoverer
from .media import extract_audio, frames_digest, read_video, sha256_file, write_rgba_webm, write_video
from .project import IDENTITY, SCHEMA, bbox_track, save_masks, save_project, stable_id

VERSION = "0.1.0"


def _guard(fn):
    """Never leave a half-written project behind: remove the out_dir this call created if it fails."""
    import functools
    import shutil

    @functools.wraps(fn)
    def run(src, out_dir, *a, **kw):
        out = Path(out_dir).resolve()
        existed = out.exists()
        try:
            return fn(src, out_dir, *a, **kw)
        except BaseException:
            if not existed and out.exists():
                shutil.rmtree(out, ignore_errors=True)
            raise
    return run


def _prepare_out(out_dir: Path) -> Path:
    out_dir = Path(out_dir).resolve()
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"decomposition out_dir not empty (never overwritten): {out_dir}")
    (out_dir / "masks").mkdir(parents=True)
    (out_dir / "media").mkdir()
    return out_dir


def detect_cuts(frames: np.ndarray) -> list[tuple[int, int]]:
    """Hard cuts in a bare video: a frame difference far above the clip's typical motion."""
    small = np.stack([cv2.resize(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
                      for f in frames]).astype(np.float32)
    d = np.abs(np.diff(small, axis=0)).mean(axis=(1, 2))
    thr = max(25.0, 6 * float(np.median(d))) if len(d) else 25.0
    cuts = [0] + [i + 1 for i, v in enumerate(d) if v > thr] + [len(frames)]
    return [(a, b) for a, b in zip(cuts, cuts[1:]) if b > a]


def _build(video: Path, out_dir: Path, *, discoverer, max_side: int, previews: bool, text_tracks: list,
           audio_tracks: list, ducking, source_meta: dict, steps: list, segments=None) -> dict:
    t0 = time.perf_counter()
    src_sha = sha256_file(video)
    frames, info = read_video(video, max_side=max_side)
    t_count, h, w, _ = frames.shape
    if segments is None:
        segments = [{"start": a, "end": b, "kind": "video"} for a, b in detect_cuts(frames)]
    steps.append({"name": "decompose.decode", "duration_ms": int((time.perf_counter() - t0) * 1000),
                  "outputs": {"frames": t_count, "work_size": [w, h], "segments": len(segments)}})

    plate_frames = frames.copy()
    found, seg_report, cost, warnings = [], [], 0.0, []
    for si, seg in enumerate(segments):
        a, b = seg["start"], min(seg["end"], t_count)
        rep = {"index": si, "start_frame": a, "end_frame": b, "kind": seg.get("kind", "video"),
               "shot_id": seg.get("shot_id"), "objects": 0}
        seg_report.append(rep)
        if b - a < 8 or seg.get("kind") == "card":
            rep["skipped"] = "card or shorter than 8 frames"
            continue
        t1 = time.perf_counter()
        disc: Discovery = discoverer.discover(frames[a:b], video_path=video, frame_range=(a, b))
        cost += disc.cost_usd
        steps.append({"name": "decompose.discover", "segment": si, "duration_ms": int((time.perf_counter() - t1) * 1000),
                      "tool_calls": disc.tool_calls, "outputs": {"objects": len(disc.objects)}})
        rep["objects"] = len(disc.objects)
        rep["camera_inlier_ratio"] = round(float(np.mean(disc.camera.inlier_ratio)), 3)
        if not disc.objects:
            continue
        t2 = time.perf_counter()
        plate = reconstruct(frames[a:b], disc.camera, [o.masks for o in disc.objects])
        plate_frames[a:b] = plate.frames
        rep["background"] = plate.stats
        steps.append({"name": "decompose.background", "segment": si,
                      "duration_ms": int((time.perf_counter() - t2) * 1000), "outputs": plate.stats})
        for o in disc.objects:
            full = np.zeros((t_count, h, w), bool)
            full[a:b] = o.masks
            found.append((si, o, full))
    if not found:
        warnings.append("no editable objects found (decomposer abstained); background, text and audio stay editable")
    plate_path = write_video(out_dir / "media" / "background_plate.mp4", plate_frames, info.fps, crf=12)
    fills = [r["background"] for r in seg_report if r.get("background")]
    tot = sum(f["removal_px"] for f in fills) or 1
    recon = {"method": "per shot: camera-compensated masked temporal median + Telea inpaint in canvas space",
             "dilate_px": 6,
             "temporal_fill_ratio": round(sum(f["temporal_fill_ratio"] * f["removal_px"] for f in fills) / tot, 4) if fills else None,
             "spatial_fill_ratio": round(sum(f["spatial_fill_ratio"] * f["removal_px"] for f in fills) / tot, 4) if fills else None}
    layers = [{
        "layer_id": stable_id("bg", src_sha), "kind": "background", "name": "Background", "role": "background",
        "z": 0, "visible": True, "locked": False, "deleted": False, "transform": dict(IDENTITY), "replacement": None,
        "media": {"plate_uri": "media/background_plate.mp4", "sha256": sha256_file(plate_path)},
        "reconstruction": recon,
    }]
    t3 = time.perf_counter()
    found.sort(key=lambda x: (x[0], -x[1].score))
    for i, (si, o, masks) in enumerate(found):
        lid = stable_id("obj", src_sha, si, o.method, o.prompt or o.role, i)
        mask_meta = save_masks(out_dir / "masks" / f"{lid}.npz", masks)
        layer = {
            "layer_id": lid, "kind": "object", "name": o.label if len(segments) == 1 else f"{o.label} (shot {si + 1})",
            "role": o.role, "segment": si, "z": 10 + (len(found) - i) * 10,
            "frame_range": [segments[si]["start"], min(segments[si]["end"], t_count)],
            "visible": True, "locked": False, "deleted": False, "transform": dict(IDENTITY), "replacement": None,
            "discovery": {"method": o.method, "score": o.score, "prompt": o.prompt, **o.extra},
            "masks": mask_meta, "track": bbox_track(masks), "media": {},
        }
        if previews:
            rgba = np.concatenate([frames, (masks[..., None] * 255).astype(np.uint8)], axis=3)
            write_rgba_webm(out_dir / "media" / f"{lid}.webm", rgba, info.fps)
            layer["media"]["rgba_uri"] = f"media/{lid}.webm"
        layers.append(layer)
    steps.append({"name": "decompose.layers", "duration_ms": int((time.perf_counter() - t3) * 1000),
                  "outputs": {"layers": len(layers)}})

    fps_s = f"{info.fps.numerator}/{info.fps.denominator}"
    project = {
        "schema": SCHEMA, "project_id": stable_id("prj", src_sha, discoverer.name), "revision": 0,
        "created_by": f"decompose {VERSION}",
        "source": {**source_meta, "sha256": src_sha, "width": info.width, "height": info.height,
                   "fps": fps_s, "frame_count": info.frame_count, "duration_s": round(info.duration_s, 6)},
        "work": {"width": w, "height": h, "max_side": max_side, "frames_sha256": frames_digest(frames)},
        "canvas": {"width": w, "height": h, "fps": fps_s, "frame_count": t_count,
                   "units": {"transform": "source_px", "masks": "work_px"}},
        "layers": layers,
        "tracks": {"text": text_tracks, "audio": audio_tracks, "ducking": ducking},
        "edits": {"history": [], "cursor": 0},
        "decomposition": {"discoverer": discoverer.name, "cost_usd": cost, "segments": seg_report,
                          "background": {"dilate_px": 6}, "warnings": warnings, "trace": steps},
    }
    if sha256_file(video) != src_sha:
        raise RuntimeError("source video changed during decomposition")
    project["decomposition"]["source_unchanged"] = True
    save_project(out_dir, project)
    return project


@_guard
def decompose_video(video, out_dir, *, discoverer=None, max_side: int = 960, previews: bool = True,
                    source_meta: dict | None = None) -> dict:
    video = Path(video).resolve()
    out_dir = _prepare_out(out_dir)
    audio_tracks = []
    wav = extract_audio(video, out_dir / "media" / "original_audio.wav")
    if wav:
        audio_tracks.append({"track_id": stable_id("aud", sha256_file(video), "original"), "role": "original",
                             "name": "Original audio", "asset_uri": "media/original_audio.wav",
                             "sha256": sha256_file(wav), "visible": True, "muted": False, "locked": False,
                             "params": {"gain_db": 0.0, "loop": False}})
    meta = {"video_uri": str(video), "decompose_input_uri": str(video), **(source_meta or {})}
    return _build(video, out_dir, discoverer=discoverer or LocalDiscoverer(), max_side=max_side,
                  previews=previews, text_tracks=[], audio_tracks=audio_tracks, ducking=None,
                  source_meta=meta, steps=[])


@_guard
def decompose_render(render_dir, out_dir, *, discoverer=None, max_side: int = 960, previews: bool = True) -> dict:
    """Decompose a rendering/ output. The video analysed is the same timeline re-rendered without text and
    audio, so captions never become 'objects' and stay editable as text tracks."""
    render_dir = Path(render_dir).resolve()
    tl_path = render_dir / "timeline.json"
    rj = render_dir / "render.json"
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    out_dir = _prepare_out(out_dir)
    fps = Fraction(tl["fps"])
    clean = copy.deepcopy(tl)
    clean["text"] = None
    clean["dropped_text"] = []
    clean["audio"] = {**clean["audio"], "mode": "none", "tracks": [], "ducking": None}
    # A deliberately derived timeline gets its own content id; every referenced asset hash is still verified.
    from rendering.timeline import timeline_id
    clean["timeline_id"] = timeline_id(clean)
    t0 = time.perf_counter()
    doc = render_timeline_file(timeline=clean, out_dir=out_dir / "media" / "clean_render", timeout_s=600)
    clean_video = out_dir / "media" / "clean_render" / doc["uri"]
    steps = [{"name": "decompose.clean_render", "duration_ms": int((time.perf_counter() - t0) * 1000),
              "tool_calls": [c for s in doc["trace"]["steps"] for c in s.get("tool_calls", [])],
              "outputs": {"video": str(clean_video), "technical_pass": doc["qc"]["technical_pass"]}}]

    text_tracks = []
    for it in (tl.get("text") or {}).get("items", []):
        text_tracks.append({"track_id": stable_id("txt", tl["timeline_id"], it["id"]), "role": it["role"],
                            "text": it["text"], "position": it.get("position") or "bottom",
                            "start_frame": it["start_tick"], "end_frame": it["end_tick"], "shot_id": it.get("shot_id"),
                            "visible": True, "locked": False})
    for d in tl.get("dropped_text") or []:
        text_tracks.append({"track_id": stable_id("txt", tl["timeline_id"], d["shot_id"]), "role": "caption",
                            "text": d["text"], "position": "bottom", "shot_id": d["shot_id"], "visible": True,
                            "locked": False, **_shot_range(tl, d["shot_id"])})
    audio_tracks, ducking = [], None
    for tr in tl["audio"].get("tracks", []):
        a = tr["asset"]
        params = {"gain_db": tr["gain_db"]}
        if tr["role"] == "music":
            params.update({"source_in_s": float(Fraction(tr["source_in_ticks"]) / fps), "loop": tr["loop"],
                           "fade_in_s": float(Fraction(tr["fade_in_ticks"]) / fps),
                           "fade_out_s": float(Fraction(tr["fade_out_ticks"]) / fps)})
        else:
            params["start_s"] = float(Fraction(tr["timeline_in"]) / fps)
        audio_tracks.append({"track_id": stable_id("aud", tl["timeline_id"], a["asset_id"], tr["role"]),
                             "role": tr["role"], "name": a["asset_id"], "asset_uri": a["path"], "sha256": a["sha256"],
                             "visible": True, "muted": False, "locked": False, "params": params})
    dk = tl["audio"].get("ducking")
    if dk:
        ducking = {"enabled": True, "duck_db": dk["duck_db"], "ramp_s": float(Fraction(dk["ramp_ticks"]) / fps)}
    meta = {"video_uri": str(render_dir / (json.loads(rj.read_text(encoding="utf-8"))["uri"] if rj.is_file() else "final.mp4")),
            "decompose_input_uri": str(clean_video), "timeline_uri": str(tl_path), "timeline_id": tl["timeline_id"],
            "brief_id": tl.get("brief_id")}
    segments = [{"start": c["timeline_in"], "end": c["timeline_in"] + c["duration_ticks"], "shot_id": c["shot_id"],
                 "kind": c["kind"]} for c in tl["video_track"]]
    return _build(clean_video, out_dir, discoverer=discoverer or LocalDiscoverer(), max_side=max_side,
                  previews=previews, text_tracks=text_tracks, audio_tracks=audio_tracks, ducking=ducking,
                  source_meta=meta, steps=steps, segments=segments)


def _shot_range(tl, shot_id):
    for c in tl["video_track"]:
        if c["shot_id"] == shot_id:
            return {"start_frame": c["timeline_in"], "end_frame": c["timeline_in"] + c["duration_ticks"]}
    return {"start_frame": 0, "end_frame": tl["duration_ticks"]}


def auto_decompose(obj, out_dir=None, **kw) -> dict:
    """Start decomposition right after generation, from whatever the generator returned."""
    if hasattr(obj, "to_dict"):
        obj = obj.to_dict()
    if hasattr(obj, "model_dump"):
        obj = obj.model_dump()
    if isinstance(obj, dict):
        reports = obj.get("reports") or {}
        if reports.get("timeline"):
            render_dir = Path(reports["timeline"]).parent
        elif obj.get("asset_uri") and (Path(obj["asset_uri"]).parent / "timeline.json").is_file():
            render_dir = Path(obj["asset_uri"]).parent
        else:
            video = Path(obj.get("video_path") or obj.get("asset_uri"))
            return decompose_video(video, out_dir or video.parent / "decomposition", **kw)
    else:
        p = Path(obj)
        if p.is_dir():
            render_dir = p
        elif (p.parent / "timeline.json").is_file():
            render_dir = p.parent
        else:
            return decompose_video(p, out_dir or p.parent / "decomposition", **kw)
    return decompose_render(render_dir, out_dir or render_dir / "decomposition", **kw)
