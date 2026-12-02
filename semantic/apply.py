"""Core-facing deterministic semantic edit that creates a new candidate, never a source mutation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from core.fileops import assert_not_alias, publish, sha256_file, temp_beside
from core.lineage import derive_child
from core.procs import BoundedWriter, run_bounded
from core.schemas import Candidate, ToolCall

from .compositor import FEATHER_PX, replace_background
from .demo import _ffmpeg, _write_mp4
from .models import SemanticLayer
from .protection import PreservationAccumulator, require_preservation


def _frames(path: Path) -> tuple[list[np.ndarray], float]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot decode video: {path}")
    fps = capture.get(cv2.CAP_PROP_FPS)
    frames: list[np.ndarray] = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    if not frames or fps <= 0:
        raise ValueError(f"video has no decodable frames: {path}")
    return frames, fps


class VariableFrameRateSource(ValueError):
    """The source's frame timestamps are not on one constant rate (G2). Re-encoding it at a constant rate would
    silently re-time its motion and audio sync, so the edit is refused; convert the source to CFR first."""


def _iter_frames(path: Path, fps: float | None = None):
    """Yield decoded BGR frames one at a time (SEM-010); the capture is always released. With ``fps``, every
    frame's own timestamp must sit on that constant rate (within half a frame), else VariableFrameRateSource."""
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot decode video: {path}")
    try:
        index, first = 0, None
        while True:
            ok, frame = capture.read()
            if not ok:
                return
            if fps:
                t = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                first = t if first is None else first
                if abs((t - first) - index / fps) > 0.5 / fps:
                    raise VariableFrameRateSource(
                        f"{Path(path).name}: frame {index} is at {t - first:.4f}s, a constant {fps:g} fps puts it at "
                        f"{index / fps:.4f}s; variable-frame-rate sources are refused (convert to CFR first)")
            index += 1
            yield frame
    finally:
        capture.release()


def _video_props(path: Path) -> tuple[int, int, float]:
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError(f"cannot decode video: {path}")
        w, h = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = capture.get(cv2.CAP_PROP_FPS)
    finally:
        capture.release()
    if w <= 0 or h <= 0 or not fps or fps <= 0:
        raise ValueError(f"video has no decodable frames: {path}")
    return w, h, fps


WRITE_TIMEOUT_S = 600.0


def _encoder(path: Path, width: int, height: int, fps: float, deadline=None) -> BoundedWriter:
    """Lossless RGB encoder fed frame by frame (SEM-010/SEM-011: streamed, bounded, killed on expiry)."""
    return BoundedWriter([_ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size",
                          f"{width}x{height}", "-framerate", repr(float(fps)), "-i", "-", "-an",
                          "-c:v", "libx264rgb", "-crf", "0", str(path)],
                         timeout_s=WRITE_TIMEOUT_S, deadline=deadline, operation="semantic.encode")


def _write_video(path: Path, frames: Sequence[np.ndarray], fps: float) -> None:
    # Lossless RGB avoids encoder drift in locked pixels before the audio remux.
    _write_mp4(path, [cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) for frame in frames], fps)


MUX_TIMEOUT_S = 120.0


def _mux_source_audio(video: Path, source: Path, output: Path, *, duration_s: float, deadline=None) -> None:
    """Copy the source audio next to the edited video. SEM-012: no -shortest - the video keeps every frame;
    audio longer than the video is cut at the video's duration. SEM-011: bounded, killed on timeout."""
    run_bounded([_ffmpeg(), "-y", "-i", str(video), "-i", str(source), "-map", "0:v:0", "-map", "1:a?",
                 "-c:v", "copy", "-c:a", "copy", "-t", f"{duration_s:.6f}", str(output)],
                timeout_s=MUX_TIMEOUT_S, deadline=deadline, operation="semantic.mux_audio", check=True)


def _decoded_audio(path: Path, deadline=None) -> bytes | None:
    """Decode the first audio stream to a canonical PCM representation for an evidence check."""
    r = run_bounded([_ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                     "-f", "s16le", "-"], timeout_s=MUX_TIMEOUT_S, deadline=deadline,
                    operation="semantic.decode_audio", max_capture=1 << 30)
    return r.stdout if r.ok else None


def _audio_preserved(source_audio: bytes | None, output_audio: bytes | None, duration_s: float) -> bool:
    """The output audio is the source audio, cut at most at the video's end (16 kHz mono s16le)."""
    if source_audio is None:
        return output_audio is None or len(output_audio) == 0
    if not output_audio:
        return False
    want = min(len(source_audio), int(duration_s * 16000) * 2)
    tolerance = int(0.05 * 16000) * 2                     # one AAC frame of boundary slack
    n = min(len(output_audio), len(source_audio))
    return abs(len(output_audio) - want) <= tolerance and output_audio[:n - tolerance] == source_audio[:n - tolerance]


def apply(
    *, candidate: Candidate, workdir: Path, layers: Sequence[SemanticLayer], background_asset_uri: str,
    report: Any = None, action: Any = None, plan: Any = None, parent: Candidate | None = None, **kw: Any,
) -> Candidate:
    """Replace only unlocked pixels with background media and retain source audio when present.

    The result is an immutable child of `candidate` (core.lineage.derive_child): lineage, unchanged assets,
    attempt/request ids and degradations are kept, measurements are invalidated (SEM-003). Mask tracks that
    carry a MaskBinding must be bound to these exact source bytes (SEM-005)."""
    deadline = kw.get("deadline")
    source, background = Path(candidate.asset_uri), Path(background_asset_uri)
    if not source.is_file() or not background.is_file():
        raise ValueError("semantic.apply requires local source and background video paths")
    if not layers or any(not layer.locked for layer in layers):
        raise ValueError("semantic.apply requires at least one locked semantic layer")
    source_hash = sha256_file(source)
    w, h, fps = _video_props(source)
    bw, bh, background_fps = _video_props(background)
    if (bw, bh) != (w, h) or abs(fps - background_fps) > 0.01:
        raise ValueError("source and background must have matching frame size and FPS")
    n_masks = {layer.masks.frame_count for layer in layers}
    if len(n_masks) != 1:
        raise ValueError("each semantic mask track must align exactly with source frame count")
    n_expected = n_masks.pop()
    for layer in layers:                                   # SEM-005: masks bound to these exact bytes
        if layer.masks.binding is not None:
            layer.masks.binding.check(source_sha256=source_hash, width=w, height=h, fps=fps,
                                      frame_count=n_expected)
    if any(not any(mask.any() for mask in layer.masks.frames) for layer in layers):
        raise ValueError("each locked semantic layer must contain protected pixels")
    output_dir = Path(workdir) / "semantic"
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{candidate.candidate_id}-r{candidate.round + 1}"
    output = output_dir / f"{stem}.mp4"
    assert_not_alias(output, source, background)          # SEM-009: never overwrite an input
    silent, tmp = temp_beside(output, ".silent.mp4"), temp_beside(output)
    try:
        # pass 1 (SEM-010): decode, composite, measure and encode one frame at a time
        pre_acc = PreservationAccumulator(layers)
        count = 0
        with _encoder(silent, w, h, fps, deadline) as enc:
            backgrounds = _iter_frames(background, background_fps)
            for count, original in enumerate(_iter_frames(source, fps), start=1):
                if count > n_expected:
                    raise ValueError("each semantic mask track must align exactly with source frame count")
                replacement = next(backgrounds, None)
                if replacement is None:
                    raise ValueError("source and background must have matching frame count and FPS")
                edited = replace_background(original, replacement, layers, frame_index=count - 1, feather_px=FEATHER_PX)
                pre_acc.add(count - 1, original, edited)
                enc.write(cv2.cvtColor(edited, cv2.COLOR_BGR2RGB).tobytes())
            if next(backgrounds, None) is not None:
                raise ValueError("source and background must have matching frame count and FPS")
            if count != n_expected or count == 0:
                raise ValueError("each semantic mask track must align exactly with source frame count")
            enc.close()
        pre = pre_acc.result()
        require_preservation(pre)
        duration = count / fps
        _mux_source_audio(silent, source, tmp, duration_s=duration, deadline=deadline)
        # pass 2: verify the encoded bytes against the source, again frame by frame
        post_acc, encoded_count = PreservationAccumulator(layers), 0
        originals = _iter_frames(source)
        for encoded_count, encoded in enumerate(_iter_frames(tmp), start=1):
            original = next(originals, None)
            if original is None:
                break
            post_acc.add(encoded_count - 1, original, encoded)
        if encoded_count != count:
            raise RuntimeError("encoded output frame count differs from source")
        post = post_acc.result()
        require_preservation(post, max_channel_delta=12)
        source_audio, output_audio = _decoded_audio(source, deadline), _decoded_audio(tmp, deadline)
        if not _audio_preserved(source_audio, output_audio, duration):
            raise RuntimeError("source audio was not preserved or synchronised")
        if source_hash != sha256_file(source):
            raise RuntimeError("source asset was modified")
        publish(tmp, output, sources=(source, background))
    finally:
        silent.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return derive_child(
        candidate, asset_uri=output, operation="semantic.background_composite", producer="semantic",
        scope={"edit": "background", "protected": [layer.tracking_id for layer in layers],
               "stage": "edit", "temporal": "full"},
        model="semantic/deterministic-background-composite", duration_s=encoded_count / fps, geometric=False,
        params={"preservation_pre": pre.as_dict(), "preservation_post": post.as_dict(),
                "media_verification": {"frame_count": encoded_count, "fps": fps, "streamed": True,
                                       "source_unchanged": True, "audio_preserved": source_audio is not None}},
        tool_calls=[
            ToolCall(tool="semantic.apply", arguments={"background_asset_uri": str(background), "layers": len(layers)},
                     result={"asset_uri": str(output), "source_unchanged": True}),
            ToolCall(tool="ffmpeg.mux_audio", arguments={"source": str(source)}, result={"output": str(output)}),
        ],
    )
