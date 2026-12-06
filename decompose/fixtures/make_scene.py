"""Encoded test scene with ground truth (NOT AI-generated video; see README for the real-video blocker).

Textured background (multi-scale noise + shapes) larger than the frame, slow camera pan; a shaded
"bottle" product moving across; a second round object on another path; a 440/660 Hz audio tone.
Writes scene.mp4 (H.264 + AAC) and truth.npz (per-frame background without objects + object masks).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from rendering.tools import media_arg, require_tool


def _texture(h, w, rng):
    base = np.zeros((h, w, 3), np.float32)
    for scale, amp in ((8, 60), (32, 40), (128, 25)):
        n = rng.random((h // scale + 2, w // scale + 2, 3)).astype(np.float32)
        base += cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC) * amp
    base += np.array([60, 80, 95], np.float32)
    img = base.clip(0, 255).astype(np.uint8)
    for _ in range(40):
        c = tuple(int(x) for x in rng.integers(30, 220, 3))
        p = (int(rng.integers(0, w)), int(rng.integers(0, h)))
        if rng.random() < 0.5:
            cv2.circle(img, p, int(rng.integers(8, 40)), c, -1, cv2.LINE_AA)
        else:
            cv2.rectangle(img, p, (p[0] + int(rng.integers(20, 90)), p[1] + int(rng.integers(10, 60))), c, -1)
    return cv2.GaussianBlur(img, (3, 3), 0)


def _bottle(h, w):
    img = np.zeros((h, w, 3), np.uint8)
    m = np.zeros((h, w), np.uint8)
    cv2.rectangle(m, (w // 2 - w // 8, 0), (w // 2 + w // 8, h // 5), 255, -1)
    cv2.ellipse(m, (w // 2, h // 5 + w // 4), (w // 2 - 2, w // 4), 0, 180, 360, 255, -1)
    cv2.rectangle(m, (2, h // 5 + w // 4), (w - 3, h - 3), 255, -1)
    xs = np.linspace(-1, 1, w)[None, :, None]
    shade = (1 - 0.55 * xs ** 2)
    img[:] = (np.array([200, 40, 50])[None, None] * shade).clip(0, 255).astype(np.uint8)
    cv2.rectangle(img, (4, h // 2), (w - 5, h // 2 + h // 5), (245, 240, 230), -1)
    cv2.putText(img, "UNF", (w // 6, h // 2 + h // 7), cv2.FONT_HERSHEY_SIMPLEX, w / 90, (30, 30, 30), 2, cv2.LINE_AA)
    return img, m.astype(bool)


def make_scene(out_dir: Path, *, width=640, height=360, fps=30, seconds=4.0, seed=7) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    n = int(round(seconds * fps))
    world = _texture(height + 40, width + 160, rng)
    bottle, bmask = _bottle(int(height * 0.55), int(width * 0.14))
    bh, bw = bmask.shape
    r = int(height * 0.09)
    frames = np.zeros((n, height, width, 3), np.uint8)
    bg_truth = np.zeros_like(frames)
    masks = np.zeros((2, n, height, width), bool)
    for t in range(n):
        cam_x = int(round(20 + 100 * t / max(1, n - 1)))      # camera pans right by 100 px
        bg = world[20:20 + height, cam_x:cam_x + width].copy()
        bg_truth[t] = bg
        f = bg.copy()
        # product: moves left->right in screen space, slight bob
        px = int(width * 0.18 + width * 0.45 * t / max(1, n - 1))
        py = int(height * 0.30 + 6 * np.sin(t / 6))
        region = f[py:py + bh, px:px + bw]
        region[bmask] = bottle[bmask]
        masks[0, t, py:py + bh, px:px + bw] = bmask
        # second object: ball moving right->left near the bottom
        cx = int(width * 0.85 - width * 0.6 * t / max(1, n - 1))
        cy = int(height * 0.78)
        ball = np.zeros((height, width), np.uint8)
        cv2.circle(ball, (cx, cy), r, 255, -1, cv2.LINE_AA)
        bm = ball > 127
        yy, xx = np.mgrid[0:height, 0:width]
        light = (1.15 - ((xx - cx + r / 3) ** 2 + (yy - cy + r / 3) ** 2) ** 0.5 / (2 * r)).clip(0.3, 1.2)
        ballc = (np.array([40, 150, 220])[None, None] * light[..., None]).clip(0, 255).astype(np.uint8)
        f[bm] = ballc[bm]
        masks[1, t] = bm & ~masks[0, t]
        frames[t] = f
    video = out_dir / "scene.mp4"
    tone = out_dir / "tone.wav"
    sr = 48000
    tt = np.arange(int(sr * seconds)) / sr
    pcm = (0.2 * np.sin(2 * np.pi * 440 * tt) + 0.1 * np.sin(2 * np.pi * 660 * tt))
    pcm16 = (np.stack([pcm, pcm], 1) * 32767).astype("<i2").tobytes()
    import wave
    with wave.open(str(tone), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16)
    args = [require_tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-video_size", f"{width}x{height}", "-framerate", str(fps), "-i", "-", "-i", media_arg(tone),
            "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest",
            "-frames:v", str(n), media_arg(video)]
    subprocess.run(args, input=frames.tobytes(), check=True, capture_output=True)
    tone.unlink()
    np.savez_compressed(out_dir / "truth.npz", background=bg_truth, masks=masks)
    return {"video": video, "truth": out_dir / "truth.npz", "frames": n}


if __name__ == "__main__":
    print(make_scene(Path(sys.argv[1] if len(sys.argv) > 1 else "decompose/.work/scene")))
