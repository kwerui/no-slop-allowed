"""Expansion geometry: where the source sits on the expanded canvas, and how much canvas stabilisation needs.

All geometry is in source-pixel units: the source is never resampled by AI Expand, it is placed 1:1 at
``src_rect`` inside a ``canvas`` of ``(width, height)``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np


@dataclass(frozen=True)
class Margins:
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0

    def __post_init__(self) -> None:
        if min(self.left, self.top, self.right, self.bottom) < 0:
            raise ValueError("margins must be >= 0")

    @property
    def any(self) -> bool:
        return bool(self.left or self.top or self.right or self.bottom)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Canvas:
    width: int
    height: int
    src_x: int
    src_y: int
    src_w: int
    src_h: int

    @property
    def margins(self) -> Margins:
        return Margins(self.src_x, self.src_y, self.width - self.src_x - self.src_w,
                       self.height - self.src_y - self.src_h)

    @property
    def aspect(self) -> float:
        return self.width / self.height

    def src_slice(self) -> tuple[slice, slice]:
        return slice(self.src_y, self.src_y + self.src_h), slice(self.src_x, self.src_x + self.src_w)

    def src_mask(self) -> np.ndarray:
        m = np.zeros((self.height, self.width), bool)
        m[self.src_slice()] = True
        return m

    def offset(self) -> np.ndarray:
        """3x3 source -> canvas."""
        return np.array([[1, 0, self.src_x], [0, 1, self.src_y], [0, 0, 1]], float)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["margins"] = self.margins.as_dict()
        d["aspect"] = round(self.aspect, 6)
        return d


def parse_aspect(aspect: str | float) -> float:
    if isinstance(aspect, (int, float)):
        a = float(aspect)
    else:
        s = str(aspect).strip()
        if ":" in s:
            n, d = s.split(":", 1)
            a = float(n) / float(d)
        else:
            a = float(s)
    if not (0.1 < a < 10):
        raise ValueError(f"unsupported aspect ratio {aspect!r}")
    return a


def _even_up(v: float) -> int:
    return int(math.ceil(v / 2.0) * 2)


def canvas_from_margins(src_w: int, src_h: int, m: Margins, *, even: bool = True) -> Canvas:
    w, h = src_w + m.left + m.right, src_h + m.top + m.bottom
    if even and (w % 2 or h % 2):   # yuv420p needs even dims; grow right/bottom by one pixel
        m = Margins(m.left, m.top, m.right + (w % 2), m.bottom + (h % 2))
        w, h = src_w + m.left + m.right, src_h + m.top + m.bottom
    return Canvas(w, h, m.left, m.top, src_w, src_h)


def canvas_for_aspect(src_w: int, src_h: int, aspect: str | float, *, expand: float = 0.0,
                      anchor: tuple[float, float] = (0.5, 0.5)) -> Canvas:
    """Smallest canvas of ``aspect`` that contains the source at 1:1, then grown by ``expand``
    (fraction of the canvas, on every side proportionally). ``anchor`` places the source inside the
    canvas (0 = flush left/top, 1 = flush right/bottom). Never shrinks or crops the source."""
    a = parse_aspect(aspect)
    if expand < 0:
        raise ValueError("expand must be >= 0")
    w = max(src_w, src_h * a)
    h = w / a
    if h < src_h:
        h = src_h
        w = h * a
    w, h = w * (1 + expand), h * (1 + expand)
    w, h = _even_up(w), _even_up(h)
    ax, ay = (min(1.0, max(0.0, float(v))) for v in anchor)
    x = int(round((w - src_w) * ax))
    y = int(round((h - src_h) * ay))
    return Canvas(w, h, x, y, src_w, src_h)


def required_margins(src_to_out: list[np.ndarray], out_w: int, out_h: int, src_w: int, src_h: int,
                     *, pad: int = 4) -> Margins:
    """Background area a set of per-frame transforms needs.

    ``src_to_out[t]`` maps source pixels of frame t to the output frame (stabilisation correction).
    Every output pixel must come from somewhere: its pre-image is ``inv(src_to_out[t]) @ out``; whatever
    falls outside ``[0, src_w] x [0, src_h]`` must be generated. Returns the per-side maximum over time.
    """
    corners = np.array([[0, 0, 1], [out_w, 0, 1], [out_w, out_h, 1], [0, out_h, 1]], float).T
    # also sample edge midpoints (rotation makes edges, not only corners, the extremes for similarity)
    mids = np.array([[out_w / 2, 0, 1], [out_w, out_h / 2, 1], [out_w / 2, out_h, 1], [0, out_h / 2, 1]], float).T
    pts = np.hstack([corners, mids])
    left = top = right = bottom = 0.0
    for m in src_to_out:
        p = np.linalg.inv(m) @ pts
        p = p[:2] / p[2]
        left = max(left, -p[0].min())
        top = max(top, -p[1].min())
        right = max(right, p[0].max() - src_w)
        bottom = max(bottom, p[1].max() - src_h)
    f = lambda v: int(math.ceil(v)) + pad if v > 1e-6 else 0
    return Margins(f(left), f(top), f(right), f(bottom))


def uncovered_fraction(src_to_out: np.ndarray, out_w: int, out_h: int, src_w: int, src_h: int) -> float:
    """Fraction of the output frame NOT covered by the transformed source (needs generated background)."""
    import cv2
    m = cv2.warpPerspective(np.ones((src_h, src_w), np.uint8), src_to_out, (out_w, out_h),
                            flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return float(1.0 - m.mean())


def conventional_crop_zoom(src_to_out: list[np.ndarray], w: int, h: int) -> float:
    """Zoom a conventional crop-stabiliser would need so no frame shows a border (for comparison only)."""
    zoom = 1.0
    cx, cy = w / 2, h / 2
    for m in src_to_out:
        inv = np.linalg.inv(m)
        lo, hi = 1.0, 4.0
        for _ in range(30):     # bisection: smallest zoom whose output rectangle maps inside the source
            z = (lo + hi) / 2
            hw, hh = w / (2 * z), h / (2 * z)
            pts = np.array([[cx - hw, cy - hh, 1], [cx + hw, cy - hh, 1], [cx + hw, cy + hh, 1], [cx - hw, cy + hh, 1]]).T
            p = inv @ pts
            p = p[:2] / p[2]
            inside = (p[0].min() >= 0) and (p[1].min() >= 0) and (p[0].max() <= w) and (p[1].max() <= h)
            lo, hi = (lo, z) if inside else (z, hi)
        zoom = max(zoom, hi)
    return zoom
