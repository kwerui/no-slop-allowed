"""Deterministic media probing, frame sampling, shot segmentation, and border detection."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from .schemas import MediaInfo, ShotBoundary

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}


def get_ffmpeg_bin() -> str:
    env_bin = os.environ.get("FFMPEG_BIN", "").strip()
    if env_bin:
        return env_bin
    sys_bin = shutil.which("ffmpeg")
    if sys_bin:
        return sys_bin
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        return "ffmpeg"


def get_ffprobe_bin() -> str:
    env_bin = os.environ.get("FFPROBE_BIN", "").strip()
    if env_bin:
        return env_bin
    return shutil.which("ffprobe") or "ffprobe"


def infer_media_kind(path: str | Path) -> Literal["image", "video"]:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    # Fallback via OpenCV frame count
    cap = cv2.VideoCapture(str(path))
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return "video" if n > 1 else "image"
    finally:
        cap.release()


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in {"0/0", "0"}:
        return 0.0
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        num, den = float(num_s), float(den_s)
        return num / den if den > 0 else 0.0
    return float(rate_str)


def probe_media(path: str | Path, kind: Literal["image", "video"] | None = None) -> MediaInfo:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Candidate media does not exist: {p}")

    resolved_kind = kind or infer_media_kind(p)

    if resolved_kind == "image":
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"Failed to decode image: {p}")
        h, w = img.shape[:2]
        return MediaInfo(
            path=str(p),
            kind="image",
            width=w,
            height=h,
            fps=1.0,
            duration_s=0.0,
            frame_count=1,
            sampled_frames=1,
            aspect_ratio=round(w / max(h, 1), 6),
            codec=p.suffix.lstrip(".").lower() or "image",
            has_audio=False,
        )

    # Video: probe via ffprobe first for exact container/stream metadata
    codec = "unknown"
    has_audio = False
    width = 0
    height = 0
    fps = 0.0
    duration_s = 0.0
    frame_count = 0

    try:
        out = subprocess.check_output(
            [
                get_ffprobe_bin(),
                "-v",
                "error",
                "-show_entries",
                "stream=index,codec_name,codec_type,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration:format=duration",
                "-of",
                "json",
                str(p),
            ],
            text=True,
            timeout=15,
        )
        info = json.loads(out)
        fmt_dur = float(info.get("format", {}).get("duration") or 0.0)
        for s in info.get("streams", []):
            stype = s.get("codec_type")
            if stype == "audio":
                has_audio = True
            elif stype == "video" and width == 0:
                codec = s.get("codec_name") or "unknown"
                width = int(s.get("width") or 0)
                height = int(s.get("height") or 0)
                fps = _parse_fps(s.get("avg_frame_rate")) or _parse_fps(s.get("r_frame_rate")) or 24.0
                s_dur = float(s.get("duration") or 0.0)
                duration_s = s_dur if s_dur > 0 else fmt_dur
                nb = s.get("nb_frames")
                if nb and str(nb).isdigit():
                    frame_count = int(nb)
    except Exception:
        pass

    if width == 0 or height == 0 or frame_count == 0:
        cap = cv2.VideoCapture(str(p))
        try:
            if not cap.isOpened():
                raise ValueError(f"Failed to open video: {p}")
            width = width or int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = height or int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = fps or float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
            frame_count = frame_count or int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if duration_s <= 0 and fps > 0 and frame_count > 0:
                duration_s = frame_count / fps
        finally:
            cap.release()

    if frame_count <= 0 and duration_s > 0 and fps > 0:
        frame_count = max(1, int(round(duration_s * fps)))

    return MediaInfo(
        path=str(p),
        kind="video",
        width=width,
        height=height,
        fps=round(fps, 4),
        duration_s=round(duration_s, 4),
        frame_count=max(1, frame_count),
        sampled_frames=0,
        aspect_ratio=round(width / max(height, 1), 6),
        codec=codec,
        has_audio=has_audio,
    )


SPIKE_FACTOR = 3.0      # a frame change > 3x the clip's median change is suspicious (heuristic, uncalibrated)
SPIKE_MIN_MAD = 4.0     # ... and at least this mean-abs luma step at 64x36
MAX_SPIKES = 3          # bursts reserved for suspicious intervals (3 frames each)
COVERAGE_GAP_S = 1.0    # longer stretches without a sampled frame are reported as unsampled


def change_spikes(path: str, max_spikes: int = MAX_SPIKES) -> list[int]:
    """VIS-016: frame indexes where the picture changes abruptly, from one cheap sequential pass over EVERY frame
    (a short injected artefact is a spike in and out; a cut is a single step)."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return []
    mads, prev = [], None
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
            g = g.astype(np.int16)
            mads.append(float(np.abs(g - prev).mean()) if prev is not None else 0.0)
            prev = g
    finally:
        cap.release()
    if len(mads) < 3:
        return []
    med = float(np.median(mads[1:]))
    cand = [i for i in range(1, len(mads)) if mads[i] > max(SPIKE_MIN_MAD, SPIKE_FACTOR * med)]
    return sorted(sorted(cand, key=lambda i: -mads[i])[:max_spikes])


def sampling_coverage(times_s: list[float], end_s: float) -> dict:
    end = max(0.0, end_s, *times_s) if times_s else max(0.0, end_s)
    edges = [0.0, *sorted(times_s), end]
    gaps = [(a, b) for a, b in zip(edges, edges[1:]) if b - a > COVERAGE_GAP_S]
    return {"max_gap_s": round(max((b - a for a, b in zip(edges, edges[1:])), default=end), 3),
            "unsampled_intervals_s": [[round(a, 3), round(b, 3)] for a, b in gaps],
            "complete": not gaps}


def sample_media_frames(
    media_info: MediaInfo,
    max_frames: int = 24,
    analysis_max_dim: int = 640,
    report: dict | None = None,
    adaptive: bool = True,
) -> tuple[np.ndarray, list[float], list[int], float]:
    """Decode up to ``max_frames`` RGB frames resized for fast analysis: contiguous 3-frame bursts at evenly
    spaced anchors plus (VIS-016, ``adaptive``) bursts around abrupt changes found by a cheap full pass.
    ``report`` (optional dict) receives the suspicious frames and the sampling coverage.

    Returns ``(frames_rgb [T,H,W,3] uint8, timestamps_s, source_frame_indices, scale_factor)``.
    """
    p = media_info.path
    if media_info.kind == "image":
        bgr = cv2.imread(p, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"Cannot read image: {p}")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        scale = min(1.0, analysis_max_dim / max(w, h, 1))
        if scale < 1.0:
            nw = max(2, int(round(w * scale)))
            nh = max(2, int(round(h * scale)))
            rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
        return rgb[None, ...], [0.0], [0], scale

    cap = cv2.VideoCapture(p)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {p}")

    try:
        total = max(1, media_info.frame_count)
        spikes: list[int] = []
        if total <= max_frames:
            target_indices = set(range(total))
        else:
            # Sample contiguous 3-frame micro-bursts across evenly spaced timeline anchors:
            # gives global timeline coverage AND true adjacent (f, f+1, f+2) pairs for optical flow!
            burst_len = 3 if max_frames >= 9 else 1
            target_indices = set()
            if adaptive and max_frames >= 9:
                # VIS-016: up to a third of the budget goes to bursts AROUND abrupt changes the anchors may miss
                spikes = change_spikes(p, max_spikes=min(MAX_SPIKES, max_frames // 9))
                for sp in spikes:
                    target_indices |= {k for k in (sp - 1, sp, sp + 1) if 0 <= k < total}
            n_anchors = max(1, (max_frames - len(target_indices)) // burst_len)
            anchors = np.linspace(0, max(0, total - burst_len), num=n_anchors, dtype=int).tolist()
            for a in anchors:
                for k in range(burst_len):
                    if a + k < total and len(target_indices) < max_frames:
                        target_indices.add(a + k)

        frames: list[np.ndarray] = []
        timestamps: list[float] = []
        indices: list[int] = []
        scale = 1.0

        idx = 0
        fps = media_info.fps if media_info.fps > 0 else 24.0
        while True:
            ok, bgr = cap.read()
            if not ok or bgr is None:
                break
            if idx in target_indices or total <= max_frames:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                h, w = rgb.shape[:2]
                scale = min(1.0, analysis_max_dim / max(w, h, 1))
                if scale < 1.0:
                    nw = max(2, int(round(w * scale)))
                    nh = max(2, int(round(h * scale)))
                    rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
                frames.append(rgb)
                indices.append(idx)
                # G2: the decoded frame's own timestamp; index/fps is wrong for variable-frame-rate media
                pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                timestamps.append(round(pts if pts > 0 or idx == 0 else idx / fps, 4))
                if len(frames) >= max_frames:
                    break
            idx += 1

        if not frames:
            raise ValueError(f"Decoded 0 frames from video: {p}")
        if report is not None:
            report.update(suspicious_frames=spikes, adaptive=bool(adaptive and total > max_frames),
                          **sampling_coverage(timestamps, max(media_info.duration_s - 1.0 / fps, 0.0)))
        return np.stack(frames, axis=0), timestamps, indices, scale
    finally:
        cap.release()


def sample_frames_at(
    media_info: MediaInfo,
    times_s: list[float],
    analysis_max_dim: int = 640,
) -> list[np.ndarray]:
    """Decode one RGB frame at each requested timestamp (seek-based, clamped to the clip)."""
    if media_info.kind == "image":
        bgr = cv2.imread(media_info.path, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"Cannot read image: {media_info.path}")
        return [_resize_rgb(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), analysis_max_dim) for _ in times_s]

    cap = cv2.VideoCapture(media_info.path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {media_info.path}")
    out: list[np.ndarray] = []
    try:
        last_ok: np.ndarray | None = None
        limit = max(0.0, (media_info.duration_s or 0.0) - 0.05)
        for t in times_s:
            tt = min(max(0.0, t), limit) if limit > 0 else max(0.0, t)
            cap.set(cv2.CAP_PROP_POS_MSEC, tt * 1000.0)
            ok, bgr = cap.read()
            if ok and bgr is not None:
                last_ok = _resize_rgb(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), analysis_max_dim)
            if last_ok is not None:
                out.append(last_ok)
        if not out:
            raise ValueError(f"Decoded 0 frames from video: {media_info.path}")
        return out
    finally:
        cap.release()


def _resize_rgb(rgb: np.ndarray, analysis_max_dim: int) -> np.ndarray:
    h, w = rgb.shape[:2]
    scale = min(1.0, analysis_max_dim / max(w, h, 1))
    if scale < 1.0:
        rgb = cv2.resize(
            rgb,
            (max(2, int(round(w * scale))), max(2, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    return rgb


def shot_windows(shot_durations_s: list[float], media_duration_s: float) -> list[tuple[float, float]]:
    """Map plan shot durations onto the real clip timeline (handles trims / freeze-tail by scaling)."""
    total = float(sum(shot_durations_s))
    if total <= 0 or media_duration_s <= 0:
        return []
    scale = media_duration_s / total
    windows: list[tuple[float, float]] = []
    cursor = 0.0
    for d in shot_durations_s:
        start = cursor
        end = cursor + d * scale
        windows.append((start, end))
        cursor = end
    return windows


def detect_shots(frames_rgb: np.ndarray, timestamps_s: list[float], frame_indices: list[int]) -> list[ShotBoundary]:
    """Segment video into shots via HSV histogram correlation + luma step discontinuity (Doc 6 P0)."""
    t_len = int(frames_rgb.shape[0])
    if t_len <= 1:
        return [
            ShotBoundary(
                shot_index=0,
                start_frame=frame_indices[0] if frame_indices else 0,
                end_frame=frame_indices[0] if frame_indices else 0,
                start_time_s=timestamps_s[0] if timestamps_s else 0.0,
                end_time_s=timestamps_s[0] if timestamps_s else 0.0,
            )
        ]

    hists = []
    lumas = []
    for i in range(t_len):
        hsv = cv2.cvtColor(frames_rgb[i], cv2.COLOR_RGB2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        hists.append(hist)
        lumas.append(frames_rgb[i].mean(axis=2))

    cut_positions = [0]
    for i in range(1, t_len):
        corr = float(cv2.compareHist(hists[i - 1], hists[i], cv2.HISTCMP_CORREL))
        mad = float(np.mean(np.abs(lumas[i].astype(np.float32) - lumas[i - 1].astype(np.float32)))) / 255.0
        if corr < 0.45 and mad > 0.18:
            cut_positions.append(i)

    shots: list[ShotBoundary] = []
    for s_idx, start_pos in enumerate(cut_positions):
        end_pos = (cut_positions[s_idx + 1] - 1) if (s_idx + 1 < len(cut_positions)) else (t_len - 1)
        shots.append(
            ShotBoundary(
                shot_index=s_idx,
                start_frame=frame_indices[start_pos],
                end_frame=frame_indices[end_pos],
                start_time_s=timestamps_s[start_pos],
                end_time_s=timestamps_s[end_pos],
            )
        )
    return shots


def detect_letterbox_bbox(
    frames_rgb: np.ndarray,
    orig_width: int,
    orig_height: int,
    black_thresh: float = 16.0,
    var_thresh: float = 8.0,
) -> tuple[tuple[int, int, int, int], float]:
    """Detect persistent black/dead letterbox or pillarbox bars across sampled frames.

    Returns ``((x, y, w, h) in native resolution, border_area_ratio)``.
    """
    # Use median/max across frames so transient dark shadows don't trigger false crop
    max_rgb = np.max(frames_rgb, axis=0).astype(np.float32)  # [H, W, 3]
    luma = 0.2126 * max_rgb[..., 0] + 0.7152 * max_rgb[..., 1] + 0.0722 * max_rgb[..., 2]
    h, w = luma.shape

    row_active = (np.percentile(luma, 95, axis=1) > black_thresh) | (np.std(luma, axis=1) > var_thresh)
    col_active = (np.percentile(luma, 95, axis=0) > black_thresh) | (np.std(luma, axis=0) > var_thresh)

    active_rows = np.where(row_active)[0]
    active_cols = np.where(col_active)[0]

    if len(active_rows) < max(4, int(0.25 * h)) or len(active_cols) < max(4, int(0.25 * w)):
        # Mostly dark low-key shot rather than letterbox bars — do not crop!
        return (0, 0, orig_width, orig_height), 0.0

    y0, y1 = int(active_rows[0]), int(active_rows[-1]) + 1
    x0, x1 = int(active_cols[0]), int(active_cols[-1]) + 1

    # Map back to native coordinates with even dimensions for H.264/yuv420p compatibility
    sx = orig_width / float(w)
    sy = orig_height / float(h)

    nx0 = int(round(x0 * sx))
    ny0 = int(round(y0 * sy))
    nx1 = int(round(x1 * sx))
    ny1 = int(round(y1 * sy))

    # Ignore tiny 1-2px edge noise
    if nx0 < max(4, int(0.015 * orig_width)):
        nx0 = 0
    if (orig_width - nx1) < max(4, int(0.015 * orig_width)):
        nx1 = orig_width
    if ny0 < max(4, int(0.015 * orig_height)):
        ny0 = 0
    if (orig_height - ny1) < max(4, int(0.015 * orig_height)):
        ny1 = orig_height

    nx0 = (nx0 // 2) * 2
    ny0 = (ny0 // 2) * 2
    nw = max(2, ((nx1 - nx0) // 2) * 2)
    nh = max(2, ((ny1 - ny0) // 2) * 2)

    active_area = float(nw * nh)
    total_area = float(max(1, orig_width * orig_height))
    border_ratio = round(max(0.0, 1.0 - active_area / total_area), 5)
    return (nx0, ny0, nw, nh), border_ratio
