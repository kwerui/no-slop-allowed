"""On-screen text and end cards (P1) with FFmpeg drawtext.

Safety: text is never put into a filtergraph or argv. Each text goes to a UTF-8 file with a
generated name (t000.txt), the font is copied to the same private folder under a fixed name, and
FFmpeg runs with that folder as cwd, so drawtext only ever sees `textfile=t000.txt:fontfile=font.ttf`.
`expansion=none` disables %{...} expansion.

Fit: the real ink box of the rendered text is measured with FFmpeg's `bbox` filter (same font,
same size), so overflow detection does not rely on guessed character widths. Text is word-wrapped
and shrunk until it fits the title-safe area; if it still does not fit at the minimum size the
layout is marked overflow (QC check `text_fits_safe_area` fails) — nothing is silently cut.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .errors import CompileError, FeatureUnavailable
from .tools import has_filter, require_tool, run

POSITIONS = ("bottom", "center", "top")
FONT_EXTS = (".ttf", ".otf", ".ttc")
DEFAULTS = {
    "color": "#FFFFFF",
    "box_opacity": 0.45,
    "position": "bottom",
    "title_safe": 0.90,          # text stays inside the central 90% of width and height
    "caption_max_frac": 0.065,   # font size limits as a fraction of the canvas height
    "end_card_max_frac": 0.09,
    "min_frac": 0.03,
    "max_lines": 3,
}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_config(cfg: dict | None, problems: list[str]) -> dict | None:
    """Validate typography options at compile time (no FFmpeg needed)."""
    if cfg is None:
        return None
    if not isinstance(cfg, dict):
        problems.append("typography must be an object")
        return None
    font = cfg.get("font_file")
    if not font:
        problems.append("typography.font_file is required (an explicit .ttf/.otf font; none is assumed)")
        return None
    path = Path(font).expanduser().resolve()
    if not path.is_file():
        problems.append(f"typography.font_file not found: {path}")
        return None
    if path.suffix.lower() not in FONT_EXTS:
        problems.append(f"typography.font_file must be one of {FONT_EXTS}")
        return None
    out = dict(DEFAULTS)
    for k in DEFAULTS:
        if cfg.get(k) is not None:
            out[k] = cfg[k]
    if not _HEX.match(str(out["color"])):
        problems.append("typography.color must be #RRGGBB")
    if out["position"] not in POSITIONS:
        problems.append(f"typography.position must be one of {POSITIONS}")
    try:
        for k in ("box_opacity", "title_safe", "caption_max_frac", "end_card_max_frac", "min_frac"):
            out[k] = float(out[k])
        out["max_lines"] = int(out["max_lines"])
    except (TypeError, ValueError):
        problems.append("typography numeric options must be numbers")
        return None
    if not 0 <= out["box_opacity"] <= 1:
        problems.append("typography.box_opacity must be in [0, 1]")
    if not 0.5 <= out["title_safe"] <= 1:
        problems.append("typography.title_safe must be in [0.5, 1]")
    if not 0 < out["min_frac"] <= min(out["caption_max_frac"], out["end_card_max_frac"]) <= 0.3:
        problems.append("typography size fractions must satisfy 0 < min_frac <= max_frac <= 0.3")
    if out["max_lines"] < 1:
        problems.append("typography.max_lines must be >= 1")
    out["font"] = {"file_name": path.name, "sha256": _sha(path), "path": str(path)}
    return out


def clean_text(value, where: str, problems: list[str]) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        problems.append(f"{where} must be a string")
        return None
    text = " ".join(value.replace("\r", " ").replace("\n", " ").replace("\t", " ").split())
    if any(ord(c) < 32 for c in text):
        problems.append(f"{where} contains control characters")
        return None
    if len(text) > 300:
        problems.append(f"{where} is longer than 300 characters")
        return None
    return text or None


# ── render-time layout ─────────────────────────────────────────────────────────────────────────
@dataclass
class Layout:
    item_id: str
    text_file: str
    lines: list[str]
    font_size: int
    line_spacing: int
    x: int
    y: int
    width: int
    height: int
    safe_box: list[int]
    overflow: bool
    reason: str = ""

    def to_json(self) -> dict:
        return {"id": self.item_id, "lines": self.lines, "font_size": self.font_size, "x": self.x, "y": self.y,
                "width": self.width, "height": self.height, "safe_box": self.safe_box, "overflow": self.overflow,
                "reason": self.reason}


def prepare_workdir(work: Path, typo: dict) -> str:
    """Private folder with the font under a fixed safe name. Returns that name."""
    work.mkdir(parents=True, exist_ok=True)
    src = Path(typo["font"]["path"])
    if _sha(src) != typo["font"]["sha256"]:
        raise CompileError("typography font file changed since the timeline was compiled")
    name = "font" + src.suffix.lower()
    shutil.copyfile(src, work / name)
    return name


def _write_text(work: Path, name: str, text: str) -> str:
    (work / name).write_text(text, encoding="utf-8", newline="\n")
    return name


def _measure(work: Path, font: str, size: int, texts: list[str], canvas: tuple[int, int]) -> list[tuple[int, int]]:
    """Ink width/height of each text at `size`, measured by rendering it (one frame per text)."""
    exe = require_tool("ffmpeg")
    w, h = canvas
    mw, mh = max(w * 3, 64), max(h * 2, 64)  # oversized canvas so measurement itself never clips
    chain = []
    for k, t in enumerate(texts):
        f = _write_text(work, f"m{k:03d}.txt", t)
        chain.append(f"drawtext=textfile={f}:fontfile={font}:fontsize={size}:fontcolor=white:expansion=none"
                     f":x=(w-text_w)/2:y=(h-text_h)/2:text_align=C:enable=eq(n\\,{k})")
    chain.append("bbox=min_val=16")
    res = run([exe, "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-f", "lavfi",
               "-i", f"color=c=black:s={mw}x{mh}:r=1:d={len(texts)}", "-vf", ",".join(chain),
               "-frames:v", str(len(texts)), "-f", "null", "-"], timeout=120, cwd=work)
    sizes = {}
    for m in re.finditer(r"n:(\d+).*?x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)", res.stderr or ""):
        n, x1, x2, y1, y2 = map(int, m.groups())
        sizes[n] = (x2 - x1 + 1, y2 - y1 + 1)
    if res.returncode != 0:
        raise FeatureUnavailable("drawtext text measurement failed", details=(res.stderr or "").splitlines()[-8:])
    return [sizes.get(k, (0, 0)) for k in range(len(texts))]


def _wrap(words: list[str], widths: dict[str, int], space: int, max_w: int) -> list[str] | None:
    lines, cur, cur_w = [], [], 0
    for wd in words:
        ww = widths[wd]
        if ww > max_w:
            return None
        add = ww if not cur else cur_w + space + ww
        if cur and add > max_w:
            lines.append(" ".join(cur))
            cur, cur_w = [wd], ww
        else:
            cur.append(wd)
            cur_w = add
    if cur:
        lines.append(" ".join(cur))
    return lines


def layout_items(items: list[dict], typo: dict, canvas: tuple[int, int], work: Path, font: str) -> list[Layout]:
    if not has_filter("drawtext") or not has_filter("bbox"):
        raise FeatureUnavailable("this FFmpeg build has no drawtext/bbox filter (needs libfreetype): "
                                 "on-screen text cannot be rendered")
    w, h = canvas
    safe = typo["title_safe"]
    mx, my = round(w * (1 - safe) / 2), round(h * (1 - safe) / 2)
    max_w, max_h = w - 2 * mx, h - 2 * my
    out = []
    for item in items:
        frac_max = typo["end_card_max_frac"] if item["role"] == "end_card" else typo["caption_max_frac"]
        size_max = max(8, round(h * frac_max * item.get('size_scale', 1)))
        size_min = min(size_max, max(8, round(h * typo['min_frac'])))
        words = item["text"].split(" ")
        uniq = sorted(set(words))
        result = None
        size = size_max
        while True:
            pad = max(2, round(size * 0.35))          # box border, part of the footprint
            spacing = round(size * 0.25)
            meas = _measure(work, font, size, uniq + ["x x", "xx"], canvas)
            widths = dict(zip(uniq, (m[0] for m in meas[:len(uniq)])))
            space = max(1, meas[-2][0] - meas[-1][0])
            lines = _wrap(words, widths, space, max_w - 2 * pad)
            if lines is not None and len(lines) <= typo["max_lines"]:
                (tw, th), = _measure(work, font, size, ["\n".join(lines)], canvas)
                bw, bh = tw + 2 * pad, th + 2 * pad
                if bw <= max_w and bh <= max_h:
                    result = (size, spacing, lines, bw, bh, pad, False, "")
                    break
            if size <= size_min:
                lines = lines or words
                (tw, th), = _measure(work, font, size, ["\n".join(lines)], canvas)
                reason = (f"text needs {tw + 2 * pad}x{th + 2 * pad}px at the minimum size {size}px, "
                          f"title-safe area is {max_w}x{max_h}px")
                result = (size, spacing, lines, tw + 2 * pad, th + 2 * pad, pad, True, reason)
                break
            size = max(size_min, int(size * 0.88))
        size, spacing, lines, bw, bh, pad, overflow, reason = result
        x = (w - bw) // 2
        pos = "center" if item["role"] == "end_card" else item.get("position") or typo["position"]
        y = {"top": my, "center": (h - bh) // 2, "bottom": h - my - bh}[pos]
        if 'y_fraction' in item:
            y = round(h * item['y_fraction'] - bh / 2)
            if y < my or y + bh > h - my:
                overflow = True
                reason = 'Explicit overlay position exceeds the title-safe area'
        fname = _write_text(work, f"{item['id']}.txt", "\n".join(lines))
        # x, y, width, height describe the whole text box (ink + box border) in canvas pixels
        out.append(Layout(item["id"], fname, lines, size, spacing, x, y, bw, bh,
                          [mx, my, w - mx, h - my], overflow, reason))
    for f in work.glob("m*.txt"):
        f.unlink()
    return out


def text_collisions(items: list[dict], layouts: list[dict]) -> list[dict]:
    """Exact tick overlap and measured box intersection; both layers must approve an exception.

    Boxes include ink and backing-box padding. Boundary-touching boxes/intervals do
    not collide. Results localize the conflict; no inferred readability score.
    """
    by_id={layout['id']:layout for layout in layouts}
    collisions=[]
    for i,left in enumerate(items):
        a=by_id.get(left['id'])
        if a is None:continue
        for right in items[i+1:]:
            b=by_id.get(right['id'])
            if b is None:continue
            start=max(left['start_tick'],right['start_tick']);end=min(left['end_tick'],right['end_tick'])
            x=max(a['x'],b['x']);y=max(a['y'],b['y'])
            width=min(a['x']+a['width'],b['x']+b['width'])-x
            height=min(a['y']+a['height'],b['y']+b['height'])-y
            if start>=end or width<=0 or height<=0:continue
            allowed=all(item.get('allow_overlap') is True and item.get('overlap_reason','').strip() for item in (left,right))
            collisions.append({'ids':[left['id'],right['id']],'start_tick':start,'end_tick':end,
                'intersection_px':[x,y,width,height],'intentional':allowed,
                'reasons':[left['overlap_reason'],right['overlap_reason']] if allowed else []})
    return collisions


def drawtext_filters(items: list[dict], layouts: list[Layout], typo: dict, font: str) -> list[str]:
    color = "0x" + typo["color"][1:]
    filters = []
    for item, lay in zip(items, layouts):
        pad = round(lay.font_size * 0.35)
        alpha=''
        if item.get('animation'):
            count=item['animation']['duration_ticks']
            alpha=f":alpha='min(1\\,max(0\\,(n-{item['start_tick']})/{count-1}))'"
        filters.append(
            f"drawtext=textfile={lay.text_file}:fontfile={font}:fontsize={lay.font_size}:fontcolor={color}"
            f":line_spacing={lay.line_spacing}:text_align=C:expansion=none"
            f":x={lay.x + pad}+({lay.width - 2 * pad}-text_w)/2:y={lay.y + pad}"
            f":box=1:boxcolor=black@{typo['box_opacity']:.2f}:boxborderw={pad}"
            +alpha+
            f":enable=between(n\\,{item['start_tick']}\\,{item['end_tick'] - 1})")
    return filters
