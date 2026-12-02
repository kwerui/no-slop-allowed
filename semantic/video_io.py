"""OpenCV file boundary for rendering a non-destructive semantic composite."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from .compositor import replace_background
from .models import SemanticLayer


class EncoderUnavailable(RuntimeError):
    """The video writer could not be opened (codec/container/path): nothing was rendered (SEM-024)."""


def composite_video(
    original_video: str | Path, replacement_background_video: str | Path,
    output_video: str | Path, layers: Sequence[SemanticLayer], *, cv2_module: Any = None,
    keep_audio: bool = True, deadline=None, feather_px: int = 0,
) -> None:
    """Read two equal video streams and write an edit; input files are never opened for writing.

    SEM-009: the output may not alias an input and is published atomically only when complete.
    SEM-024: an encoder that cannot be opened is an explicit error and leaves no partial file.
    SEM-025: OpenCV drops audio, so the original's approved audio is remuxed (bounded FFmpeg) and verified."""
    from core.fileops import assert_not_alias, publish, temp_beside
    injected = cv2_module is not None
    if cv2_module is None:
        try:
            import cv2 as cv2_module  # type: ignore[import-not-found]
        except ImportError as error:
            raise RuntimeError("install semantic/requirements.txt to render video") from error
    output = Path(output_video)
    assert_not_alias(output, Path(original_video), Path(replacement_background_video))
    original = cv2_module.VideoCapture(str(original_video))
    background = cv2_module.VideoCapture(str(replacement_background_video))
    if not original.isOpened() or not background.isOpened():
        raise ValueError("both input videos must be readable")
    width = int(original.get(cv2_module.CAP_PROP_FRAME_WIDTH))
    height = int(original.get(cv2_module.CAP_PROP_FRAME_HEIGHT))
    fps = original.get(cv2_module.CAP_PROP_FPS)
    silent = temp_beside(output, ".silent" + (output.suffix or ".mp4"))
    writer = cv2_module.VideoWriter(str(silent), cv2_module.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    frame_index = 0
    try:
        if not getattr(writer, "isOpened", lambda: True)():
            raise EncoderUnavailable(f"video writer could not be opened for {output.suffix or 'the output'} "
                                     "(codec/container unavailable)")
        while True:
            has_original, original_frame = original.read()
            has_background, background_frame = background.read()
            if not has_original and not has_background:
                break
            if not has_original or not has_background:
                raise ValueError("input videos must contain the same number of frames")
            writer.write(replace_background(original_frame, background_frame, layers, frame_index,
                                            feather_px=feather_px))
            frame_index += 1
    except BaseException:
        original.release()
        background.release()
        writer.release()
        Path(silent).unlink(missing_ok=True)
        raise
    original.release()
    background.release()
    writer.release()
    if not Path(silent).exists() or Path(silent).stat().st_size == 0:
        Path(silent).unlink(missing_ok=True)
        if injected:                       # an injected test double encoder writes no file; nothing to publish
            return
        raise EncoderUnavailable("video writer produced no bytes")
    try:
        final = silent
        if keep_audio and Path(original_video).is_file() and frame_index and fps > 0:
            from .apply import _audio_preserved, _decoded_audio, _mux_source_audio
            source_audio = _decoded_audio(Path(original_video), deadline)
            if source_audio:
                final = temp_beside(output)
                duration = frame_index / fps
                _mux_source_audio(Path(silent), Path(original_video), Path(final), duration_s=duration,
                                  deadline=deadline)
                if not _audio_preserved(source_audio, _decoded_audio(Path(final), deadline), duration):
                    raise RuntimeError("original audio was not preserved in the composite")
        publish(final, output, sources=(Path(original_video), Path(replacement_background_video)))
    finally:
        Path(silent).unlink(missing_ok=True)
        if final != silent:
            Path(final).unlink(missing_ok=True)
