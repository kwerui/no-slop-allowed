"""Optional hosted 2.5D geometry escalation via fal.ai (MoGe-3 / Video Depth Anything).

Kept cleanly isolated and strictly optional (``VisionOptions.enable_fal_escalation=True``)
so ``vision/`` runs 100% deterministically offline by default while supporting hosted
metric depth/normal/FoV cross-checks when ``FAL_KEY`` is configured.
"""

from __future__ import annotations

import os
from typing import Any


def probe_fal_keyframe_geometry(image_path: str) -> dict[str, Any] | None:
    """Optionally query ``fal-ai/moge-3`` if ``FAL_KEY`` and ``fal_client`` are available."""
    if not os.environ.get("FAL_KEY"):
        return None
    try:
        import fal_client  # type: ignore[import-not-found]

        url = fal_client.upload_file(image_path)
        result = fal_client.subscribe(
            "fal-ai/moge-3",
            arguments={"image_url": url},
        )
        return dict(result) if isinstance(result, dict) else {"raw": str(result)}
    except Exception as exc:
        return {"error": str(exc)}
