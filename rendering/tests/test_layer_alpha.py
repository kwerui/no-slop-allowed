"""NEW-09: a transparent ProRes 4444 overlay whose colour profile needs conversion keeps its alpha through the real
editor-layer filter chain (transparent pixels must not cover the picture underneath)."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from rendering.color import input_policy
from rendering.editor_layers import append_graph
from rendering.probe import ffprobe_json, summarize
from rendering.tools import require_tool


class LayerAlpha(unittest.TestCase):
    def _overlay(self, d, tags):
        ff = require_tool("ffmpeg")
        src = d / "ov.mov"   # transparent 64x64 with an opaque red 16x16 centre
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red@0.0:s=64x64:r=25:d=1,format=rgba",
                        "-f", "lavfi", "-i", "color=red:s=16x16:r=25:d=1,format=rgba", "-filter_complex",
                        "[0][1]overlay=24:24:format=auto,format=yuva444p10le,setparams=color_primaries=smpte170m:color_trc=smpte170m:colorspace=smpte170m", "-c:v", "prores_ks",
                        "-profile:v", "4444", "-movflags", "+write_colr", *tags, str(src)], check=True)
        return src

    def _render(self, src):
        ff = require_tool("ffmpeg")
        info = summarize(ffprobe_json(src))
        policy = input_policy(info, "video")
        tl = {"fps": "25", "canvas": {"width": 128, "height": 72}, "editor_layers": [
            {"id": "l", "type": "video", "in": 0, "loop": False, "duration": 5, "start": 0,
             "transform": {"width": 64, "height": 64, "x": 64, "y": 36, "rotation": 0},
             "source": {"path": str(src), "color_policy": policy}}]}
        args, graph = [], ["color=white:s=128x72:r=25:d=1[base]"]
        out, _ = append_graph(tl, args, graph, "[base]", 0, text_files={})
        png = src.with_suffix(".png")
        subprocess.run([ff, "-v", "error", "-y", *args, "-filter_complex", ";".join(graph), "-map", out,
                        "-frames:v", "1", str(png)], check=True)
        return np.asarray(Image.open(png).convert("RGB")).astype(int), policy

    def test_converted_transparent_overlay_keeps_alpha(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        d = Path(work.name)
        tags = ["-color_primaries", "smpte170m", "-color_trc", "smpte170m", "-colorspace", "smpte170m"]
        px, policy = self._render(self._overlay(d, tags))
        self.assertTrue(policy["conversion"])                        # the conversion path is exercised
        self.assertGreater(px[10, 40].min(), 230)                    # transparent overlay corner: still white
        self.assertGreater(px[36, 64, 0], 150)                       # opaque centre: red
        self.assertLess(px[36, 64, 2], 100)
