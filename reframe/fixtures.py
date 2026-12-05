"""Offline fixture: synthetic handheld clip with KNOWN wide-field ground truth (NOT AI-generated video).

A textured world larger than the frame, an intended camera move (pan + slight push-free drift) plus
handheld shake (4-9 Hz translation, roll jitter), a moving protected "product" layer, and a stereo tone.
``render_canvas(canvas, n)`` renders the same camera with a larger field of view: this is what a perfect
outpainting would contain, so FixtureProvider can stand in for fal offline and metrics have a truth.
"""

from __future__ import annotations

import math
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from decompose.fixtures.make_scene import _bottle, _texture
from rendering.tools import media_arg, require_tool

from .geometry import Canvas


@dataclass
class Scene:
    width: int
    height: int
    fps: int
    frames: int
    world: np.ndarray
    cam: np.ndarray          # (T, 4): world x, y of frame centre, roll (rad), intended-only flag columns unused
    intended: np.ndarray     # (T, 2): intended centre path (no shake)
    obj_pos: np.ndarray      # (T, 2): product top-left in world px
    bottle: np.ndarray
    bmask: np.ndarray

    def frame_to_world(self, t: int) -> np.ndarray:
        cx, cy, roll = self.cam[t, 0], self.cam[t, 1], self.cam[t, 2]
        c, s = math.cos(roll), math.sin(roll)
        w2, h2 = self.width / 2, self.height / 2
        return np.array([[c, -s, cx - (c * w2 - s * h2)], [s, c, cy - (s * w2 + c * h2)], [0, 0, 1]], float)

    def _world_t(self, t: int) -> tuple[np.ndarray, np.ndarray]:
        img = self.world.copy()
        m = np.zeros(self.world.shape[:2], np.uint8)
        x, y = (int(round(v)) for v in self.obj_pos[t])
        bh, bw = self.bmask.shape
        region = img[y:y + bh, x:x + bw]
        region[self.bmask] = self.bottle[self.bmask]
        m[y:y + bh, x:x + bw][self.bmask] = 255
        return img, m

    def render_canvas(self, canvas: Canvas, n: int | None = None, *, with_mask: bool = False):
        n = self.frames if n is None else n
        out = np.empty((n, canvas.height, canvas.width, 3), np.uint8)
        masks = np.empty((n, canvas.height, canvas.width), bool)
        shift = np.array([[1, 0, -canvas.src_x], [0, 1, -canvas.src_y], [0, 0, 1]], float)
        for t in range(n):
            tt = min(t, self.frames - 1)
            world_t, m = self._world_t(tt)
            a = (self.frame_to_world(tt) @ shift)[:2]          # canvas px -> world px
            out[t] = cv2.warpAffine(world_t, a, (canvas.width, canvas.height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                    borderMode=cv2.BORDER_CONSTANT)
            if with_mask:
                masks[t] = cv2.warpAffine(m, a, (canvas.width, canvas.height), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 127
        return (out, masks) if with_mask else out


def make_scene(*, width: int = 640, height: int = 360, fps: int = 30, seconds: float = 4.0, shake_px: float = 7.0,
               roll_deg: float = 0.5, pan_px: float = 140.0, seed: int = 11) -> Scene:
    rng = np.random.default_rng(seed)
    n = int(round(seconds * fps))
    world = _texture(height * 3, width * 3, rng)
    t = np.arange(n) / fps
    base = np.array([world.shape[1] / 2 - pan_px / 2, world.shape[0] / 2])
    intended = np.stack([base[0] + pan_px * (0.5 - 0.5 * np.cos(np.pi * t / seconds)), base[1] + 10 * np.sin(t / seconds * np.pi)], 1)
    shake = np.zeros((n, 3))
    for f_hz in (4.3, 6.1, 8.7):
        ph = rng.random(3) * 2 * np.pi
        shake[:, 0] += np.sin(2 * np.pi * f_hz * t + ph[0])
        shake[:, 1] += np.sin(2 * np.pi * f_hz * 1.07 * t + ph[1])
        shake[:, 2] += np.sin(2 * np.pi * f_hz * 0.93 * t + ph[2])
    shake /= np.abs(shake).max(axis=0)
    cam = np.zeros((n, 4))
    cam[:, :2] = intended + shake[:, :2] * shake_px
    cam[:, 2] = np.radians(roll_deg) * shake[:, 2]
    bottle, bmask = _bottle(int(height * 0.5), int(width * 0.13))
    obj = np.stack([base[0] - width * 0.12 + width * 0.25 * t / seconds, base[1] - height * 0.2 + 4 * np.sin(t * 3)], 1)
    return Scene(width, height, fps, n, world, cam, intended, obj, bottle, bmask)


def write_scene(scene: Scene, out_dir: Path) -> dict:
    """Encode the source clip (H.264 + AAC tone) and the protected product layer masks."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src_canvas = Canvas(scene.width, scene.height, 0, 0, scene.width, scene.height)
    frames, masks = scene.render_canvas(src_canvas, with_mask=True)
    tone = out_dir / "tone.wav"
    sr = 48000
    tt = np.arange(int(sr * scene.frames / scene.fps)) / sr
    pcm = 0.2 * np.sin(2 * np.pi * 440 * tt) + 0.1 * np.sin(2 * np.pi * 660 * tt)
    with wave.open(str(tone), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.stack([pcm, pcm], 1) * 32767).astype("<i2").tobytes())
    video = out_dir / "shaky_source.mp4"
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-video_size", f"{scene.width}x{scene.height}", "-framerate", str(scene.fps), "-i", "-", "-i", media_arg(tone),
            "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-frames:v", str(scene.frames), media_arg(video)]
    subprocess.run(args, input=frames.tobytes(), check=True, capture_output=True)
    tone.unlink()
    return {"video": video, "frames": frames, "product_mask": masks}
