"""Batch runner + offline-preview profile. Offline test media only (tones/noise/placeholder frames)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rendering import RenderTimeout, offline_preview_profile, render_storyboard
from rendering.batch import PREVIEW_SIZES, ProfileError, load_jobs, run_batch
from rendering.fixtures.make_fixtures import make_fixture
from rendering.tools import have_ffmpeg

FONT = Path(r"C:\Windows\Fonts\arial.ttf")
REPO = Path(__file__).resolve().parents[2]


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class _Spy:
    """Stands in for render_storyboard to check what the batch passes through (no FFmpeg)."""

    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on or {}

    def __call__(self, **kw):
        self.calls.append(kw)
        exc = self.fail_on.get(Path(kw["out_dir"]).name)
        if exc:
            raise exc
        raise RuntimeError("spy: no render")


class ProfileTest(unittest.TestCase):
    def test_sizes_and_labels(self):
        for aspect, (w, h) in PREVIEW_SIZES.items():
            p = offline_preview_profile(aspect)
            self.assertEqual((p["output"]["width"], p["output"]["height"], p["output"]["fps"]), (w, h, "30/1"))
            self.assertIs(p["final"], False)
            self.assertIn("NOT the team's agreed final", p["note"])
            self.assertIsNone(p["typography"])
            self.assertIsNone(p["loudness"])

    def test_everything_overridable(self):
        p = offline_preview_profile("9:16", width=360, height=640, fps="25/1", fit="contain",
                                    loudness={"target_lufs": -20, "true_peak_dbtp": -1})
        self.assertEqual(p["output"], {"width": 360, "height": 640, "fps": "25/1", "fit": "contain"})
        self.assertEqual(p["loudness"], {"target_lufs": -20, "true_peak_dbtp": -1})

    def test_text_without_font_is_clear_error(self):
        with self.assertRaises(ProfileError) as cm:
            offline_preview_profile("16:9", text=True)
        self.assertIn("no font_file", str(cm.exception))
        self.assertEqual(cm.exception.code, "invalid_profile")
        with self.assertRaises(ProfileError):
            offline_preview_profile("16:9", font_file="Z:/nope/missing font.ttf")
        with self.assertRaises(ProfileError):
            offline_preview_profile("21:9")


class BatchUnitTest(unittest.TestCase):
    """Job handling without FFmpeg (render is a spy)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="batch unit & 100% "))
        self.fx = make_fixture(self.tmp / "in put") if have_ffmpeg() else None
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _inputs(self):
        if self.fx:
            return self.fx["storyboard"], self.fx["assets"]
        sb, a = self.tmp / "sb.json", self.tmp / "assets.json"
        sb.write_text('{"shots": []}', encoding="utf-8")
        a.write_text('{"assets": []}', encoding="utf-8")
        return sb, a

    def test_settings_and_spaced_paths_pass_through(self):
        sb, a = self._inputs()
        font_dir = self.tmp / "my fonts & co"
        font_dir.mkdir()
        font = font_dir / "a font 100%.ttf"
        font.write_bytes(b"not used by the spy")
        spy = _Spy()
        jobs = [{"job_id": "explicit", "storyboard_path": str(sb), "assets_path": str(a),
                 "out_dir": "out dir/explicit & 1", "output": {"width": 640, "height": 360, "fps": "30000/1001"},
                 "typography": {"font_file": str(font), "caption_max_frac": 0.05},
                 "loudness": {"target_lufs": -18.5, "true_peak_dbtp": -1.0}, "timeout_s": 42},
                {"job_id": "preview", "storyboard_path": str(sb), "assets_path": str(a), "out_dir": "out dir/preview",
                 "profile": "offline-preview", "aspect": "9:16", "output": {"fps": "24/1"},
                 "typography": {"font_file": str(font)}, "timeout_s": 5}]
        rep = run_batch(jobs, report_path=self.tmp / "rep ort" / "batch_report.json", base_dir=self.tmp, render=spy)
        self.assertEqual(len(spy.calls), 2)
        c0, c1 = spy.calls
        self.assertEqual(Path(c0["storyboard"]), Path(sb).resolve())
        self.assertEqual(Path(c0["assets"]), Path(a).resolve())
        self.assertEqual(Path(c0["out_dir"]), (self.tmp / "out dir" / "explicit & 1").resolve())
        self.assertEqual(c0["output"], {"width": 640, "height": 360, "fps": "30000/1001"})
        self.assertEqual(c0["typography"], {"font_file": str(font), "caption_max_frac": 0.05})
        self.assertEqual(c0["loudness"], {"target_lufs": -18.5, "true_peak_dbtp": -1.0})
        self.assertEqual(c0["timeout_s"], 42)
        self.assertEqual(c1["output"], {"width": 180, "height": 320, "fps": "24/1"})
        self.assertEqual(c1["typography"], {"font_file": str(font)})
        self.assertIsNone(c1["loudness"])
        self.assertEqual(rep["jobs"][1]["settings"]["profile"]["final"], False)
        # the spy raises RuntimeError: reported as internal_error, the batch went on
        self.assertEqual([j["error"]["code"] for j in rep["jobs"]], ["internal_error", "internal_error"])
        on_disk = json.loads((self.tmp / "rep ort" / "batch_report.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["summary"], {"total": 2, "error": 2})

    def test_profile_text_without_font(self):
        sb, a = self._inputs()
        rep = run_batch([{"job_id": "j", "storyboard_path": str(sb), "assets_path": str(a), "out_dir": "o",
                          "profile": "offline-preview", "typography": {}}],
                        report_path=self.tmp / "r.json", render=_Spy())
        j = rep["jobs"][0]
        self.assertEqual(j["status"], "error")
        self.assertEqual(j["error"]["code"], "invalid_profile")
        self.assertIn("font_file", j["error"]["message"])

    def test_invalid_jobs_and_duplicates(self):
        sb, a = self._inputs()
        good = {"storyboard_path": str(sb), "assets_path": str(a)}
        jobs = ["not an object", {"job_id": "x"}, {"job_id": "d", "out_dir": "o1", **good},
                {"job_id": "d", "out_dir": "o2", **good}, {"job_id": "e", "out_dir": "o1", **good}]
        rep = run_batch(jobs, report_path=self.tmp / "r.json", render=_Spy())
        codes = [j["error"]["code"] for j in rep["jobs"]]
        self.assertEqual(codes, ["invalid_job", "invalid_job", "internal_error", "duplicate_job", "duplicate_job"])
        self.assertEqual(rep["jobs"][1]["error"]["details"]["missing_keys"],
                         ["storyboard_path", "assets_path", "out_dir"])

    def test_jobs_file_formats(self):
        p = self.tmp / "jobs dir" / "jobs.json"
        p.parent.mkdir()
        p.write_text('[{"job_id": "a"}]', encoding="utf-8")
        self.assertEqual(load_jobs(p)[0], [{"job_id": "a"}])
        p.write_text('{"jobs": [{"job_id": "b"}]}', encoding="utf-8")
        jobs, base = load_jobs(p)
        self.assertEqual((jobs, base), ([{"job_id": "b"}], p.parent.resolve()))
        p.write_text("{broken", encoding="utf-8")
        with self.assertRaises(Exception):
            load_jobs(p)


@unittest.skipUnless(have_ffmpeg(), "ffmpeg/ffprobe not installed")
class BatchRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="batch e2e & 100% "))
        cls.fx = make_fixture(cls.tmp / "fixture in")
        cls.src_digest = {p: _sha(p) for p in cls.fx["dir"].rglob("*") if p.is_file()}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _job(self, jid, **kw):
        return {"job_id": jid, "storyboard_path": str(self.fx["storyboard"]), "assets_path": str(self.fx["assets"]),
                "out_dir": f"runs/{jid}", "timeout_s": 120} | kw

    def _broken_copy(self, name: str, mutate) -> Path:
        d = self.tmp / name
        shutil.copytree(self.fx["dir"], d)
        mutate(d)
        return d

    def test_mixed_batch_continues_after_failures(self):
        def drop_clip(d):
            (d / "media files" / "motion clip.mp4").unlink()

        def corrupt_png(d):
            (d / "media files" / "wide still 01.png").write_bytes(b"\x89PNG not really")

        def bad_json(d):
            (d / "assets.json").write_text("{ not json", encoding="utf-8")

        missing = self._broken_copy("missing media", drop_clip)
        corrupt = self._broken_copy("corrupt media", corrupt_png)
        badjson = self._broken_copy("bad json", bad_json)
        jobs = [
            self._job("missing storyboard", storyboard_path=str(self.tmp / "nowhere" / "storyboard.json")),
            self._job("missing media", storyboard_path=str(missing / "storyboard.json"),
                      assets_path=str(missing / "assets.json")),
            self._job("ok one", output={"width": 320, "height": 180, "fps": "25/1"}),
            self._job("corrupt media", storyboard_path=str(corrupt / "storyboard.json"),
                      assets_path=str(corrupt / "assets.json")),
            self._job("bad json", storyboard_path=str(badjson / "storyboard.json"),
                      assets_path=str(badjson / "assets.json")),
            self._job("timeout", timeout_s=0.01),
            self._job("ok preview", profile="offline-preview", aspect="1:1"),
        ]
        report_path = self.tmp / "report dir" / "batch_report.json"
        rep = run_batch(jobs, report_path=report_path, base_dir=self.tmp)
        by = {j["job_id"]: j for j in rep["jobs"]}
        self.assertEqual([j["job_id"] for j in rep["jobs"]], [j["job_id"] for j in jobs])

        self.assertEqual(by["missing storyboard"]["status"], "blocked_missing_inputs")
        self.assertEqual(by["missing storyboard"]["missing_inputs"],
                         [str((self.tmp / "nowhere" / "storyboard.json").resolve())])
        self.assertEqual(by["missing media"]["status"], "blocked_missing_inputs")
        self.assertEqual(by["missing media"]["missing_inputs"],
                         [str((missing / "media files" / "motion clip.mp4").resolve())])
        self.assertEqual(by["corrupt media"]["status"], "error")
        self.assertEqual(by["corrupt media"]["error"]["code"], "compile_failed")
        self.assertTrue(any("wide still 01.png" in str(x) or "a_" in str(x)
                            for x in by["corrupt media"]["error"]["details"]))
        self.assertEqual(by["bad json"]["status"], "error")
        self.assertEqual(by["bad json"]["error"]["code"], "invalid_manifest")
        self.assertEqual(by["timeout"]["status"], "timeout")
        self.assertEqual(by["timeout"]["error"]["code"], "timeout")

        for jid, size in (("ok one", (320, 180)), ("ok preview", (256, 256))):
            j = by[jid]
            self.assertEqual(j["status"], "rendered", j["error"])
            self.assertIs(j["technical_pass"], True)
            self.assertEqual(j["decision"], "pending_core")
            self.assertEqual(_sha(Path(j["video_path"])), j["sha256"])
            self.assertEqual((j["artifact"]["width"], j["artifact"]["height"]), size)
            for k in ("render", "timeline", "qc", "assets", "trace"):
                self.assertTrue(Path(j["reports"][k]).is_file(), k)
            self.assertGreater(j["duration_ms"], 0)
            self.assertEqual(Path(j["video_path"]).parent, (self.tmp / "runs" / jid).resolve())
        self.assertEqual(by["ok one"]["artifact"]["fps"], "25/1")
        self.assertEqual(by["ok preview"]["settings"]["profile"]["profile"], "offline-preview")

        for j in rep["jobs"]:
            self.assertEqual(j["decision"], "pending_core")
            if j["status"] not in ("rendered", "qc_failed"):
                self.assertIsNone(j["video_path"])
                self.assertTrue({"code", "message", "details"} <= set(j["error"]))
        self.assertEqual(rep["summary"], {"total": 7, "blocked_missing_inputs": 2, "rendered": 2, "error": 2,
                                          "timeout": 1})
        self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["summary"], rep["summary"])
        # sources untouched
        self.assertEqual({p: _sha(p) for p in self.src_digest}, self.src_digest)

    def test_refuses_to_overwrite(self):
        out = self.tmp / "runs" / "keep me"
        out.mkdir(parents=True)
        (out / "final.mp4").write_bytes(b"earlier result")
        rep = run_batch([self._job("keep me"),
                         self._job("into source", out_dir=str(self.fx["dir"]))],
                        report_path=self.tmp / "r2.json", base_dir=self.tmp)
        self.assertEqual([j["error"]["code"] for j in rep["jobs"]], ["out_dir_not_empty", "unsafe_out_dir"])
        self.assertEqual((out / "final.mp4").read_bytes(), b"earlier result")

    @unittest.skipUnless(FONT.is_file(), "test font not found")
    def test_text_with_spaced_font_path_and_cli(self):
        fdir = self.tmp / "font dir & 100%"
        fdir.mkdir(exist_ok=True)
        font = fdir / "my font.ttf"
        shutil.copy(FONT, font)
        sb = json.loads(self.fx["storyboard"].read_text(encoding="utf-8"))
        sb["shots"][0]["on_screen_text"] = "Batch & 100% caption"
        sbp = self.fx["dir"].parent / "text storyboard.json"
        sbp.write_text(json.dumps(sb), encoding="utf-8")
        jobs_file = self.tmp / "cli jobs" / "jobs file.json"
        jobs_file.parent.mkdir()
        jobs_file.write_text(json.dumps([self._job("text", storyboard_path=str(sbp), profile="offline-preview",
                                                   typography={"font_file": str(font)},
                                                   loudness={"target_lufs": -20, "true_peak_dbtp": -2})]),
                             encoding="utf-8")
        report = self.tmp / "cli out" / "batch_report.json"
        p = subprocess.run([sys.executable, "-m", "rendering", "batch", "--jobs", str(jobs_file),
                            "--out-base", str(self.tmp / "cli out"), "--report", str(report)],
                           cwd=REPO, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        j = json.loads(report.read_text(encoding="utf-8"))["jobs"][0]
        self.assertEqual(j["status"], "rendered", j["error"])
        tl = json.loads(Path(j["reports"]["timeline"]).read_text(encoding="utf-8"))
        self.assertEqual([i["text"] for i in tl["text"]["items"]], ["Batch & 100% caption"])
        self.assertEqual(Path(j["video_path"]).parent, (self.tmp / "cli out" / "runs" / "text").resolve())
        qc = json.loads(Path(j["reports"]["qc"]).read_text(encoding="utf-8"))
        self.assertTrue({c["name"]: c for c in qc["checks"]}["loudness_integrated"]["passed"])

    def test_caption_without_font_fails_qc(self):
        sb = json.loads(self.fx["storyboard"].read_text(encoding="utf-8"))
        sb["shots"][0]["on_screen_text"] = "No font given"
        sbp = self.fx["dir"].parent / "caption no font.json"
        sbp.write_text(json.dumps(sb), encoding="utf-8")
        rep = run_batch([self._job("no font", storyboard_path=str(sbp))], report_path=self.tmp / "r3.json",
                        base_dir=self.tmp)
        j = rep["jobs"][0]
        self.assertEqual(j["status"], "qc_failed", j["error"])
        self.assertIn("text_rendered", j["failed_checks"])
        self.assertTrue(Path(j["video_path"]).is_file())  # still rendered, core decides

    def test_direct_api_timeout_still_raises(self):
        with self.assertRaises(RenderTimeout):
            render_storyboard(storyboard=self.fx["storyboard"], assets=self.fx["assets"],
                              out_dir=self.tmp / "direct timeout", timeout_s=0.01)


if __name__ == "__main__":
    unittest.main()
