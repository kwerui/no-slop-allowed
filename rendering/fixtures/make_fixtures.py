"""Shared offline fixture (no network, no paid APIs), generated with FFmpeg lavfi sources.

    python -m rendering.fixtures.make_fixtures ["<out dir>"] [--no-audio] [--end-card FONT]

Produces media + assets.json + storyboard.json in the same shape as creative/'s handoff
(aspect, output, shots with prompt/audio_cue/protect_hints) plus an explicit storyboard.audio.

Audio is real, non-silent signal with separable spectra so tests can measure each track in the
final mix:
  music  — 8 s chord (110/165/220 Hz) pulsing at 120 BPM, energy only below ~300 Hz
  vo_a   — 1.6 s "speech-like" phrase: band-limited noise 1.5–3.8 kHz, 4 Hz syllable envelope
  vo_b   — 1.2 s second phrase, same band
Visuals differ from the canvas on purpose (normalisation), the video is shorter than its shot
(freeze test) and the folder name has spaces, '&' and '%' (Windows path / image2 pattern tests).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rendering.assets import sha256_file
from rendering.tools import media_arg, require_tool, run

DEFAULT_DIR_NAME = "fixture assets with spaces & 100%"
MUSIC_EXPR = ("0.22*(sin(2*PI*110*t)+0.7*sin(2*PI*164.81*t)+0.5*sin(2*PI*220*t))"
              "*(0.55+0.45*lt(mod(t,0.5),0.15))")
VO_FILTER = "highpass=f=1500,highpass=f=1500,lowpass=f=3800,lowpass=f=3800,volume='0.35+0.65*abs(sin(2*PI*2*t))':eval=frame"

# timing used by the tests (seconds)
SHOTS = [("s1", 1.5), ("s2; echo injected && del *", 2.4), ("s3 \"quoted\" $(whoami)", 1.2)]
VO_A = {"start_s": 1.0, "length_s": 1.6}
VO_B = {"start_s": 3.6, "length_s": 1.2}


def _ff(args: list[str]) -> None:
    exe = require_tool("ffmpeg")
    res = run([exe, "-nostdin", "-hide_banner", "-y", "-v", "error", *args], timeout=120, record=False)
    if res.returncode != 0:
        raise RuntimeError(f"fixture generation failed: {res.stderr.strip()}")


def _vo(path: Path, seconds: float, seed: int) -> None:
    _ff(["-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=white:r=24000:a=0.6:s={seed}",
         "-af", VO_FILTER, "-ac", "1", media_arg(path)])


def make_fixture(out_dir: Path, *, audio: bool = True, music_loop: bool = False,
                 end_card_text: str | None = None) -> dict:
    out_dir = Path(out_dir)
    media = out_dir / "media files"
    media.mkdir(parents=True, exist_ok=True)
    files = {
        "img_wide": media / "wide still 01.png",
        "img_square": media / "square still %d.jpg",
        "clip": media / "motion clip.mp4",
        "music": media / "music bed.wav",
        "vo_a": media / "voice over a.wav",
        "vo_b": media / "voice over b.wav",
    }
    _ff(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=1", "-frames:v", "1", media_arg(files["img_wide"])])
    _ff(["-f", "lavfi", "-i", "mandelbrot=size=800x800:rate=1", "-frames:v", "1", "-q:v", "3",
         "-update", "1", media_arg(files["img_square"])])
    _ff(["-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", media_arg(files["clip"])])
    if audio:
        _ff(["-f", "lavfi", "-i", f"aevalsrc=exprs='{MUSIC_EXPR}':s=44100:d=8", "-ac", "2",
             media_arg(files["music"])])
        _vo(files["vo_a"], VO_A["length_s"], 11)
        _vo(files["vo_b"], VO_B["length_s"], 23)

    def entry(asset_id, kind, key, shot_id=None):
        return {
            "asset_id": asset_id, "shot_id": shot_id, "kind": kind,
            "uri": files[key].relative_to(out_dir).as_posix(),
            "sha256": sha256_file(files[key]),
            "width": None, "height": None, "fps": None, "duration_s": None,
            "model": "fixture/lavfi", "seed": 0, "fal_request_id": None,
        }

    assets = {
        "schema_version": "0.1",
        "brief_id": "fixture-brief",
        "assets": [
            entry("a_wide", "image", "img_wide", SHOTS[0][0]),
            entry("a_clip", "video", "clip", SHOTS[1][0]),
            entry("a_square", "image", "img_square", SHOTS[2][0]),
        ],
    }
    shots = [{"shot_id": sid, "duration_s": d, "description": "fixture shot", "prompt": "fixture",
              "camera": "static", "audio_cue": "none", "protect_hints": []} for sid, d in SHOTS]
    shots[1]["source_in_s"] = 0.2
    shots[2]["fit"] = "contain"
    storyboard = {
        "schema_version": "0.1",
        "brief_id": "fixture-brief",
        "storyboard_id": "sb-fixture",
        "aspect": "9:16",
        "planner": "fixture",
        "duration_s": sum(d for _, d in SHOTS),
        "output": {"width": 1080, "height": 1920, "fps": "30000/1001", "fit": "cover", "background": "black"},
        "shots": shots,
    }
    if audio:
        assets["assets"] += [entry("a_music", "audio", "music"), entry("a_vo_a", "audio", "vo_a"),
                             entry("a_vo_b", "audio", "vo_b")]
        storyboard["audio"] = {
            "music": {"asset_id": "a_music", "gain_db": -6, "fade_in_s": 0.3, "fade_out_s": 0.5,
                      "loop": music_loop, "source_in_s": 0},
            "voiceover": [{"asset_id": "a_vo_a", "start_s": VO_A["start_s"], "gain_db": 0},
                          {"asset_id": "a_vo_b", "start_s": VO_B["start_s"], "gain_db": 0}],
            "ducking": {"enabled": True, "duck_db": -12, "ramp_s": 0.2},
            "on_missing": "none",
        }
    if end_card_text:
        storyboard["shots"][0]["on_screen_text"] = "Made for makers"
        storyboard["shots"].append({"shot_id": "end", "duration_s": 1.0, "end_card": True,
                                    "background": "#101820", "on_screen_text": end_card_text})
        storyboard["duration_s"] += 1.0
    (out_dir / "assets.json").write_text(json.dumps(assets, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "storyboard.json").write_text(json.dumps(storyboard, indent=2, ensure_ascii=False),
                                             encoding="utf-8")
    return {"dir": out_dir, "assets": out_dir / "assets.json", "storyboard": out_dir / "storyboard.json"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("out_dir", nargs="?", default=str(Path("rendering") / ".work" / DEFAULT_DIR_NAME))
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--end-card", metavar="TEXT", help="append an end card shot with this text")
    a = p.parse_args(argv)
    res = make_fixture(Path(a.out_dir), audio=not a.no_audio, end_card_text=a.end_card)
    print(json.dumps({k: str(v) for k, v in res.items()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
