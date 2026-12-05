"""Generative outpainting providers (fal.ai) behind one adapter, plus an offline fixture provider.

Endpoints (request schemas verified against fal's official OpenAPI, stored in reframe/schemas/):
- primary      fal-ai/ltx-2.3-quality/outpaint   video->video; target ``aspect_ratio`` enum + ``source_scale``
                                                  (source centred, no per-side margins)
- alternative  luma/agent/ray/v3.2/reframe       video->video; ``aspect_ratio`` enum + exact normalised
                                                  ``source_position``; source <= 10 s
- static bg    fal-ai/flux-2-pro/outpaint        image->image; per-side ``expand_*`` px (<= 2048); used on a
                                                  camera-space background plate, then warped per frame

Paid inference never runs implicitly. ``run`` needs a ``PaidApproval`` naming the endpoint AND an active Core
provider gateway (``core.providers``): every upload and inference call goes through that gateway, so the run's
paid authorization, upload authorization, spending limit, deadline and attempt ledger apply exactly as for every
other UNFLAT provider call. There is no direct-credential path: outside an authorized Core run nothing is called.
Results are downloaded through ``core.fetch`` (HTTPS provider allowlist, byte limit, deadline). Credentials are
never read here. ``plan`` is pure and builds the exact request
arguments offline, validated against the stored schema.

``FixtureProvider`` is NOT generative: it returns a ground-truth wide render of a synthetic scene with
provider-like distortions, so alignment/compositing/metrics can be tested offline. Its results carry
``generative=False, fixture=True`` and every report/demo that uses it is labelled FIXTURE.
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .geometry import Canvas, Margins

SCHEMA_DIR = Path(__file__).with_name("schemas")
LTX = "fal-ai/ltx-2.3-quality/outpaint"
LUMA = "luma/agent/ray/v3.2/reframe"
FLUX = "fal-ai/flux-2-pro/outpaint"


class PaidInferenceNotApproved(PermissionError):
    pass


class ProviderUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class PaidApproval:
    endpoints: frozenset[str]
    max_requests: int = 1
    approved_by: str = "user"

    def allows(self, endpoint: str) -> bool:
        return endpoint in self.endpoints and self.max_requests > 0


@dataclass(frozen=True)
class OutpaintRequest:
    source_video: Path
    canvas: Canvas
    fps: Fraction
    frame_count: int
    prompt: str
    seed: int = 7
    negative_prompt: str | None = None
    plate_image: Path | None = None        # static-background path (flux): camera-space plate
    plate_margins: Margins | None = None


@dataclass
class Placement:
    """Where the provider is expected to put the source inside its output (refined by reframe.align)."""
    out_w: int
    out_h: int
    src_x: float
    src_y: float
    src_w: float
    src_h: float
    canvas_x: float = 0.0     # our canvas origin inside the provider output (provider px)
    canvas_y: float = 0.0
    scale: float = 1.0        # provider px per source px

    def as_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in asdict(self).items()}


@dataclass
class OutpaintPlan:
    provider: str
    endpoint: str
    arguments: dict[str, Any]
    placement: Placement
    kind: str                 # "video" or "plate"
    notes: list[str] = field(default_factory=list)


@dataclass
class OutpaintResult:
    provider: str
    endpoint: str
    output: Path              # local file (mp4 for video providers, png/jpg for plate)
    kind: str
    placement: Placement
    generative: bool
    fixture: bool
    elapsed_s: float
    response: dict = field(default_factory=dict)   # provider metadata (seed, prompt...), never credentials


# ---------------------------------------------------------------- schema validation (offline)

def load_schema(endpoint: str) -> dict:
    return json.loads((SCHEMA_DIR / (endpoint.replace("/", "_") + ".json")).read_text(encoding="utf-8"))


def input_schema(endpoint: str) -> dict:
    s = load_schema(endpoint)["components"]["schemas"]
    name = next(k for k in s if k.endswith("Input"))
    return s[name]


def validate_arguments(endpoint: str, args: dict) -> None:
    """Check request arguments against the stored official schema: names, required, enums, ranges."""
    sch = input_schema(endpoint)
    props = sch.get("properties", {})
    unknown = set(args) - set(props)
    if unknown:
        raise ValueError(f"{endpoint}: unknown arguments {sorted(unknown)}")
    missing = set(sch.get("required", [])) - set(args)
    if missing:
        raise ValueError(f"{endpoint}: missing required {sorted(missing)}")
    for k, v in args.items():
        p = props[k]
        if "enum" in p and v not in p["enum"]:
            raise ValueError(f"{endpoint}: {k}={v!r} not in {p['enum']}")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in p and v < p["minimum"]:
                raise ValueError(f"{endpoint}: {k}={v} < {p['minimum']}")
            if "maximum" in p and v > p["maximum"]:
                raise ValueError(f"{endpoint}: {k}={v} > {p['maximum']}")


def _enum(endpoint: str, key: str) -> list:
    p = input_schema(endpoint)["properties"][key]
    if "enum" in p:
        return p["enum"]
    for alt in p.get("anyOf", []):
        if "enum" in alt:
            return alt["enum"]
    raise KeyError(key)


def _ratio(s: str) -> float:
    a, b = s.split(":")
    return float(a) / float(b)


def _enclosing(w: float, h: float, aspect: float) -> tuple[float, float]:
    pw = max(w, h * aspect)
    return pw, pw / aspect


def _tier_dims(short: int, aspect: float, multiple: int = 32) -> tuple[int, int]:
    if aspect >= 1:
        h = short
        w = int(round(short * aspect / multiple)) * multiple
    else:
        w = short
        h = int(round(short / aspect / multiple)) * multiple
    return w, h


# ---------------------------------------------------------------- providers

class Provider:
    name = "base"
    endpoint = ""
    kind = "video"
    generative = True

    def plan(self, req: OutpaintRequest, *, video_url: str = "<uploaded source video url>") -> OutpaintPlan:
        raise NotImplementedError

    #: conservative per-call estimate handed to the gateway's spending check (the gateway, not this module,
    #: admits or refuses the call against the run's approved budget)
    cost_estimate_usd = 1.0

    def run(self, req: OutpaintRequest, workdir: Path, *, approval: PaidApproval | None) -> OutpaintResult:
        if approval is None or not approval.allows(self.endpoint):
            raise PaidInferenceNotApproved(
                f"{self.endpoint} is paid inference; it needs explicit user approval (PaidApproval / --approve-paid {self.endpoint})")
        from core.providers import gateway_fal_client
        client = gateway_fal_client(operation=f"reframe.{self.name}",
                                    endpoint_class="image" if self.kind == "plate" else "video",
                                    timeout_s=float(os.environ.get("REFRAME_FAL_TIMEOUT_S", "900")),
                                    cost_estimate_usd=self.cost_estimate_usd)
        if client is None:
            raise ProviderUnavailable(
                "no Core provider gateway in this run context: reframe paid calls run only inside an authorized Core run "
                "(paid authorization + spending limit); direct provider calls are disabled")
        # validate the exact arguments before anything is uploaded or billed
        validate_arguments(self.endpoint, self.plan(req).arguments)
        return self._run_fal(req, Path(workdir), client)

    def _run_fal(self, req: OutpaintRequest, workdir: Path, client) -> OutpaintResult:
        from core.execution import current_deadline
        from core.fetch import fetch

        workdir.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        src = req.plate_image if self.kind == "plate" else req.source_video
        url = client.upload_file(str(src))
        plan = self.plan(req, video_url=url)
        validate_arguments(self.endpoint, plan.arguments)
        res = client.subscribe(self.endpoint, plan.arguments)
        media = res["video"]["url"] if self.kind == "video" else res["images"][0]["url"]
        ext = ".mp4" if self.kind == "video" else (".png" if plan.arguments.get("output_format") == "png" else ".jpg")
        out = workdir / f"{self.name}_output{ext}"
        fetch(media, out, deadline=current_deadline(), timeout_s=300, max_bytes=2 * 1024 ** 3)
        meta = {k: v for k, v in res.items() if k in ("seed", "prompt")}
        return OutpaintResult(self.name, self.endpoint, out, self.kind, plan.placement, True, False,
                              round(time.monotonic() - t0, 3), meta)


class LtxOutpaint(Provider):
    """Primary. LTX centres the source and only takes an aspect enum + source_scale, so we request the
    smallest enum canvas that contains our canvas symmetrically around the source, then crop/align."""
    name, endpoint = "ltx-2.3-quality-outpaint", LTX

    def plan(self, req: OutpaintRequest, *, video_url: str = "<uploaded source video url>") -> OutpaintPlan:
        c = req.canvas
        cx, cy = c.src_x + c.src_w / 2, c.src_y + c.src_h / 2
        need_w, need_h = 2 * max(cx, c.width - cx), 2 * max(cy, c.height - cy)
        best = None
        for a in _enum(LTX, "aspect_ratio"):
            pw, ph = _enclosing(need_w, need_h, _ratio(a))
            f = min(pw / c.src_w, ph / c.src_h)
            if best is None or pw * ph < best[1] * best[2]:
                best = (a, pw, ph, f)
        aspect, pw, ph, f = best
        scale = 1.0 / f
        if scale < 0.25:
            raise ValueError(f"expansion too large for {LTX}: source_scale {scale:.3f} < 0.25")
        short = min(pw, ph)
        tier = next((t for t in ("480p", "720p", "1080p") if int(t[:-1]) >= short), "1080p")
        ow, oh = _tier_dims(int(tier[:-1]), _ratio(aspect))
        q = ow / pw
        frames = req.frame_count
        n = min(481, max(9, int(math.ceil((frames - 1) / 8)) * 8 + 1))     # LTX frame counts are 8k+1
        notes = []
        if n < frames:
            notes.append(f"clip has {frames} frames; {LTX} max 481: chunking required")
        args = {
            "prompt": req.prompt, "video_url": video_url, "aspect_ratio": aspect, "source_scale": round(scale, 4),
            "output_resolution": tier, "num_frames": n, "frames_per_second": round(float(req.fps), 4),
            "generate_audio": False, "enable_prompt_expansion": False, "video_strength": 1.0,
            "video_quality": "high", "seed": int(req.seed),
        }
        if req.negative_prompt:
            args["negative_prompt"] = req.negative_prompt
        sw, sh = c.src_w * q, c.src_h * q
        sx, sy = (ow - sw) / 2, (oh - sh) / 2
        pl = Placement(ow, oh, sx, sy, sw, sh, canvas_x=sx - c.src_x * q, canvas_y=sy - c.src_y * q, scale=q)
        return OutpaintPlan(self.name, LTX, args, pl, "video", notes)


class LumaReframe(Provider):
    """Alternative. Exact source placement via normalised ``source_position``; <= 10 s sources."""
    name, endpoint = "luma-ray-3.2-reframe", LUMA

    def plan(self, req: OutpaintRequest, *, video_url: str = "<uploaded source video url>") -> OutpaintPlan:
        c = req.canvas
        dur = req.frame_count / float(req.fps)
        if dur > 10.0:
            raise ValueError(f"{LUMA} accepts sources up to 10 s (got {dur:.2f} s)")
        best = None
        for a in _enum(LUMA, "aspect_ratio"):
            pw, ph = _enclosing(c.width, c.height, _ratio(a))
            if best is None or pw * ph < best[1] * best[2]:
                best = (a, pw, ph)
        aspect, pw, ph = best
        ox, oy = (pw - c.width) / 2, (ph - c.height) / 2          # our canvas centred in the provider canvas
        short = min(pw, ph)
        tier = next((t for t in ("540p", "720p", "1080p") if int(t[:-1]) >= short), "1080p")
        ow, oh = _tier_dims(int(tier[:-1]), _ratio(aspect), multiple=2)
        q = ow / pw
        pos = {"x_norm": round((ox + c.src_x) / pw, 6), "y_norm": round((oy + c.src_y) / ph, 6),
               "w_norm": round(c.src_w / pw, 6), "h_norm": round(c.src_h / ph, 6)}
        args = {"prompt": req.prompt, "video_url": video_url, "aspect_ratio": aspect, "resolution": tier,
                "source_position": pos}
        pl = Placement(ow, oh, (ox + c.src_x) * q, (oy + c.src_y) * q, c.src_w * q, c.src_h * q,
                       canvas_x=ox * q, canvas_y=oy * q, scale=q)
        return OutpaintPlan(self.name, LUMA, args, pl, "video",
                            ["output duration follows the source; 5s/10s override not used"])


class FluxPlateOutpaint(Provider):
    """Static-background fallback: outpaint ONE camera-space background plate (per shot); reframe warps it
    into every frame with the camera path, so the generated region cannot flicker."""
    name, endpoint, kind = "flux-2-pro-outpaint", FLUX, "plate"

    def plan(self, req: OutpaintRequest, *, video_url: str = "<uploaded plate image url>") -> OutpaintPlan:
        m = req.plate_margins
        if req.plate_image is None or m is None:
            raise ValueError("flux plate outpaint needs plate_image and plate_margins")
        if max(m.left, m.top, m.right, m.bottom) > 2048:
            raise ValueError(f"{FLUX}: per-side expansion is limited to 2048 px")
        args = {"image_url": video_url, "expand_left": m.left, "expand_top": m.top, "expand_right": m.right,
                "expand_bottom": m.bottom, "mode": "high", "output_format": "png"}
        import cv2
        ph, pw = cv2.imread(str(req.plate_image)).shape[:2]
        pl = Placement(pw + m.left + m.right, ph + m.top + m.bottom, m.left, m.top, pw, ph, 0, 0, 1.0)
        return OutpaintPlan(self.name, FLUX, args, pl, "plate", ["prompt is not part of the flux outpaint schema"])


PROVIDERS: dict[str, Callable[[], Provider]] = {"ltx": LtxOutpaint, "luma": LumaReframe, "flux": FluxPlateOutpaint}


class FixtureProvider(Provider):
    """OFFLINE FIXTURE — not generative. Wraps a ground-truth renderer of the synthetic scene and imitates
    what a real provider returns (own resolution, slightly shifted/scaled placement, colour drift,
    re-rendered source region), so alignment, colour matching, preservation and metrics are exercised."""
    name, endpoint, generative = "fixture-ground-truth", "offline-fixture", False

    def __init__(self, render_canvas: Callable[[Canvas, int], np.ndarray], *, imitate: str = "ltx",
                 gain: tuple[float, float, float] = (1.05, 0.97, 1.02), placement_error_px: tuple[float, float] = (3.0, -2.0),
                 scale_error: float = 0.006, blur_source: bool = True):
        self.render_canvas, self.imitate = render_canvas, imitate
        self.gain, self.err, self.scale_error, self.blur_source = gain, placement_error_px, scale_error, blur_source

    def plan(self, req: OutpaintRequest, *, video_url: str = "<fixture>") -> OutpaintPlan:
        base = PROVIDERS[self.imitate]().plan(req)
        return OutpaintPlan(self.name, self.endpoint, {"imitates": base.endpoint, **base.arguments}, base.placement,
                            "video", ["FIXTURE: ground-truth render, not generative"])

    def run(self, req: OutpaintRequest, workdir: Path, *, approval: PaidApproval | None = None) -> OutpaintResult:
        import cv2
        from decompose.media import write_video

        t0 = time.monotonic()
        plan = self.plan(req)
        pl = plan.placement
        # provider canvas in source units around our canvas, from the planned placement
        q = pl.scale * (1 + self.scale_error)
        pw_src, ph_src = pl.out_w / pl.scale, pl.out_h / pl.scale
        big = Canvas(int(math.ceil(pw_src)) + 2, int(math.ceil(ph_src)) + 2,
                     int(round(pl.canvas_x / pl.scale + req.canvas.src_x)), int(round(pl.canvas_y / pl.scale + req.canvas.src_y)),
                     req.canvas.src_w, req.canvas.src_h)
        frames = self.render_canvas(big, req.frame_count)
        # true placement differs from plan by a small shift + scale (the aligner must recover it)
        m = np.array([[q, 0, self.err[0]], [0, q, self.err[1]]], float)
        out = np.stack([cv2.warpAffine(f, m, (pl.out_w, pl.out_h), flags=cv2.INTER_AREA if q < 1 else cv2.INTER_LINEAR,
                                       borderMode=cv2.BORDER_CONSTANT) for f in frames])
        out = np.clip(out.astype(np.float32) * np.array(self.gain, np.float32), 0, 255).astype(np.uint8)
        if self.blur_source:   # providers re-render the source region too; it must never reach the output
            out = np.stack([cv2.GaussianBlur(f, (5, 5), 1.2) for f in out])
        path = write_video(Path(workdir) / "fixture_provider_output.mp4", out, req.fps, crf=16)
        return OutpaintResult(self.name, self.endpoint, path, "video", pl, False, True,
                              round(time.monotonic() - t0, 3), {"imitates": self.imitate, "true_scale": q,
                                                                "true_shift_px": list(self.err)})
