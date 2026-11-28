"""Clean background plate behind every discovered object.

1. Temporal: the masked temporal median in the camera-compensated canvas recovers background pixels that
   any frame saw unoccluded (objects move, or the camera reveals what is behind them).
2. Spatial: canvas pixels no frame ever saw are inpainted ONCE in canvas space (OpenCV Telea), so the fill
   is identical in every frame (no flicker) and moves exactly with the camera.
3. Per frame: plate = source outside the removal mask, canvas background warped back inside it.

The paid alternative is Kristina's ``semantic.targeted.FalVoidVideoInpainter`` (generative temporal
inpaint); it is not called here without an agreed budget.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .discover import background_model
from .motion import CameraPath, warp


@dataclass
class Plate:
    frames: np.ndarray        # (T, H, W, 3) uint8
    removal: np.ndarray       # (T, H, W) bool, union of dilated object masks (where the plate differs from source)
    stats: dict


def removal_masks(object_masks: list[np.ndarray], dilate_px: int) -> np.ndarray:
    if not object_masks:
        raise ValueError("no object masks")
    union = np.any(np.stack(object_masks), axis=0)
    if dilate_px <= 0:
        return union
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate_px + 1, 2 * dilate_px + 1))
    return np.stack([cv2.dilate(m.astype(np.uint8), k).astype(bool) for m in union])


def reconstruct(frames: np.ndarray, cam: CameraPath, object_masks: list[np.ndarray], *, dilate_px: int = 6,
                inpaint_radius: int = 7) -> Plate:
    t_count, h, w, _ = frames.shape
    removal = removal_masks(object_masks, dilate_px)
    bg, seen = background_model(frames, cam, removal, samples=min(t_count, 60))
    # canvas pixels any frame covers (the plate must be defined there)
    needed = np.zeros(seen.shape, bool)
    for t in range(t_count):
        needed |= warp(removal[t].astype(np.uint8), cam.to_ref[t], cam.canvas, nearest=True).astype(bool)
    holes = needed & ~seen
    filled = bg.copy()
    if holes.any():
        filled = cv2.cvtColor(cv2.inpaint(cv2.cvtColor(bg, cv2.COLOR_RGB2BGR), holes.astype(np.uint8) * 255,
                                          inpaint_radius, cv2.INPAINT_TELEA), cv2.COLOR_BGR2RGB)
    out = frames.copy()
    temporal_px = spatial_px = 0
    for t in range(t_count):
        inv = cam.from_ref(t)
        bt = warp(filled, inv, (w, h))
        ht = warp(holes.astype(np.uint8), inv, (w, h), nearest=True).astype(bool)
        r = removal[t]
        out[t][r] = bt[r]
        temporal_px += int((r & ~ht).sum())
        spatial_px += int((r & ht).sum())
    total = max(1, temporal_px + spatial_px)
    stats = {"method": "camera-compensated masked temporal median + Telea inpaint in canvas space",
             "dilate_px": dilate_px, "removal_px": int(removal.sum()),
             "temporal_fill_ratio": round(temporal_px / total, 4), "spatial_fill_ratio": round(spatial_px / total, 4),
             "canvas": list(cam.canvas)}
    return Plate(out, removal, stats)
