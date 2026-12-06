"""Callable APIs + a non-destructive, reversible edit stack for the editor.

    from reframe import ai_expand, intelligent_stabilise, expand_stabilise, EditStack

Each operation reads the source, writes new files into its own output folder and never touches the
source (its SHA-256 is checked before and after). Expand is exactly invertible (crop ``src_rect``);
Stabilise stores its per-frame corrections, whose inverses map every output pixel back to the source.
EditStack records operations in ``edits.json`` with undo/redo; undo never deletes rendered outputs.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .combined import expand_stabilise
from .expand import ai_expand, finish
from .io import read_full, save_masks, sha256_file
from .providers import PaidApproval
from .stabilise import apply_stabilise, camera_jitter, plan_stabilise

SCHEMA = "unflat.reframe.edits/0.1"
KINDS = ("expand", "stabilise", "expand_stabilise")


def intelligent_stabilise(source_video: str | Path, out_dir: str | Path, *, strength: float = 1.0, smoothness: float = 1.0,
                          max_correction: float = 0.15, fill: str = "none", layers: dict[str, np.ndarray] | None = None) -> dict:
    """Stabilise only. fill="none": output keeps the source size, uncovered pixels are black and reported
    (use expand_stabilise to generate them); fill="crop": conventional zoom-crop, labelled as such."""
    t_all = time.monotonic()
    source_video, out_dir = Path(source_video), Path(out_dir)
    sha = sha256_file(source_video)
    src, info = read_full(source_video)
    layers = layers or {}
    exclude = np.any(np.stack(list(layers.values())), axis=0) if layers else None
    t0 = time.monotonic()
    plan = plan_stabilise(src, exclude=exclude, strength=strength, smoothness=smoothness, max_correction=max_correction)
    t_plan = time.monotonic() - t0
    t0 = time.monotonic()
    out, cov = apply_stabilise(src, plan, fill=fill)
    t_warp = time.monotonic() - t0
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    final, _ = finish(out, info.fps, source_video, out_dir, f"stabilise_{fill}")
    t_enc = time.monotonic() - t0
    t0 = time.monotonic()
    before, after = camera_jitter(src), camera_jitter(out, valid=cov)
    t_met = time.monotonic() - t0
    zoom = plan.stats["conventional_crop_zoom"] if fill == "crop" else 1.0
    report = {"operation": "intelligent_stabilise", "fill": fill,
              "label": "STABILISE (conventional zoom-crop)" if fill == "crop" else "STABILISE (no zoom; uncovered area reported)",
              "stabilise": plan.stats, "jitter_before": before, "jitter_after": after,
              "jitter_reduction": round(1 - after["shake_rms_px"] / max(before["shake_rms_px"], 1e-6), 4),
              "zoom_applied": zoom, "uncovered_output_fraction_mean": round(float((~cov).mean()), 5),
              "retained_source_area_fraction": round(1 / zoom ** 2, 5) if fill == "crop" else None,
              "timings": {"plan_s": round(t_plan, 3), "warp_s": round(t_warp, 3), "encode_s": round(t_enc, 3),
                          "metrics_s": round(t_met, 3), "total_s": round(time.monotonic() - t_all, 3)},
              "source": {"path": source_video.name, "sha256": sha, "frames": int(src.shape[0]), "fps": str(info.fps)},
              "source_unchanged": sha256_file(source_video) == sha, "output": final.name}
    save_masks(out_dir / f"stabilise_{fill}_coverage.npz", coverage=cov)
    (out_dir / "stabilise_plan.json").write_text(json.dumps(plan.to_json()), encoding="utf-8")
    (out_dir / f"stabilise_{fill}_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return {"output": final, "report": report, "frames": out, "coverage": cov, "plan": plan}


def invert_expand(frames: np.ndarray, src_rect: dict) -> np.ndarray:
    """Exact inverse of AI Expand: the original frames are the source rectangle of the canvas."""
    x, y, w, h = (int(src_rect[k]) for k in ("src_x", "src_y", "src_w", "src_h"))
    return frames[:, y:y + h, x:x + w]


@dataclass
class EditStack:
    """Persistent op list for one source clip; outputs are cached by an op hash, undo/redo move a cursor."""
    project_dir: Path

    def __post_init__(self) -> None:
        self.project_dir = Path(self.project_dir)
        self.path = self.project_dir / "edits.json"

    def load(self) -> dict:
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return {"schema": SCHEMA, "source": None, "ops": [], "cursor": 0}

    def _save(self, d: dict) -> dict:
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, indent=2), encoding="utf-8")
        return d

    def init(self, source_video: str | Path) -> dict:
        p = Path(source_video).resolve()
        return self._save({"schema": SCHEMA, "source": {"path": str(p), "sha256": sha256_file(p)}, "ops": [], "cursor": 0})

    def current_input(self) -> Path:
        d = self.load()
        active = d["ops"][: d["cursor"]]
        return Path(active[-1]["output"]) if active else Path(d["source"]["path"])

    def apply(self, kind: str, params: dict, *, provider=None, approval: PaidApproval | None = None, **kw) -> dict:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        d = self.load()
        if not d["source"]:
            raise ValueError("call init(source_video) first")
        if sha256_file(Path(d["source"]["path"])) != d["source"]["sha256"]:
            raise RuntimeError("source file changed since init; refusing to edit")
        inp = self.current_input()
        key = hashlib.sha256(json.dumps([str(inp), kind, params, getattr(provider, "name", provider)], sort_keys=True,
                                        default=str).encode()).hexdigest()[:12]
        out_dir = self.project_dir / "ops" / f"{kind}-{key}"
        if kind == "expand":
            r = ai_expand(inp, out_dir, provider=provider or "ltx", approval=approval, **params, **kw)
            out, rep = r.output, r.report
        elif kind == "stabilise":
            r = intelligent_stabilise(inp, out_dir, **params, **kw)
            out, rep = r["output"], r["report"]
        else:
            r = expand_stabilise(inp, out_dir, provider=provider or "ltx", approval=approval, **params, **kw)
            out, rep = r["output"], r["report"]
        op = {"id": f"{kind}-{key}", "kind": kind, "params": params, "input": str(inp), "output": str(out),
              "report": str(out_dir / f"{Path(out).stem}_report.json"), "label": rep.get("label")}
        d["ops"] = d["ops"][: d["cursor"]] + [op]
        d["cursor"] = len(d["ops"])
        self._save(d)
        return op

    def undo(self) -> dict:
        d = self.load()
        d["cursor"] = max(0, d["cursor"] - 1)
        return self._save(d)

    def redo(self) -> dict:
        d = self.load()
        d["cursor"] = min(len(d["ops"]), d["cursor"] + 1)
        return self._save(d)
