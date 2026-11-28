"""Integration tests through the public API (rendering.render_storyboard) on the shared fixture.

Checks on the FINAL encoded MP4: track inclusion, VO timing, ducking depth, duration, the three
audio modes, loudness normalisation, typography, trace fragment, errors and timeout.
Skipped when FFmpeg is missing.
"""

import copy
import json
import math
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from rendering import (CompileError, ManifestError, RenderArtifact, RenderTimeout, render_storyboard)
from rendering.fixtures.make_fixtures import DEFAULT_DIR_NAME, VO_A, VO_B, make_fixture
from rendering.tools import has_ffmpeg_filters, have_ffmpeg, media_arg, require_tool, run

FFMPEG = have_ffmpeg()
FONT = next((p for p in (r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                         "/System/Library/Fonts/Supplemental/Arial.ttf") if os.path.isfile(p)), None)
WINDOW = 0.1


def band_levels(mp4: Path, band: str) -> list[float]:
    """RMS level (dBFS) of one frequency band of the final mix in 0.1 s windows."""
    exe = require_tool("ffmpeg")
    af = (f"{band},aresample=48000,asetnsamples=n=4800:p=0,"
          "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
          "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level")
    res = run([exe, "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-i", media_arg(mp4),
               "-map", "0:a:0", "-af", af, "-f", "null", "-"], timeout=120, record=False)
    vals = re.findall(r"lavfi\.astats\.Overall\.RMS_level=(-?inf|-?[\d.]+)", res.stderr or "")
    return [-120.0 if "inf" in v else float(v) for v in vals]


def mean_db(levels: list[float], t0: float, t1: float) -> float:
    win = levels[round(t0 / WINDOW):round(t1 / WINDOW)]
    power = sum(10 ** (v / 10) for v in win) / len(win)
    return 10 * math.log10(power) if power > 0 else -120.0


MUSIC_BAND = "lowpass=f=300,lowpass=f=300"
VO_BAND = "highpass=f=1500,highpass=f=1500"


@unittest.skipUnless(FFMPEG, "ffmpeg/ffprobe not installed")
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="render integ "))
        cls.fx = make_fixture(cls.tmp / DEFAULT_DIR_NAME)
        cls.sb = json.loads(cls.fx["storyboard"].read_text(encoding="utf-8"))
        cls.art = render_storyboard(storyboard=cls.fx["storyboard"], assets=cls.fx["assets"],
                                    out_dir=cls.tmp / "mix out", timeout_s=300)
        cls.music = band_levels(Path(cls.art.video_path), MUSIC_BAND)
        cls.vo = band_levels(Path(cls.art.video_path), VO_BAND)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def render(self, sb, name, **kw):
        p = self.tmp / f"{name}.storyboard.json"
        p.write_text(json.dumps(sb), encoding="utf-8")
        return render_storyboard(storyboard=p, assets=self.fx["assets"], out_dir=self.tmp / name, **kw)

    # ── contract ──────────────────────────────────────────────────────────────────────────────
    def test_artifact_contract_is_serialisable(self):
        d = self.art.to_dict()
        self.assertIsInstance(self.art, RenderArtifact)
        json.dumps(d)
        for k in ("render_id", "timeline_id", "video_path", "sha256", "duration_s", "width", "height", "fps",
                  "video_codec", "audio_codec", "audio_mode", "reports", "qc", "trace", "schema", "status"):
            self.assertIn(k, d)
        self.assertEqual((d["width"], d["height"], d["fps"]), (1080, 1920, "30000/1001"))
        self.assertEqual((d["video_codec"], d["audio_codec"], d["audio_mode"]), ("h264", "aac", "mix"))
        self.assertEqual(d["qc"]["decision"], "pending_core")
        self.assertTrue(d["qc"]["technical_pass"], d["qc"])
        for key in ("render", "timeline", "qc", "assets", "trace"):
            self.assertTrue(Path(d["reports"][key]).is_file(), key)
        self.assertLessEqual(abs(d["duration_s"] - d["expected_duration_s"]), 1001 / 30000 + 1e-6)

    def test_trace_fragment(self):
        tr = self.art.trace
        names = [s["name"] for s in tr["steps"]]
        self.assertEqual(names, ["rendering.validate_assets", "rendering.compile_timeline", "rendering.encode",
                                 "rendering.technical_qc"])
        for s in tr["steps"]:
            for k in ("id", "name", "model", "inputs", "prompt", "tool_calls", "outputs", "duration_ms"):
                self.assertIn(k, s)
        tools = {c["tool"] for s in tr["steps"] for c in s["tool_calls"]}
        self.assertEqual(tools, {"ffmpeg", "ffprobe"})
        call = tr["steps"][2]["tool_calls"][0]
        self.assertEqual(set(call), {"tool", "arguments", "result", "duration_ms", "cost_usd"})
        text = json.dumps(tr)
        self.assertNotIn(str(self.tmp), text)
        self.assertNotIn(os.path.expanduser("~"), text)
        self.assertNotIn("FAL_KEY", text)

    # ── audio in the final mix ────────────────────────────────────────────────────────────────
    def test_music_and_vo_are_in_the_mix(self):
        self.assertGreater(mean_db(self.music, 0.3, 0.8), -40)
        self.assertGreater(mean_db(self.vo, VO_A["start_s"] + 0.2, VO_A["start_s"] + 1.4), -40)

    def test_vo_timing(self):
        a0, a1 = VO_A["start_s"], VO_A["start_s"] + VO_A["length_s"]
        b0, b1 = VO_B["start_s"], VO_B["start_s"] + VO_B["length_s"]
        silent, loud = mean_db(self.vo, 0.1, a0 - 0.2), mean_db(self.vo, a0 + 0.1, a1 - 0.1)
        self.assertGreater(loud - silent, 30, (silent, loud))
        self.assertGreater(loud - mean_db(self.vo, a1 + 0.2, b0 - 0.2), 30)
        self.assertGreater(mean_db(self.vo, b0 + 0.1, b1 - 0.1) - silent, 30)
        # onset within one 0.1 s window of the requested start
        onset = next(i for i, v in enumerate(self.vo) if v > silent + 20) * WINDOW
        self.assertAlmostEqual(onset, a0, delta=0.1)

    def test_ducking_depth_and_recovery(self):
        full = mean_db(self.music, 0.3, 0.8)                                   # one 0.5 s beat period
        ducked = mean_db(self.music, VO_A["start_s"] + 0.3, VO_A["start_s"] + 1.3)   # two periods
        recovered = mean_db(self.music, 2.8, 3.3)
        self.assertGreater(full - ducked, 9.0, (full, ducked))
        self.assertLess(full - ducked, 15.0)
        self.assertLess(abs(full - recovered), 2.0, (full, recovered))

    def test_duration_exact(self):
        tl = json.loads(Path(self.art.reports["timeline"]).read_text(encoding="utf-8"))
        self.assertEqual(tl["duration_ticks"], 153)
        self.assertLessEqual(abs(self.art.frames - 153), 1)
        self.assertLessEqual(len(self.music) * WINDOW - 5.1051, 0.11)

    def test_audio_present_in_assets_is_not_auto_used(self):
        sb = copy.deepcopy(self.sb)
        del sb["audio"]
        art = self.render(sb, "no audio")
        self.assertEqual(art.audio_mode, "silence")  # default: silent AAC track, assets still not used
        self.assertEqual(art.audio_codec, "aac")
        self.assertTrue(any("not assigned" in w for w in art.warnings))

    def test_silence_mode(self):
        sb = copy.deepcopy(self.sb)
        sb["audio"] = {"on_missing": "silence"}
        art = self.render(sb, "silence")
        self.assertEqual((art.audio_mode, art.audio_codec), ("silence", "aac"))
        self.assertTrue(art.qc["technical_pass"], art.qc)
        qc = json.loads(Path(art.reports["qc"]).read_text(encoding="utf-8"))
        self.assertIsNone(qc["loudness"]["integrated_lufs"])

    # ── errors ────────────────────────────────────────────────────────────────────────────────
    def assert_compile_error(self, sb, needle):
        with self.assertRaises(CompileError) as ctx:
            self.render(sb, "bad")
        self.assertIn(needle, " ".join(map(str, ctx.exception.details)))

    def test_wrong_audio_asset_id(self):
        sb = copy.deepcopy(self.sb)
        sb["audio"]["voiceover"][0]["asset_id"] = "nope"
        self.assert_compile_error(sb, "'nope' not in assets.json")

    def test_bad_audio_timings(self):
        sb = copy.deepcopy(self.sb)
        sb["audio"]["voiceover"][1]["start_s"] = 9
        self.assert_compile_error(sb, "outside the video")
        sb = copy.deepcopy(self.sb)
        sb["audio"]["music"]["fade_in_s"] = -1
        self.assert_compile_error(sb, "fade_in_s must be >= 0")
        sb = copy.deepcopy(self.sb)
        sb["audio"]["ducking"]["duck_db"] = 3
        self.assert_compile_error(sb, "duck_db must be negative")
        sb = copy.deepcopy(self.sb)
        del sb["audio"]["voiceover"][0]["start_s"]
        self.assert_compile_error(sb, "start_s is required")

    def test_visual_asset_as_voiceover(self):
        sb = copy.deepcopy(self.sb)
        sb["audio"]["voiceover"][0]["asset_id"] = "a_wide"
        self.assert_compile_error(sb, "has no audio stream")

    def test_dict_inputs_need_base_dir(self):
        with self.assertRaises(ManifestError):
            render_storyboard(storyboard=self.sb, assets=json.loads(self.fx["assets"].read_text(encoding="utf-8")),
                              out_dir=self.tmp / "dict")

    def test_timeout_is_honoured(self):
        with self.assertRaises(RenderTimeout):
            render_storyboard(storyboard=self.fx["storyboard"], assets=self.fx["assets"],
                              out_dir=self.tmp / "timeout", timeout_s=0.01)

    # ── P1 ────────────────────────────────────────────────────────────────────────────────────
    def test_loudness_normalisation(self):
        target = {"target_lufs": -16.0, "true_peak_dbtp": -1.5}
        art = self.render(copy.deepcopy(self.sb), "loud", loudness=target)
        qc = json.loads(Path(art.reports["qc"]).read_text(encoding="utf-8"))
        names = {c["name"]: c for c in qc["checks"]}
        self.assertTrue(names["loudness_integrated"]["passed"], names["loudness_integrated"])
        self.assertTrue(names["true_peak"]["passed"], names["true_peak"])
        self.assertTrue(qc["loudness"]["normalization"]["applied"])
        self.assertTrue(art.qc["technical_pass"])
        self.assertIn("rendering.loudness_normalize", [s["name"] for s in art.trace["steps"]])

    def test_loudness_needs_explicit_targets(self):
        with self.assertRaises(CompileError):
            self.render(copy.deepcopy(self.sb), "loud bad", loudness={"target_lufs": -16})

    @unittest.skipUnless(FONT and has_ffmpeg_filters("drawtext", "bbox"), "no font or drawtext")
    def test_end_card_and_caption(self):
        fx = make_fixture(self.tmp / "text fixture", end_card_text="Ünïcode «x» 100% $(whoami) 'q' C:\\a:b; x")
        art = render_storyboard(storyboard=fx["storyboard"], assets=fx["assets"], out_dir=self.tmp / "text out",
                                typography={"font_file": FONT})
        qc = json.loads(Path(art.reports["qc"]).read_text(encoding="utf-8"))
        fit = next(c for c in qc["checks"] if c["name"] == "text_fits_safe_area")
        self.assertTrue(fit["passed"], fit)
        self.assertEqual(len(qc["text_layout"]), 2)
        for lay in qc["text_layout"]:
            x0, y0, x1, y1 = lay["safe_box"]
            self.assertTrue(x0 <= lay["x"] and lay["x"] + lay["width"] <= x1, lay)
            self.assertTrue(y0 <= lay["y"] and lay["y"] + lay["height"] <= y1, lay)
        self.assertTrue(art.qc["technical_pass"])
        argvs = json.dumps([c["arguments"]["argv"] for s in art.trace["steps"] for c in s["tool_calls"]],
                           ensure_ascii=False)
        self.assertNotIn("whoami", argvs)       # text reaches FFmpeg only through t000.txt files
        self.assertNotIn("Ünïcode", argvs)
        self.assertIn("textfile=t001.txt", argvs)

    @unittest.skipUnless(FONT and has_ffmpeg_filters("drawtext", "bbox"), "no font or drawtext")
    def test_text_overflow_is_reported(self):
        fx = make_fixture(self.tmp / "overflow fixture", audio=False,
                          end_card_text="Supercalifragilisticexpialidocious" * 3)
        sb = json.loads(fx["storyboard"].read_text(encoding="utf-8"))
        sb["output"] = {"width": 320, "height": 180, "fps": "30/1", "fit": "contain"}
        p = fx["dir"] / "small.json"
        p.write_text(json.dumps(sb), encoding="utf-8")
        art = render_storyboard(storyboard=p, assets=fx["assets"], out_dir=self.tmp / "overflow out",
                                typography={"font_file": FONT})
        self.assertFalse(art.qc["technical_pass"])
        self.assertIn("text_fits_safe_area", art.qc["failed_checks"])

    def test_end_card_without_typography_is_an_error(self):
        sb = copy.deepcopy(self.sb)
        sb["shots"].append({"shot_id": "end", "duration_s": 1, "end_card": True, "on_screen_text": "x"})
        self.assert_compile_error(sb, "needs the typography option")


if __name__ == "__main__":
    unittest.main()
