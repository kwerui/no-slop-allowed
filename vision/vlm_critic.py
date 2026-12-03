"""Multimodal Contact-Sheet VLM Critic for AI Slop & Physical/Cinematographic Coherence.

Builds a single lightweight 2x3 timestamped contact sheet from sampled frames and queries
the shared OpenRouter vision route (bounded request; current cost must be admitted)
to detect semantic-physical AI artifacts that classical pixel/geometry statistics cannot see:
- Anatomy/object morphing, extra/melted limbs, impossible object warping or interpenetration
- Severe lighting/shadow contradictions or visual corruption across frames

Boundaries (no duplication with sibling modules):
- Product/brand presence & brief coverage belong to ``semantic/`` (do NOT judge ``must_keep`` here).
- On-screen text OCR belongs to ``textcheck/`` in ``core/``.
- Intentional graphic design, kinetic typography, and stylized visuals are valid modalities and
  must NOT be penalized as physical failures.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .fal_geometry import _upload, call_fal_bounded, remote_available

from core.vlm_contract import (VLM_ENDPOINT, VLM_MODEL, vision_arguments, vision_output,
                               require_transfer_preflight)
from core.providers import SyncGateway

VLM_SYSTEM_PROMPT = """You are a cinematography and physical-coherence inspector for commercial video production.
You inspect a chronological multi-frame contact sheet and return ONLY valid JSON:
{
  "physical_plausibility": 0.0-1.0,
  "composition_appeal": 0.0-1.0,
  "severe_slop": false,
  "defects": ["concise visual/physical artifact note if any, else empty"]
}
Rules:
- Respect intentional graphic design, 2D motion graphics, clean title cards, and stylized aesthetics: if a piece is graphic/typographic rather than live-action, score physical_plausibility >= 0.85 unless shapes corrupt or glitch unnaturally.
- Do NOT judge whether a specific brand/product is shown (another module checks brief/product presence).
- Score physical_plausibility < 0.45 ONLY for clear AI generation artifacts: melted/extra limbs or fingers, objects morphing/warping unnaturally between frames, impossible gravity/interpenetration, or severe temporal corruption.
- Set severe_slop=true ONLY when severe, unmistakable AI visual artifacts make the footage unusable."""


@dataclass(frozen=True)
class VlmCritique:
    """A VLM opinion. None means *not measured* (missing field, invalid value or failed request): it is never
    replaced by an optimistic default (VIS-003/004). `state` is MEASURED, PARTIAL or NOT_VERIFIED."""
    physical_plausibility: float | None
    composition_appeal: float | None
    severe_slop: bool | None
    defects: list[str]
    contact_sheet_path: str
    tool_call: dict[str, Any]
    # Per-shot verdicts: [{"shot_id": "s3", "score": 0.4, "issues": [...], "fix": "..."}]
    shots: list[dict[str, Any]] = field(default_factory=list)
    character_consistency: float | None = None
    state: str = "MEASURED"
    error: str | None = None


def _unit(v: Any) -> float | None:
    """A finite score in [0, 1], else None (no clamping of garbage into a valid-looking score)."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 0.0 <= f <= 1.0 else None


def _flag(v: Any) -> bool | None:
    return v if isinstance(v, bool) else None


def _not_verified(sheet_p, tool_call: dict, error: str) -> "VlmCritique":
    return VlmCritique(physical_plausibility=None, composition_appeal=None, severe_slop=None, defects=[],
                       contact_sheet_path=str(sheet_p), tool_call=tool_call, state="NOT_VERIFIED", error=error)


SLOP_SYSTEM_PROMPT = """You are a ruthless senior creative-director reviewing AI-generated commercial footage for 'AI slop'.
You get ONE image: a grid where each ROW is one shot (labelled S1, S2, ...) showing 2 frames from that shot.
Return ONLY valid JSON:
{
  "shots": [{"shot_id": "s1", "score": 0.0-1.0, "issues": ["short concrete defect"], "fix": "one imperative sentence for the image generator"}],
  "character_consistency": 0.0-1.0,
  "physical_plausibility": 0.0-1.0,
  "composition_appeal": 0.0-1.0,
  "severe_slop": false
}
What counts as slop (penalise hard, be critical, 1.0 is rare):
- Misspelled / garbled / gibberish lettering that is PART OF THE SCENE: signs, packaging, labels, cans, screens, clothing prints. A fake brand name with wrong letters is a major defect.
- Hands, fingers, faces, mouths, limbs that are melted, extra, merged or oddly posed; objects that are absurdly oversized or merge with the body.
- Over-smooth plastic/waxy skin, glossy airbrushed look, symmetrical stock-photo staging, generic 'AI aesthetic'.
- Warped or morphing objects between the two frames of a shot; impossible geometry or physics.
- The same recurring person/product looking different from shot to shot (different face, hair, clothes, product design).
IGNORE the crisp white caption text burned into the bottom of some frames: it is a clean overlay, not part of the scene.
Scoring: >=0.8 clean and professional; 0.6-0.8 minor flaws; 0.4-0.6 clearly visible AI artifacts; <0.4 unusable.
'fix' must be a concrete instruction like 'no readable text on the sign, show it blank' or 'hands relaxed and anatomically normal, no object near the mouth'."""


def build_shot_grid(
    shot_frames: list[tuple[str, list[np.ndarray]]],
    output_path: str | Path,
    tile_w: int = 360,
    tile_h: int = 203,
) -> Path:
    """One row per shot (label S1..), up to 2 frames per row."""
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cols = 2
    rows = max(1, len(shot_frames))
    sheet = np.full((rows * tile_h, cols * tile_w, 3), 18, dtype=np.uint8)
    for r, (shot_id, frames) in enumerate(shot_frames):
        for c in range(cols):
            if not frames:
                continue
            rgb = frames[min(c, len(frames) - 1)]
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            h, w = bgr.shape[:2]
            scale = min(tile_w / max(w, 1), tile_h / max(h, 1))
            nw, nh = max(2, int(round(w * scale))), max(2, int(round(h * scale)))
            tile = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
            y0 = r * tile_h + (tile_h - nh) // 2
            x0 = c * tile_w + (tile_w - nw) // 2
            sheet[y0 : y0 + nh, x0 : x0 + nw] = tile
        cv2.rectangle(sheet, (4, r * tile_h + 4), (60, r * tile_h + 26), (0, 0, 0), -1)
        cv2.putText(sheet, shot_id.upper(), (9, r * tile_h + 21), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    (80, 220, 255), 2, cv2.LINE_AA)
    cv2.imwrite(str(dst), sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return dst


def run_vlm_shot_slop_critic(
    shot_frames: list[tuple[str, list[np.ndarray]]],
    contact_sheet_path: str | Path,
    style: str = "",
    timeout_s: float | None = None,
) -> VlmCritique | None:
    """Single bounded VLM call that scores every shot for AI slop and proposes a concrete fix per shot."""
    if not remote_available() or os.environ.get("SLON_VISION_VLM", "1") == "0" or not shot_frames:
        return None
    sheet_p = build_shot_grid(shot_frames, contact_sheet_path)
    t0 = time.perf_counter()
    try:
        ids = ", ".join(s.upper() for s, _ in shot_frames)
        args = vision_arguments(system_prompt=SLOP_SYSTEM_PROMPT,
            prompt=f"Declared style: {style or 'commercial'}. Rows: {ids}. Review every shot and return the JSON.",
            image_urls=["PENDING_UPLOAD"])
        require_transfer_preflight(SyncGateway.current(), cost_estimate_usd=None, image_count=1)
        args["image_urls"] = [_upload(str(sheet_p), "vision.vlm_critic")]
        res = call_fal_bounded(VLM_ENDPOINT, arguments=args, timeout_s=timeout_s)
        raw_out = vision_output(res)
        dur_ms = int(round((time.perf_counter() - t0) * 1000))
        m = re.search(r"\{.*\}", raw_out, re.S)
        parsed = json.loads(m.group(0) if m else raw_out)

        def _f(key: str, default: float | None = None) -> float | None:
            return _unit(parsed.get(key))

        valid_ids = {s for s, _ in shot_frames}
        shots: list[dict[str, Any]] = []
        for item in parsed.get("shots") or []:
            sid = str(item.get("shot_id", "")).lower().strip()
            if sid not in valid_ids:
                continue
            score = _unit(item.get("score"))
            if score is None:
                continue                                      # no score for this shot: not measured
            shots.append({
                "shot_id": sid,
                "score": round(score, 3),
                "issues": [str(i) for i in (item.get("issues") or []) if str(i).strip()][:3],
                "fix": str(item.get("fix") or "").strip()[:240],
            })
        phys, comp = _f("physical_plausibility"), _f("composition_appeal")
        cc = _f("character_consistency")
        severe = _flag(parsed.get("severe_slop"))
        defects = [f"{s['shot_id']}: {s['issues'][0]}" for s in shots if s["issues"] and s["score"] < 0.65][:5]
        if not defects:
            defects = [str(d) for d in (parsed.get("defects") or []) if str(d).strip()][:5]
        missing = [k for k, v in (("physical_plausibility", phys), ("composition_appeal", comp),
                                  ("character_consistency", cc), ("severe_slop", severe)) if v is None]
        return VlmCritique(
            physical_plausibility=None if phys is None else round(phys, 4),
            composition_appeal=None if comp is None else round(comp, 4), severe_slop=severe,
            defects=defects, contact_sheet_path=str(sheet_p), shots=shots,
            character_consistency=None if cc is None else round(cc, 3),
            state="PARTIAL" if missing else "MEASURED", error=("missing: " + ", ".join(missing)) if missing else None,
            tool_call={"tool": VLM_ENDPOINT, "arguments": {"model": VLM_MODEL, "contact_sheet": str(sheet_p), "shots": len(shot_frames)},
                       "result": {"shots": shots, "character_consistency": cc, "physical_plausibility": phys,
                                  "composition_appeal": comp, "severe_slop": severe},
                       "duration_ms": dur_ms},
        )
    except Exception as exc:
        dur_ms = int(round((time.perf_counter() - t0) * 1000))
        err = f"{type(exc).__name__}: {exc}"
        return _not_verified(sheet_p, {"tool": VLM_ENDPOINT, "arguments": {"model": VLM_MODEL,
                                                                           "contact_sheet": str(sheet_p)},
                                       "result": {"error": err}, "duration_ms": dur_ms}, err)


def build_contact_sheet(
    frames_rgb: np.ndarray,
    timestamps_s: list[float],
    output_path: str | Path,
    cols: int = 3,
    rows: int = 2,
    tile_w: int = 384,
    tile_h: int = 216,
) -> Path:
    """Render up to ``cols * rows`` evenly spaced frames into a single JPEG contact sheet."""
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    t_len = int(frames_rgb.shape[0])
    n_tiles = cols * rows
    pick_idxs = np.linspace(0, t_len - 1, num=min(n_tiles, t_len), dtype=int).tolist()

    sheet = np.full((rows * tile_h, cols * tile_w, 3), 18, dtype=np.uint8)
    for slot, f_pos in enumerate(pick_idxs):
        r = slot // cols
        c = slot % cols
        rgb = frames_rgb[f_pos]
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        h, w = bgr.shape[:2]
        scale = min(tile_w / max(w, 1), tile_h / max(h, 1))
        nw = max(2, int(round(w * scale)))
        nh = max(2, int(round(h * scale)))
        resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)

        y0 = r * tile_h + (tile_h - nh) // 2
        x0 = c * tile_w + (tile_w - nw) // 2
        sheet[y0 : y0 + nh, x0 : x0 + nw] = resized

        ts = timestamps_s[f_pos] if f_pos < len(timestamps_s) else 0.0
        label = f"#{slot + 1} {ts:.1f}s"
        cv2.rectangle(sheet, (c * tile_w + 4, r * tile_h + 4), (c * tile_w + 92, r * tile_h + 24), (0, 0, 0), -1)
        cv2.putText(
            sheet,
            label,
            (c * tile_w + 8, r * tile_h + 19),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (235, 235, 235),
            1,
            cv2.LINE_AA,
        )

    cv2.imwrite(str(dst), sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 86])
    return dst


def run_vlm_contact_sheet_critic(
    frames_rgb: np.ndarray,
    timestamps_s: list[float],
    contact_sheet_path: str | Path,
    style: str = "",
    timeout_s: float | None = None,
    **_: Any,
) -> VlmCritique | None:
    """Evaluate contact sheet using the bounded shared vision route."""
    if not remote_available():
        return None
    if os.environ.get("SLON_VISION_VLM", "1") == "0":
        return None

    sheet_p = build_contact_sheet(frames_rgb, timestamps_s, contact_sheet_path)
    t0 = time.perf_counter()
    try:
        prompt = (
            f"Declared visual style: {style or 'commercial video'}\n"
            "Inspect the contact sheet panels in chronological order for AI physical/geometric artifacts "
            "and cinematography quality, and return the JSON report."
        )
        args = vision_arguments(system_prompt=VLM_SYSTEM_PROMPT, prompt=prompt,
                                image_urls=["PENDING_UPLOAD"])
        require_transfer_preflight(SyncGateway.current(), cost_estimate_usd=None, image_count=1)
        args["image_urls"] = [_upload(str(sheet_p), "vision.vlm_critic")]
        res = call_fal_bounded(VLM_ENDPOINT, arguments=args, timeout_s=timeout_s)
        raw_out = vision_output(res)
        dur_ms = int(round((time.perf_counter() - t0) * 1000))

        m = re.search(r"\{.*\}", raw_out, re.S)
        parsed = json.loads(m.group(0) if m else raw_out)

        phys = _unit(parsed.get("physical_plausibility"))
        comp = _unit(parsed.get("composition_appeal"))
        severe = _flag(parsed.get("severe_slop"))
        defects = [str(d) for d in (parsed.get("defects") or []) if str(d).strip()][:5]

        tc = {
            "tool": VLM_ENDPOINT,
            "arguments": {"model": VLM_MODEL, "contact_sheet": str(sheet_p)},
            "result": {
                "physical_plausibility": phys,
                "composition_appeal": comp,
                "severe_slop": severe,
                "defects": defects,
            },
            "duration_ms": dur_ms,
        }
        missing = [k for k, v in (("physical_plausibility", phys), ("composition_appeal", comp),
                                  ("severe_slop", severe)) if v is None]
        return VlmCritique(
            physical_plausibility=None if phys is None else round(phys, 4),
            composition_appeal=None if comp is None else round(comp, 4),
            severe_slop=severe,
            defects=defects,
            contact_sheet_path=str(sheet_p),
            tool_call=tc,
            state="PARTIAL" if missing else "MEASURED",
            error=("missing: " + ", ".join(missing)) if missing else None,
        )
    except Exception as exc:
        dur_ms = int(round((time.perf_counter() - t0) * 1000))
        return VlmCritique(
            physical_plausibility=None,
            composition_appeal=None,
            severe_slop=None,
            defects=[],
            contact_sheet_path=str(sheet_p),
            state="NOT_VERIFIED",
            error=f"{type(exc).__name__}: {exc}",
            tool_call={
                "tool": VLM_ENDPOINT,
                "arguments": {"model": VLM_MODEL, "contact_sheet": str(sheet_p)},
                "result": {"error": f"{type(exc).__name__}: {exc}"},
                "duration_ms": dur_ms,
            },
        )
