"""End-to-end on generated fixtures. Skipped when FFmpeg is not installed."""

import json
import shutil
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from rendering.assets import load_assets
from rendering.errors import CompileError
from rendering.pipeline import run_all
from rendering.probe import ffprobe_json, summarize
from rendering.tools import have_ffmpeg

FFMPEG = have_ffmpeg()


@unittest.skipUnless(FFMPEG, "ffmpeg/ffprobe not installed")
class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from rendering.fixtures.make_fixtures import DEFAULT_DIR_NAME, make_fixture
        cls.tmp = Path(tempfile.mkdtemp(prefix="render e2e "))
        cls.fx = make_fixture(cls.tmp / DEFAULT_DIR_NAME)
        cls.fx_silent = make_fixture(cls.tmp / "silent fixture", audio=False)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _verify(self, render, out_dir, expect_audio):
        tl = json.loads((out_dir / "timeline.json").read_text(encoding="utf-8"))
        mp4 = out_dir / render["uri"]
        self.assertTrue(mp4.is_file())
        failed = [c for c in render["qc"]["checks"] if not c["passed"]]
        self.assertEqual(failed, [])
        self.assertTrue(render["qc"]["technical_pass"])
        info = summarize(ffprobe_json(mp4, count_frames=True))
        self.assertEqual((info.width, info.height), (1080, 1920))
        self.assertEqual(info.fps, Fraction(30000, 1001))
        self.assertEqual(info.video_codec, "h264")
        self.assertLessEqual(abs(info.nb_frames - tl["duration_ticks"]), 1)
        self.assertEqual(info.has_audio, expect_audio)
        if expect_audio:
            self.assertEqual(info.audio_codec, "aac")
        on_disk = json.loads((out_dir / "render.json").read_text(encoding="utf-8"))
        for key in ("render_id", "timeline_id", "uri", "sha256", "duration_s", "resolution", "fps", "codec", "qc"):
            self.assertIn(key, on_disk)
        self.assertEqual(on_disk["timeline_id"], tl["timeline_id"])

    def test_full_render_with_music_vo_and_ducking(self):
        out = self.tmp / "out with spaces"
        render = run_all(self.fx["storyboard"], self.fx["assets"], out)
        self._verify(render, out, expect_audio=True)
        self.assertEqual(render["codec"]["audio"], "aac")
        self.assertIsNotNone(render["qc"]["measurements"]["integrated_lufs"])

    def test_render_without_audio(self):
        sb = json.loads(self.fx_silent["storyboard"].read_text(encoding="utf-8"))
        sb["audio"] = {"on_missing": "none"}
        sbp = self.fx_silent["storyboard"].with_name("storyboard no audio.json")
        sbp.write_text(json.dumps(sb), encoding="utf-8")
        out = self.tmp / "out no audio"
        render = run_all(sbp, self.fx_silent["assets"], out)
        self._verify(render, out, expect_audio=False)
        self.assertIsNone(render["codec"]["audio"])

    def test_default_without_audio_is_silent_track(self):
        out = self.tmp / "out silent"
        render = run_all(self.fx_silent["storyboard"], self.fx_silent["assets"], out)
        self._verify(render, out, expect_audio=True)
        self.assertEqual(render["codec"]["audio"], "aac")

    def test_deterministic_timeline(self):
        a, b = self.tmp / "det a", self.tmp / "det b"
        ra = run_all(self.fx_silent["storyboard"], self.fx_silent["assets"], a)
        rb = run_all(self.fx_silent["storyboard"], self.fx_silent["assets"], b)
        self.assertEqual(ra["timeline_id"], rb["timeline_id"])

    def test_validation_detects_bad_hash_and_missing_file(self):
        manifest = json.loads(self.fx["assets"].read_text(encoding="utf-8"))
        manifest["assets"][0]["sha256"] = "0" * 64
        manifest["assets"][1]["uri"] = "media files/nope.mp4"
        bad = self.fx["dir"] / "bad assets.json"
        bad.write_text(json.dumps(manifest), encoding="utf-8")
        rep = load_assets(bad)
        codes = {i["code"] for i in rep.errors()}
        self.assertEqual(codes, {"sha256_mismatch", "missing_file"})
        with self.assertRaises(CompileError):
            run_all(self.fx["storyboard"], bad, self.tmp / "bad out")

    def test_validation_detects_kind_mismatch_and_corrupt_file(self):
        manifest = json.loads(self.fx["assets"].read_text(encoding="utf-8"))
        corrupt = self.fx["dir"] / "media files" / "corrupt.mp4"
        corrupt.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"garbage" * 100)
        manifest["assets"][0]["kind"] = "audio"
        manifest["assets"][1]["uri"] = "media files/corrupt.mp4"
        manifest["assets"][1]["sha256"] = None
        bad = self.fx["dir"] / "bad kinds.json"
        bad.write_text(json.dumps(manifest), encoding="utf-8")
        codes = {i["code"] for i in load_assets(bad).errors()}
        self.assertIn("kind_mismatch", codes)
        self.assertTrue(codes & {"probe_failed", "decode_failed", "kind_mismatch"})

    def test_actual_metadata_overrides_declared(self):
        manifest = json.loads(self.fx["assets"].read_text(encoding="utf-8"))
        manifest["assets"][1].update({"width": 99, "height": 99, "fps": 60, "duration_s": 9})
        p = self.fx["dir"] / "declared wrong.json"
        p.write_text(json.dumps(manifest), encoding="utf-8")
        rep = load_assets(p)
        self.assertTrue(rep.ok)
        clip = rep.assets["a_clip"]
        self.assertEqual((clip.width, clip.height, clip.fps), (640, 360, Fraction(25)))
        self.assertTrue(any(i["code"] == "metadata_mismatch" for i in rep.issues))


if __name__ == "__main__":
    unittest.main()
