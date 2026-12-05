"""Editable project manifest (``unflat.project/0.1``) and non-destructive edit operations.

The manifest references immutable media (source video, background plate, mask files). Edits are an
operation log with a cursor: ``state = base layers + history[:cursor]``. Undo/redo move the cursor; a
new edit after an undo drops the redo tail. Nothing in the source or in the decomposition media is ever
rewritten by an edit.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np

SCHEMA = "unflat.project/0.1"
IDENTITY = {"dx": 0.0, "dy": 0.0, "scale": 1.0, "rotation_deg": 0.0}
OPS = {"move", "set_transform", "scale", "rotate", "delete", "restore", "hide", "show", "lock", "unlock",
       "reorder", "replace", "clear_replacement", "set_text", "mute", "unmute"}


class EditError(ValueError):
    pass


# --- stable ids + mask files -----------------------------------------------------------------------

def stable_id(prefix: str, *parts) -> str:
    return f"{prefix}-" + hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:10]


def rle_column_major(mask: np.ndarray) -> list[int]:
    """COCO-style uncompressed RLE, column-major, starting with background (same as SAM-3 output and
    ``semantic.models.decode_uncompressed_rle``)."""
    flat = np.asarray(mask, bool).flatten(order="F")
    if not flat.size:
        return []
    change = np.flatnonzero(np.diff(flat.astype(np.int8))) + 1
    bounds = np.concatenate([[0], change, [flat.size]])
    runs = np.diff(bounds).tolist()
    return ([0] + runs) if flat[0] else runs


def save_masks(path: Path, masks: np.ndarray) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, packed=np.packbits(masks.astype(bool), axis=-1), shape=np.array(masks.shape))
    rle_path = path.with_suffix(".rle.json")
    rle_path.write_text(json.dumps({"format": "coco-uncompressed-rle/column-major", "height": int(masks.shape[1]),
                                    "width": int(masks.shape[2]), "frames": [rle_column_major(m) for m in masks]}),
                        encoding="utf-8")
    return {"uri": path.name, "rle_uri": rle_path.name, "frames": int(masks.shape[0]),
            "sha256": hashlib.sha256(np.packbits(masks.astype(bool)).tobytes()).hexdigest()}


def load_masks(path: Path) -> np.ndarray:
    d = np.load(path)
    t, h, w = (int(x) for x in d["shape"])
    return np.unpackbits(d["packed"], axis=-1, count=w).astype(bool).reshape(t, h, w)


def bbox_track(masks: np.ndarray) -> list[list[int] | None]:
    out = []
    for m in masks:
        ys, xs = np.nonzero(m)
        out.append(None if not len(xs) else [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1),
                                              int(ys.max() - ys.min() + 1)])
    return out


# --- manifest i/o ----------------------------------------------------------------------------------

def load_project(project_dir: Path) -> dict:
    return json.loads((Path(project_dir) / "project.json").read_text(encoding="utf-8"))


def save_project(project_dir: Path, project: dict) -> Path:
    p = Path(project_dir) / "project.json"
    tmp = p.with_suffix(".json.partial")
    tmp.write_text(json.dumps(project, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def _find(items: list[dict], key: str, ident: str) -> dict:
    for it in items:
        if it[key] == ident:
            return it
    raise EditError(f"unknown {key} {ident!r}")


def _items(state: dict) -> dict[str, tuple[str, dict]]:
    out = {l["layer_id"]: ("layer", l) for l in state["layers"]}
    out.update({t["track_id"]: ("text", t) for t in state["tracks"]["text"]})
    out.update({t["track_id"]: ("audio", t) for t in state["tracks"]["audio"]})
    return out


# --- operations ------------------------------------------------------------------------------------

def apply_op(state: dict, op: dict) -> None:
    """Apply one operation in place on a materialised state. Raises EditError (state unchanged)."""
    if not isinstance(op, dict) or op.get("op") not in OPS:
        raise EditError(f"unknown op {op!r}; known: {sorted(OPS)}")
    kind = op["op"]
    target = op.get("layer_id") or op.get("track_id")
    if not target:
        raise EditError(f"{kind}: layer_id or track_id required")
    items = _items(state)
    if target not in items:
        raise EditError(f"{kind}: unknown id {target!r}")
    what, it = items[target]
    if it.get("locked") and kind not in ("unlock", "lock"):
        raise EditError(f"{kind}: {target} is locked")

    def num(name, default=None):
        v = op.get(name, default)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not np.isfinite(v):
            raise EditError(f"{kind}: {name} must be a number")
        return float(v)

    if what in ("text", "audio") and kind not in ("hide", "show", "lock", "unlock", "set_text", "mute", "unmute"):
        raise EditError(f"{kind} is not supported on {what} tracks")
    if it.get("kind") == "background" and kind in ("move", "set_transform", "scale", "rotate"):
        raise EditError(f"{kind}: the background layer cannot be transformed")
    tr = it.get("transform")
    if kind == "move":
        tr["dx"] += num("dx", 0.0)
        tr["dy"] += num("dy", 0.0)
    elif kind == "set_transform":
        for k in IDENTITY:
            if k in op:
                tr[k] = num(k)
    elif kind == "scale":
        f = num("factor")
        if not 0.05 <= tr["scale"] * f <= 20:
            raise EditError("scale: resulting scale must be within 0.05..20")
        tr["scale"] *= f
    elif kind == "rotate":
        tr["rotation_deg"] = (tr["rotation_deg"] + num("deg")) % 360
    elif kind == "delete":
        if it.get("kind") == "background":
            raise EditError("delete: use hide or replace for the background")
        it["deleted"] = True
    elif kind == "restore":
        it["deleted"] = False
    elif kind in ("hide", "show"):
        it["visible"] = kind == "show"
    elif kind in ("lock", "unlock"):
        it["locked"] = kind == "lock"
    elif kind in ("mute", "unmute"):
        if what != "audio":
            raise EditError(f"{kind} only applies to audio tracks")
        it["muted"] = kind == "mute"
    elif kind == "set_text":
        if what != "text" or not isinstance(op.get("text"), str) or not op["text"].strip():
            raise EditError("set_text needs a text track and non-empty text")
        it["text"] = op["text"]
    elif kind == "reorder":
        if it.get("kind") == "background":
            raise EditError("reorder: the background stays at the bottom")
        z = op.get("z")
        if not isinstance(z, int) or isinstance(z, bool) or z < 1:
            raise EditError("reorder: z must be an integer >= 1 (0 is the background)")
        it["z"] = z
    elif kind == "replace":
        uri = op.get("asset_uri")
        if not isinstance(uri, str) or not uri:
            raise EditError("replace: asset_uri required (local image or video)")
        it["replacement"] = {"asset_uri": uri, "fit": op.get("fit", "contain")}
    elif kind == "clear_replacement":
        it["replacement"] = None


def materialize(project: dict, cursor: int | None = None) -> dict:
    """Effective state after history[:cursor] (default: the project's cursor)."""
    state = {"layers": copy.deepcopy(project["layers"]), "tracks": copy.deepcopy(project["tracks"])}
    hist = project["edits"]["history"]
    for op in hist[: project["edits"]["cursor"] if cursor is None else cursor]:
        apply_op(state, op)
    state["layers"].sort(key=lambda l: (l["z"], l["layer_id"]))
    return state


def edit(project: dict, op: dict) -> dict:
    """Validate + append an op (dropping any redo tail). Returns the new effective state."""
    state = materialize(project)
    apply_op(state, copy.deepcopy(op))  # raises before anything is recorded
    e = project["edits"]
    del e["history"][e["cursor"]:]
    e["history"].append(copy.deepcopy(op))
    e["cursor"] = len(e["history"])
    project["revision"] += 1
    return materialize(project)


def undo(project: dict) -> dict:
    e = project["edits"]
    if e["cursor"] == 0:
        raise EditError("nothing to undo")
    e["cursor"] -= 1
    project["revision"] += 1
    return materialize(project)


def redo(project: dict) -> dict:
    e = project["edits"]
    if e["cursor"] >= len(e["history"]):
        raise EditError("nothing to redo")
    e["cursor"] += 1
    project["revision"] += 1
    return materialize(project)


def is_changed(layer: dict) -> bool:
    return bool(layer.get("deleted") or not layer.get("visible", True) or layer.get("replacement")
                or any(abs(layer["transform"][k] - v) > 1e-9 for k, v in IDENTITY.items()))
