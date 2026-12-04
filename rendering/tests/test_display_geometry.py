"""BUG-32: non-square-pixel sources keep their display aspect through the real renderer filter chain."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from rendering import render
from rendering.tests import test_command as _tc
from rendering.tools import require_tool


class DisplayGeometry(unittest.TestCase):
    def test_sar_2_source_is_not_squeezed(self):
        ff = require_tool("ffmpeg")
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        d = Path(work.name)
        src = d / "sar2.mp4"     # 320x240 stored, SAR 2:1 => 640x240 displayed (8:3)
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "color=white:s=320x240:r=25:d=3",
                        "-vf", "setsar=2", "-pix_fmt", "yuv420p", str(src)], check=True)
        t = _tc.CommandTests.timeline(_tc.CommandTests())
        clip = next(c for c in t["video_track"] if c["kind"] == "video")
        clip["asset"]["noncanonical_display_geometry"] = True
        clip["fit"] = "contain"
        t["canvas"]["background"] = "black"
        args = render.build_command(t, Path(d / "x.mp4"))
        graph = args[args.index("-filter_complex") + 1]
        chain = re.search(r"\[\d+:v:0\]([^\[]*)\[v%d\]" % clip["index"], graph).group(1)
        png = d / "f.png"
        subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-filter_complex", f"[0:v:0]{chain}[o]",
                        "-map", "[o]", "-frames:v", "1", str(png)], check=True)
        from PIL import Image
        import numpy as np
        a = np.asarray(Image.open(png).convert("L")) > 128
        rows, cols = np.where(a.any(1))[0], np.where(a.any(0))[0]
        aspect = (cols[-1] - cols[0] + 1) / (rows[-1] - rows[0] + 1)
        self.assertAlmostEqual(aspect, 8 / 3, delta=0.05)
