"""Generate a local fixture (no network, no paid APIs) with FFmpeg's lavfi sources.

    python -m rendering.fixtures.make_fixtures "<out dir>" [--no-audio]

Writes images, a video, music and a voiceover plus assets.json and storyboard.json.
Asset sizes/fps differ from the output canvas on purpose (normalisation test), the
video is shorter than its shot (freeze test), and the directory name contains spaces,
'&' and '%' (Windows path + image2 pattern tests).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rendering.assets import sha256_file
from rendering.tools import media_arg, require_tool, run

DEFAULT_DIR_NAME = "fixture assets with spaces & 100%"


def _ff(args: list[str]) -> None:
    exe = require_tool("ffmpeg")
    res = run([exe, "-nostdin", "-hide_banner", "-y", "-v", "error", *args], timeout=120)
    if res.returncode != 0:
        raise RuntimeError(f"fixture generation failed: {res.stderr.strip()}")


def make_fixture(out_dir: Path, *, audio: bool = True, music_loop: bool = False) -> dict:
    out_dir = Path(out_dir)
    media = out_dir / "media files"
    media.mkdir(parents=True, exist_ok=True)
    files = {
        "img_wide": media / "wide still 01.png",
        "img_square": media / "square still %d.jpg",
        "clip": media / "motion clip.mp4",
        "music": media / "music bed.wav",
        "vo": media / "voice over.wav",
    }
    _ff(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=1", "-frames:v", "1", media_arg(files["img_wide"])])
    _ff(["-f", "lavfi", "-i", "mandelbrot=size=800x800:rate=1", "-frames:v", "1", "-q:v", "3",
         "-update", "1", media_arg(files["img_square"])])
    _ff(["-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", media_arg(files["clip"])])
    if audio:
        _ff(["-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=8",
             "-af", "volume=0.5", media_arg(files["music"])])
        _ff(["-f", "lavfi", "-i", "sine=frequency=880:sample_rate=24000:duration=1.5",
             "-af", "volume=0.5", "-ac", "1", media_arg(files["vo"])])

    def entry(asset_id, kind, key, shot_id=None):
        return {
            "asset_id": asset_id, "shot_id": shot_id, "kind": kind,
            "uri": files[key].relative_to(out_dir).as_posix(),
            "sha256": sha256_file(files[key]),
            "width": None, "height": None, "fps": None, "duration_s": None,
            "model": None, "seed": None, "fal_request_id": None,
        }

    assets = {
        "schema_version": "0.1",
        "brief_id": "fixture-brief",
        "assets": [
            entry("a_wide", "image", "img_wide", "s1"),
            entry("a_clip", "video", "clip", "s2; echo injected && del *"),
            entry("a_square", "image", "img_square", "s3 \"quoted\" $(whoami)"),
        ],
    }
    storyboard = {
        "schema_version": "0.1",
        "brief_id": "fixture-brief",
        "storyboard_id": "sb-fixture",
        "output": {"width": 1080, "height": 1920, "fps": "30000/1001", "fit": "cover"},
        "shots": [
            {"shot_id": "s1", "duration_s": 1.5},
            {"shot_id": "s2; echo injected && del *", "duration_s": 2.4, "source_in_s": 0.2},
            {"shot_id": "s3 \"quoted\" $(whoami)", "duration_s": 1.2, "fit": "contain"},
        ],
    }
    if audio:
        assets["assets"] += [entry("a_music", "audio", "music"), entry("a_vo", "audio", "vo")]
        storyboard["audio"] = {
            "music": {"asset_id": "a_music", "gain_db": -10, "fade_in_s": 0.3, "fade_out_s": 0.8,
                      "loop": music_loop},
            "voiceover": [{"asset_id": "a_vo", "start_s": 1.0, "gain_db": -3}],
            "ducking": {"enabled": True, "duck_db": -12, "ramp_s": 0.2},
        }
    (out_dir / "assets.json").write_text(json.dumps(assets, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "storyboard.json").write_text(json.dumps(storyboard, indent=2, ensure_ascii=False),
                                             encoding="utf-8")
    return {"dir": out_dir, "assets": out_dir / "assets.json", "storyboard": out_dir / "storyboard.json"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("out_dir", nargs="?", default=str(Path("rendering") / ".work" / DEFAULT_DIR_NAME))
    p.add_argument("--no-audio", action="store_true")
    a = p.parse_args(argv)
    res = make_fixture(Path(a.out_dir), audio=not a.no_audio)
    print(json.dumps({k: str(v) for k, v in res.items()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
