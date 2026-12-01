"""Offline regression reproductions for docs/recovery/critical/04_POSTPRODUCTION.md.

Real rendering engine (rendering/), real FFmpeg, tiny synthetic fixtures generated at test time
(320x180 / 2-6 s, lavfi). No network, no fal, no production-code changes, nothing large written to the repo.

Each defect has:
  * test_REN_xxx_characterise - PASSES today: proves the defect exists at the baseline SHA.
  * test_REN_xxx_acceptance   - the behaviour the fix must deliver. xfail(strict=True, raises=AssertionError):
                                fails today; XPASS after the fix turns into a failure so the marker gets removed.

Run from the repository root (needs ffmpeg/ffprobe with drawtext on PATH; ~1-2 min):
    python -m pytest -p no:cacheprovider -q -rxX docs/recovery/critical/04_postproduction_evidence
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import types
import urllib.request
from pathlib import Path

import pytest

os.environ.pop("FAL_KEY", None)
REPO = Path(__file__).resolve().parents[4]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
pytestmark = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not on PATH")

from rendering import render_storyboard                       # noqa: E402
from rendering.assets import validate_assets                   # noqa: E402
from rendering.timeline import compile_timeline                 # noqa: E402

W, H, FPS = 320, 180, 30
STRICT = dict(strict=True, raises=AssertionError)


def test_imports_come_from_this_checkout():
    import rendering
    assert Path(rendering.__file__).resolve().is_relative_to(REPO), rendering.__file__


# ── fixtures ────────────────────────────────────────────────────────────────────────────────────────
def ff(*args, timeout=60):
    subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-v", "error", "-y", *args], check=True, timeout=timeout)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("ren_media")
    for name, color in (("dark", "0x282828"), ("bright", "0xC8C8C8"), ("black", "black")):
        ff("-f", "lavfi", "-i", f"color=c={color}:s=640x360:d=1", "-vf", "noise=alls=12:allf=t", "-frames:v", "1",
           str(d / f"{name}.png"))
    # textured still (a frozen keyframe stand-in) and a 6 s moving clip (an i2v stand-in)
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:d=1", "-frames:v", "1", str(d / "still.png"))
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=6", "-pix_fmt", "yuv420p", "-c:v", "libx264",
       "-preset", "ultrafast", str(d / "clip6s.mp4"))
    # 120 BPM click bed (beat every 0.5 s) and a peaky bed that forces loudnorm out of linear mode
    ff("-f", "lavfi", "-i", "aevalsrc='0.05*sin(2*PI*110*t)+0.6*sin(2*PI*880*t)*lt(mod(t\\,0.5)\\,0.03)':s=48000:d=16",
       "-ac", "2", str(d / "music120.wav"))
    ff("-f", "lavfi", "-i", "aevalsrc='0.03*sin(2*PI*220*t)+0.9*sin(2*PI*1000*t)*lt(mod(t\\,2)\\,0.02)':s=44100:d=16",
       "-ac", "2", str(d / "peaky.wav"))
    ff("-f", "lavfi", "-i", "anoisesrc=d=0.4:c=pink:a=0.5", "-ac", "2", str(d / "whoosh.wav"))
    return d


def manifest(media: Path, ids: dict[str, tuple[str, str | None, str]]) -> dict:
    """ids: asset_id -> (file, shot_id, kind)"""
    return {"schema": "0.1", "assets": [{"asset_id": a, "shot_id": s, "kind": k, "uri": str(media / f),
                                         "sha256": sha(media / f)} for a, (f, s, k) in ids.items()]}


def render(tmp_path, media, assets: dict, sb: dict, **kw) -> dict:
    sb = {"brief_id": "ren", "storyboard_id": "ren", "output": {"width": W, "height": H, "fps": f"{FPS}/1"}, **sb}
    art = render_storyboard(storyboard=sb, assets=assets, assets_base_dir=str(media), out_dir=str(tmp_path / "r"),
                            timeout_s=120, **kw)
    return art.to_dict()


def compile_only(media, assets: dict, sb: dict, typography=None) -> dict:
    sb = {"brief_id": "ren", "storyboard_id": "ren", "output": {"width": W, "height": H, "fps": f"{FPS}/1"}, **sb}
    rep = validate_assets(assets, media, decode=False)
    return compile_timeline(sb, rep, typography=typography)


def frozen_fraction(video: str) -> float:
    res = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-nostats", "-i", video, "-vf",
                          "freezedetect=n=0.003:d=0.3", "-an", "-f", "null", "-"], capture_output=True, text=True,
                         timeout=60)
    dur = float(subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                               capture_output=True, text=True, timeout=30).stdout)
    s = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", res.stderr)]
    e = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", res.stderr)]
    e += [dur] * (len(s) - len(e))
    return sum(b - a for a, b in zip(s, e)) / dur


def shot_luma(video: str, ranges: list[tuple[float, float]]) -> list[float]:
    res = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-nostats", "-i", video, "-vf",
                          "signalstats,metadata=mode=print:key=lavfi.signalstats.YAVG", "-an", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=60)
    pts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", res.stderr)]
    ys = [float(x) for x in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", res.stderr)]
    return [sum(y for t, y in zip(pts, ys) if a <= t < b) / max(1, sum(1 for t in pts if a <= t < b))
            for a, b in ranges]


# ── REN-001: stills are rendered as frozen frames (no procedural motion) ────────────────────────────
def _ren001(tmp_path, media, motion: dict | None):
    assets = manifest(media, {"s1-img": ("still.png", "s1", "image"), "s2-img": ("still.png", "s2", "image")})
    shots = [{"shot_id": "s1", "duration_s": 1.5}, {"shot_id": "s2", "duration_s": 1.5}]
    if motion:
        for s in shots:
            s["motion"] = motion
    a = render(tmp_path, media, assets, {"shots": shots, "audio": {"on_missing": "none"}})
    return frozen_fraction(a["video_path"]), a


def test_REN_001_characterise(tmp_path, media):
    frac, a = _ren001(tmp_path, media, None)
    assert frac > 0.9, frac                       # a 100 % motionless "video", like all 6 competition cuts
    assert a["qc"]["technical_pass"] is True      # ...and technical QC passes it


@pytest.mark.xfail(**STRICT, reason="REN-001: no procedural motion for still images")
def test_REN_001_acceptance(tmp_path, media):
    frac, _ = _ren001(tmp_path, media, {"type": "push_in", "scale_to": 1.08})
    assert frac < 0.2, frac


# ── REN-002: technical QC passes a black opening (and a frozen cut) ────────────────────────────────
def _ren002(tmp_path, media):
    assets = manifest(media, {"s1-img": ("black.png", "s1", "image"), "s2-img": ("still.png", "s2", "image")})
    a = render(tmp_path, media, assets, {"shots": [{"shot_id": "s1", "duration_s": 1.3},
                                                   {"shot_id": "s2", "duration_s": 2.0}],
                                         "audio": {"on_missing": "silence"}})
    return json.loads(Path(a["reports"]["qc"]).read_text(encoding="utf-8")), a


def test_REN_002_characterise(tmp_path, media):
    qc, a = _ren002(tmp_path, media)
    assert a["qc"]["technical_pass"] is True
    assert any("near-black" in w for w in qc["warnings"])        # measured, but only a warning


@pytest.mark.xfail(**STRICT, reason="REN-002: black hook / frozen cut not reported as a failed check")
def test_REN_002_acceptance(tmp_path, media):
    qc, _ = _ren002(tmp_path, media)
    names = {c["name"] for c in qc["checks"] if not c["passed"]}
    assert names & {"no_black_opening", "black_frames", "motion_present"}, names


# ── REN-003: loudnorm falls back to dynamic mode on peaky music and misses the target ──────────────
def _ren003(tmp_path, media):
    assets = manifest(media, {"s1-img": ("still.png", "s1", "image"), "music": ("peaky.wav", None, "audio")})
    sb = {"shots": [{"shot_id": "s1", "duration_s": 14.3}],
          "audio": {"music": {"asset_id": "music", "gain_db": -6, "fade_in_s": 0.3, "fade_out_s": 1.0, "loop": True}}}
    a = render(tmp_path, media, assets, sb, loudness={"target_lufs": -14, "true_peak_dbtp": -1.0})
    return a["qc"]


def test_REN_003_characterise(tmp_path, media):
    qc = _ren003(tmp_path, media)
    assert qc["loudness"]["normalization"]["normalization_type"] == "dynamic"
    assert "loudness_integrated" in qc["failed_checks"]           # measured -17.9 LUFS vs -14 target on this host


@pytest.mark.xfail(**STRICT, reason="REN-003: no true-peak limiting before linear loudnorm")
def test_REN_003_acceptance(tmp_path, media):
    qc = _ren003(tmp_path, media)
    assert qc["technical_pass"] and qc["loudness"]["normalization"]["normalization_type"] == "linear"


# ── REN-004: the creative adapter hands the renderer a slideshow storyboard ────────────────────────
class _FakeFal(types.ModuleType):
    def __init__(self):
        super().__init__("fal_client")

    async def subscribe_async(self, app, arguments=None, **kw):
        if "video" in app:
            raise RuntimeError("i2v unavailable")            # as in every measured competition run
        if "audio" in app:
            return {"audio_file": {"url": "http://fake/music.wav"}}
        return {"images": [{"url": "http://fake/key.png"}]}


def _ren004(tmp_path, media, monkeypatch):
    import creative
    from core.schemas import Brief, Plan, Shot
    monkeypatch.setitem(sys.modules, "fal_client", _FakeFal())

    def fake_get(url, dst):
        shutil.copyfile(media / ("music120.wav" if url.endswith(".wav") else "still.png"), dst)
        return dst, None
    monkeypatch.setattr(urllib.request, "urlretrieve", fake_get)
    seen = {}

    class Art:
        def to_dict(self):
            return {"video_path": "x.mp4", "duration_s": 6.0}

    def capture(**kw):
        seen["storyboard"] = json.loads(Path(kw["storyboard"]).read_text())
        seen["kw"] = kw
        return Art()
    monkeypatch.setitem(sys.modules, "rendering", types.SimpleNamespace(render_storyboard=capture))
    plan = Plan(brief_id="ren", concept="c", format="f", duration_s=6.0, style="s", seed=1, shots=[
        Shot(shot_id="s1", duration_s=1.3, description="hook", audio="glass clink"),
        Shot(shot_id="s2", duration_s=2.2, description="product", on_screen_text="MADE TO LAST", audio="whoosh"),
        Shot(shot_id="s3", duration_s=2.5, description="end", on_screen_text="BRAND.COM")])
    asyncio.run(creative._render(plan, Brief(brief_id="ren", path="x", title="t", text="t"), None, None, tmp_path))
    return seen["storyboard"]


def test_REN_004_characterise(tmp_path, media, monkeypatch):
    sb = _ren004(tmp_path, media, monkeypatch)
    keys = {k for s in sb["shots"] for k in s}
    assert keys <= {"shot_id", "duration_s", "fit", "on_screen_text", "text_position"}   # no motion/transition/trim
    assert {s.get("text_position") for s in sb["shots"] if s.get("on_screen_text")} == {"bottom"}
    assert set(sb["audio"]) == {"music", "on_missing"}           # plan's per-shot audio cues are dropped
    assert not any(s.get("end_card") for s in sb["shots"])       # brand/URL shot is a caption over a still


@pytest.mark.xfail(**STRICT, reason="REN-004: adapter emits no edit intent (motion, transitions, SFX, end card)")
def test_REN_004_acceptance(tmp_path, media, monkeypatch):
    sb = _ren004(tmp_path, media, monkeypatch)
    assert all("motion" in s for s in sb["shots"] if not s.get("end_card"))
    assert "sfx" in sb["audio"]


# ── REN-005: unsupported editorial shot fields are dropped silently ────────────────────────────────
def _ren005(media):
    assets = manifest(media, {"s1-img": ("still.png", "s1", "image"), "s2-img": ("still.png", "s2", "image")})
    tl = compile_only(media, assets, {"shots": [
        {"shot_id": "s1", "duration_s": 1.0, "motion": {"type": "push_in"}, "overlay": {"asset_id": "logo"}},
        {"shot_id": "s2", "duration_s": 1.0, "transition_in": {"type": "crossfade", "duration_s": 0.3}}],
        "audio": {"on_missing": "none"}})
    return tl


def test_REN_005_characterise(media):
    tl = _ren005(media)
    assert [c["transition_in"] for c in tl["video_track"]] == ["cut", "cut"]
    assert not any(re.search(r"motion|overlay|transition", w) for w in tl["warnings"]), tl["warnings"]


@pytest.mark.xfail(**STRICT, reason="REN-005: editorial intent silently ignored")
def test_REN_005_acceptance(media):
    tl = _ren005(media)
    assert tl["video_track"][1]["transition_in"] != "cut" or any("transition" in w for w in tl["warnings"])
    assert any("motion" in w for w in tl["warnings"]) or "motion" in tl["video_track"][0]


# ── REN-006: no SFX / ambience track ────────────────────────────────────────────────────────────────
def _ren006(media):
    assets = manifest(media, {"s1-img": ("still.png", "s1", "image"), "music": ("music120.wav", None, "audio"),
                              "sfx1": ("whoosh.wav", None, "audio")})
    return compile_only(media, assets, {"shots": [{"shot_id": "s1", "duration_s": 3.0}], "audio": {
        "music": {"asset_id": "music"}, "sfx": [{"asset_id": "sfx1", "start_s": 1.0, "gain_db": -6}]}})


def test_REN_006_characterise(media):
    tl = _ren006(media)
    assert [t["role"] for t in tl["audio"]["tracks"]] == ["music"]
    assert any("sfx" in w for w in tl["warnings"])


@pytest.mark.xfail(**STRICT, reason="REN-006: SFX track not supported")
def test_REN_006_acceptance(media):
    assert "sfx" in [t["role"] for t in _ren006(media)["audio"]["tracks"]]


# ── REN-007: cuts ignore the music's beat grid ──────────────────────────────────────────────────────
def _ren007(media, sync: bool):
    assets = manifest(media, {f"s{i}-img": ("still.png", f"s{i}", "image") for i in (1, 2, 3, 4)}
                      | {"music": ("music120.wav", None, "audio")})
    music = {"asset_id": "music", "loop": True}
    if sync:
        music["sync_cuts"] = "beats"
    tl = compile_only(media, assets, {"shots": [{"shot_id": f"s{i}", "duration_s": d}
                                                for i, d in zip((1, 2, 3, 4), (1.3, 2.1, 1.8, 2.3))],
                                      "audio": {"music": music}})
    cuts = [c["timeline_in"] / FPS for c in tl["video_track"][1:]]
    return max(min(abs(t - round(t / 0.5) * 0.5), 0.5) for t in cuts)   # worst distance to a 120 BPM beat


def test_REN_007_characterise(media):
    assert _ren007(media, sync=False) >= 0.1


@pytest.mark.xfail(**STRICT, reason="REN-007: no beat-synchronised cutting")
def test_REN_007_acceptance(media):
    assert _ren007(media, sync=True) <= 1 / FPS


# ── REN-008: no cross-shot colour treatment ─────────────────────────────────────────────────────────
def _ren008(tmp_path, media, color: dict | None):
    assets = manifest(media, {"s1-img": ("dark.png", "s1", "image"), "s2-img": ("bright.png", "s2", "image")})
    sb = {"shots": [{"shot_id": "s1", "duration_s": 1.0}, {"shot_id": "s2", "duration_s": 1.0}],
          "audio": {"on_missing": "none"}}
    if color:
        sb["color"] = color
    a = render(tmp_path, media, assets, sb)
    y1, y2 = shot_luma(a["video_path"], [(0.1, 0.9), (1.1, 1.9)])
    return abs(y2 - y1)


def test_REN_008_characterise(tmp_path, media):
    assert _ren008(tmp_path, media, None) > 100          # ~40 vs ~200 mean luma passed straight through


@pytest.mark.xfail(**STRICT, reason="REN-008: no shot-to-shot colour matching")
def test_REN_008_acceptance(tmp_path, media):
    assert _ren008(tmp_path, media, {"match": "median"}) < 40


# ── REN-009: QC re-decodes the final file several times ────────────────────────────────────────────
def _ren009(tmp_path, media):
    assets = manifest(media, {"s1-img": ("still.png", "s1", "image"), "music": ("music120.wav", None, "audio")})
    a = render(tmp_path, media, assets, {"shots": [{"shot_id": "s1", "duration_s": 2.0}],
                                         "audio": {"music": {"asset_id": "music"}}})
    qc = [s for s in a["trace"]["steps"] if s["name"] == "rendering.technical_qc"][0]
    return len(qc["tool_calls"])


def test_REN_009_characterise(tmp_path, media):
    assert _ren009(tmp_path, media) >= 3                 # ffprobe -count_frames + decode check + blackdetect/ebur128


@pytest.mark.xfail(**STRICT, reason="REN-009: QC full-decode passes not merged")
def test_REN_009_acceptance(tmp_path, media):
    assert _ren009(tmp_path, media) <= 2                 # one ffprobe (no -count_frames) + one combined decode


# ── REN-010: a technically failed render is never seen by core ─────────────────────────────────────
def _ren010(tmp_path):
    import core.pipeline as cp
    from core.modules import Modules
    from core.policy import Policy
    from core.schemas import (Brief, Candidate, Plan, Preservation, SemanticReport, Shot, VisualCheck,
                              VisualReport)
    cp_text = cp.textcheck
    cp.textcheck = None
    try:
        async def plan_fn(**kw):
            return Plan(brief_id="ren", concept="c", format="f", duration_s=2, must_keep=["p"], seed=1,
                        shots=[Shot(shot_id="s1", duration_s=2, description="d")])

        async def render_fn(*, plan, brief, workdir, **kw):
            p = Path(workdir) / "cut.mp4"
            p.write_bytes(b"\0")
            return Candidate(brief_id="ren", plan_id=plan.plan_id, asset_uri=str(p),
                             params={"render": {"qc": {"technical_pass": False, "failed_checks": ["audio_duration"]}}})

        async def mv(*, candidate, **kw):
            return VisualReport(candidate_id=candidate.candidate_id, checks=[VisualCheck(name="composition", score=0.95)])

        async def ms(*, candidate, **kw):
            return SemanticReport(candidate_id=candidate.candidate_id, reference_id="ren", brief_coverage=0.95,
                                  engagement=0.95, preservation=[Preservation(element="p", score=0.95, status="kept")])
        mods = Modules(render=render_fn, measure_visual=mv, apply_visual=None, measure_semantic=ms, sources={})
        res = asyncio.run(cp.run_brief(Brief(brief_id="ren", path="x", title="t", text="t"), plan_fn, mods, tmp_path,
                                       Policy(), budget_s=600))
        return res.verdict
    finally:
        cp.textcheck = cp_text


def test_REN_010_characterise(tmp_path):
    assert _ren010(tmp_path) == "accepted"               # QC failed_checks=['audio_duration'] (as LV-1) ignored


@pytest.mark.xfail(**STRICT, reason="REN-010: render QC not part of core's hard gates")
def test_REN_010_acceptance(tmp_path):
    assert _ren010(tmp_path) != "accepted"
