"""fal SAM-3 adapter isolated from the rest of the semantic editing graph."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Protocol

from .models import SemanticLayer

SAM3_VIDEO_RLE_ENDPOINT = "fal-ai/sam-3/video-rle"
RLE_MAX_BYTES = 64 * 1024 * 1024        # RLE text for a short clip is far smaller; anything bigger is refused
RLE_DOWNLOAD_TIMEOUT_S = 60.0


class FalClient(Protocol):
    def upload_file(self, path: str) -> str: ...
    def subscribe(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class FalSamVideoSegmenter:
    """Turns SAM-3's temporally tracked RLE output into a protected semantic layer."""

    def __init__(self, client: FalClient | None = None, download_text: Callable[[str], str] | None = None) -> None:
        if client is None:
            from core.providers import require_gateway_fal_client   # authorization + spending via the gateway
            client = require_gateway_fal_client(operation="semantic.sam3", endpoint_class="video", timeout_s=240)
        self.client = client
        self.download_text = download_text or self._download_text

    def segment(
        self, source_video: str | Path, *, prompt: str, tracking_id: str,
        height: int, width: int, detection_threshold: float = 0.5,
    ) -> SemanticLayer:
        """Upload without modifying source video, then request raw masks rather than a baked edit."""
        source_url = self.client.upload_file(str(source_video))
        return self._segment_url(source_url, prompt, tracking_id, height, width, detection_threshold)

    def segment_many(
        self, source_video: str | Path, targets: list[tuple[str, str]], *, height: int, width: int,
        detection_threshold: float = 0.5, frame_count: int | None = None,
    ) -> list[SemanticLayer]:
        """Segment each object independently to avoid conflating model mask indexes with identity."""
        if not targets:
            raise ValueError("at least one (tracking_id, prompt) target is required")
        source_url = self.client.upload_file(str(source_video))
        return [
            self._segment_url(source_url, prompt, tracking_id, height, width, detection_threshold, frame_count)
            for tracking_id, prompt in targets
        ]

    def _segment_url(
        self, source_url: str, prompt: str, tracking_id: str, height: int, width: int, detection_threshold: float,
        frame_count: int | None = None,
    ) -> SemanticLayer:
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
        if frame_count is not None and len(rles) != frame_count:
            raise ValueError("invalid mask: segmentation frame count differs from the verified source")
        return SemanticLayer.from_rles(tracking_id, prompt, rles, height, width, locked=True)

    def _frame_rles(self, result: dict[str, Any]) -> list[str | list[int]]:
        rle = result.get("rle")
        if isinstance(rle, dict) and isinstance(rle.get("url"), str):
            rle = self.download_text(rle["url"])
        if isinstance(rle, str):
            try:
                decoded = json.loads(rle)
            except json.JSONDecodeError:
                return [rle]
            rle = decoded
        if isinstance(rle, list) and rle:
            return rle
        raise ValueError("fal response has no inline RLE frames; request the RLE output endpoint")

    @staticmethod
    def _download_text(url: str) -> str:
        """Bounded download of the RLE output (SEM-007): HTTPS provider allowlist re-checked on every
        redirect, one absolute allowance within the run deadline, a byte limit; the URL is never logged."""
        import tempfile

        from core.execution import current_deadline
        from core.fetch import fetch
        with tempfile.TemporaryDirectory(prefix="sam_rle_") as d:
            got = fetch(url, Path(d) / "rle.json", deadline=current_deadline(), timeout_s=RLE_DOWNLOAD_TIMEOUT_S,
                        max_bytes=RLE_MAX_BYTES)
            return got.path.read_text(encoding="utf-8")
