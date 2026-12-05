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
    # price bound declared by the operator (SLON_OCR_COST_USD); without it the gateway refuses the call in
    # production (no verified cost bound) - never a guessed price
    from core.final_cut import price
    cost = price(FAL_OCR)                     # admitted, fingerprint-bound final-cut price (CR-031) first
    if cost is None:
        try:
            cost = float(os.environ["SLON_OCR_COST_USD"]) if os.environ.get("SLON_OCR_COST_USD") else None
        except ValueError:
            cost = None
    client = require_gateway_fal_client(operation="textcheck.ocr", endpoint_class="ocr", timeout_s=60,
                                        cost_estimate_usd=cost)
    from core.vlm_contract import require_priced_transfer
    # final-cut OCR: refuse an unpriced/over-cap request before the frame is uploaded (no wasted transfer)
    require_priced_transfer(getattr(client, "gw", None), cost_estimate_usd=cost, image_count=1, endpoint=FAL_OCR)
    url = client.upload_file(str(png))
    res = client.subscribe(FAL_OCR, arguments={"image_url": url})
    from core.vlm_contract import ocr_output
    return ocr_output(res)


def available(timeout: float = 3) -> bool:
    return _fal_ok() or gx10_available(timeout)


TRANSFERS: list[dict] = []          # every frame sent to the GX10 (destination host, bytes): data transfer record


def _gx10_allowed() -> bool:
    """TXT-003: frames leave this machine only with explicit transfer authorization for the GX10 host."""
    return bool(GX10) and os.environ.get("SLON_GX10_AUTHORIZED", "").strip().lower() in ("1", "true", "yes")


def gx10_available(timeout: float = 3) -> bool:
    if not _gx10_allowed():
        return False
    try:
        with urllib.request.urlopen(f"{GX10}/health", timeout=timeout) as r:
            return json.load(r).get("status") == "ok"
    except Exception:
        return False


def _ocr(png: Path, deadline=None) -> tuple[str, str]:
    """(text found in the frame or "", backend used)."""
    if _fal_ok():
        try:
            return re.sub(r"\s+", " ", _fal_ocr(png)).strip(), FAL_OCR
        except Exception:
            if not gx10_available():
                raise
    if not _gx10_allowed():
        raise RuntimeError("no authorized OCR backend (fal via gateway, or GX10 with SLON_GX10_AUTHORIZED=1)")
    return _gx10_ocr(png, deadline=deadline), "gx10/chandra-ocr"


def _gx10_ocr(png: Path, deadline=None) -> str:
    for prompt in PROMPTS:
        text = extract_text(_ask(png, prompt, deadline=deadline))
        if re.search(r"\w", text, re.UNICODE):
            return text
    return ""


def _ask(png: Path, prompt: str, deadline=None) -> str:
    if not _gx10_allowed():
        raise RuntimeError("GX10 transfer not authorized (SLON_GX10_AUTHORIZED=1)")
    timeout = TIMEOUT_S if deadline is None else deadline.clip(TIMEOUT_S)     # TXT-006
    if timeout < 5:
        raise TimeoutError(f"GX10 OCR needs >= 5 s, {timeout:.1f} s remain")
    img = base64.b64encode(png.read_bytes()).decode()
    TRANSFERS.append({"destination": urllib.parse.urlsplit(GX10).hostname, "bytes": png.stat().st_size})
    body = {"model": "chandra", "max_tokens": 300, "temperature": 0,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + img}},
                {"type": "text", "text": prompt}]}]}
    req = urllib.request.Request(f"{GX10}/ocr/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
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
    """Unicode-aware (TXT-001): letters of any script, digits, % and currency symbols survive."""
    from core.textmatch import canon
    return re.sub(r"[^\w%$£€¥₹₽₩₺₴₦₱฿]+", " ", canon(s), flags=re.UNICODE).strip().upper()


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


def _frame(video: str, t: float, out: Path, deadline=None) -> Path:
    from core.procs import run_bounded
    run_bounded(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}", "-i", video,
                 "-frames:v", "1", str(out)], timeout_s=60, deadline=deadline, operation="textcheck.frame",
                check=True)
    return out


_OCR_CACHE: dict[tuple[str, str], tuple[str, str]] = {}   # (frame sha256, backend family) -> (text, backend)


def _ocr_cached(png: Path, deadline=None) -> tuple[str, str]:
    """One OCR call per distinct frame bytes per backend family (TXT-002)."""
    from core.fileops import sha256_file
    from core.providers import fresh_measurement_scope
    # A3: an admitted fresh re-measurement reads the frame again instead of the cached first answer
    key = (sha256_file(png), "fal" if _fal_ok() else "gx10", fresh_measurement_scope())
    if key not in _OCR_CACHE:
        _OCR_CACHE[key] = _ocr(png, deadline=deadline)
    return _OCR_CACHE[key]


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
    deadline = kw.get("deadline")
    starts = {}
    for s in plan.shots:
        starts[s.shot_id] = t
        t += s.duration_s
    for s in shots:
        mid = (starts[s.shot_id] + s.duration_s / 2) * scale
        png = Path(workdir) / f"text-{candidate.candidate_id}-{s.shot_id}.png"
        t0 = time.monotonic()
        try:
            if deadline is not None and deadline.remaining() < 3:
                raise TimeoutError("deadline reached before OCR")
            seen, backend = _ocr(_frame(candidate.asset_uri, mid, png, deadline=deadline), deadline=deadline)
        except Exception as e:
            checks.append(VisualCheck(name=f"text:{s.shot_id}", score=0.5, severity="info", confidence=0.0,
                                      evidence=f"OCR unavailable: {type(e).__name__}", state="NOT_VERIFIED"))
            continue
        # A1: graded with the same canonical comparison as the mandatory text:rendered check, so the two can
        # never disagree about the same copy. An exact match passes; a frame that shows a DIFFERENT critical
        # value (amount, currency, URL, percent, quantity) fails; a frame that merely misses words (fade,
        # blur) is only a warning here: whether the copy appears at all is owned by text:rendered.
        from core.textmatch import match as canonical_match
        ok, diffs = canonical_match(s.on_screen_text, seen)
        contradiction = [d for d in diffs if d.startswith(("currency mismatch", "url mismatch", "percent missing",
                                                            "quantity association changed"))]
        sc = 1.0 if ok else similarity(s.on_screen_text, seen)
        sev = "info" if ok else ("fail" if contradiction else "warn")
        checks.append(VisualCheck(
            name=f"text:{s.shot_id}", score=sc, severity=sev, confidence=0.8,
            evidence=(f'expected "{s.on_screen_text}", frame at {mid:.1f}s reads "{seen[:120]}"'
                      + (f"; {'; '.join(diffs[:3])}" if diffs else "")),
            region={"t_start_s": round(mid, 2), "t_end_s": round(mid, 2)},
            tool_calls=[ToolCall(tool=backend, arguments={"frame_s": round(mid, 2)},
                                 result={"text": seen[:200]}, duration_ms=int((time.monotonic() - t0) * 1000))]))
    return checks


def max_ocr_frames() -> int:
    """Distinct OCR frames admitted per evaluated cut (request/transfer cap, TXT-005). Default 24."""
    try:
        v = int(os.environ.get("SLON_MAX_OCR_FRAMES", "24"))
    except ValueError:
        return 0                                         # garbage = admit nothing (fail closed)
    return max(0, v)


def read_text(*, candidate: Candidate, plan: Plan, workdir: Path, deadline=None) -> tuple[list | None, str | None]:
    """OCR reads for every planned overlay at 20 % / 50 % / 80 % of its interval, for the mandatory exact-text
    checks (core.requirements.text_checks). Returns (reads, None) or (None, reason) when OCR is unavailable,
    fails or runs out of time: the caller records NOT_VERIFIED, never a neutral score (QUA-004)."""
    from core.evaluation import TextRead
    from core.requirements import ocr_sample_plan
    # TXT-002/005: overlay samples first, then one midpoint per generative shot not already covered; at most
    # SLON_MAX_OCR_FRAMES distinct frames are admitted (each one is a billable request or a data transfer)
    times, refused = ocr_sample_plan(plan, max_ocr_frames(), detailed=True)
    if not times and not refused:
        return [], None
    if candidate.asset_uri.startswith(("http://", "https://")):
        return None, "OCR needs the delivered file locally"
    if not available():
        return None, "no OCR backend available (gateway-authorized fal OCR or GX10)"
    reads, error = [], None
    if refused:
        error = f"OCR admission: {len(refused)} frame(s) not admitted (SLON_MAX_OCR_FRAMES={max_ocr_frames()})"
    from .surface import SurfaceUnavailable, rectify, tracking_receipt
    receipt = None
    failures = []
    unadmitted_surfaces = {sample.surface_key for sample in refused if sample.surface_key is not None}
    for index, sample in enumerate(times):
        t = sample.time_s
        if sample.surface_key in unadmitted_surfaces:
            continue
        if deadline is not None and deadline.remaining() < 3:
            error = "deadline reached before OCR finished"       # TXT-006: no work without time
            break
        png = Path(workdir) / f"ocr-{candidate.candidate_id}-{index}-{t:.2f}.png"
        try:
            if sample.surface_key is None:
                png = _frame(candidate.asset_uri, t, png, deadline=deadline)
            else:
                if receipt is None:
                    try:
                        receipt = tracking_receipt(candidate)
                    except (OSError, ValueError) as exc:
                        receipt = SurfaceUnavailable(str(exc))
                if isinstance(receipt, SurfaceUnavailable):
                    raise receipt
                png, t = rectify(candidate.asset_uri, receipt, sample.surface_key,
                                 sample.fraction, png, deadline=deadline)
            seen, backend = _ocr_cached(png, deadline=deadline)
        except SurfaceUnavailable as exc:
            failures.append(f"{sample.surface_key}: {exc}")
            continue
        except Exception as e:                           # noqa: BLE001
            failures.append(f"OCR failed at {t:.2f}s: {type(e).__name__}: {str(e)[:200]}")
            # An individual failed frame must not discard independent later samples.
            # The existing frame cap and shared deadline still bound the remaining work.
            if deadline is not None and deadline.remaining() < 3:
                break
            continue
        reads.append(TextRead(text=seen, time_s=t, surface_key=sample.surface_key))
    if failures:
        error = "; ".join(filter(None, [error, *dict.fromkeys(failures)]))
    if not reads and error:
        return None, error
    return reads, error
