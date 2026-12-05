"""BUG-01: unlocalized, confidence-free OCR reads are corroborated by image inspection before they reject media.

OCR outputs are the saved Florence-2 responses of the Louis Vuitton run ("11", "0", "٠٠"); image-inspection answers
are controlled responses in the model's own JSON shape, parsed by the production parser. They exercise the decision
rule only: what the real VLM answers for these images is not measured here (no live inference).
"""
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from core.analyzers import _judgement
from core.evaluation import (Analyzers, Judgement, TextRead, corroborate_cut_text, evaluate_keyframe,
                             resolve_text_evidence)
from core.requirements import unexpected_text_checks
from core.schemas import Plan, Shot

LV = Path("K:/unflat-production/louis-vuitton-live/run/louis-vuitton/work/run_57e000270a83/"
          "creative-933898a6df1188a03608")
LV_READS = [("8e07dbbf3f70e35f73909f743a769f4e4db8786e2e337f26f3c95c4a4867614e.png", "a1", "11"),
            ("6403a3807ad217fd3cd496623ef1f38f499023a36913f1ae8ba5ea3077b04674.png", "a1", "0"),
            ("1a233766fe9a962f73169eb710e284ce6fb26fc5edc478fefb12bbfce36d9b04.png", "a3", "\u0660\u0660"),
            ("abe94a97ec3215263de9c53ed14f6fb9f7b7a08a8adf6e74ff2e11d1b7b02545.png", "a3", "\u0660\u0660")]


def shot(sid="s1", **kw):
    return Shot(**{"shot_id": sid, "duration_s": 2.0, "description": "leather panel on an atelier bench",
                   "modality": "generated_video", "motion_requirement": "camera", "camera": "slow push in", **kw})


def plan(*shots):
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=sum(s.duration_s for s in shots),
                shots=list(shots))


def model(no_writing, evidence="checked the marked areas"):
    """Controlled inspection: every question PASSes; the corroboration statement gets the model-shaped answer."""
    calls = []

    def inspect(path, questions, deadline=None):
        calls.append([q.question_id for q in questions])
        out = {}
        for q in questions:
            if q.question_id.endswith("#corroboration"):
                out[q.question_id] = _judgement({"holds": no_writing, "confidence": 0.9, "evidence": evidence},
                                                "vlm:controlled")
            else:
                out[q.question_id] = Judgement("PASS", 0.9, ("controlled",), method="vlm:controlled")
        return out
    return inspect, calls


def text_check(report, sid):
    return next(c for c in report.checks if c.check_id == f"text:unintended@{sid}")


@pytest.mark.skipif(not LV.is_dir(), reason="Louis Vuitton production workspace not present")
@pytest.mark.parametrize("name,sid,read", LV_READS)
def test_lv_ocr_false_positive_passes_only_when_inspection_rules_out_writing(name, sid, read):
    image, s = LV / name, shot(sid)
    for answer, state in ((True, "PASS"), (False, "FAIL"), (None, "NOT_VERIFIED")):
        inspect, calls = model(answer, "leather, stitching and tools; no lettering" if answer else "two numerals")
        an = Analyzers(ocr=lambda p, deadline=None: [TextRead(text=read)], inspect_image=inspect)
        r = evaluate_keyframe(image_uri=str(image), shot=s, plan=plan(s), analyzers=an)
        c = text_check(r, sid)
        assert c.state == state and c.method == "ocr+vlm"
        assert len(calls) == 1 and f"text:unintended@{sid}#corroboration" in calls[0]   # same single request
        assert c.observed["unintended"] == [read]                                        # OCR evidence kept
        assert all(not x.check_id.endswith("#corroboration") for x in r.checks)
        if state == "PASS":
            assert c.observed["ocr_false_positive"] is True and r.eligible
        else:
            assert not r.eligible
            assert c.suggestion.operation == ("regenerate_keyframe" if state == "FAIL" else "remeasure")


@pytest.fixture
def lettered(tmp_path):
    path = tmp_path / "lettered.png"
    img = Image.new("RGB", (640, 360), (120, 80, 50))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=96) if hasattr(ImageFont, "load_default") else None
    d.text((60, 120), "1854 SALE", fill=(250, 240, 220), font=font)
    img.save(path)
    return path


@pytest.mark.parametrize("read", ["1854", "SALE", "0"])            # short strings and digits are not ignored
def test_genuine_lettering_confirmed_by_inspection_fails(lettered, read):
    s = shot()
    inspect, _ = model(False, "large light numerals and capital letters across the centre")
    an = Analyzers(ocr=lambda p, deadline=None: [TextRead(text=read)], inspect_image=inspect)
    c = text_check(evaluate_keyframe(image_uri=str(lettered), shot=s, plan=plan(s), analyzers=an), "s1")
    assert c.state == "FAIL" and c.suggestion.operation == "regenerate_keyframe"
    assert any("image inspection" in d for d in c.defects)


def test_localized_confident_read_is_conclusive_without_corroboration(lettered):
    s = shot()
    inspect, calls = model(True)                         # even a (wrong) "no writing" answer cannot clear it
    an = Analyzers(ocr=lambda p, deadline=None: [TextRead("1854", 0.95, (60, 120, 300, 100))], inspect_image=inspect)
    c = text_check(evaluate_keyframe(image_uri=str(lettered), shot=s, plan=plan(s), analyzers=an), "s1")
    assert c.state == "FAIL" and c.region == {"bbox": [60, 120, 300, 100]}
    assert not any(q.endswith("#corroboration") for q in calls[0])


def test_low_confidence_clearance_and_missing_inspection_stay_not_verified(lettered):
    s = shot()
    an = Analyzers(ocr=lambda p, deadline=None: [TextRead("11")], inspect_image=None)
    assert text_check(evaluate_keyframe(image_uri=str(lettered), shot=s, plan=plan(s), analyzers=an),
                      "s1").state == "NOT_VERIFIED"
    from core.schemas import CheckResult
    fail = CheckResult(check_id="text:unintended@s1", family="text", state="FAIL", mandatory=True, method="ocr",
                       observed={"unintended": ["11"]})
    weak = CheckResult(check_id="q", family="text", state="PASS", mandatory=True, confidence=0.2, method="vlm")
    assert resolve_text_evidence(fail, weak).state == "NOT_VERIFIED"


def test_permitted_text_still_passes_without_inspection(lettered):
    s = shot(permitted_text=["Maison 1854"])
    inspect, calls = model(False)
    an = Analyzers(ocr=lambda p, deadline=None: [TextRead("MAISON 1854")], inspect_image=inspect)
    c = text_check(evaluate_keyframe(image_uri=str(lettered), shot=s, plan=plan(s), analyzers=an), "s1")
    assert c.state == "PASS" and not any(q.endswith("#corroboration") for q in calls[0])


# ── final cut: same evidence rule on the delivered frame ───────────────────────────────────────────────
@pytest.fixture
def cut(tmp_path, lettered):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not available")
    out = tmp_path / "cut.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-loop", "1", "-i", str(lettered), "-t", "2",
                    "-r", "24", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


@pytest.mark.parametrize("answer,state", [(True, "PASS"), (False, "FAIL"), (None, "NOT_VERIFIED")])
def test_final_cut_unexpected_text_is_corroborated_on_the_delivered_frame(cut, tmp_path, answer, state):
    p = plan(shot())
    checks = unexpected_text_checks(p, [TextRead(text="0", time_s=1.0)], None)
    assert checks[0].state == "FAIL" and checks[0].observed["samples"][0]["conclusive"] is False
    inspect, calls = model(answer)
    out = corroborate_cut_text(checks, cut, analyzers=Analyzers(inspect_image=inspect), workdir=tmp_path,
                               deadline=None)
    assert out[0].state == state and len(calls) == 1
    assert any(e.startswith("frame_sha256:") for e in out[0].evidence)


def test_final_cut_conclusive_read_and_unavailable_inspection(cut, tmp_path):
    p = plan(shot())
    sure = unexpected_text_checks(p, [TextRead("SALE", 0.97, (1, 2, 3, 4), time_s=1.0)], None)
    inspect, calls = model(True)
    assert corroborate_cut_text(sure, cut, analyzers=Analyzers(inspect_image=inspect), workdir=tmp_path,
                                deadline=None)[0].state == "FAIL" and calls == []
    vague = unexpected_text_checks(p, [TextRead("SALE", time_s=1.0)], None)
    assert corroborate_cut_text(vague, cut, analyzers=Analyzers(), workdir=tmp_path,
                                deadline=None)[0].state == "NOT_VERIFIED"


def test_final_cut_quote_includes_the_corroboration_requests():
    from core.analyzers import VLM_ENDPOINT
    from core.final_cut import items
    p = plan(shot(), shot("s2"))
    eval_vlm = sum(i["count"] for i in items(p) if i["family"] == "eval" and i["route"] == VLM_ENDPOINT)
    assert eval_vlm >= 2
