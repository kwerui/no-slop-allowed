import copy
import unittest
from fractions import Fraction
from pathlib import Path

from rendering.assets import AssetReport, ResolvedAsset
from rendering.errors import CompileError
from rendering.rational import fmt_decimal, parse_fps, seconds_to_ticks, to_fraction
from rendering.timeline import compile_timeline


def _asset(aid, kind, shot=None, *, dur=None, w=1920, h=1080, fps=None, root="C:/fx dir"):
    return ResolvedAsset(asset_id=aid, kind=kind, uri=f"media/{aid}", path=Path(root) / "media" / aid,
                         shot_id=shot, sha256=(aid * 64)[:64], width=w, height=h,
                         fps=Fraction(fps) if fps else None,
                         duration=to_fraction(dur) if dur is not None else None,
                         has_video=kind != "audio", has_audio=kind == "audio", probed=True)


def report(*assets):
    return AssetReport(manifest_path=None, brief_id="b1", assets={a.asset_id: a for a in assets},
                       order=[a.asset_id for a in assets], issues=[])


BASE_ASSETS = [
    _asset("img1", "image", "s1"),
    _asset("vid1", "video", "s2", dur="2.0", fps=25),
    _asset("img2", "image", "s3"),
    _asset("music", "audio", dur="10"),
    _asset("vo", "audio", dur="1.5"),
]
BASE_SB = {
    "brief_id": "b1", "storyboard_id": "sb1",
    "output": {"width": 1080, "height": 1920, "fps": "30/1"},
    "shots": [
        {"shot_id": "s1", "duration_s": 1.5},
        {"shot_id": "s2", "duration_s": 2.4, "source_in_s": 0.2},
        {"shot_id": "s3", "duration_s": 1.2, "fit": "contain"},
    ],
    "audio": {"music": {"asset_id": "music", "gain_db": -10},
              "voiceover": [{"asset_id": "vo", "start_s": 1.0}]},
}


class RationalTests(unittest.TestCase):
    def test_float_goes_through_decimal(self):
        self.assertEqual(to_fraction(0.1), Fraction(1, 10))
        self.assertEqual(to_fraction("30000/1001"), Fraction(30000, 1001))

    def test_ticks_round_half_up(self):
        self.assertEqual(seconds_to_ticks("0.05", Fraction(30)), 2)  # 1.5 -> 2
        self.assertEqual(seconds_to_ticks(1, Fraction(30000, 1001)), 30)  # 29.97 -> 30

    def test_fmt_decimal(self):
        self.assertEqual(fmt_decimal(Fraction(1001, 30000)), "0.033367")
        self.assertEqual(fmt_decimal(Fraction(-1, 2)), "-0.500000")

    def test_bad_fps(self):
        for bad in (0, -1, "abc", 1000, True):
            with self.assertRaises(CompileError):
                parse_fps(bad)


class CompileTests(unittest.TestCase):
    def compile(self, sb=None, assets=None, **kw):
        return compile_timeline(copy.deepcopy(sb or BASE_SB), report(*(assets or BASE_ASSETS)), **kw)

    def test_sequence_and_ticks(self):
        tl = self.compile()
        clips = tl["video_track"]
        self.assertEqual([c["duration_ticks"] for c in clips], [45, 72, 36])
        self.assertEqual([c["timeline_in"] for c in clips], [0, 45, 117])
        self.assertEqual(tl["duration_ticks"], 153)
        self.assertEqual(tl["duration_s"], "5.100000")
        self.assertTrue(all(isinstance(c["duration_ticks"], int) for c in clips))

    def test_video_trim_and_freeze(self):
        clip = self.compile()["video_track"][1]
        self.assertEqual(clip["source_in_ticks"], 6)
        self.assertEqual(clip["source_used_ticks"], 54)  # 2.0s*30 - 6
        self.assertEqual(clip["freeze_tail_ticks"], 18)

    def test_deterministic_and_path_independent(self):
        a = self.compile()
        b = self.compile()
        self.assertEqual(a, b)
        moved = [_asset(x.asset_id, x.kind, x.shot_id, dur=x.duration, fps=x.fps, root="D:/other place")
                 for x in BASE_ASSETS]
        c = self.compile(assets=moved)
        self.assertEqual(a["timeline_id"], c["timeline_id"])
        sb = copy.deepcopy(BASE_SB)
        sb["shots"][0]["duration_s"] = 1.6
        self.assertNotEqual(a["timeline_id"], self.compile(sb=sb)["timeline_id"])

    def test_ntsc_rate(self):
        sb = copy.deepcopy(BASE_SB)
        sb["output"]["fps"] = "30000/1001"
        tl = self.compile(sb=sb)
        self.assertEqual(tl["fps"], "30000/1001")
        self.assertEqual(tl["duration_ticks"], 45 + 72 + 36)

    def test_ducking_intervals(self):
        tl = self.compile()
        duck = tl["audio"]["ducking"]
        self.assertEqual(duck["intervals"], [[30, 75]])
        self.assertEqual(tl["audio"]["mode"], "mix")

    def test_overlapping_vo_merge(self):
        sb = copy.deepcopy(BASE_SB)
        sb["audio"]["voiceover"].append({"asset_id": "vo", "start_s": 2.0})
        self.assertEqual(self.compile(sb=sb)["audio"]["ducking"]["intervals"], [[30, 105]])

    def test_no_audio_is_explicit(self):
        sb = copy.deepcopy(BASE_SB)
        del sb["audio"]
        self.assertEqual(self.compile(sb=sb)["audio"]["mode"], "silence")  # default
        sb["audio"] = {"on_missing": "none"}
        tl = self.compile(sb=sb)
        self.assertEqual(tl["audio"]["mode"], "none")
        self.assertTrue(any("no audio" in w for w in tl["warnings"]))

    def test_output_size_from_aspect(self):
        for aspect, size in (("16:9", (1920, 1080)), ("9:16", (1080, 1920)), ("1:1", (1080, 1080))):
            sb = copy.deepcopy(BASE_SB)
            sb.pop("output", None)
            sb["aspect"] = aspect
            tl = self.compile(sb=sb)
            self.assertEqual((tl["canvas"]["width"], tl["canvas"]["height"]), size)
        sb["output"] = {"width": 640, "height": 360}
        self.assertEqual(self.compile(sb=sb)["canvas"]["width"], 640)  # explicit size wins
        sb.pop("output")
        sb["aspect"] = "21:9"
        with self.assertRaises(CompileError):
            self.compile(sb=sb)

    def test_dropped_caption_is_recorded(self):
        sb = copy.deepcopy(BASE_SB)
        sb["shots"][0]["on_screen_text"] = "Hello"
        tl = self.compile(sb=sb)
        self.assertEqual(tl["dropped_text"], [{"shot_id": sb["shots"][0]["shot_id"], "text": "Hello"}])
        self.assertTrue(any("NOT drawn" in w for w in tl["warnings"]))

    def test_music_shorter_than_video(self):
        assets = BASE_ASSETS[:3] + [_asset("music", "audio", dur="3"), BASE_ASSETS[4]]
        tl = self.compile(assets=assets)
        music = tl["audio"]["tracks"][0]
        self.assertEqual(music["duration_ticks"], 90)
        sb = copy.deepcopy(BASE_SB)
        sb["audio"]["music"]["loop"] = True
        self.assertEqual(self.compile(sb=sb, assets=assets)["audio"]["tracks"][0]["duration_ticks"], 153)

    def test_vo_cut_at_end(self):
        sb = copy.deepcopy(BASE_SB)
        sb["audio"]["voiceover"][0]["start_s"] = 4.5
        tl = self.compile(sb=sb)
        vo = tl["audio"]["tracks"][1]
        self.assertEqual(vo["duration_ticks"], 153 - 135)
        self.assertTrue(any("cut" in w for w in tl["warnings"]))

    def test_explicit_asset_and_video_preference(self):
        assets = BASE_ASSETS + [_asset("img_s2", "image", "s2")]
        self.assertEqual(self.compile(assets=assets)["video_track"][1]["asset"]["asset_id"], "vid1")
        sb = copy.deepcopy(BASE_SB)
        sb["shots"][1]["asset_id"] = "img_s2"
        self.assertEqual(self.compile(sb=sb, assets=assets)["video_track"][1]["kind"], "image")

    def test_errors_are_collected(self):
        sb = copy.deepcopy(BASE_SB)
        sb["shots"][0]["duration_s"] = 0
        sb["shots"][2]["shot_id"] = "missing"
        sb["output"]["width"] = 1081
        with self.assertRaises(CompileError) as ctx:
            self.compile(sb=sb)
        text = " ".join(ctx.exception.details)
        self.assertIn("duration_s", text)
        self.assertIn("missing", text)
        self.assertIn("even", text)

    def test_source_in_past_end(self):
        sb = copy.deepcopy(BASE_SB)
        sb["shots"][1]["source_in_s"] = 5
        with self.assertRaises(CompileError):
            self.compile(sb=sb)

    def test_overrides(self):
        tl = self.compile(overrides={"width": 1920, "height": 1080, "fps": 25})
        self.assertEqual((tl["canvas"]["width"], tl["canvas"]["height"], tl["fps"]), (1920, 1080, "25/1"))

    def test_invalid_assets_block_compile(self):
        rep = report(*BASE_ASSETS)
        rep.issues.append({"level": "error", "code": "missing_file", "asset_id": "img1", "message": "x"})
        with self.assertRaises(CompileError):
            compile_timeline(copy.deepcopy(BASE_SB), rep)


if __name__ == "__main__":
    unittest.main()
