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
    assert any(e.startswith("frame_sha256") for e in out[0].evidence)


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


# ── follow-up 1: every distinct suspicious frame is corroborated, in one bounded multi-image request ──────
@pytest.fixture
def two_frame_cut(tmp_path, lettered):
    """1 s of a text-free picture, then 1 s of lettering: OCR reads at 0.5 s and 1.5 s land on different frames."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not available")
    clean = tmp_path / "clean.png"
    Image.new("RGB", (640, 360), (120, 80, 50)).save(clean)
    out = tmp_path / "two.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-loop", "1", "-t", "1", "-i", str(clean),
                    "-loop", "1", "-t", "1", "-i", str(lettered), "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0,fps=24,format=yuv420p", str(out)], check=True)
    return out


def frames_model(per_image):
    """Controlled multi-image inspection: answer k of the request is per_image[k] (None = cannot tell)."""
    calls = []

    def inspect_frames(frames, questions, deadline=None):
        calls.append(([t for t, _ in frames], [q.question_id for q in questions], [q.prompt for q in questions]))
        return {q.question_id: _judgement({"holds": per_image[k], "confidence": 0.9, "evidence": f"image {k + 1}"},
                                          "vlm:controlled") for k, q in enumerate(questions)}

    def inspect_image(path, questions, deadline=None):       # must not be used for several frames
        raise AssertionError("a multi-frame corroboration must be one multi-image request")
    return Analyzers(inspect_image=inspect_image, inspect_frames=inspect_frames), calls


@pytest.mark.parametrize("answers,state", [((True, False), "FAIL"),         # the first frame alone would clear it
                                           ((True, True), "PASS"),
                                           ((True, None), "NOT_VERIFIED"),
                                           ((False, True), "FAIL")])
def test_final_cut_corroborates_every_suspicious_frame(two_frame_cut, tmp_path, answers, state):
    p = plan(shot())
    checks = unexpected_text_checks(p, [TextRead("0", time_s=0.5), TextRead("SALE", time_s=1.5)], None)
    an, calls = frames_model(answers)
    out = corroborate_cut_text(checks, two_frame_cut, analyzers=an, workdir=tmp_path, deadline=None)[0]
    assert out.state == state
    assert len(calls) == 1 and calls[0][0] == [0.5, 1.5] and len(calls[0][1]) == 2      # one request, two images
    frames = out.observed["corroboration_frames"]
    assert [f["time_s"] for f in frames] == [0.5, 1.5]
    assert len({f["frame_sha256"] for f in frames}) == 2                                  # bound to exact frames
    assert all(any(f["frame_sha256"] in e for e in out.evidence) for f in frames)
    assert [f["state"] for f in frames] == [{True: "PASS", False: "FAIL", None: "NOT_VERIFIED"}[a] for a in answers]


def test_identical_frames_are_inspected_once(cut, tmp_path):
    """Two reads of the same delivered frame upload one image, and the single-image path is used."""
    p = plan(shot())
    checks = unexpected_text_checks(p, [TextRead("0", time_s=0.5), TextRead("11", time_s=0.5)], None)
    inspect, calls = model(True)
    out = corroborate_cut_text(checks, cut, analyzers=Analyzers(inspect_image=inspect), workdir=tmp_path,
                               deadline=None)[0]
    assert out.state == "PASS" and len(calls) == 1 and len(out.observed["corroboration_frames"]) == 1


def test_several_frames_without_multi_image_inspection_stay_not_verified(two_frame_cut, tmp_path):
    p = plan(shot())
    checks = unexpected_text_checks(p, [TextRead("0", time_s=0.5), TextRead("SALE", time_s=1.5)], None)
    inspect, calls = model(True)
    out = corroborate_cut_text(checks, two_frame_cut, analyzers=Analyzers(inspect_image=inspect), workdir=tmp_path,
                               deadline=None)[0]
    assert out.state == "NOT_VERIFIED" and calls == []


def test_admission_counts_one_request_and_every_frame_per_shot(monkeypatch):
    import textcheck
    from core.analyzers import VLM_ENDPOINT
    from core.final_cut import items
    from core.requirements import cut_text_corroboration_frames
    from core.schemas import OverlaySpec
    s1 = shot("s1", overlays=[OverlaySpec(overlay_id="o1", text="Maison 1854", start_s=0.0, end_s=2.0)])
    s2 = shot("s2")
    p = plan(s1, s2)
    frames = cut_text_corroboration_frames(p, textcheck.max_ocr_frames())
    assert frames == {"s1": 3, "s2": 1}               # 3 overlay samples in s1, the midpoint probe in s2
    got = [i for i in items(p) if i["family"] == "eval"]
    assert sum(i["count"] for i in got if i["route"] == VLM_ENDPOINT) >= 2
    assert sum(i["count"] for i in got if i["kind"] == "upload") >= 4


# ── follow-up 2: permitted text and deterministic overlays are named, exactly ────────────────────────────
def test_corroboration_question_separates_authorized_copy_from_unauthorized_lettering():
    from core.evaluation import text_corroboration_question
    q = text_corroboration_question("text:unexpected@s1", "s1", ["MAISON 1B54"], permitted=["Louis"],
                                    overlays=["Maison 1854"])
    assert "'Maison 1854'" in q.prompt and "'Louis'" in q.prompt
    assert "exactly as quoted" in q.prompt and "re-numbered" in q.prompt and "unauthorized" in q.prompt
    plain = text_corroboration_question("text:unintended@s1", "s1", ["11"])
    assert "overlay" not in plain.prompt and "NO unauthorized legible writing" in plain.prompt


def test_cut_corroboration_names_the_overlay_on_screen(cut, tmp_path):
    from core.schemas import OverlaySpec
    s = shot(overlays=[OverlaySpec(overlay_id="o1", text="Maison 1854", start_s=0.0, end_s=2.0)],
             permitted_text=["Atelier"])
    checks = unexpected_text_checks(plan(s), [TextRead("Maison 1854 SALE", time_s=1.0)], None)
    assert checks[0].state == "FAIL"
    seen = []

    def inspect(path, questions, deadline=None):
        seen.extend(q.prompt for q in questions)
        return {q.question_id: _judgement({"holds": False, "confidence": 0.9, "evidence": "SALE"}, "vlm:c")
                for q in questions}
    out = corroborate_cut_text(checks, cut, analyzers=Analyzers(inspect_image=inspect), workdir=tmp_path,
                               deadline=None)[0]
    assert out.state == "FAIL" and "'Maison 1854'" in seen[0] and "'Atelier'" in seen[0]


def test_keyframe_question_names_shot_permitted_text(lettered):
    s = shot(permitted_text=["Maison"])
    inspect, _ = model(False)
    asked = []

    def spy(path, questions, deadline=None):
        asked.extend(q.prompt for q in questions if q.question_id.endswith("#corroboration"))
        return inspect(path, questions, deadline)
    an = Analyzers(ocr=lambda p, deadline=None: [TextRead("SALE")], inspect_image=spy)
    evaluate_keyframe(image_uri=str(lettered), shot=s, plan=plan(s), analyzers=an)
    assert asked and "'Maison'" in asked[0]
