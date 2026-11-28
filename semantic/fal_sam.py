"""fal SAM-3 adapter isolated from the rest of the semantic editing graph."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol

from .models import SemanticLayer

SAM3_VIDEO_RLE_ENDPOINT = "fal-ai/sam-3/video-rle"


class FalClient(Protocol):
    def upload_file(self, path: str) -> str: ...
    def subscribe(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class FalSamVideoSegmenter:
    """Turns SAM-3's temporally tracked RLE output into a protected semantic layer."""

    def __init__(self, client: FalClient | None = None) -> None:
        if client is None:
            if not os.environ.get("FAL_KEY"):
                raise RuntimeError("FAL_KEY is required to run fal video segmentation")
            try:
                import fal_client  # type: ignore[import-not-found]
            except ImportError as error:
                raise RuntimeError("install semantic/requirements.txt to use fal segmentation") from error
            client = fal_client
        self.client = client

    def segment(
        self, source_video: str | Path, *, prompt: str, tracking_id: str,
        height: int, width: int, detection_threshold: float = 0.5,
    ) -> SemanticLayer:
        """Upload without modifying source video, then request raw masks rather than a baked edit."""
        source_url = self.client.upload_file(str(source_video))
        result = self.client.subscribe(
            SAM3_VIDEO_RLE_ENDPOINT,
            arguments={
                "video_url": source_url,
                "prompt": prompt,
                "apply_mask": False,
                "detection_threshold": detection_threshold,
            },
        )
        rles = self._frame_rles(result)
        return SemanticLayer.from_rles(tracking_id, prompt, rles, height, width, locked=True)

    @staticmethod
    def _frame_rles(result: dict[str, Any]) -> list[str | list[int]]:
        rle = result.get("rle")
        if isinstance(rle, str):
            try:
                decoded = json.loads(rle)
            except json.JSONDecodeError:
                return [rle]
            rle = decoded
        if isinstance(rle, list) and rle:
            return rle
        raise ValueError("fal response has no inline RLE frames; request the RLE output endpoint")
