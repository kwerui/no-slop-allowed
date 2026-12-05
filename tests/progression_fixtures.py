"""Deterministic synthetic footage for the progression scenarios: real encoded H.264 files, decoded by the same
proxy path the evaluator uses. No model, no network."""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

W, H, FPS = 320, 180, 24


def texture(seed: int, w: int = 2 * W, h: int = 2 * H) -> np.ndarray:
    import cv2
    rng = np.random.default_rng(seed)
    base = cv2.GaussianBlur(rng.integers(0, 255, (h, w), dtype=np.uint8).astype(np.float32), (0, 0), 3)
    base = (base - base.min()) / (np.ptp(base) + 1e-6) * 180 + 40
    return base.astype(np.uint8)


BG = None


def background() -> np.ndarray:
    global BG
    if BG is None:
        BG = texture(7)
    return BG


def view(scale: float = 1.0, dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
    """A camera view of the large background: scale > 1 = pushed in; dx, dy in output pixels."""
    import cv2
    bg = background()
    cx, cy = bg.shape[1] / 2 + dx, bg.shape[0] / 2 + dy
    M = np.array([[scale, 0, W / 2 - scale * cx], [0, scale, H / 2 - scale * cy]], np.float32)
    return cv2.warpAffine(bg, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def disc(frame: np.ndarray, x: float, y: float, r: float, value: int = 250) -> np.ndarray:
    import cv2
    out = frame.copy()
    cv2.circle(out, (int(round(x)), int(round(y))), int(round(r)), int(value), -1, lineType=cv2.LINE_AA)
    cv2.circle(out, (int(round(x)), int(round(y))), max(2, int(r / 3)), 30, -1, lineType=cv2.LINE_AA)
    return out


def write(path: Path, frames, *, audio: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = list(frames)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-"]
    if audio:   # music-like audio: changes constantly, must never count as visual progression
        dur = len(frames) / FPS
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=220:beep_factor=4:duration={dur}", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, input=b"".join(np.ascontiguousarray(f, np.uint8).tobytes() for f in frames), check=True)
    return path


def seconds(n_s: float) -> range:
    return range(int(round(n_s * FPS)))


# ── scenarios ─────────────────────────────────────────────────────────────────────────────────────────
def static_scene(path, dur=4.0, audio=True):
    f = disc(view(), W * .5, H * .5, 22)
    return write(path, (f for _ in seconds(dur)), audio=audio)


def subject_action(path, dur=4.0, scene_seed=None):
    """Static camera; a disc travels steadily across the frame (continuous meaningful action, no cut).
    scene_seed: a different scene (another location), so that a cut to another shot is a real scene change."""
    base = view() if scene_seed is None else (255 - texture(scene_seed)[:H, :W])
    return write(path, (disc(base, 40 + (W - 80) * i / (dur * FPS), H * .55, 18) for i in seconds(dur)))


def three_stages(path):
    """0-1.5 s camera approaches the closed object; 1.5-3 s the 'clasp' opens (a bar rotates);
    3-4.5 s the interior is revealed (an inner disc grows)."""
    import cv2
    frames = []
    for i in seconds(4.5):
        t = i / FPS
        scale = 1.0 + 0.25 * min(t, 1.5) / 1.5
        f = disc(view(scale), W / 2, H / 2, 30 * scale, 200)
        ang = 0.0 if t < 1.5 else min(1.0, (t - 1.5) / 1.5) * math.pi / 2
        c, s = math.cos(ang), math.sin(ang)
        L = 34 * scale
        cv2.line(f, (int(W / 2 - L * c), int(H / 2 - L * s)), (int(W / 2 + L * c), int(H / 2 + L * s)), 20, 5)
        if t >= 3.0:
            cv2.circle(f, (W // 2, H // 2), int(4 + 20 * (t - 3.0) / 1.5), 255, -1)
        frames.append(f)
    return write(path, frames)


def missing_intermediate(path):
    """Approach, then nothing happens for 2 s (the opening stage never occurs), then the reveal."""
    import cv2
    frames = []
    for i in seconds(5.0):
        t = i / FPS
        scale = 1.0 + 0.25 * min(t, 1.0)
        f = disc(view(scale), W / 2, H / 2, 30 * scale, 200)
        if t >= 3.5:
            cv2.circle(f, (W // 2, H // 2), int(4 + 20 * (t - 3.5) / 1.5), 255, -1)
        frames.append(f)
    return write(path, frames)


def zoom_and_flicker(path, dur=4.0):
    """Static content; the camera zooms in and out every second and the exposure flickers every other frame."""
    frames = []
    for i in seconds(dur):
        t = i / FPS
        f = disc(view(1.0 + 0.06 * (0.5 - 0.5 * math.cos(2 * math.pi * t))), W / 2, H / 2, 22).astype(np.int16)
        f += 18 if i % 2 else -18
        frames.append(np.clip(f, 0, 255).astype(np.uint8))
    return write(path, frames)


def hold_then_action(path, hold=2.0, action=2.0):
    base = disc(view(), W * .2, H * .5, 18)
    frames = [base for _ in seconds(hold)]
    frames += [disc(view(), W * .2 + (W * .6) * i / (action * FPS), H * .5, 18) for i in seconds(action)]
    return write(path, frames)
