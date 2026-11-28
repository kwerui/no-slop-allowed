"""Multimodal Contact-Sheet VLM Critic for AI Slop, Text Legibility & Physical Plausibility.

Builds a single lightweight 2x3 timestamped contact sheet from sampled frames and queries
``fal-ai/any-llm/vision`` (1 call per real candidate, ~$0.003) to detect semantic-physical
defects that classical pixel/geometry statistics cannot see:
- Garbled/misspelled AI text on title cards or product packaging
- Anatomy/object morphing, extra limbs, impossible object physics, floating/clipping props
- Severe visual clutter or off-brief aesthetic slop
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

VLM_ENDPOINT = os.environ.get("SLON_VLM_APP", "fal-ai/any-llm/vision")
VLM_MODEL = os.environ.get("SLON_VLM_MODEL", "google/gemini-2.5-flash")

VLM_SYSTEM_PROMPT = """You are a strict cinematography, physics, and typography quality inspector for AI-generated commercials.
You inspect a numbered multi-frame contact sheet from a candidate video and return ONLY valid JSON:
{
  "physical_plausibility": 0.0-1.0,
  "composition_appeal": 0.0-1.0,
  "text_legibility": 0.0-1.0,
  "severe_slop": false,
  "defects": ["concise factual defect note if any, else empty"]
}
Scoring rules:
- Set text_legibility=1.0 if there is NO text in frame and none was required, or if all visible text is crisp and spelled accurately. Score <0.45 if visible text has garbled AI letters/gibberish.
- Set physical_plausibility <0.45 if objects/hands melt, morph unnaturally across panels, float impossibly, or clip through surfaces.
- Set severe_slop=true ONLY for catastrophic unusable defects (severe body-horror morphing or completely garbled hero brand name)."""


@dataclass(frozen=True)
class VlmCritique:
    physical_plausibility: float
    composition_appeal: float
    text_legibility: float
    severe_slop: bool
    defects: list[str]
    contact_sheet_path: str
    tool_call: dict[str, Any]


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

        # Subtle timestamp badge in top-left corner of tile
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
    concept: str = "",
    expected_texts: list[str] | None = None,
    must_keep: list[str] | None = None,
) -> VlmCritique | None:
    """Upload contact sheet to ``fal-ai/any-llm/vision`` and parse structured slop/text scores."""
    if not os.environ.get("FAL_KEY"):
        return None
    if os.environ.get("SLON_VISION_VLM", "1") == "0":
        return None

    sheet_p = build_contact_sheet(frames_rgb, timestamps_s, contact_sheet_path)
    t0 = time.perf_counter()
    try:
        import fal_client  # type: ignore[import-not-found]

        img_url = fal_client.upload_file(str(sheet_p))
        txt_req = ", ".join(f"'{t}'" for t in (expected_texts or []) if t.strip()) or "none required"
        keep_req = ", ".join(must_keep or []) or "none specified"
        prompt = (
            f"Concept: {concept or 'product commercial'}\n"
            f"Must-keep brand/product elements: {keep_req}\n"
            f"Expected on-screen text (if shown): {txt_req}\n"
            "Inspect the contact sheet panels in chronological order and return the JSON quality report."
        )
        args = {
            "model": VLM_MODEL,
            "system_prompt": VLM_SYSTEM_PROMPT,
            "prompt": prompt,
            "image_urls": [img_url],
        }
        res = fal_client.subscribe(VLM_ENDPOINT, arguments=args)
        raw_out = res.get("output", "") if isinstance(res, dict) else str(res)
        dur_ms = int(round((time.perf_counter() - t0) * 1000))

        m = re.search(r"\{.*\}", raw_out, re.S)
        parsed = json.loads(m.group(0) if m else raw_out)

        phys = float(max(0.0, min(1.0, float(parsed.get("physical_plausibility", 0.8)))))
        comp = float(max(0.0, min(1.0, float(parsed.get("composition_appeal", 0.8)))))
        text_leg = float(max(0.0, min(1.0, float(parsed.get("text_legibility", 0.85)))))
        severe = bool(parsed.get("severe_slop", False))
        defects = [str(d) for d in (parsed.get("defects") or []) if str(d).strip()][:5]

        tc = {
            "tool": VLM_ENDPOINT,
            "arguments": {"model": VLM_MODEL, "contact_sheet": str(sheet_p)},
            "result": {
                "physical_plausibility": phys,
                "composition_appeal": comp,
                "text_legibility": text_leg,
                "severe_slop": severe,
                "defects": defects,
            },
            "duration_ms": dur_ms,
        }
        return VlmCritique(
            physical_plausibility=round(phys, 4),
            composition_appeal=round(comp, 4),
            text_legibility=round(text_leg, 4),
            severe_slop=severe,
            defects=defects,
            contact_sheet_path=str(sheet_p),
            tool_call=tc,
        )
    except Exception as exc:
        dur_ms = int(round((time.perf_counter() - t0) * 1000))
        return VlmCritique(
            physical_plausibility=0.8,
            composition_appeal=0.8,
            text_legibility=0.85,
            severe_slop=False,
            defects=[],
            contact_sheet_path=str(sheet_p),
            tool_call={
                "tool": VLM_ENDPOINT,
                "arguments": {"model": VLM_MODEL, "contact_sheet": str(sheet_p)},
                "result": {"error": f"{type(exc).__name__}: {exc}"},
                "duration_ms": dur_ms,
            },
        )
