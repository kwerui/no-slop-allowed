"""AI Expand: temporally consistent generative outpainting beyond the original frame.

Pipeline (deterministic parts are OpenCV/FFmpeg; the only generative step is the provider):
1. geometry   canvas from aspect/expand/anchor or explicit margins; source placed 1:1 (never resampled)
2. provider   fal video outpaint (LTX primary, Luma alternative) on the original clip, or the static
              background path: one camera-space plate outpainted by FLUX and warped per frame
3. align      provider output registered to the real source (global similarity + temporal lag)
4. colour     provider colours matched to the source on a ring inside the border, smoothed over time
5. composite  generated pixels outside the source rectangle, ORIGINAL pixels inside it, byte-exact
6. layers     semantic layer masks shifted into canvas coordinates; protected layers that touch the
              frame edge are reported (the generator continues them)
Never: mirrored/reflected borders, stretching, or zoom. Without a generative provider nothing is
produced (the fixture provider is offline-test only and labelled).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from decompose.motion import estimate_camera, warp

from .align import align_provider, colour_match, warp_provider
from .geometry import Canvas, Margins, canvas_for_aspect, canvas_from_margins
from .io import mux_audio, read_full, save_masks, sha256_file, write_video
from .metrics import psnr, seam_metric, temporal_consistency
from .providers import (PROVIDERS, FluxPlateOutpaint, OutpaintRequest, OutpaintResult, PaidApproval, Provider)

ORIGIN_SOURCE, ORIGIN_GENERATED = 0, 1


@dataclass
class ExpandResult:
    canvas: Canvas
    frames: np.ndarray                  # (T, H, W, 3) composited canvas frames
    generated: np.ndarray               # (H, W) bool: generated pixels (same every frame for expand)
    provider: OutpaintResult
    layers: dict[str, np.ndarray] = field(default_factory=dict)   # tracking_id -> (T,H,W) canvas masks
    report: dict = field(default_factory=dict)
    output: Path | None = None


def resolve_canvas(src_w: int, src_h: int, *, aspect: str | float | None = None, expand: float = 0.0,
                   anchor: tuple[float, float] = (0.5, 0.5), margins: Margins | dict | None = None) -> Canvas:
    if margins is not None:
        m = margins if isinstance(margins, Margins) else Margins(**margins)
        return canvas_from_margins(src_w, src_h, m)
    if aspect is None and expand <= 0:
        raise ValueError("give aspect, expand or margins")
    return canvas_for_aspect(src_w, src_h, aspect if aspect is not None else src_w / src_h, expand=expand, anchor=anchor)


def _layers_to_canvas(layers: dict[str, np.ndarray], canvas: Canvas) -> dict[str, np.ndarray]:
    out = {}
    ys, xs = canvas.src_slice()
    for k, m in layers.items():
        c = np.zeros((m.shape[0], canvas.height, canvas.width), bool)
        c[:, ys, xs] = m
        out[k] = c
    return out


def _edge_contact(layers: dict[str, np.ndarray], protected: set[str], px: int = 2) -> list[dict]:
    hits = []
    for k in protected:
        m = layers[k]
        edge = np.zeros(m.shape[1:], bool)
        edge[:px] = edge[-px:] = True
        edge[:, :px] = edge[:, -px:] = True
        frames = np.flatnonzero((m & edge).any(axis=(1, 2)))
        if frames.size:
            hits.append({"layer": k, "frames_touching_edge": int(frames.size), "first": int(frames[0])})
    return hits


def _static_plate(src: np.ndarray, exclude: np.ndarray | None, canvas: Canvas, workdir: Path):
    """Camera-space background plate (temporal median of the camera-compensated frames, protected/moving
    pixels excluded) and the margins the plate needs so every canvas frame is covered."""
    t_count, h, w, _ = src.shape
    cam = estimate_camera(src, exclude, max_canvas_scale=3.0)
    cw, ch = cam.canvas
    acc = np.zeros((ch, cw, 3), np.float64)
    cnt = np.zeros((ch, cw), np.float64)
    picks = np.linspace(0, t_count - 1, min(t_count, 40)).astype(int)
    stack, valid = [], []
    for t in picks:
        wf = warp(src[t], cam.to_ref[t], (cw, ch))
        vm = warp(np.full((h, w), 255, np.uint8) if exclude is None else (~exclude[t]).astype(np.uint8) * 255,
                  cam.to_ref[t], (cw, ch), nearest=True) > 0
        stack.append(wf)
        valid.append(vm)
    stack = np.stack(stack).astype(np.float32)
    valid = np.stack(valid)
    stack[~valid] = np.nan
    plate = np.nanmedian(stack, axis=0)
    seen = valid.any(axis=0)
    plate = np.nan_to_num(plate, nan=0).clip(0, 255).astype(np.uint8)
    ys, xs = np.nonzero(seen)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    plate_crop = plate[y0:y1, x0:x1]
    # canvas corners of every frame mapped into plate space -> how far the plate must be extended
    shift = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], float)
    corners = np.array([[0, 0, 1], [canvas.width, 0, 1], [canvas.width, canvas.height, 1], [0, canvas.height, 1]], float).T
    l = t_ = r = b = 0.0
    canvas_to_plate = []
    for t in range(t_count):
        m = shift @ cam.to_ref[t] @ np.linalg.inv(canvas.offset())
        canvas_to_plate.append(m)
        p = m @ corners
        p = p[:2] / p[2]
        l, t_ = max(l, -p[0].min()), max(t_, -p[1].min())
        r, b = max(r, p[0].max() - (x1 - x0)), max(b, p[1].max() - (y1 - y0))
    pm = Margins(*(int(np.ceil(v)) + 8 for v in (l, t_, r, b)))
    path = Path(workdir) / "background_plate.png"
    cv2.imwrite(str(path), cv2.cvtColor(plate_crop, cv2.COLOR_RGB2BGR))
    holes = (~seen[y0:y1, x0:x1]).mean()
    return path, pm, canvas_to_plate, {"plate_size": [int(x1 - x0), int(y1 - y0)], "plate_unseen_fraction": round(float(holes), 5)}


def expand_frames(src: np.ndarray, fps, source_video: Path, canvas: Canvas, workdir: Path, *, provider: Provider,
                  prompt: str, approval: PaidApproval | None = None, layers: dict[str, np.ndarray] | None = None,
                  protected: set[str] | None = None, seed: int = 7) -> ExpandResult:
    """Core AI Expand on decoded frames (also used by combined mode)."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    timings = {}
    t_count, h, w, _ = src.shape
    layers = layers or {}
    protected = set(protected or {k for k in layers})
    exclude = np.any(np.stack([layers[k] for k in protected]), axis=0) if protected else None

    t0 = time.monotonic()
    if isinstance(provider, FluxPlateOutpaint):
        plate, pm, canvas_to_plate, plate_stats = _static_plate(src, exclude, canvas, workdir)
        req = OutpaintRequest(source_video, canvas, fps, t_count, prompt, seed, plate_image=plate, plate_margins=pm)
    else:
        req = OutpaintRequest(source_video, canvas, fps, t_count, prompt, seed)
        plate_stats = None
    timings["prepare_s"] = round(time.monotonic() - t0, 3)

    t0 = time.monotonic()
    res = provider.run(req, workdir, approval=approval)
    timings["provider_s"] = round(time.monotonic() - t0, 3)

    t0 = time.monotonic()
    if res.kind == "plate":
        big = cv2.cvtColor(cv2.imread(str(res.output)), cv2.COLOR_BGR2RGB)
        # flux keeps the reference at (expand_left, expand_top); verify with phase correlation
        ref = cv2.cvtColor(cv2.imread(str(req.plate_image)), cv2.COLOR_BGR2RGB)
        crop = big[pm.top:pm.top + ref.shape[0], pm.left:pm.left + ref.shape[1]]
        (dx, dy), _ = cv2.phaseCorrelate(cv2.cvtColor(ref, cv2.COLOR_RGB2GRAY).astype(np.float32),
                                         cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32))
        off = np.array([[1, 0, pm.left + dx], [0, 1, pm.top + dy], [0, 0, 1]], float)
        aligned = np.stack([cv2.warpPerspective(big, np.linalg.inv(off @ m), (canvas.width, canvas.height),
                                                flags=cv2.INTER_LINEAR) for m in canvas_to_plate])
        align_stats = {"plate_registration_shift_px": [round(dx, 3), round(dy, 3)], **(plate_stats or {})}
    else:
        prov, _ = read_full(res.output)
        al = align_provider(src, prov, canvas, res.placement)
        aligned = warp_provider(prov, al, canvas)
        align_stats = al.stats
    timings["align_s"] = round(time.monotonic() - t0, 3)

    t0 = time.monotonic()
    matched, colour_stats = colour_match(src, aligned, canvas)
    out = matched
    ys, xs = canvas.src_slice()
    out[:, ys, xs] = src                                           # original pixels, untouched
    generated = ~canvas.src_mask()
    timings["composite_s"] = round(time.monotonic() - t0, 3)
    canvas_layers = _layers_to_canvas(layers, canvas)

    exact = bool(np.array_equal(out[:, ys, xs], src))
    report = {
        "operation": "ai_expand", "canvas": canvas.as_dict(),
        "provider": {"name": res.provider, "endpoint": res.endpoint, "generative": res.generative,
                     "fixture": res.fixture, "elapsed_s": res.elapsed_s, "placement": res.placement.as_dict(),
                     "response": res.response},
        "label": "AI EXPAND" if res.generative else "FIXTURE (offline ground truth, NOT generative)",
        "alignment": align_stats, "colour_match": colour_stats,
        "source_pixels_preserved_exact": exact,
        "generated_area_fraction": round(float(generated.mean()), 5),
        "retained_source_area_fraction": 1.0,
        "protected_layers": sorted(protected),
        "protected_layers_touching_edge": _edge_contact(layers, protected) if layers else [],
        "timings": timings,
    }
    return ExpandResult(canvas, out, generated, res, canvas_layers, report)


def finish(result_frames: np.ndarray, fps, source_video: Path, out_dir: Path, name: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = write_video(out_dir / f"{name}.video.mp4", result_frames, fps, crf=14)
    final = mux_audio(tmp, source_video, out_dir / f"{name}.mp4")
    return final, out_dir


def ai_expand(source_video: str | Path, out_dir: str | Path, *, aspect: str | float | None = None, expand: float = 0.0,
              anchor: tuple[float, float] = (0.5, 0.5), margins: Margins | dict | None = None, provider: str | Provider = "ltx",
              prompt: str = "", approval: PaidApproval | None = None, layers: dict[str, np.ndarray] | None = None,
              protected: set[str] | None = None, seed: int = 7, truth: np.ndarray | None = None) -> ExpandResult:
    """Callable AI Expand. Writes ``<out_dir>/expand.mp4`` (+ audio), ``expand_report.json``,
    ``expand_layers.npz`` (canvas-space layer masks + generated-area mask). The source file is never written."""
    t_all = time.monotonic()
    source_video, out_dir = Path(source_video), Path(out_dir)
    src_sha = sha256_file(source_video)
    src, info = read_full(source_video)
    canvas = resolve_canvas(info.width, info.height, aspect=aspect, expand=expand, anchor=anchor, margins=margins)
    prov = PROVIDERS[provider]() if isinstance(provider, str) else provider
    r = expand_frames(src, info.fps, source_video, canvas, out_dir / "work", provider=prov, prompt=prompt,
                      approval=approval, layers=layers, protected=protected, seed=seed)
    t0 = time.monotonic()
    final, _ = finish(r.frames, info.fps, source_video, out_dir, "expand")
    r.report["timings"]["encode_s"] = round(time.monotonic() - t0, 3)
    t0 = time.monotonic()
    r.report["temporal_consistency"] = temporal_consistency(r.frames, r.generated)
    r.report["seam"] = seam_metric(r.frames, canvas.src_mask())
    if truth is not None:      # fixtures only: compare the generated area with the true wide scene
        r.report["fixture_truth_psnr_generated"] = psnr(r.frames, truth, r.generated)
    r.report["timings"]["metrics_s"] = round(time.monotonic() - t0, 3)
    r.report["timings"]["total_s"] = round(time.monotonic() - t_all, 3)
    r.report.update({"source": {"path": source_video.name, "sha256": src_sha, "frames": int(src.shape[0]),
                                "fps": str(info.fps), "width": info.width, "height": info.height},
                     "source_unchanged": sha256_file(source_video) == src_sha, "output": final.name})
    save_masks(out_dir / "expand_layers.npz", generated=r.generated, **r.layers)
    (out_dir / "expand_report.json").write_text(json.dumps(r.report, indent=2), encoding="utf-8")
    r.output = final
    return r
