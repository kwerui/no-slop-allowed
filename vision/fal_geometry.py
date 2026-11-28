"""Selective hosted 2.5D geometry escalation via fal.ai (MoGe-3 keyframe check).

Triggered only when 2D/Hough/LK physics diagnostics fall in the uncertain borderline band
(or when explicitly requested via ``VisionOptions.enable_fal_escalation=True``), comparing
estimated keyframe Field-of-View and valid geometry mask coverage across shots.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

MOGE_ENDPOINT = os.environ.get("SLON_MOGE_APP", "fal-ai/moge-3")


def probe_fal_keyframe_geometry(image_path: str) -> dict[str, Any] | None:
    """Query ``fal-ai/moge-3`` on a single image path if ``FAL_KEY`` is set."""
    if not os.environ.get("FAL_KEY"):
        return None
    try:
        import fal_client  # type: ignore[import-not-found]

        url = fal_client.upload_file(image_path)
        result = fal_client.subscribe(
            MOGE_ENDPOINT,
            arguments={"image_url": url},
        )
        return dict(result) if isinstance(result, dict) else {"raw": str(result)}
    except Exception as exc:
        return {"error": str(exc)}


def escalate_shot_geometry_moge(
    frames_rgb: np.ndarray,
    workdir: str | Path,
    tag: str = "cand",
) -> dict[str, Any] | None:
    """Compare start & mid-clip keyframe FoV via MoGe-3 to disambiguate camera zoom vs warp."""
    if not os.environ.get("FAL_KEY") or frames_rgb.shape[0] < 1:
        return None

    t0 = time.perf_counter()
    out_dir = Path(workdir)
    out_dir.mkdir(parents=True, exist_ok=True)

    idxs = [0] if frames_rgb.shape[0] == 1 else [0, frames_rgb.shape[0] // 2]
    fovs: list[float] = []
    errors: list[str] = []

    for slot, f_idx in enumerate(idxs):
        kp = out_dir / f"moge-{tag}-{slot}.jpg"
        cv2.imwrite(str(kp), cv2.cvtColor(frames_rgb[f_idx], cv2.COLOR_RGB2BGR), [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        res = probe_fal_keyframe_geometry(str(kp))
        if not res:
            continue
        if "error" in res:
            errors.append(str(res["error"]))
            continue
        for key in ("fov_x", "fov", "fov_deg"):
            if key in res and isinstance(res[key], (int, float)):
                fovs.append(float(res[key]))
                break

    dur_ms = int(round((time.perf_counter() - t0) * 1000))
    fov_delta = abs(fovs[-1] - fovs[0]) if len(fovs) >= 2 else 0.0
    return {
        "tool": MOGE_ENDPOINT,
        "arguments": {"keyframes": len(idxs)},
        "result": {
            "fov_estimates_deg": [round(f, 2) for f in fovs],
            "fov_delta_deg": round(fov_delta, 2),
            "errors": errors[:2],
        },
        "duration_ms": dur_ms,
    }
