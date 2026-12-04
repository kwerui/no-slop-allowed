"""BUG-34: re-rendering a saved timeline.json verifies its content id and the bytes of every referenced asset."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from rendering.api import render_timeline_file
from rendering.errors import CompileError
from rendering.pipeline import run_all
from rendering.tools import have_ffmpeg


@unittest.skipUnless(have_ffmpeg(), "ffmpeg not installed")
class SavedTimeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from rendering.fixtures.make_fixtures import DEFAULT_DIR_NAME, make_fixture
        cls.tmp = Path(tempfile.mkdtemp(dir="K:/no-slop-wt/.tmp"))
        fx = make_fixture(cls.tmp / DEFAULT_DIR_NAME)
        cls.out = cls.tmp / "out"
        run_all(fx["storyboard"], fx["assets"], cls.out)
        cls.tl = json.loads((cls.out / "timeline.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _write(self, tl, name):
        p = self.tmp / name
        p.write_text(json.dumps(tl), encoding="utf-8")
        return p

    def test_unchanged_timeline_rerenders(self):
        doc = render_timeline_file(timeline=self.out / "timeline.json", out_dir=self.tmp / "again")
        self.assertEqual(doc["timeline_id"], self.tl["timeline_id"])

    def test_edited_timeline_is_refused(self):
        tl = json.loads(json.dumps(self.tl))
        tl["video_track"][0]["duration_ticks"] += 5
        with self.assertRaises(CompileError):
            render_timeline_file(timeline=self._write(tl, "edited.json"), out_dir=self.tmp / "e")

    def test_swapped_asset_bytes_are_refused(self):
        tl = json.loads(json.dumps(self.tl))
        clip = next(c for c in tl["video_track"] if c.get("asset"))
        other = next(c for c in tl["video_track"] if c.get("asset") and c["asset"]["path"] != clip["asset"]["path"])
        clip["asset"]["path"] = other["asset"]["path"]     # path is excluded from the id: only bytes reveal it
        with self.assertRaises(CompileError):
            render_timeline_file(timeline=self._write(tl, "swapped.json"), out_dir=self.tmp / "s")
