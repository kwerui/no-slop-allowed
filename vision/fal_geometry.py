"""Bounded-timeout fal.ai client helper + selective 2.5D MoGe-3 geometry escalation.

Key deadline safeguard (from live integration Run 2):
- Congested fal queues can stall unguarded ``subscribe()`` calls for 70-500s.
- ``call_fal_bounded`` submits with ``start_timeout`` and enforces a hard wall-clock ceiling
  (default ``SLON_VISION_FAL_TIMEOUT_S=20`` seconds). On timeout, it explicitly calls
  ``handle.cancel()`` so abandoned requests never hold the team's concurrent fal slots!
"""

from __future__ import annotations

import concurrent.futures
import os
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

MOGE_ENDPOINT = os.environ.get("SLON_MOGE_APP", "fal-ai/moge-3")
DEFAULT_FAL_TIMEOUT_S = float(os.environ.get("SLON_VISION_FAL_TIMEOUT_S", "20.0"))


def call_fal_bounded(
    endpoint: str,
    arguments: dict[str, Any],
    timeout_s: float | None = None,
    *,
    operation: str = "vision.remote",
    endpoint_class: str = "vlm",
) -> Any:
    """Invoke a provider endpoint through the run's ProviderGateway (authorization, spending limit,
    bounded timeout, remote cancel request, trace). Raises when no authorized gateway is available;
    there is no direct fal_client path any more."""
    from core.providers import gateway_fal_client

    limit = float(timeout_s if timeout_s is not None else DEFAULT_FAL_TIMEOUT_S)
    client = gateway_fal_client(operation=operation, endpoint_class=endpoint_class, timeout_s=limit)
    if client is None:
        raise RuntimeError("remote vision call unavailable: no provider gateway in this run context")
    try:
        return client.subscribe(endpoint, arguments, timeout_s=limit)
    except Exception as exc:
        res = getattr(exc, "result", None)
        if res is not None and res.status in ("timeout", "unknown"):
            raise TimeoutError(f"{endpoint} {res.status} after {limit:.1f}s ({res.error})") from exc
        raise


def _upload(path: str, operation: str) -> str:
    from core.providers import gateway_fal_client

    client = gateway_fal_client(operation=operation, endpoint_class="upload")
    if client is None:
        raise RuntimeError("upload unavailable: no provider gateway in this run context")
    return client.upload_file(path)


def remote_available() -> bool:
    from core.providers import remote_evaluation_available

    return remote_evaluation_available()


def probe_fal_keyframe_geometry(image_path: str, timeout_s: float | None = None) -> dict[str, Any] | None:
    """Query ``fal-ai/moge-3`` on a single image through the gateway (upload needs authorization)."""
    if not remote_available():
        return None
    try:
        url = _upload(image_path, "vision.moge")
        result = call_fal_bounded(
            MOGE_ENDPOINT,
            arguments={"image_url": url},
            timeout_s=timeout_s,
            operation="vision.moge",
            endpoint_class="image",
        )
        return dict(result) if isinstance(result, dict) else {"raw": str(result)}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def escalate_shot_geometry_moge(
    frames_rgb: np.ndarray,
    workdir: str | Path,
    tag: str = "cand",
    timeout_s: float | None = None,
) -> dict[str, Any] | None:
    """Compare start & mid-clip keyframe FoV via MoGe-3 to disambiguate camera zoom vs warp."""
    if not remote_available() or frames_rgb.shape[0] < 1:
        return None
    from core import final_cut
    if final_cut.current() is not None and final_cut.price(MOGE_ENDPOINT) is None:
        # CR-031: optional geometry is not in the admitted final-cut allowance; skip it BEFORE uploading, so
        # its keyframe transfer cannot consume the uploads admitted for the slop critic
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
        res = probe_fal_keyframe_geometry(str(kp), timeout_s=timeout_s)
        if not res:
            continue
        if "error" in res:
            errors.append(str(res["error"]))
            break
        for key in ("fov_x", "fov", "fov_deg"):
            if key in res and isinstance(res[key], (int, float)):
                fovs.append(float(res[key]))
                break

    dur_ms = int(round((time.perf_counter() - t0) * 1000))
    fov_delta = abs(fovs[-1] - fovs[0]) if len(fovs) >= 2 else None   # < 2 measurements: unknown (VIS-015)
    return {
        "tool": MOGE_ENDPOINT,
        "arguments": {"keyframes": len(idxs)},
        "result": {
            "fov_estimates_deg": [round(f, 2) for f in fovs],
            "fov_delta_deg": None if fov_delta is None else round(fov_delta, 2),
            "fov_delta_reason": None if fov_delta is not None else
            f"insufficient data: {len(fovs)} FoV measurement(s), need 2",
            "errors": errors[:2],
        },
        "duration_ms": dur_ms,
    }
