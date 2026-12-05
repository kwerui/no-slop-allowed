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


def test_measure_passes_shared_deadline_to_frame_and_ocr(tmp_path, monkeypatch):
    class Deadline:
        def remaining(self):
            return 10
    deadline = Deadline()
    calls = []
    def frame(video, t, out, deadline=None):
        calls.append(("frame", deadline))
        return out
    def ocr(path, deadline=None):
        calls.append(("ocr", deadline))
        return "COPY", "fixture"
    monkeypatch.setattr(textcheck, "available", lambda: True)
    monkeypatch.setattr(textcheck, "_frame", frame)
    monkeypatch.setattr(textcheck, "_ocr", ocr)
    plan = Plan(brief_id="b", concept="c", format="f", duration_s=2,
                shots=[Shot(shot_id="s", duration_s=2, description="d", on_screen_text="COPY")])
    candidate = Candidate(brief_id="b", plan_id=plan.plan_id, asset_uri=str(tmp_path/"test.mp4"), duration_s=2)
    assert textcheck.measure(candidate=candidate, plan=plan, workdir=tmp_path, deadline=deadline)[0].score == 1
    assert calls == [("frame", deadline), ("ocr", deadline)]


def test_independent_ocr_samples_survive_one_failed_frame(tmp_path, monkeypatch):
    from core.requirements import OCRSample
    import core.requirements as requirements
    plan = Plan(brief_id="b", concept="c", format="f", duration_s=2,
                shots=[Shot(shot_id="s", duration_s=2, description="d", on_screen_text="COPY")])
    candidate = Candidate(brief_id="b", plan_id=plan.plan_id, asset_uri=str(tmp_path/"test.mp4"), duration_s=2)
    monkeypatch.setattr(textcheck, "available", lambda: True)
    monkeypatch.setattr(requirements, "ocr_sample_plan", lambda *a, **kw: ([OCRSample(.4), OCRSample(1.), OCRSample(1.6)], []))
    def frame(video, t, out, deadline=None):
        if t == .4:
            raise ValueError("bad frame")
        return out
    monkeypatch.setattr(textcheck, "_frame", frame)
    monkeypatch.setattr(textcheck, "_ocr_cached", lambda *a, **kw: ("COPY", "fixture"))
    reads, error = textcheck.read_text(candidate=candidate, plan=plan, workdir=tmp_path)
    assert [r.time_s for r in reads] == [1., 1.6]
    assert "bad frame" in error


def test_legacy_measure_agrees_with_the_canonical_exact_copy_rule(monkeypatch, tmp_path):
    """A1: the legacy midpoint read uses core.textmatch, the same comparison as text:rendered."""
    import textcheck
    from core.schemas import Candidate, Plan, Shot
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2,
                shots=[Shot(shot_id="s1", duration_s=2, description="d", on_screen_text="Only $49 today")])
    cand = Candidate(brief_id="b", plan_id="p", asset_uri=str(tmp_path / "x.mp4"), duration_s=2)
    monkeypatch.setattr(textcheck, "available", lambda: True)
    monkeypatch.setattr(textcheck, "_frame", lambda uri, t, png, deadline=None: png)
    got = {}
    for seen in ("ONLY $49 TODAY!", "Only €49 today", "Only"):
        monkeypatch.setattr(textcheck, "_ocr", lambda p, deadline=None, s=seen: (s, "fal"))
        got[seen] = textcheck.measure(candidate=cand, plan=plan, workdir=tmp_path)[0].severity
    assert got == {"ONLY $49 TODAY!": "info",        # exact under canonical folding: never a fuzzy fail
                   "Only €49 today": "fail",         # a different critical value is a genuine failure
                   "Only": "warn"}                   # missing words: presence is owned by text:rendered
