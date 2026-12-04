"""FFmpeg argv construction: no shell, paths isolated, no external text in the graph."""

import copy
import json
import os
import sys
import unittest
from unittest import mock

import pytest

from rendering import render
from rendering.timeline import compile_timeline
from rendering.tests.test_timeline import BASE_ASSETS, BASE_SB, _asset, report

EVIL = 's2; echo pwned && del /q * $(whoami) `id` "quote\' [x],;'


def test_failed_encode_retains_stderr_and_tool_exit(tmp_path):
    from rendering.errors import RenderFailed
    from rendering.trace import Trace, activate

    path = tmp_path / "render_failure.json"
    trace = Trace()
    with pytest.raises(RenderFailed, match="encoder failed"):
        with activate(trace, failure_path=path), trace.step("encode"):
            trace.tool_call(["ffmpeg", "-i", "file:/private/clip.mp4"], 1, 2, "allocation failed")
            raise RenderFailed("encoder failed")
    step = json.loads(path.read_text(encoding="utf-8"))["steps"][0]
    assert step["status"] == "error"
    assert step["tool_calls"][0]["arguments"]["argv"][-1] == "file:clip.mp4"
    assert step["tool_calls"][0]["result"] == {"returncode": 1, "stderr_tail": ["allocation failed"]}


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"FFMPEG": sys.executable})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def timeline(self):
        sb = copy.deepcopy(BASE_SB)
        sb["shots"][1]["shot_id"] = EVIL
        sb["storyboard_id"] = EVIL
        sb["brief_id"] = EVIL
        assets = list(BASE_ASSETS)
        assets[1] = _asset("vid1", "video", EVIL, dur="2.0", fps=25, root="C:/My Assets & 100% done")
        return compile_timeline(sb, report(*assets))

    def test_argv_is_list_of_strings(self):
        args = render.build_command(self.timeline(), render.Path("C:/out dir/final.mp4"))
        self.assertIsInstance(args, list)
        self.assertTrue(all(isinstance(a, str) for a in args))

    def test_external_text_never_in_argv(self):
        args = render.build_command(self.timeline(), render.Path("C:/out dir/final.mp4"))
        for a in args:
            self.assertNotIn("pwned", a)
            self.assertNotIn("whoami", a)

    def test_paths_are_single_argv_items_with_file_protocol(self):
        args = render.build_command(self.timeline(), render.Path("C:/out dir/final.mp4"))
        inputs = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
        self.assertEqual(len(inputs), 5)
        self.assertTrue(all(p.startswith("file:") for p in inputs))
        self.assertTrue(any("My Assets & 100% done" in p for p in inputs))
        self.assertTrue(args[-1].startswith("file:") and args[-1].endswith("final.mp4"))
        graph = args[args.index("-filter_complex") + 1]
        self.assertNotIn("My Assets", graph)

    def test_images_disable_pattern_expansion(self):
        args = render.build_command(self.timeline(), render.Path("C:/o/final.mp4"))
        self.assertEqual(args.count("-pattern_type"), 2)

    def test_video_codec_and_frames(self):
        tl = self.timeline()
        args = render.build_command(tl, render.Path("C:/o/final.mp4"))
        self.assertIn("libx264", args)
        self.assertIn("aac", args)
        self.assertGreater(args.index("-threads:v"), args.index("-c:v"))
        self.assertEqual(args[args.index("-threads:v") + 1], "4")
        # Per-clip trim bounds video. A mux-level frame cap can stop audio early.
        self.assertNotIn('-frames:v',args)
        graph=args[args.index('-filter_complex')+1]
        for clip in tl['video_track']:
            self.assertIn(f"trim=end_frame={clip['duration_ticks']}",graph)
        self.assertNotIn('-shortest',args)
        self.assertIn('asetpts=N/SR/TB[aout]',graph)

    def test_no_audio_disables_audio(self):
        sb = copy.deepcopy(BASE_SB)
        sb["audio"] = {"on_missing": "none"}
        args = render.build_command(compile_timeline(sb, report(*BASE_ASSETS)), render.Path("C:/o/f.mp4"))
        self.assertIn("-an", args)
        self.assertNotIn("aac", args)

    def test_default_is_silent_track(self):
        sb = copy.deepcopy(BASE_SB)
        del sb["audio"]
        args = render.build_command(compile_timeline(sb, report(*BASE_ASSETS)), render.Path("C:/o/f.mp4"))
        self.assertNotIn("-an", args)
        self.assertIn("aac", args)

    def test_duck_expression(self):
        expr = render._duck_expr({"duck_db": -12.0, "ramp_ticks": 6, "intervals": [[30, 75], [90, 120]]},
                                 render.Fraction(30))
        self.assertTrue(expr.startswith("1-0.748811*"))
        self.assertIn("max(", expr)
        self.assertNotIn(",", expr.replace("\\,", ""))  # every comma is escaped


if __name__ == "__main__":
    unittest.main()
