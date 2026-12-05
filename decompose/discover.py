"""Automatic object discovery: no user prompts, no hand-drawn masks.

Two discoverers share one output type (``DiscoveredObject``):

* ``LocalDiscoverer`` (free, offline, default). Camera-compensated background model (masked temporal
  median in a mosaic canvas) gives a per-frame foreground residual: anything that does not move like the
  background (moving products, people, props, parallax foreground) becomes a track. A spectral-residual
  saliency map + GrabCut finds the dominant static subject (a product held still in frame). Tracks are
  associated across frames by mask IoU; the most salient central track is the ``product``.
* ``FalDiscoverer`` (paid, opt-in with an explicit budget). A VLM names the objects on a contact sheet,
  then Kristina's ``semantic.fal_sam.FalSamVideoSegmenter.segment_many`` (SAM-3 video RLE) tracks each one.
"""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .motion import CameraPath, estimate_camera, warp


@dataclass
class DiscoveredObject:
    label: str
    role: str                      # product | foreground
    masks: np.ndarray              # (T, H, W) bool, frame-aligned with the work frames
    score: float
    method: str                    # local:motion | local:saliency | fal:vlm+sam3
    prompt: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class Discovery:
    objects: list[DiscoveredObject]
    camera: CameraPath
    tool_calls: list[dict]
    cost_usd: float = 0.0


# --- helpers ---------------------------------------------------------------------------------------

def _fill_holes(m: np.ndarray) -> np.ndarray:
    m8 = m.astype(np.uint8)
    h, w = m8.shape
    flood = m8.copy()
    pad = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(flood, pad, (0, 0), 1)
    return (m8 | (1 - flood)).astype(bool) if not m8[0, 0] else m.astype(bool)


def _clean(m: np.ndarray, k_open: int, k_close: int) -> np.ndarray:
    m8 = m.astype(np.uint8)
    m8 = cv2.morphologyEx(m8, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open, k_open)))
    m8 = cv2.morphologyEx(m8, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_close, k_close)))
    return m8.astype(bool)


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 0.0


def background_model(frames: np.ndarray, cam: CameraPath, exclude: np.ndarray | None, samples: int = 40):
    """Masked temporal median in canvas space -> (canvas RGB uint8, valid bool)."""
    t_count = len(frames)
    idx = np.unique(np.linspace(0, t_count - 1, min(samples, t_count)).round().astype(int))
    cw, ch = cam.canvas
    stack = np.full((len(idx), ch, cw, 3), np.nan, np.float32)
    ones = np.ones(frames.shape[1:3], np.uint8)
    for i, t in enumerate(idx):
        img = warp(frames[t], cam.to_ref[t], cam.canvas).astype(np.float32)
        valid = warp(ones, cam.to_ref[t], cam.canvas, nearest=True).astype(bool)
        if exclude is not None:
            ex = warp(exclude[t].astype(np.uint8), cam.to_ref[t], cam.canvas, nearest=True).astype(bool)
            valid &= ~ex
        valid = cv2.erode(valid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        img[~valid] = np.nan
        stack[i] = img
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(stack, axis=0)
    valid = ~np.isnan(med[..., 0])
    return np.nan_to_num(med).clip(0, 255).astype(np.uint8), valid


def _residual_masks(frames, cam, bg, bg_valid, min_area):
    t_count, h, w, _ = frames.shape
    out = np.zeros((t_count, h, w), bool)
    for t in range(t_count):
        inv = cam.from_ref(t)
        bt = warp(bg, inv, (w, h)).astype(np.int16)
        vt = warp(bg_valid.astype(np.uint8), inv, (w, h), nearest=True).astype(bool)
        d = np.abs(cv2.GaussianBlur(frames[t], (5, 5), 0).astype(np.int16) - cv2.GaussianBlur(bt, (5, 5), 0)).max(axis=2)
        thr = max(22.0, float(np.percentile(d[vt], 50)) * 3 + 10) if vt.any() else 255
        m = (d > thr) & vt
        m = _clean(m, 5, 9)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
        keep = np.zeros_like(m)
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] >= min_area:
                keep |= lab == i
        out[t] = keep
    return out


def _components(m: np.ndarray, min_area: int) -> list[np.ndarray]:
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    return [_fill_holes(lab == i) for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= min_area]


def _track(per_frame: list[list[np.ndarray]], t_count: int, shape, min_len: int) -> list[np.ndarray]:
    tracks: list[dict] = []
    for t, comps in enumerate(per_frame):
        used = set()
        for tr in tracks:
            if tr["last"] < t - 3:
                continue
            best, bi = 0.0, None
            for i, c in enumerate(comps):
                if i in used:
                    continue
                s = _iou(tr["masks"][tr["last"]], c)
                if s > best:
                    best, bi = s, i
            if bi is not None and best >= 0.2:
                tr["masks"][t] = comps[bi]
                tr["last"] = t
                used.add(bi)
        for i, c in enumerate(comps):
            if i not in used:
                masks = np.zeros((t_count, *shape), bool)
                masks[t] = c
                tracks.append({"masks": masks, "last": t})
    return _merge_tracks([tr["masks"] for tr in tracks], t_count, min_len)


def _centroid(m):
    ys, xs = np.nonzero(m)
    return np.array([xs.mean(), ys.mean()]) if len(xs) else None


def _shift(m: np.ndarray, dx: float, dy: float) -> np.ndarray:
    M = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(m.astype(np.uint8), M, (m.shape[1], m.shape[0]), flags=cv2.INTER_NEAREST).astype(bool)


def _merge_tracks(tracks: list[np.ndarray], t_count: int, min_len: int, max_gap: int = 45) -> list[np.ndarray]:
    """Re-join a track broken by an occlusion/merge: B starts within max_gap frames after A ends, at the
    position A's recent velocity predicts, with a similar area. In the gap, the object's predicted mask is
    carved out of whichever track absorbed it (two objects touching form one blob)."""
    def span(m):
        idx = np.nonzero(m.reshape(t_count, -1).any(axis=1))[0]
        return idx[0], idx[-1], idx
    changed = True
    while changed:
        changed = False
        tracks.sort(key=lambda m: span(m)[0])
        for i in range(len(tracks)):
            a0, a1, ai = span(tracks[i])
            tail = ai[-min(6, len(ai)):]
            ca, cb = _centroid(tracks[i][tail[0]]), _centroid(tracks[i][tail[-1]])
            vel = (cb - ca) / max(1, tail[-1] - tail[0])
            area_a = tracks[i][a1].sum()
            diag = np.hypot(*tracks[i].shape[1:])
            for j in range(len(tracks)):
                if i == j:
                    continue
                b0, b1, bi = span(tracks[j])
                if not (a1 < b0 <= a1 + max_gap):
                    continue
                pred = cb + vel * (b0 - a1)
                c = _centroid(tracks[j][b0])
                ratio = tracks[j][b0].sum() / max(1, area_a)
                if np.linalg.norm(pred - c) < 0.05 * diag + 0.5 * (b0 - a1) and 0.4 < ratio < 2.5:
                    merged = tracks[i] | tracks[j]
                    # interpolate position across the gap, then take those pixels from the absorbing tracks
                    step = (c - cb) / max(1, b0 - a1)
                    for k, t in enumerate(range(a1 + 1, b0), start=1):
                        guess = _shift(tracks[i][a1], *(step * k))
                        others = [o for n, o in enumerate(tracks) if n not in (i, j)]
                        if not others:
                            continue
                        absorbed = guess & np.any([o[t] for o in others], axis=0)
                        merged[t] = absorbed
                        for o in others:
                            o[t] &= ~absorbed
                    tracks[i] = merged
                    del tracks[j]
                    changed = True
                    break
            if changed:
                break
    return [m for m in tracks if (m.reshape(t_count, -1).any(axis=1)).sum() >= min_len]


def spectral_saliency(rgb: np.ndarray) -> np.ndarray:
    """Hou & Zhang spectral residual saliency, normalised 0..1 at the input size."""
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    small = cv2.resize(g, (128, max(8, round(128 * g.shape[0] / g.shape[1]))), interpolation=cv2.INTER_AREA)
    f = np.fft.fft2(small)
    log_amp = np.log(np.abs(f) + 1e-6)
    residual = log_amp - cv2.blur(log_amp, (3, 3))
    sal = np.abs(np.fft.ifft2(np.exp(residual + 1j * np.angle(f)))) ** 2
    sal = cv2.GaussianBlur(sal.astype(np.float32), (9, 9), 2.5)
    sal = cv2.resize(sal, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_LINEAR)
    return (sal - sal.min()) / (sal.max() - sal.min() + 1e-9)


def _center_prior(h, w):
    yy, xx = np.mgrid[0:h, 0:w]
    return np.exp(-(((xx - w / 2) / (0.45 * w)) ** 2 + ((yy - h / 2) / (0.45 * h)) ** 2))


def _salient_subject(frame: np.ndarray, min_area: int) -> np.ndarray | None:
    h, w = frame.shape[:2]
    sal = spectral_saliency(frame) * _center_prior(h, w)
    thr = np.percentile(sal, 92)
    seed = _clean(sal >= thr, 3, 15)
    comps = _components(seed, max(16, min_area // 8))
    if not comps:
        return None
    seed = max(comps, key=lambda c: float((sal * c).sum()))
    ys, xs = np.nonzero(seed)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    pad_x, pad_y = int((x1 - x0) * 0.35) + 4, int((y1 - y0) * 0.35) + 4
    rect = (max(0, x0 - pad_x), max(0, y0 - pad_y), min(w - 1, x1 + pad_x) - max(0, x0 - pad_x),
            min(h - 1, y1 + pad_y) - max(0, y0 - pad_y))
    if rect[2] < 8 or rect[3] < 8 or rect[2] * rect[3] > 0.8 * w * h:
        return None
    gc = np.zeros((h, w), np.uint8)
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR), gc, rect, bgd, fgd, 5, cv2.GC_INIT_WITH_RECT)
    m = (gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)
    comps = _components(_clean(m, 3, 7), min_area)
    if not comps:
        return None
    m = max(comps, key=lambda c: c.sum())
    area = m.mean()
    return m if 0.01 <= area <= 0.6 else None


# --- local discoverer ------------------------------------------------------------------------------

class LocalDiscoverer:
    name = "local"

    def __init__(self, *, min_area_frac: float = 0.004, min_track_frac: float = 0.3, dilate_px: int = 2):
        self.min_area_frac, self.min_track_frac, self.dilate_px = min_area_frac, min_track_frac, dilate_px

    def discover(self, frames: np.ndarray, **_) -> Discovery:
        t0 = time.perf_counter()
        t_count, h, w, _ = frames.shape
        min_area = max(24, int(self.min_area_frac * h * w))
        cam = estimate_camera(frames)
        bg, valid = background_model(frames, cam, None)
        fg = _residual_masks(frames, cam, bg, valid, min_area)
        # second pass: camera and background without the found foreground
        cam = estimate_camera(frames, exclude=fg)
        bg, valid = background_model(frames, cam, fg)
        fg = _residual_masks(frames, cam, bg, valid, min_area)
        per_frame = [_components(fg[t], min_area) for t in range(t_count)]
        min_len = max(3, int(self.min_track_frac * t_count))
        motion_tracks = _track(per_frame, t_count, (h, w), min_len)

        objects: list[DiscoveredObject] = []
        for masks in motion_tracks:
            objects.append(DiscoveredObject("object", "foreground", masks, 0.0, "local:motion"))

        ref = cam.ref_index
        sal = _salient_subject(frames[ref], min_area)
        if sal is not None and not any(_iou(o.masks[ref], sal) > 0.3 for o in objects):
            masks = np.zeros((t_count, h, w), bool)
            for t in range(t_count):
                masks[t] = warp(sal.astype(np.uint8), cam.between(ref, t), (w, h), nearest=True).astype(bool)
            objects.append(DiscoveredObject("object", "foreground", masks, 0.0, "local:saliency"))

        prior = _center_prior(h, w)
        for o in objects:
            present = o.masks.reshape(t_count, -1).any(axis=1)
            idx = np.nonzero(present)[0]
            mid = idx[len(idx) // 2]
            s = spectral_saliency(frames[mid])
            area = float(o.masks[present].mean()) if present.any() else 0.0
            o.score = round(float((s * prior)[o.masks[mid]].mean()) * (0.5 + present.mean()) * min(1.0, area * 20), 4)
            o.extra = {"frames_present": int(present.sum()), "mean_area_frac": round(area, 4)}
        objects.sort(key=lambda o: -o.score)
        for i, o in enumerate(objects):
            o.role = "product" if i == 0 else "foreground"
            o.label = "product" if i == 0 else f"object {i}"
        call = {"tool": "decompose.local_discover", "arguments": {"frames": t_count, "size": [w, h]},
                "result": {"objects": len(objects), "methods": [o.method for o in objects]},
                "duration_ms": int((time.perf_counter() - t0) * 1000), "cost_usd": 0.0}
        return Discovery(objects, cam, [call])


# --- paid discoverer (VLM -> SAM-3), opt-in only ---------------------------------------------------

VLM_ENDPOINT = "fal-ai/any-llm/vision"
VLM_MODEL = "google/gemini-2.5-flash"
EST_COST = {"vlm": 0.002, "sam3_per_object": 0.05}  # estimates, reported as such; real cost unknown


class BudgetError(RuntimeError):
    pass


class FalDiscoverer:
    """VLM names objects; Kristina's SAM-3 adapter segments each one independently. Paid: needs an explicit
    ``budget_usd`` covering the estimate (otherwise BudgetError before any call) AND an active Core provider
    gateway, through which every upload and call is authorized, priced and traced. No direct-credential path."""

    name = "fal"

    def __init__(self, *, budget_usd: float, client=None, max_objects: int = 3):
        self.budget_usd, self.client, self.max_objects = float(budget_usd), client, max_objects

    def _client(self):
        if self.client is not None:
            return self.client
        from core.providers import gateway_fal_client
        client = gateway_fal_client(operation="decompose.discover", endpoint_class="video", timeout_s=240,
                                    cost_estimate_usd=EST_COST["vlm"] + EST_COST["sam3_per_object"] * self.max_objects)
        if client is None:
            raise BudgetError("no Core provider gateway in this run context: paid discovery runs only inside an "
                              "authorized Core run (paid authorization + spending limit); no call made")
        return client

    def discover(self, frames: np.ndarray, *, video_path: Path, frame_range=None, **_) -> Discovery:
        est = EST_COST["vlm"] + EST_COST["sam3_per_object"] * self.max_objects
        if self.budget_usd < est:
            raise BudgetError(f"estimated ${est:.2f} exceeds budget ${self.budget_usd:.2f}; no call made")
        from semantic.fal_sam import FalSamVideoSegmenter  # Kristina's SAM-3 adapter, reused as-is

        client = self._client()
        t_count, h, w, _ = frames.shape
        idx = sorted({round(i * (t_count - 1) / 5) for i in range(6)})
        calls = []
        with tempfile.TemporaryDirectory(prefix="decompose-vlm-") as d:
            sheet = Path(d) / "sheet.jpg"
            cv2.imwrite(str(sheet), cv2.cvtColor(cv2.hconcat([frames[i] for i in idx]), cv2.COLOR_RGB2BGR))
            prompt = ("This contact sheet shows frames of one generated ad video, left to right. List the distinct "
                      f"physical objects worth editing separately (at most {self.max_objects}): the advertised product "
                      "first, then other foreground objects/people. Exclude background, sky, floor, walls and text. "
                      'Return JSON only: {"objects":[{"name":"...","role":"product|foreground","sam_prompt":"2-4 word noun phrase"}]}')
            t1 = time.perf_counter()
            res = client.subscribe(VLM_ENDPOINT, {"model": VLM_MODEL, "prompt": prompt,
                                                  "image_urls": [client.upload_file(str(sheet))]})
            raw = res.get("output") or res.get("text") or res.get("response") or "{}"
            data = raw if isinstance(raw, dict) else json.loads(str(raw).strip().removeprefix("```json").removesuffix("```"))
            calls.append({"tool": VLM_ENDPOINT, "arguments": {"model": VLM_MODEL, "frames": idx},
                          "result": data, "duration_ms": int((time.perf_counter() - t1) * 1000),
                          "cost_usd": res.get("cost_usd", EST_COST["vlm"]), "cost_estimated": "cost_usd" not in res})
        items = [o for o in (data.get("objects") or []) if isinstance(o, dict) and o.get("sam_prompt")][: self.max_objects]
        seg = FalSamVideoSegmenter(client=client)
        t2 = time.perf_counter()
        layers = seg.segment_many(video_path, [(f"obj{i}", o["sam_prompt"]) for i, o in enumerate(items)],
                                  height=h, width=w) if items else []
        calls.append({"tool": "fal-ai/sam-3/video-rle", "arguments": {"prompts": [o["sam_prompt"] for o in items]},
                      "result": {"layers": len(layers)}, "duration_ms": int((time.perf_counter() - t2) * 1000),
                      "cost_usd": EST_COST["sam3_per_object"] * len(items), "cost_estimated": True})
        objects = []
        for o, layer in zip(items, layers):
            a0 = frame_range[0] if frame_range else 0
            m = np.stack([layer.masks.frame(min(a0 + t, layer.masks.frame_count - 1)) for t in range(t_count)])
            if m.shape[1:] != (h, w):
                m = np.stack([cv2.resize(x.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool) for x in m])
            objects.append(DiscoveredObject(o.get("name", o["sam_prompt"]), o.get("role", "foreground"), m,
                                            1.0, "fal:vlm+sam3", prompt=o["sam_prompt"]))
        cam = estimate_camera(frames, exclude=np.any([o.masks for o in objects], axis=0) if objects else None)
        return Discovery(objects, cam, calls, cost_usd=sum(c["cost_usd"] for c in calls))
