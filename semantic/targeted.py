"""Local and fal-backed targeted corrections that never deliberately edit locked layers."""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any, Protocol

import numpy as np

from .compositor import protected_mask, replace_background_frames
from .models import SemanticLayer

VOID_VIDEO_INPAINTING_ENDPOINT = "fal-ai/void-video-inpainting"


class FalClient(Protocol):
    def upload_file(self, path: str) -> str: ...
    def subscribe(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


def local_background_edit(
    original_frames: Sequence[np.ndarray], generated_background_frames: Sequence[np.ndarray], layers: Sequence[SemanticLayer],
) -> list[np.ndarray]:
    """Fast deterministic fallback for generated media from Damir or any local source."""
    return replace_background_frames(original_frames, generated_background_frames, layers)


def quad_masks_for_edit(layers: Sequence[SemanticLayer], frame_count: int, shape: tuple[int, int],
                        targets: Sequence[SemanticLayer] | None = None, *,
                        whole_background: bool = False) -> list[np.ndarray]:
    """VOID convention: 0 is editable, 255 is protected/kept.

    SEM-020: editable = target mask AND NOT protected. Only an explicit `whole_background=True` makes every
    unlocked pixel editable (a background replacement); otherwise target layers are required."""
    if not whole_background and not targets:
        raise ValueError("targeted edit needs target layers (or explicit whole_background=True)")
    out = []
    for index in range(frame_count):
        protected = protected_mask(layers, index, shape)
        if whole_background:
            editable = ~protected
        else:
            editable = np.zeros(shape, dtype=bool)
            for t in targets or ():
                editable |= t.masks.frame(index)
            editable &= ~protected
        out.append(np.where(editable, 0, 255).astype(np.uint8))
    return out


class FalVoidVideoInpainter:
    def __init__(self, client: FalClient | None = None) -> None:
        if client is None:
            from core.providers import require_gateway_fal_client   # authorization + spending via the gateway
            client = require_gateway_fal_client(operation="semantic.void_inpaint", endpoint_class="video",
                                                timeout_s=240)
        self.client = client

    def edit(self, source_video: str, quad_mask_video: str, prompt: str) -> dict[str, Any]:
        result = self.client.subscribe(
            VOID_VIDEO_INPAINTING_ENDPOINT,
            arguments={
                "video_url": self.client.upload_file(source_video),
                "quad_mask_video_url": self.client.upload_file(quad_mask_video),
                "prompt": prompt,
                "enable_safety_checker": True,
            },
        )
        if not isinstance(result.get("video"), dict) or not result["video"].get("url"):
            raise ValueError("fal VOID response omitted output video URL")
        return result
