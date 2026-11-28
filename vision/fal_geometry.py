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
) -> Any:
    """Invoke a fal endpoint with a hard wall-clock timeout and automatic slot cancellation."""
    import fal_client  # type: ignore[import-not-found]

    limit = float(timeout_s if timeout_s is not None else DEFAULT_FAL_TIMEOUT_S)

    if hasattr(fal_client, "submit"):
        handle = fal_client.submit(
            endpoint,
            arguments=arguments,
            start_timeout=max(3, int(limit)),
        )
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(handle.get)
        try:
            return fut.result(timeout=limit)
        except concurrent.futures.TimeoutError as exc:
            try:
                handle.cancel()
            except Exception:
                pass
            raise TimeoutError(f"fal {endpoint} timed out after {limit:.1f}s (cancelled)") from exc
        finally:
            ex.shutdown(wait=False, cancel_futures=True)

    # Fallback for unit-test mocks that only provide fal_client.subscribe
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fal_client.subscribe, endpoint, arguments=arguments)
    try:
        return fut.result(timeout=limit)
    except concurrent.futures.TimeoutError as exc:
        raise TimeoutError(f"fal {endpoint} timed out after {limit:.1f}s") from exc
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def probe_fal_keyframe_geometry(image_path: str, timeout_s: float | None = None) -> dict[str, Any] | None:
    """Query ``fal-ai/moge-3`` on a single image path with bounded timeout if ``FAL_KEY`` is set."""
    if not os.environ.get("FAL_KEY"):
        return None
    try:
        import fal_client  # type: ignore[import-not-found]

        url = fal_client.upload_file(image_path)
        result = call_fal_bounded(
            MOGE_ENDPOINT,
            arguments={"image_url": url},
            timeout_s=timeout_s,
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
