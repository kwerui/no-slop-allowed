"""Integration check on agent 1's (creative/) real offline handoff, read-only.

The handoff folder is taken from RENDERING_HANDOFF_DIR, else the last public-API Candidate of agent 1's
worktree on this machine; the test is skipped where neither exists. Its media are agent 1's offline mock
outputs (test tones / placeholder frames): this checks plumbing, not AI generation, music or speech.
Nothing is written into the handoff folder; the render goes to a temporary directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from rendering import render_storyboard
from rendering.batch import load_jobs, run_batch
from rendering.tools import find_tool

DEFAULT_HANDOFF = Path(r"K:\Nostr-a2a\.venv\no-slop-creative\.venv\core-adapter-public-api\creative"
                       r"\753a16391908323dba90\df1bf17a7ac990db926305a8")
HANDOFF = Path(os.environ.get("RENDERING_HANDOFF_DIR") or DEFAULT_HANDOFF)
FONT = Path(os.environ.get("RENDERING_TEST_FONT") or r"C:\Windows\Fonts\arial.ttf")
TEST_LOUDNESS = {"target_lufs": -23.0, "true_peak_dbtp": -2.0}  # test-only values, not a delivery spec


def _tree_digest(folder: Path) -> dict:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@unittest.skipUnless((HANDOFF / "storyboard.json").is_file() and (HANDOFF / "assets.json").is_file(),
                     f"creative handoff not found at {HANDOFF}")
@unittest.skipUnless(find_tool("ffmpeg") and find_tool("ffprobe"), "ffmpeg/ffprobe not installed")
@unittest.skipUnless(FONT.is_file(), f"test font not found: {FONT}")
class CreativeHandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sb = json.loads((HANDOFF / "storyboard.json").read_text(encoding="utf-8"))
        cls.before = _tree_digest(HANDOFF)
        cls.tmp = Path(tempfile.mkdtemp(prefix="handoff check "))
        cls.art = render_storyboard(storyboard=HANDOFF / "storyboard.json", assets=HANDOFF / "assets.json",
                                    out_dir=cls.tmp / "render", timeout_s=180, loudness=TEST_LOUDNESS,
                                    typography={"font_file": str(FONT)})
        cls.d = cls.art.to_dict()
        cls.tl = json.loads(Path(cls.d["reports"]["timeline"]).read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_handoff_untouched(self):
        self.assertEqual(_tree_digest(HANDOFF), self.before)

    def test_technical_pass_pending_core(self):
        self.assertTrue(self.d["qc"]["technical_pass"], self.d["qc"]["failed_checks"])
        self.assertEqual(self.d["qc"]["decision"], "pending_core")
        self.assertEqual(hashlib.sha256(Path(self.d["video_path"]).read_bytes()).hexdigest(), self.d["sha256"])

    def test_music_and_vo_assigned_explicitly(self):
        audio = self.sb.get("audio") or {}
        want = {("music", audio["music"]["asset_id"])} if audio.get("music") else set()
        want |= {("voiceover", v["asset_id"]) for v in audio.get("voiceover") or []}
        self.assertTrue(want, "handoff storyboard assigns no music/VO")
        got = {(t["role"], t["asset"]["asset_id"]) for t in self.tl["audio"]["tracks"]}
        self.assertEqual(got, want)
        self.assertEqual(self.d["audio_mode"], "mix")
        for v in audio.get("voiceover") or []:
            t = next(t for t in self.tl["audio"]["tracks"] if t["asset"]["asset_id"] == v["asset_id"])
            self.assertEqual(t["timeline_in"], round(Fraction(str(v["start_s"])) * Fraction(self.d["fps"])))

    def test_caption_text_preserved(self):
        want = [s["on_screen_text"] for s in self.sb["shots"] if s.get("on_screen_text")]
        got = [i["text"] for i in self.tl["text"]["items"]]
        self.assertEqual(got, want)
        layout = json.loads(Path(self.d["reports"]["qc"]).read_text(encoding="utf-8"))["text_layout"]
        self.assertEqual(len(layout), len(want))
        self.assertFalse(any(x.get("overflow") for x in layout))

    def test_aspect_and_duration(self):
        a, b = (int(x) for x in self.sb["aspect"].split(":"))
        self.assertEqual(Fraction(self.d["width"], self.d["height"]), Fraction(a, b))
        want = sum(Fraction(str(s["duration_s"])) for s in self.sb["shots"])
        self.assertEqual(Fraction(str(self.sb["duration_s"])), want)
        self.assertLessEqual(abs(Fraction(str(self.d["duration_s"])) - want), 1 / Fraction(self.d["fps"]))
        self.assertEqual(self.d["frames"], int(want * Fraction(self.d["fps"])))

    def test_qc_runs_after_final_encode_and_loudnorm(self):
        names = [s["name"] for s in self.d["trace"]["steps"]]
        self.assertEqual(names[-1], "rendering.technical_qc")
        self.assertLess(names.index("rendering.encode"), names.index("rendering.loudness_normalize"))
        self.assertLess(names.index("rendering.loudness_normalize"), names.index("rendering.technical_qc"))
        qc = json.loads(Path(self.d["reports"]["qc"]).read_text(encoding="utf-8"))
        self.assertEqual(qc["checked_file"], Path(self.d["video_path"]).name)
        loud = {c["name"]: c for c in qc["checks"]}
        self.assertTrue(loud["loudness_integrated"]["passed"])
        self.assertTrue(loud["true_peak"]["passed"])
        qc_step = self.d["trace"]["steps"][-1]
        argv_files = {a for c in qc_step["tool_calls"] for a in c["arguments"]["argv"]}
        self.assertTrue(any(Path(self.d["video_path"]).name in a for a in argv_files))

    def test_trace_has_real_tool_calls(self):
        calls = [c for s in self.d["trace"]["steps"] for c in s["tool_calls"]]
        tools = {c["tool"] for c in calls}
        self.assertIn("ffmpeg", tools)
        self.assertIn("ffprobe", tools)
        self.assertTrue(all(c["result"]["returncode"] == 0 for c in calls))
        self.assertTrue(all(c["duration_ms"] >= 0 and c["cost_usd"] == 0 for c in calls))

    def test_same_handoff_through_batch(self):
        jobs = [{"job_id": "handoff", "storyboard_path": str(HANDOFF / "storyboard.json"),
                 "assets_path": str(HANDOFF / "assets.json"), "out_dir": "out/handoff job",
                 "profile": "offline-preview", "aspect": self.sb["aspect"],
                 "typography": {"font_file": str(FONT)}, "loudness": TEST_LOUDNESS, "timeout_s": 180}]
        p = self.tmp / "batch dir" / "jobs.json"
        p.parent.mkdir()
        p.write_text(json.dumps(jobs), encoding="utf-8")
        jl, base = load_jobs(p)
        rep = run_batch(jl, report_path=p.parent / "batch_report.json", base_dir=base)
        j = rep["jobs"][0]
        self.assertEqual(j["status"], "rendered", j["error"])
        self.assertEqual(j["settings"]["profile"]["final"], False)
        self.assertEqual(_tree_digest(HANDOFF), self.before)


if __name__ == "__main__":
    unittest.main()
