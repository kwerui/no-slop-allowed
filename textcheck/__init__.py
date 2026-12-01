"""On-screen text check: does the text the plan asked for actually appear, spelled right?

Generated video often garbles lettering (slogans, product names, URLs). For every shot whose plan has
`on_screen_text`, take the frame in the middle of that shot, OCR it, and compare. Returns
VisualCheck entries named "text:<shot_id>".

OCR backends, in order: fal Florence-2 OCR (needs FAL_KEY, ~1 s/frame, works on every team machine),
then Chandra OCR on Nikolay's GX10 (free, but reachable only from his network). If neither is
available, `measure` returns [] and the run goes on without this check.

    from textcheck import measure, warmup
    checks = measure(candidate=cand, plan=plan, workdir=work)     # -> list[VisualCheck]
"""
from __future__ import annotations

import base64
import difflib
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

from core.schemas import Candidate, Plan, ToolCall, VisualCheck

GX10 = os.environ.get("GX10_URL", "")          # set only on Nikolay's network
PROMPTS = ("Extract all visible text from this image. Output only the text.",
           "OCR this image to HTML.")   # Chandra sometimes answers the first with a layout only (bbox, no text)
TIMEOUT_S = float(os.environ.get("GX10_OCR_TIMEOUT", "150"))   # first call may cold-load the model (~100 s)


FAL_OCR = os.environ.get("SLON_FAL_OCR", "fal-ai/florence-2-large/ocr")


def _fal_ok() -> bool:
    """fal OCR only through the run's ProviderGateway (paid + upload authorization, spending limit)."""
    from core.providers import remote_evaluation_available
    return remote_evaluation_available()


def _fal_ocr(png: Path) -> str:
    from core.providers import require_gateway_fal_client
    client = require_gateway_fal_client(operation="textcheck.ocr", endpoint_class="ocr", timeout_s=60)
    url = client.upload_file(str(png))
    res = client.subscribe(FAL_OCR, arguments={"image_url": url})
    return str(res.get("results", "")) if isinstance(res, dict) else str(res)


def available(timeout: float = 3) -> bool:
    return _fal_ok() or gx10_available(timeout)


def gx10_available(timeout: float = 3) -> bool:
    if not GX10:
        return False
    try:
        with urllib.request.urlopen(f"{GX10}/health", timeout=timeout) as r:
            return json.load(r).get("status") == "ok"
    except Exception:
        return False


def _ocr(png: Path) -> tuple[str, str]:
    """(text found in the frame or "", backend used)."""
    if _fal_ok():
        try:
            return re.sub(r"\s+", " ", _fal_ocr(png)).strip(), FAL_OCR
        except Exception:
            if not gx10_available():
                raise
    return _gx10_ocr(png), "gx10/chandra-ocr"


def _gx10_ocr(png: Path) -> str:
    for prompt in PROMPTS:
        text = extract_text(_ask(png, prompt))
        if re.search(r"[A-Za-z0-9]", text):
            return text
    return ""


def _ask(png: Path, prompt: str) -> str:
    img = base64.b64encode(png.read_bytes()).decode()
    body = {"model": "chandra", "max_tokens": 300, "temperature": 0,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + img}},
                {"type": "text", "text": prompt}]}]}
    req = urllib.request.Request(f"{GX10}/ocr/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def extract_text(raw: str) -> str:
    """Chandra answers as JSON ([{"text": ...}]), HTML (<p>..</p>) or plain text: keep only the words."""
    found = re.findall(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    if found:
        return " ".join(json.loads(f'"{t}"') for t in found)
    if re.match(r"\s*[\[{]", raw) and '"bbox"' in raw:
        return ""                                   # layout-only answer: boxes, no words
    raw = re.sub(r"<analyze>.*?</analyze>", " ", raw, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).strip()


def norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", s.upper()).strip()


def similarity(expected: str, seen: str) -> float:
    """1.0 when every expected word is there in order; tolerant of extra text in the frame."""
    e, s = norm(expected), norm(seen)
    if not e:
        return 1.0
    if not s:
        return 0.0
    if e in s:
        return 1.0
    whole = difflib.SequenceMatcher(None, e, s).ratio()
    words = e.split()
    hit = sum(1 for w in words if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.85 for x in s.split()))
    return round(max(whole, hit / len(words)), 3)


def _frame(video: str, t: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}", "-i", video,
                    "-frames:v", "1", str(out)], check=True, timeout=60)
    return out


def warmup() -> None:
    """Load the OCR model early (cold load ~100 s) so the first real check is fast."""
    if _fal_ok() or not gx10_available():
        return                                          # fal has no cold start to hide
    try:
        p = Path(os.environ.get("TMPDIR", "/tmp")) / "textcheck-warmup.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=1",
                        "-vf", "drawtext=text='OK':fontcolor=white:fontsize=60", "-frames:v", "1", str(p)],
                       check=True, timeout=30)
        _ask(p, PROMPTS[0])
    except Exception:
        pass


def measure(*, candidate: Candidate, plan: Plan, workdir: Path, **kw) -> list[VisualCheck]:
    shots = [s for s in plan.shots if s.on_screen_text.strip()]
    if not shots or candidate.asset_uri.startswith("http") or not available():
        return []
    total_plan = sum(s.duration_s for s in plan.shots) or 1.0
    scale = (candidate.duration_s or total_plan) / total_plan      # the cut may be longer/shorter than planned
    checks, t = [], 0.0
    starts = {}
    for s in plan.shots:
        starts[s.shot_id] = t
        t += s.duration_s
    for s in shots:
        mid = (starts[s.shot_id] + s.duration_s / 2) * scale
        png = Path(workdir) / f"text-{candidate.candidate_id}-{s.shot_id}.png"
        t0 = time.monotonic()
        try:
            seen, backend = _ocr(_frame(candidate.asset_uri, mid, png))
        except Exception as e:
            checks.append(VisualCheck(name=f"text:{s.shot_id}", score=0.5, severity="info", confidence=0.0,
                                      evidence=f"OCR unavailable: {type(e).__name__}", state="NOT_VERIFIED"))
            continue
        sc = similarity(s.on_screen_text, seen)
        sev = "fail" if sc < 0.5 else ("warn" if sc < 0.85 else "info")
        checks.append(VisualCheck(
            name=f"text:{s.shot_id}", score=sc, severity=sev, confidence=0.8,
            evidence=f'expected "{s.on_screen_text}", frame at {mid:.1f}s reads "{seen[:120]}"',
            region={"t_start_s": round(mid, 2), "t_end_s": round(mid, 2)},
            tool_calls=[ToolCall(tool=backend, arguments={"frame_s": round(mid, 2)},
                                 result={"text": seen[:200]}, duration_ms=int((time.monotonic() - t0) * 1000))]))
    return checks


def read_text(*, candidate: Candidate, plan: Plan, workdir: Path, deadline=None) -> tuple[list | None, str | None]:
    """OCR reads for every planned overlay at 20 % / 50 % / 80 % of its interval, for the mandatory exact-text
    checks (core.requirements.text_checks). Returns (reads, None) or (None, reason) when OCR is unavailable,
    fails or runs out of time: the caller records NOT_VERIFIED, never a neutral score (QUA-004)."""
    from core.evaluation import TextRead
    from core.requirements import overlays
    items = overlays(plan)
    if not items:
        return [], None
    if candidate.asset_uri.startswith(("http://", "https://")):
        return None, "OCR needs the delivered file locally"
    if not available():
        return None, "no OCR backend available (gateway-authorized fal OCR or GX10)"
    reads = []
    for shot, o, a, b in items:
        for t in sorted({round(a + (b - a) * f, 3) for f in (0.2, 0.5, 0.8)}):
            if deadline is not None and deadline.remaining() < 3:
                return None, "deadline reached before OCR finished"
            png = Path(workdir) / f"ocr-{candidate.candidate_id}-{shot.shot_id}-{o.overlay_id}-{t:.2f}.png"
            try:
                seen, backend = _ocr(_frame(candidate.asset_uri, t, png))
            except Exception as e:                       # noqa: BLE001
                return None, f"OCR failed: {type(e).__name__}: {str(e)[:200]}"
            reads.append(TextRead(text=seen, confidence=None, bbox=None, time_s=t))
    return reads, None
