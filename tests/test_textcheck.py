import subprocess
from pathlib import Path

import pytest

import textcheck
import os

from conftest import REAL_FAL_KEY, REAL_GX10
from core.schemas import Candidate, Plan, Shot


def test_extract_text_handles_json_html_and_plain():
    assert textcheck.extract_text('[{"text": "JUST DO IT"}]') == "JUST DO IT"
    assert textcheck.extract_text('<div data-label="Text"><p>JUST DO IT</p></div>') == "JUST DO IT"
    assert textcheck.extract_text('[{"label": "Text", "bbox": "395 468 602 526"}]') == ""


@pytest.mark.parametrize("exp,seen,lo,hi", [
    ("Just do it", "JUST DO IT", 1.0, 1.0),
    ("Just do it", "nike.com JUST DO IT 2026", 1.0, 1.0),
    ("Just do it", "JUST D0 IT", 0.6, 0.99),
    ("Just do it", "JSUT DOO TI", 0.0, 0.84),
    ("Just do it", "", 0.0, 0.0),
])
def test_similarity(exp, seen, lo, hi):
    assert lo <= textcheck.similarity(exp, seen) <= hi


def _card(path: Path, text: str, secs: float = 2):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x223344:s=1280x720:d={secs}",
                    "-vf", f"drawtext=text='{text}':fontcolor=white:fontsize=80:x=(w-text_w)/2:y=(h-text_h)/2",
                    "-r", "24", "-pix_fmt", "yuv420p", str(path)], check=True)


@pytest.fixture(params=["gx10", "fal"])
def backend(request, monkeypatch):
    if request.param == "gx10":
        monkeypatch.setattr(textcheck, "GX10", REAL_GX10)
        if not textcheck.gx10_available():
            pytest.skip("GX10 not reachable from here")
    else:
        if not (REAL_FAL_KEY and os.environ.get("SLON_LIVE_FAL") == "1"):
            pytest.skip("set SLON_LIVE_FAL=1 with FAL_KEY to spend a few cents on live fal OCR")
        monkeypatch.setenv("FAL_KEY", REAL_FAL_KEY)
    return request.param


def test_live_ocr_passes_right_text_and_fails_garbled(tmp_path, backend):
    good, bad = tmp_path / "good.mp4", tmp_path / "bad.mp4"
    _card(good, "JUST DO IT")
    _card(bad, "JSUT DOO TI")
    plan = Plan(brief_id="b", concept="c", format="f", duration_s=2,
                shots=[Shot(shot_id="s1", duration_s=2, description="d", on_screen_text="Just do it")])
    g = textcheck.measure(candidate=Candidate(brief_id="b", plan_id=plan.plan_id, asset_uri=str(good), duration_s=2),
                          plan=plan, workdir=tmp_path)
    b = textcheck.measure(candidate=Candidate(brief_id="b", plan_id=plan.plan_id, asset_uri=str(bad), duration_s=2),
                          plan=plan, workdir=tmp_path)
    assert g[0].score == 1.0 and g[0].severity == "info"
    assert b[0].severity in ("fail", "warn") and b[0].score < 0.85
    assert backend in g[0].tool_calls[0].tool or (backend == "gx10" and "chandra" in g[0].tool_calls[0].tool)
