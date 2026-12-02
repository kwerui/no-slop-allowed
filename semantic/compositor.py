"""Pure compositing functions. They never write to the original frame or asset."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from .models import SemanticLayer


def protected_mask(layers: Sequence[SemanticLayer], frame_index: int, shape: tuple[int, int]) -> np.ndarray:
    mask = np.zeros(shape, dtype=bool)
    for layer in layers:
        if layer.locked:
            mask |= layer.masks.frame(frame_index)       # SEM-013: missing frame raises, never repeats
    return mask


FEATHER_PX = 2     # production soft edge OUTSIDE the protected region (SEM-014, used by semantic.apply)


def replace_background(
    original_frame: np.ndarray, replacement_background: np.ndarray,
    layers: Sequence[SemanticLayer], frame_index: int = 0, feather_px: int = 0,
) -> np.ndarray:
    """Return a new frame, retaining pixels covered by any locked semantic layer exactly. With feather_px > 0
    the `feather_px` pixels just outside the protected region alpha-blend from original to background, so
    the cut-out has no hard aliased edge; protected pixels themselves are never blended (SEM-014)."""
    if original_frame.shape != replacement_background.shape or original_frame.ndim != 3:
        raise ValueError("original and background must be equally sized colour frames")
    mask = protected_mask(layers, frame_index, original_frame.shape[:2])
    if mask.shape != original_frame.shape[:2]:
        raise ValueError("mask dimensions do not match frame dimensions")
    if feather_px <= 0:
        return np.where(mask[..., None], original_frame, replacement_background).copy()
    from .protection import feather_outside_protection
    alpha = feather_outside_protection(mask, feather_px)[..., None]
    blend = np.rint(alpha * original_frame.astype(np.float32)
                    + (1.0 - alpha) * replacement_background.astype(np.float32)).astype(original_frame.dtype)
    return np.where(mask[..., None], original_frame, blend)


def replace_background_frames(
    original_frames: Sequence[np.ndarray], replacement_background_frames: Sequence[np.ndarray],
    layers: Sequence[SemanticLayer],
) -> list[np.ndarray]:
    """Non-destructively composite a whole video held as synthetic or decoded frames."""
    if len(original_frames) != len(replacement_background_frames):
        raise ValueError("original and replacement videos must have the same number of frames")
    return [
        replace_background(original, background, layers, frame_index=index)
        for index, (original, background) in enumerate(zip(original_frames, replacement_background_frames))
    ]
