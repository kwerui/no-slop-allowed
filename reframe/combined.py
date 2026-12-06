"""Expand + Stabilise: stabilise without forced zoom or crop by generating the background it uncovers.

1. plan_stabilise on the source -> per-frame corrections C_t and the margins they need
2. AI Expand the ORIGINAL (unstabilised) clip by exactly those margins (provider + align + composite)
3. warp each expanded frame with C_t (shifted by the margin offset) back to the source size

Output keeps the source resolution, field of view, subject scale, frame count, duration and audio.
Source pixels are resampled once by the stabilising warp (unavoidable); every output pixel the source
cannot cover comes from the generated margin, never from zoom, stretching or reflection.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np

from .expand import expand_frames, finish
from .geometry import canvas_from_margins
from .io import read_full, save_masks, sha256_file
from .metrics import psnr, temporal_consistency
from .providers import PROVIDERS, PaidApproval, Provider
from .stabilise import StabilisePlan, camera_jitter, plan_stabilise


def expand_stabilise(source_video: str | Path, out_dir: str | Path, *, provider: str | Provider = "ltx", prompt: str = "",
                     approval: PaidApproval | None = None, strength: float = 1.0, smoothness: float = 1.0,
                     max_correction: float = 0.15, layers: dict[str, np.ndarray] | None = None,
                     protected: set[str] | None = None, seed: int = 7, truth: np.ndarray | None = None,
                     plan: StabilisePlan | None = None) -> dict:
    t_all = time.monotonic()
    source_video, out_dir = Path(source_video), Path(out_dir)
    src_sha = sha256_file(source_video)
    src, info = read_full(source_video)
    t_count, h, w, _ = src.shape
    layers = layers or {}
    protected = set(protected or layers)
    exclude = np.any(np.stack([layers[k] for k in protected]), axis=0) if protected else None
    timings = {}

    t0 = time.monotonic()
    if plan is None:
        plan = plan_stabilise(src, exclude=exclude, strength=strength, smoothness=smoothness, max_correction=max_correction)
    timings["stabilise_plan_s"] = round(time.monotonic() - t0, 3)
    canvas = canvas_from_margins(w, h, plan.margins)

    prov = PROVIDERS[provider]() if isinstance(provider, str) else provider
    ex = expand_frames(src, info.fps, source_video, canvas, out_dir / "work", provider=prov, prompt=prompt,
                       approval=approval, layers=layers, protected=protected, seed=seed)
    timings.update({f"expand_{k}": v for k, v in ex.report["timings"].items()})

    t0 = time.monotonic()
    off_inv = np.linalg.inv(canvas.offset())
    out = np.empty_like(src)
    from_source = np.empty((t_count, h, w), bool)
    holes = np.empty((t_count, h, w), bool)
    out_layers = {k: np.empty((t_count, h, w), bool) for k in layers}
    src_in_out = []
    ones_c = np.full((canvas.height, canvas.width), 255, np.uint8)
    src_c = canvas.src_mask().astype(np.uint8) * 255
    ones_s = np.full((h, w), 255, np.uint8)
    for t in range(t_count):
        m = plan.corrections[t] @ off_inv                     # canvas px -> stabilised output px
        out[t] = cv2.warpPerspective(ex.frames[t], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        holes[t] = cv2.warpPerspective(ones_c, m, (w, h), flags=cv2.INTER_NEAREST) == 0
        from_source[t] = cv2.warpPerspective(src_c, m, (w, h), flags=cv2.INTER_NEAREST) > 0
        for k, lm in ex.layers.items():
            out_layers[k][t] = cv2.warpPerspective(lm[t].astype(np.uint8) * 255, m, (w, h), flags=cv2.INTER_NEAREST) > 0
        vis = cv2.warpPerspective(ones_s, plan.corrections[t], (w, h), flags=cv2.INTER_NEAREST) > 0
        src_in_out.append(float(vis.sum()) / (w * h))        # share of the source frame's area kept in the output
    timings["stabilise_warp_s"] = round(time.monotonic() - t0, 3)

    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    final, _ = finish(out, info.fps, source_video, out_dir, "expand_stabilise")
    timings["encode_s"] = round(time.monotonic() - t0, 3)

    t0 = time.monotonic()
    jit_before = camera_jitter(src)
    jit_after = camera_jitter(out)
    tc = temporal_consistency(out, ~from_source)
    timings["metrics_s"] = round(time.monotonic() - t0, 3)
    zoom = plan.stats["conventional_crop_zoom"]
    report = {
        "operation": "expand_stabilise", "label": ex.report["label"],
        "provider": ex.report["provider"], "stabilise": plan.stats, "expand_canvas": canvas.as_dict(),
        "alignment": ex.report["alignment"], "colour_match": ex.report["colour_match"],
        "jitter_before": jit_before, "jitter_after": jit_after,
        "jitter_reduction": round(1 - jit_after["shake_rms_px"] / max(jit_before["shake_rms_px"], 1e-6), 4),
        "holes_px_total": int(holes.sum()), "zoom_applied": 1.0, "crop_applied": False,
        "output_from_source_fraction_mean": round(float(from_source.mean()), 5),
        "output_generated_fraction_mean": round(float((~from_source).mean()), 5),
        "retained_source_area_fraction_mean": round(float(np.mean(src_in_out)), 5),
        "retained_source_area_fraction_min": round(float(np.min(src_in_out)), 5),
        "conventional_crop": {"zoom": zoom, "retained_source_area_fraction": round(1 / zoom ** 2, 5)},
        "temporal_consistency": tc,
        "protected_layers": sorted(protected),
        "protected_layers_touching_edge": ex.report["protected_layers_touching_edge"],
        "timings": timings,
    }
    if truth is not None:
        report["fixture_truth_psnr_generated"] = psnr(out, truth, ~from_source)
    report["timings"]["total_s"] = round(time.monotonic() - t_all, 3)
    report.update({"source": {"path": source_video.name, "sha256": src_sha, "frames": t_count, "fps": str(info.fps),
                              "width": w, "height": h},
                   "source_unchanged": sha256_file(source_video) == src_sha, "output": final.name})
    save_masks(out_dir / "expand_stabilise_layers.npz", generated=~from_source, **out_layers)
    (out_dir / "stabilise_plan.json").write_text(json.dumps(plan.to_json()), encoding="utf-8")
    (out_dir / "expand_stabilise_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return {"output": final, "report": report, "frames": out, "plan": plan, "expanded": ex}
