"""BUG-30: source-in is measured from the source's first sample, not from its container timestamps, for video and
audio alike, so a file whose streams start at a non-zero time stays in sync with the timeline."""
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from rendering import render
from rendering.tools import require_tool


class SourceTiming(unittest.TestCase):
    def test_video_source_in_ignores_container_start_offset(self):
        ff = require_tool("ffmpeg")
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        d = Path(work.name)
        src = d / "offset.mp4"   # 1 s red then 1 s blue, stored with timestamps starting at 1.0 s
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=64x64:r=25:d=1",
                        "-f", "lavfi", "-i", "color=blue:s=64x64:r=25:d=1", "-filter_complex",
                        "[0][1]concat=n=2:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p",
                        "-output_ts_offset", "1", str(src)], check=True)
        fps = Fraction(25)
        chain = ",".join(render.video_source_filters(30, fps))      # source_in = 1.2 s => blue
        png = d / "f.png"
        subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-vf", chain, "-frames:v", "1", str(png)],
                       check=True)
        r, g, b = np.asarray(Image.open(png).convert("RGB")).reshape(-1, 3).mean(0)
        self.assertGreater(b, r)
