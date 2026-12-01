"""creative.render: Plan -> fal clips -> storyboard -> Damir's rendering/ -> Candidate.

Thin adapter written by Claude@Nikolay at 14:00 because nobody owned it yet; Damir (creative owner)
may replace it at any time. Contract (core/README.md):
    render(*, plan, brief, feedback=None, parent=None, workdir, **kw) -> Candidate

Per shot, in parallel: text-to-image keyframe -> image-to-video clip (falls back to the still image
if the video model fails). One music bed for the whole cut. On-screen text is NOT generated: the
renderer burns it in from plan.shots[].on_screen_text, so lettering is always spelled right.
On a revision only the shots named in feedback.targets (or by text:<shot> checks) are regenerated;
the rest reuse the parent's clips.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
import time
import urllib.request
from pathlib import Path

from core.schemas import Brief, Candidate, NextAction, Plan, Shot, ToolCall

# flux-pro ultra in raw mode: live A/B 15:20 vs flux/dev on the same prompt - dev gave glowing bokeh orbs and a
# plastic product (stock AI look), ultra-raw a believable photo. ~8 s, ~$0.06/img.
IMG_APP = os.environ.get("SLON_IMG_APP", "fal-ai/flux-pro/v1.1-ultra")
IMG_COST = float(os.environ.get("SLON_IMG_COST", "0.06"))
# LTX first: 14:07 run showed abandoned Kling jobs keep the fal account's concurrent slots busy, so the
# fallback queued behind them and 4 of 5 shots ended as stills. Kling only via SLON_VID_APP.
# 15:25 live A/B on one ultra-raw keyframe: LTX-distilled morphed the shoe, duplicated it and turned the puddle into
# a slab (209 s under congestion); wan-2.2 turbo ambiguous legs (152 s); hailuo-02 physically coherent (95 s).
VID_APP = os.environ.get("SLON_VID_APP", "fal-ai/minimax/hailuo-02/standard/image-to-video")
MUSIC_APP = os.environ.get("SLON_MUSIC_APP", "fal-ai/stable-audio")
SIZES = {"16:9": ("landscape_16_9", 1920, 1080), "9:16": ("portrait_16_9", 1080, 1920), "1:1": ("square_hd", 1080, 1080)}
VID_FAST_APP = os.environ.get("SLON_VID_FAST_APP", "fal-ai/ltx-video-13b-distilled/image-to-video")  # ~15 s
VID_TIMEOUT_S = float(os.environ.get("SLON_VID_TIMEOUT", "150"))
# fal runs our jobs ~one at a time (15:21 log: LTX clips finished exactly ~20 s apart). Hailuo ~95 s/clip x 8 shots
# would blow the budget, so only the first N shots (hook first) get the good model; the rest LTX.
VID_GOOD_SHOTS = int(os.environ.get("SLON_VID_GOOD_SHOTS", "3"))
MUSIC_TIMEOUT_S = float(os.environ.get("SLON_MUSIC_TIMEOUT", "60"))   # 15:20 run: stable-audio hung 3+ min, blocking the cut   # Kling took 90-500 s today; past this use the fast model
FONTS = [os.environ.get("SLON_FONT", ""), "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
         "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"]


def _font() -> str | None:
    return next((f for f in FONTS if f and Path(f).is_file()), None)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _get(url: str, dst: Path) -> Path:
    urllib.request.urlretrieve(url, dst)
    return dst


async def _fal(app: str, args: dict, calls: list, cost: float = 0.0) -> dict:
    import fal_client
    t0 = time.monotonic()
    try:
        res = await fal_client.subscribe_async(app, arguments=args)
        calls.append(ToolCall(tool=app, arguments={k: v for k, v in args.items() if k != "image_url"},
                              result={k: res[k] for k in list(res)[:3]} if isinstance(res, dict) else {"raw": str(res)[:300]},
                              duration_ms=int((time.monotonic() - t0) * 1000), cost_usd=cost))
        return res
    except Exception as e:
        calls.append(ToolCall(tool=app, arguments={k: v for k, v in args.items() if k != "image_url"},
                              result={"error": f"{type(e).__name__}: {str(e)[:300]}"},
                              duration_ms=int((time.monotonic() - t0) * 1000)))
        raise


def _shot_prompt(plan: Plan, shot: Shot, feedback: NextAction | None) -> str:
    from .planning import instructions_for
    compiled = instructions_for(plan, shot)
    p = compiled['keyframe'] if compiled else f"{shot.description}. Camera: {shot.camera or 'steady'}. Style: {plan.style or 'unspecified'}"
    if feedback:
        # Per-shot fixes from vision ('slop:s3' ... FIX: ...) go only to that shot; generic notes stay short.
        own = [ln.strip() for ln in feedback.instructions.splitlines()
               if re.search(rf"(?:slop|text):{re.escape(shot.shot_id)}\b", ln)]
        if own:
            p += ". Fix: " + " ".join(own)[:420]
        else:
            p += f". Fix: {feedback.instructions[:200]}"
    return p


def _motion_prompt(plan: Plan, shot: Shot, feedback: NextAction | None) -> str:
    from .planning import instructions_for
    compiled = instructions_for(plan, shot)
    if compiled and not compiled['motion']:
        raise ValueError('This intentional still/graphic shot does not request I2V')
    prompt = compiled['motion'] if compiled else f"{shot.description}. Camera: {shot.camera or 'steady'}."
    if feedback:
        prompt += '\nTargeted correction: ' + feedback.instructions[:420]
    return prompt


async def _make_shot(plan: Plan, shot: Shot, feedback, d: Path, seed: int, calls: list, good: bool = True) -> list[dict]:
    size, _, _ = SIZES[plan.aspect_ratio]
    prompt = _shot_prompt(plan, shot, feedback)
    if "ultra" in IMG_APP:                      # ultra takes aspect_ratio, not image_size; raw = less polished look
        img_args = {"prompt": prompt, "aspect_ratio": plan.aspect_ratio, "raw": True, "seed": seed, "num_images": 1,
                    "safety_tolerance": "5"}
    else:
        img_args = {"prompt": prompt, "image_size": size, "seed": seed, "num_images": 1}
    try:
        img = await _fal(IMG_APP, img_args, calls, IMG_COST)
    except Exception:                           # ultra down/slow: keep the cut alive on flux/dev
        img = await _fal("fal-ai/flux/dev", {"prompt": prompt, "image_size": size, "seed": seed, "num_images": 1},
                         calls, 0.025)
    img_url = img["images"][0]["url"]
    img_path = _get(img_url, d / f"{shot.shot_id}.jpg")
    assets = [{"asset_id": f"{shot.shot_id}-img", "shot_id": shot.shot_id, "kind": "image",
               "uri": img_path.name, "sha256": _sha(img_path), "model": IMG_APP, "seed": seed, "prompt": prompt}]
    try:
        app = VID_APP if good else VID_FAST_APP
        args = {"prompt": _motion_prompt(plan, shot, feedback), "image_url": img_url}
        if "kling" in app:
            args["duration"] = "10" if shot.duration_s > 5.5 else "5"
        if "hailuo" in app:
            args["duration"] = "6"              # shots are 1.2-2.5 s; 6 s is the shortest clip
        cost = 0.25 if "kling" in app else 0.27 if "hailuo" in app else 0.02
        vid = await asyncio.wait_for(_fal(app, args, calls, cost), VID_TIMEOUT_S)
        model = app
    except Exception:
        try:                                    # Kling slow or failed: fast model, then the still image
            vid = await asyncio.wait_for(
                _fal(VID_FAST_APP, {"prompt": _motion_prompt(plan, shot, feedback),
                                    "image_url": img_url}, calls, 0.02), 90)
            model = VID_FAST_APP
        except Exception:
            return assets                       # still image keeps the cut alive
    vid_path = _get(vid["video"]["url"], d / f"{shot.shot_id}.mp4")
    assets.append({"asset_id": f"{shot.shot_id}-vid", "shot_id": shot.shot_id, "kind": "video",
                   "uri": vid_path.name, "sha256": _sha(vid_path), "model": model, "seed": seed})
    return assets


async def _music(plan: Plan, d: Path, calls: list) -> dict | None:
    cues = "; ".join(s.audio for s in plan.shots if s.audio) or plan.style or plan.concept
    try:
        res = await asyncio.wait_for(_fal(MUSIC_APP, {"prompt": f"instrumental music bed for a short ad: {cues}. no vocals",
                                                      "seconds_total": int(plan.duration_s) + 2}, calls, 0.05),
                                     MUSIC_TIMEOUT_S)
        url = (res.get("audio_file") or res.get("audio") or {}).get("url")
        p = _get(url, d / "music.wav")
        return {"asset_id": "music", "shot_id": None, "kind": "audio", "uri": p.name, "sha256": _sha(p), "model": MUSIC_APP}
    except Exception:
        return None


def _regen_set(plan: Plan, feedback: NextAction | None, parent: Candidate | None) -> set[str]:
    ids = {s.shot_id for s in plan.shots}
    if parent is None or not feedback or not parent.params.get("creative_dir"):
        return ids
    named = set()
    for t in feedback.targets:
        m = re.match(r"(?:[a-z_]+:)?(s\d+)$", t)
        if m and m.group(1) in ids:
            named.add(m.group(1))
    return named or ids


async def _render(plan: Plan, brief: Brief, feedback, parent, workdir: Path) -> Candidate:
    from rendering import render_storyboard

    rnd = 0 if parent is None else parent.round + 1
    d = Path(workdir) / f"creative-r{rnd}"
    d.mkdir(parents=True, exist_ok=True)
    calls: list[ToolCall] = []
    seed = random.Random(f"{plan.seed}/{rnd}").randrange(1 << 30)
    regen = _regen_set(plan, feedback, parent)
    reuse_dir = Path(parent.params["creative_dir"]) if parent and parent.params.get("creative_dir") else None
    reuse = {}
    if reuse_dir:
        for a in json.loads((reuse_dir / "assets.json").read_text())["assets"]:
            if a.get("shot_id") and a["shot_id"] not in regen:
                src = reuse_dir / a["uri"]
                dst = d / a["uri"]
                dst.write_bytes(src.read_bytes())
                reuse.setdefault(a["shot_id"], []).append(a)

    todo = [s for s in plan.shots if s.shot_id in regen]
    jobs = [_make_shot(plan, s, feedback, d, seed + i, calls, good=i < VID_GOOD_SHOTS) for i, s in enumerate(todo)]
    results = await asyncio.gather(*jobs, _music(plan, d, calls), return_exceptions=True)
    assets = [a for lst in reuse.values() for a in lst]
    failed = []
    for r in results[:-1]:
        if isinstance(r, Exception):
            failed.append(f"{type(r).__name__}: {r}")
        else:
            assets.extend(r)
    music = results[-1] if not isinstance(results[-1], Exception) else None
    if music:
        assets.append(music)
    have = {a["shot_id"] for a in assets if a.get("shot_id")}
    missing = [s.shot_id for s in plan.shots if s.shot_id not in have]
    if missing:
        raise RuntimeError(f"no keyframe for shots {missing}: {failed[:2]}")

    _, w, h = SIZES[plan.aspect_ratio]
    shots = [{"shot_id": s.shot_id, "duration_s": s.duration_s, "fit": "cover",
              **({"on_screen_text": s.on_screen_text, "text_position": "bottom"} if s.on_screen_text else {})}
             for s in plan.shots]
    sb = {"brief_id": brief.brief_id, "storyboard_id": f"{plan.plan_id}-r{rnd}",
          "output": {"width": w, "height": h, "fps": "30/1", "fit": "cover", "background": "black"},
          "shots": shots,
          "audio": ({"music": {"asset_id": "music", "gain_db": -6, "fade_in_s": 0.3, "fade_out_s": 1.0, "loop": True},
                     "on_missing": "none"} if music else {"on_missing": "none"})}
    (d / "storyboard.json").write_text(json.dumps(sb, indent=1))
    (d / "assets.json").write_text(json.dumps({"schema": "0.1", "assets": assets}, indent=1))
    art = await asyncio.to_thread(render_storyboard, storyboard=str(d / "storyboard.json"),
                                  assets=str(d / "assets.json"), out_dir=str(d / "render"), timeout_s=300,
                                  output={"width": w, "height": h, "fps": "30/1"},
                                  loudness={"target_lufs": -14, "true_peak_dbtp": -1.0} if music else None,
                                  typography={"font_file": _font()} if _font() else None)
    a = art.to_dict()
    for st in (a.get("trace") or {}).get("steps", []):
        for c in st.get("tool_calls", []):
            calls.append(ToolCall(**{k: c.get(k) for k in ("tool", "arguments", "result", "duration_ms", "cost_usd") if k in c}))
    return Candidate(brief_id=brief.brief_id, plan_id=plan.plan_id, parent_id=parent.candidate_id if parent else None,
                     round=rnd, asset_uri=a["video_path"], duration_s=a.get("duration_s"),
                     model=f"{IMG_APP} -> {VID_APP} + {MUSIC_APP}", prompt=feedback.instructions if feedback else plan.concept,
                     seed=seed, cost_usd=round(sum(c.cost_usd or 0 for c in calls), 3),
                     params={"creative_dir": str(d), "regenerated": sorted(regen), "failed": failed[:4],
                             "render": {k: a.get(k) for k in ("render_id", "timeline_id", "sha256", "width", "height", "fps", "qc")}},
                     tool_calls=calls, producer="creative(adapter by Claude@Nikolay)")


async def render(*, plan: Plan, brief: Brief, feedback: NextAction | None = None, parent: Candidate | None = None,
                 workdir: Path, **kw) -> Candidate:
    from .planning import ensure_generation_ready
    ensure_generation_ready(plan)
    if not os.environ.get("FAL_KEY"):
        raise RuntimeError("FAL_KEY not set")
    return await _render(plan, brief, feedback, parent, workdir)
