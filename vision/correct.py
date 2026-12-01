"""Deterministic OpenCV + FFmpeg correction renderer (Research Doc 6).

Applies planned virtual-camera trajectories, 2D similarity stabilization, horizon straightening,
letterbox removal, and linear-light exposure / von-Kries white-balance grades at native resolution,
encoding H.264/yuv420p via FFmpeg while preserving any audio track.
"""

from __future__ import annotations

import math
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.fileops import assert_not_alias, publish, temp_beside

from .media import get_ffmpeg_bin
from .physics import linear_to_srgb, srgb_to_linear
from .schemas import ColorGradeKeyframe, MediaInfo, ShotPlan, VirtualCameraKeyframe


def _interp_camera(cameras: list[VirtualCameraKeyframe], frame_idx: int) -> VirtualCameraKeyframe:
    if len(cameras) == 1 or frame_idx <= cameras[0].frame_index:
        return cameras[0]
    if frame_idx >= cameras[-1].frame_index:
        return cameras[-1]

    xs = [c.frame_index for c in cameras]
    pos = int(np.searchsorted(xs, frame_idx))
    c0 = cameras[max(0, pos - 1)]
    c1 = cameras[min(len(cameras) - 1, pos)]
    span = max(1, c1.frame_index - c0.frame_index)
    alpha = float(np.clip((frame_idx - c0.frame_index) / span, 0.0, 1.0))

    return VirtualCameraKeyframe(
        frame_index=frame_idx,
        timestamp_s=c0.timestamp_s + alpha * (c1.timestamp_s - c0.timestamp_s),
        cx=c0.cx + alpha * (c1.cx - c0.cx),
        cy=c0.cy + alpha * (c1.cy - c0.cy),
        crop_w=c0.crop_w + alpha * (c1.crop_w - c0.crop_w),
        crop_h=c0.crop_h + alpha * (c1.crop_h - c0.crop_h),
        rotation_deg=c0.rotation_deg + alpha * (c1.rotation_deg - c0.rotation_deg),
        tx_norm=c0.tx_norm + alpha * (c1.tx_norm - c0.tx_norm),
        ty_norm=c0.ty_norm + alpha * (c1.ty_norm - c0.ty_norm),
        scale=c0.scale + alpha * (c1.scale - c0.scale),
        confidence=min(c0.confidence, c1.confidence),
        saliency_retained=0.5 * (c0.saliency_retained + c1.saliency_retained),
        cut_penalty=max(c0.cut_penalty, c1.cut_penalty),
    )


def _interp_grade(grades: list[ColorGradeKeyframe], frame_idx: int) -> ColorGradeKeyframe:
    if len(grades) == 1 or frame_idx <= grades[0].frame_index:
        return grades[0]
    if frame_idx >= grades[-1].frame_index:
        return grades[-1]

    xs = [g.frame_index for g in grades]
    pos = int(np.searchsorted(xs, frame_idx))
    g0 = grades[max(0, pos - 1)]
    g1 = grades[min(len(grades) - 1, pos)]
    span = max(1, g1.frame_index - g0.frame_index)
    alpha = float(np.clip((frame_idx - g0.frame_index) / span, 0.0, 1.0))

    return ColorGradeKeyframe(
        frame_index=frame_idx,
        timestamp_s=g0.timestamp_s + alpha * (g1.timestamp_s - g0.timestamp_s),
        exposure_ev=g0.exposure_ev + alpha * (g1.exposure_ev - g0.exposure_ev),
        gain_r=g0.gain_r + alpha * (g1.gain_r - g0.gain_r),
        gain_g=g0.gain_g + alpha * (g1.gain_g - g0.gain_g),
        gain_b=g0.gain_b + alpha * (g1.gain_b - g0.gain_b),
        contrast=g0.contrast + alpha * (g1.contrast - g0.contrast),
        saturation=g0.saturation + alpha * (g1.saturation - g0.saturation),
    )


def _build_color_lut_rgb(grade: ColorGradeKeyframe) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Build 256-entry per-channel LUTs in linear light for O(WH) exact exposure + WB grading."""
    needs_ev = abs(grade.exposure_ev) > 0.02
    needs_wb = (
        abs(grade.gain_r - 1.0) > 0.01
        or abs(grade.gain_g - 1.0) > 0.01
        or abs(grade.gain_b - 1.0) > 0.01
    )
    needs_contrast = abs(grade.contrast - 1.0) > 0.005
    if not (needs_ev or needs_wb or needs_contrast):
        return None

    x = np.arange(256, dtype=np.float32) / 255.0
    lin = srgb_to_linear(x)
    ev_mul = float(2.0**grade.exposure_ev)

    def _ch_lut(gain: float) -> np.ndarray:
        v = lin * (ev_mul * gain)
        # Soft shoulder roll-off above 0.85 to avoid hard highlight clipping
        hi = v > 0.85
        v = np.where(hi, 0.85 + 0.15 * np.tanh((v - 0.85) / 0.15), v)
        srgb = linear_to_srgb(np.clip(v, 0.0, 1.0))
        if needs_contrast:
            srgb = np.clip(0.5 + grade.contrast * (srgb - 0.5), 0.0, 1.0)
        return np.clip(np.round(srgb * 255.0), 0, 255).astype(np.uint8)

    return _ch_lut(grade.gain_r), _ch_lut(grade.gain_g), _ch_lut(grade.gain_b)


def transform_frame_bgr(
    frame_bgr: np.ndarray,
    cam: VirtualCameraKeyframe,
    grade: ColorGradeKeyframe,
    out_w: int,
    out_h: int,
) -> np.ndarray:
    """Apply similarity stabilization/horizon warp + virtual-camera crop + linear-light grade."""
    h, w = frame_bgr.shape[:2]
    work = frame_bgr

    # 1. Apply 2D similarity warp around active crop center when rotation/shift/scale is active
    if abs(cam.rotation_deg) > 0.05 or abs(cam.tx_norm) > 1e-4 or abs(cam.ty_norm) > 1e-4 or cam.scale > 1.001:
        pivot = (cam.cx * w, cam.cy * h)
        mat = cv2.getRotationMatrix2D(pivot, -cam.rotation_deg, cam.scale)
        mat[0, 2] += cam.tx_norm * w
        mat[1, 2] += cam.ty_norm * h
        work = cv2.warpAffine(
            work,
            mat,
            dsize=(w, h),
            flags=cv2.INTER_LANCZOS4,
            borderMode=cv2.BORDER_REFLECT_101,
        )

    # 2. Extract virtual-camera crop rectangle
    cw_px = max(2, int(round(cam.crop_w * w)))
    ch_px = max(2, int(round(cam.crop_h * h)))
    x0 = int(np.clip(round(cam.cx * w - 0.5 * cw_px), 0, max(0, w - cw_px)))
    y0 = int(np.clip(round(cam.cy * h - 0.5 * ch_px), 0, max(0, h - ch_px)))
    cropped = work[y0 : y0 + ch_px, x0 : x0 + cw_px]

    if cropped.shape[1] != out_w or cropped.shape[0] != out_h:
        interp = cv2.INTER_AREA if (out_w < cw_px or out_h < ch_px) else cv2.INTER_LANCZOS4
        cropped = cv2.resize(cropped, (out_w, out_h), interpolation=interp)

    # 3. Apply linear-light exposure + white-balance LUTs
    luts = _build_color_lut_rgb(grade)
    if luts is not None:
        lut_r, lut_g, lut_b = luts
        out = np.empty_like(cropped)
        out[..., 0] = cv2.LUT(cropped[..., 0], lut_b)
        out[..., 1] = cv2.LUT(cropped[..., 1], lut_g)
        out[..., 2] = cv2.LUT(cropped[..., 2], lut_r)
        cropped = out

    return cropped


RENDER_TIMEOUT_S = 600.0


def render_plan(
    media_info: MediaInfo,
    plan: ShotPlan,
    output_path: str | Path,
    timeout_s: float = RENDER_TIMEOUT_S,
) -> dict[str, Any]:
    """Render ``ShotPlan`` deterministically to ``output_path`` and return tool-call telemetry."""
    t0 = time.perf_counter()
    final = Path(output_path)
    final.parent.mkdir(parents=True, exist_ok=True)
    assert_not_alias(final, media_info.path)             # VIS-021: never overwrite the source
    dst = temp_beside(final)                             # rendered here, published atomically at the end
    out_w, out_h = plan.target_width, plan.target_height
    try:
        result = _render(media_info, plan, dst, out_w, out_h, timeout_s)
        publish(dst, final, sources=(media_info.path,))
    finally:
        dst.unlink(missing_ok=True)
    result["arguments"]["output"] = str(final)
    result["result"]["path"] = str(final)
    result["result"]["bytes"] = final.stat().st_size
    result["duration_ms"] = int(round((time.perf_counter() - t0) * 1000))
    return result


def _render(media_info: MediaInfo, plan: ShotPlan, dst: Path, out_w: int, out_h: int,
            timeout_s: float) -> dict[str, Any]:
    t0 = time.perf_counter()
    if media_info.kind == "image":
        bgr = cv2.imread(media_info.path, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"Failed to read source image: {media_info.path}")
        rendered = transform_frame_bgr(bgr, plan.cameras[0], plan.grades[0], out_w, out_h)
        ok = cv2.imwrite(str(dst), rendered)
        if not ok:
            raise RuntimeError(f"Failed to write corrected image: {dst}")
        dur_ms = int(round((time.perf_counter() - t0) * 1000))
        return {
            "tool": "opencv.vision_render_image",
            "arguments": {
                "input": media_info.path,
                "output": str(dst),
                "operations": list(plan.operations),
                "target_size": [out_w, out_h],
            },
            "result": {
                "path": str(dst),
                "bytes": dst.stat().st_size,
                "frames_rendered": 1,
            },
            "duration_ms": dur_ms,
        }

    # Video: stream native frames through OpenCV -> rawvideo pipe into FFmpeg (preserving audio)
    cap = cv2.VideoCapture(media_info.path)
    if not cap.isOpened():
        raise ValueError(f"Failed to open source video for rendering: {media_info.path}")

    fps = media_info.fps if media_info.fps > 0 else 24.0
    cmd = [
        get_ffmpeg_bin(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{out_w}x{out_h}",
        "-r",
        f"{fps:.4f}",
        "-i",
        "pipe:0",
    ]
    if media_info.has_audio:
        # VIS-020: no -shortest (a short audio track must not drop video frames); audio longer than the
        # video is cut at the video's duration
        cmd.extend(["-i", media_info.path, "-map", "0:v:0", "-map", "1:a:0?", "-c:a", "copy",
                    "-t", f"{max(media_info.frame_count, 1) / fps:.6f}"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(dst),
        ]
    )

    # VIS-009: stderr is drained concurrently (no pipe deadlock) and the whole encode has one absolute
    # deadline; on expiry the encoder is killed and reaped
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    err_chunks: list[bytes] = []
    drain = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read() if proc.stderr else b""),
                             daemon=True)
    drain.start()
    deadline_at = time.monotonic() + timeout_s
    frames_written = 0
    try:
        assert proc.stdin is not None
        while True:
            if time.monotonic() > deadline_at:
                raise TimeoutError(f"vision render exceeded {timeout_s:.0f}s")
            ok, bgr = cap.read()
            if not ok or bgr is None:
                break
            cam = _interp_camera(plan.cameras, frames_written)
            grade = _interp_grade(plan.grades, frames_written)
            out_bgr = transform_frame_bgr(bgr, cam, grade, out_w, out_h)
            proc.stdin.write(out_bgr.tobytes())
            frames_written += 1
        proc.stdin.close()
        ret = proc.wait(timeout=max(1.0, deadline_at - time.monotonic()))
        drain.join(timeout=5)
        if ret != 0:
            raise RuntimeError(f"FFmpeg encode failed (exit {ret}): "
                               f"{b''.join(err_chunks).decode('utf-8', errors='replace')[-2000:]}")
    finally:
        cap.release()
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=10)                    # reap
            except subprocess.TimeoutExpired:
                pass

    dur_ms = int(round((time.perf_counter() - t0) * 1000))
    return {
        "tool": "ffmpeg.vision_render_video",
        "arguments": {
            "input": media_info.path,
            "output": str(dst),
            "operations": list(plan.operations),
            "target_size": [out_w, out_h],
            "fps": round(fps, 4),
            "mean_exposure_ev": plan.mean_exposure_ev,
            "mean_wb_gains": list(plan.mean_wb_gains),
            "mean_horizon_correction_deg": plan.mean_horizon_correction_deg,
        },
        "result": {
            "path": str(dst),
            "bytes": dst.stat().st_size,
            "frames_rendered": frames_written,
        },
        "duration_ms": dur_ms,
    }
