"""Automatic decomposition -> edits -> export. Encoded H.264 test scene with ground truth (NOT AI video)."""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import numpy as np

from decompose import EditError, composite, decompose_render, decompose_video, edit, export, load_project, redo, undo
from decompose.api import serve
from decompose.fixtures.make_scene import make_scene
from decompose.media import read_video, sha256_file
from decompose.project import load_masks, materialize, rle_column_major, save_project
from rendering import render_storyboard
from rendering.fixtures.make_fixtures import make_fixture
from rendering.tools import have_ffmpeg
from semantic.models import decode_uncompressed_rle


def _iou(a, b):
    return float(np.logical_and(a, b).sum() / max(1, np.logical_or(a, b).sum()))


@unittest.skipUnless(have_ffmpeg(), "ffmpeg/ffprobe not installed")
class DecomposeVideoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="decompose test & 100% "))
        cls.scene = make_scene(cls.tmp / "scene in", width=480, height=270, seconds=3.0)
        cls.src = cls.scene["video"]
        cls.src_sha = sha256_file(cls.src)
        truth = np.load(cls.scene["truth"])
        cls.gt_bg, cls.gt_m = truth["background"], truth["masks"]
        cls.proj_dir = cls.tmp / "project"
        cls.project = decompose_video(cls.src, cls.proj_dir)
        cls.src_frames, _ = read_video(cls.src)
        cls.objs = [l for l in cls.project["layers"] if l["kind"] == "object"]
        cls.product = next(l for l in cls.objs if l["role"] == "product")
        cls.other = next(l for l in cls.objs if l["role"] != "product")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _fresh(self, name):
        d = self.tmp / name
        shutil.copytree(self.proj_dir, d)
        return d, load_project(d)

    def _masks(self, layer):
        return load_masks(self.proj_dir / "masks" / layer["masks"]["uri"])

    # --- discovery / layers ------------------------------------------------------------------------

    def test_objects_found_automatically(self):
        self.assertEqual(len(self.objs), 2, [l["discovery"] for l in self.objs])
        self.assertGreater(_iou(self._masks(self.product), self.gt_m[0]), 0.85)
        self.assertGreater(_iou(self._masks(self.other), self.gt_m[1]), 0.7)

    def test_manifest_shape_and_stable_ids(self):
        p = self.project
        self.assertEqual(p["schema"], "unflat.project/0.1")
        self.assertEqual([l["kind"] for l in p["layers"]][0], "background")
        for l in p["layers"]:
            for k in ("layer_id", "z", "visible", "locked", "transform", "replacement"):
                self.assertIn(k, l)
        self.assertEqual(len({l["layer_id"] for l in p["layers"]}), len(p["layers"]))
        again = decompose_video(self.src, self.tmp / "project again", previews=False)
        self.assertEqual([l["layer_id"] for l in again["layers"]], [l["layer_id"] for l in p["layers"]])
        self.assertEqual(p["project_id"], again["project_id"])
        self.assertTrue(p["decomposition"]["source_unchanged"])
        self.assertEqual([t["role"] for t in p["tracks"]["audio"]], ["original"])
        self.assertTrue((self.proj_dir / self.product["media"]["rgba_uri"]).is_file())

    def test_masks_rle_matches_semantic_decoder(self):
        m = self._masks(self.product)
        rle = json.loads((self.proj_dir / "masks" / self.product["masks"]["rle_uri"]).read_text())
        for t in (0, len(m) // 2, len(m) - 1):
            self.assertTrue(np.array_equal(decode_uncompressed_rle(rle["frames"][t], rle["height"], rle["width"]), m[t]))
        self.assertEqual(rle_column_major(np.ones((2, 2), bool)), [0, 4])

    def test_background_reconstructed_behind_objects(self):
        plate, _ = read_video(self.proj_dir / "media" / "background_plate.mp4")
        obj = self.gt_m.any(0)
        err = np.abs(plate.astype(np.int16) - self.gt_bg.astype(np.int16)).max(-1)
        self.assertLess(err[obj].mean(), err[~obj].mean() + 4)  # as close as encoding noise elsewhere
        self.assertGreater(self.project["layers"][0]["reconstruction"]["temporal_fill_ratio"], 0.9)

    # --- edits -------------------------------------------------------------------------------------

    def test_noop_is_bit_exact_source(self):
        d, p = self._fresh("noop")
        self.assertTrue(np.array_equal(composite(d, p), self.src_frames))

    def test_delete_reveals_background_no_ghost(self):
        d, p = self._fresh("delete")
        edit(p, {"op": "delete", "layer_id": self.product["layer_id"]})
        out = composite(d, p)
        area = self.gt_m[0] & ~self.gt_m[1]
        err = np.abs(out.astype(np.int16) - self.gt_bg.astype(np.int16)).max(-1)
        self.assertLess(err[area].mean(), 12)
        red = (out[..., 0] > 150) & (out[..., 1] < 80) & (out[..., 2] < 90)
        self.assertLess((red & self.gt_m[0]).sum() / self.gt_m[0].sum(), 0.005)
        # outside the removed product's region + the other object, every pixel is the source pixel
        from decompose.background import removal_masks
        R = removal_masks([self._masks(self.product)], self.project["decomposition"]["background"]["dilate_px"])
        self.assertTrue(np.array_equal(out[~R], self.src_frames[~R]))

    def test_move_resize_rotate(self):
        d, p = self._fresh("move")
        lid = self.other["layer_id"]
        edit(p, {"op": "move", "layer_id": lid, "dx": 0, "dy": -100})
        out = composite(d, p)
        m = self._masks(self.other)
        t = len(m) // 2
        core = m[t] & ~self.gt_m[0][t]
        ys, xs = np.nonzero(core)
        sel = ys - 100 >= 0
        moved = out[t][ys[sel] - 100, xs[sel]].astype(np.int16)
        self.assertLess(np.abs(moved - self.src_frames[t][ys[sel], xs[sel]].astype(np.int16)).mean(), 3)
        old = core & ~np.roll(core, -100, axis=0)
        err = np.abs(out[t].astype(np.int16) - self.gt_bg[t].astype(np.int16)).max(-1)
        self.assertLess(err[old].mean(), 15)  # old place shows the background
        edit(p, {"op": "scale", "layer_id": lid, "factor": 1.5})
        edit(p, {"op": "rotate", "layer_id": lid, "deg": 30})
        st = next(l for l in materialize(p)["layers"] if l["layer_id"] == lid)
        self.assertEqual((st["transform"]["scale"], st["transform"]["rotation_deg"], st["transform"]["dy"]), (1.5, 30.0, -100.0))
        out2 = composite(d, p)
        self.assertGreater((out2[t] != out[t]).any(-1).sum(), 100)

    def test_hide_reorder_replace_and_lock(self):
        d, p = self._fresh("misc")
        lid = self.product["layer_id"]
        edit(p, {"op": "hide", "layer_id": lid})
        hidden = composite(d, p)
        edit(p, {"op": "show", "layer_id": lid})
        self.assertTrue(np.array_equal(composite(d, p), self.src_frames))
        edit(p, {"op": "reorder", "layer_id": lid, "z": 999})
        self.assertEqual(materialize(p)["layers"][-1]["layer_id"], lid)
        png = d / "replacement.png"
        import cv2
        img = np.zeros((80, 40, 4), np.uint8)
        img[..., 1] = 255
        img[..., 3] = 255
        cv2.imwrite(str(png), img)
        edit(p, {"op": "replace", "layer_id": lid, "asset_uri": str(png)})
        rep = composite(d, p)
        t = len(rep) // 2
        green = (rep[t][..., 1] > 200) & (rep[t][..., 0] < 60)
        self.assertGreater(green.sum(), 500)
        self.assertFalse(np.array_equal(hidden, rep))
        edit(p, {"op": "lock", "layer_id": lid})
        n = len(p["edits"]["history"])
        with self.assertRaises(EditError):
            edit(p, {"op": "move", "layer_id": lid, "dx": 5})
        self.assertEqual(len(p["edits"]["history"]), n)  # refused op not recorded
        for bad in ({"op": "explode", "layer_id": lid}, {"op": "move", "layer_id": "nope"},
                    {"op": "move", "layer_id": self.project["layers"][0]["layer_id"], "dx": 1},
                    {"op": "scale", "layer_id": self.other["layer_id"], "factor": "big"}):
            with self.assertRaises(EditError):
                edit(p, bad)
        self.assertEqual(len(p["edits"]["history"]), n)

    def test_undo_redo(self):
        d, p = self._fresh("undo")
        before = copy.deepcopy(p["layers"])
        edit(p, {"op": "delete", "layer_id": self.product["layer_id"]})
        edit(p, {"op": "move", "layer_id": self.other["layer_id"], "dx": 40})
        after = composite(d, p)
        undo(p)
        undo(p)
        self.assertTrue(np.array_equal(composite(d, p), self.src_frames))
        with self.assertRaises(EditError):
            undo(p)
        redo(p)
        redo(p)
        self.assertTrue(np.array_equal(composite(d, p), after))
        undo(p)
        edit(p, {"op": "hide", "layer_id": self.other["layer_id"]})  # drops the redo tail
        self.assertEqual(len(p["edits"]["history"]), 2)
        with self.assertRaises(EditError):
            redo(p)
        self.assertEqual(p["layers"], before)  # base layers never mutated

    def test_temporal_consistency_of_fill(self):
        d, p = self._fresh("temporal")
        edit(p, {"op": "delete", "layer_id": self.product["layer_id"]})
        out = composite(d, p).astype(np.int16)
        gt = self.gt_bg.astype(np.int16)
        area = self.gt_m[0][1:] & self.gt_m[0][:-1] & ~self.gt_m[1][1:] & ~self.gt_m[1][:-1]
        flicker = np.abs((out[1:] - out[:-1]) - (gt[1:] - gt[:-1])).max(-1)
        rest = ~(self.gt_m.any(0)[1:] | self.gt_m.any(0)[:-1])
        self.assertLess(flicker[area].mean(), flicker[rest].mean() + 6)

    def test_export_and_source_immutable(self):
        d, p = self._fresh("export")
        edit(p, {"op": "delete", "layer_id": self.product["layer_id"]})
        save_project(d, p)
        s = export(d, self.tmp / "export out", project=p)
        self.assertTrue(s["technical_pass"], s["failed_checks"])
        self.assertEqual(s["decision"], "pending_core")
        a = s["artifact"]
        self.assertEqual((a["width"], a["height"], a["frames"]), (480, 270, 90))
        self.assertEqual(a["audio_mode"], "mix")
        self.assertEqual(sha256_file(self.src), self.src_sha)
        with self.assertRaises(FileExistsError):
            export(d, self.tmp / "export out", project=p)

    def test_http_api(self):
        d, _ = self._fresh("http")
        srv = serve(d, port=0)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            def call(path, body=None):
                req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                             method="GET" if body is None else "POST",
                                             headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
            code, v = call("/api/project")
            self.assertEqual((code, v["can_undo"]), (200, False))
            code, v = call("/api/ops", {"op": "hide", "layer_id": self.other["layer_id"]})
            self.assertEqual((code, v["can_undo"], v["project"]["edits"]["cursor"]), (200, True, 1))
            code, v = call("/api/ops", {"op": "fly", "layer_id": self.other["layer_id"]})
            self.assertEqual(code, 400)
            code, v = call("/api/undo", {})
            self.assertEqual((code, v["can_redo"]), (200, True))
            with urllib.request.urlopen(base + "/media/masks/" + self.other["masks"]["rle_uri"]) as r:
                self.assertEqual(r.status, 200)
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + "/media/../../etc")
        finally:
            srv.shutdown()
        self.assertEqual(load_project(d)["edits"]["cursor"], 0)


@unittest.skipUnless(have_ffmpeg(), "ffmpeg/ffprobe not installed")
class DecomposeRenderTest(unittest.TestCase):
    """A rendering/ output: text and music/VO must come back as independent tracks, not as pixels."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="decompose render "))
        scene = make_scene(cls.tmp / "scene", width=480, height=270, seconds=3.0)
        fx = make_fixture(cls.tmp / "fx")
        assets = json.loads(fx["assets"].read_text(encoding="utf-8"))["assets"]
        audio = [a for a in assets if a["kind"] == "audio"]
        for a in audio:
            a["uri"] = (fx["dir"] / a["uri"]).resolve().as_uri()
        assets = [{"asset_id": "clip", "kind": "video", "uri": scene["video"].resolve().as_uri(),
                   "sha256": sha256_file(scene["video"])}] + audio
        sb = {"brief_id": "dec-test", "output": {"width": 480, "height": 270, "fps": "30/1"},
              "shots": [{"shot_id": "s1", "duration_s": 1.5, "asset_id": "clip", "on_screen_text": "Made for makers"},
                        {"shot_id": "s2", "duration_s": 1.5, "asset_id": "clip", "source_in_s": 1.5}],
              "audio": {"music": {"asset_id": "a_music", "gain_db": -6}, "voiceover": [{"asset_id": "a_vo_a", "start_s": 1.0}],
                        "ducking": {"enabled": True, "duck_db": -12, "ramp_s": 0.25}}}
        (cls.tmp / "sb.json").write_text(json.dumps(sb), encoding="utf-8")
        (cls.tmp / "assets.json").write_text(json.dumps({"assets": assets}), encoding="utf-8")
        font = Path(r"C:\Windows\Fonts\arial.ttf")
        cls.art = render_storyboard(storyboard=cls.tmp / "sb.json", assets=cls.tmp / "assets.json",
                                    out_dir=cls.tmp / "render", typography={"font_file": str(font)} if font.is_file() else None)
        cls.project = decompose_render(cls.tmp / "render", cls.tmp / "project")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_tracks_preserved(self):
        p = self.project
        self.assertEqual([(t["text"], t["start_frame"], t["end_frame"]) for t in p["tracks"]["text"]],
                         [("Made for makers", 0, 45)])
        self.assertEqual(sorted(t["role"] for t in p["tracks"]["audio"]), ["music", "voiceover"])
        self.assertEqual(p["tracks"]["ducking"]["duck_db"], -12)
        self.assertGreaterEqual(len([l for l in p["layers"] if l["kind"] == "object"]), 1)
        self.assertIn("clean_render", p["source"]["decompose_input_uri"])

    def test_export_reapplies_text_and_audio(self):
        d = self.tmp / "project"
        p = load_project(d)
        prod = next(l for l in p["layers"] if l.get("role") == "product")
        edit(p, {"op": "delete", "layer_id": prod["layer_id"]})
        edit(p, {"op": "set_text", "track_id": p["tracks"]["text"][0]["track_id"], "text": "Edited caption"})
        save_project(d, p)
        s = export(d, self.tmp / "export", project=p)
        self.assertTrue(s["technical_pass"], s["failed_checks"])
        tl = json.loads(Path(s["artifact"]["reports"]["timeline"]).read_text(encoding="utf-8"))
        self.assertEqual({t["role"] for t in tl["audio"]["tracks"]}, {"music", "voiceover"})
        if tl.get("text"):
            self.assertEqual([i["text"] for i in tl["text"]["items"]], ["Edited caption"])


if __name__ == "__main__":
    unittest.main()
