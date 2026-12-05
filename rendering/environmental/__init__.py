"""Source-frame environmental lettering for the existing timeline and compositor."""
from copy import deepcopy
from contextlib import contextmanager
from fractions import Fraction
import math
from pathlib import Path
import re
import tempfile

import cv2
import numpy as np

from ..errors import CompileError
from .glyphs import TextBorder, TextLayer, TextShadow
from .planar import Part1Config, PlanarTracker, warp_and_overlay

KEYS = {"text", "surface_id", "fact_ids", "source_sha256", "font_sha256", "reference_frame", "quad", "plane",
        "visibility", "color", "font_size", "align", "material", "blend", "opacity",
        "texture", "border", "shadow", "tracking", "occlusion"}


def _require(valid, reason):
    if not valid:
        raise CompileError("Environmental text: " + reason)


def _quad(value):
    _require(isinstance(value, (list, tuple)) and len(value) == 4 and all(
        isinstance(p, (list, tuple)) and len(p) == 2 and all(
            type(v) in (int, float) and math.isfinite(v) and abs(v) <= 8192 for v in p)
        for p in value), "invalid surface coordinates")
    points = np.asarray(value, np.float32)
    _require(cv2.isContourConvex(points) and cv2.contourArea(points, oriented=True) >= 64,
             "surface corners must be clockwise, convex, and nondegenerate")
    return points


def validate(spec, *, asset_sha=None, font_sha=None):
    _require(isinstance(spec, dict) and not set(spec)-KEYS, "invalid specification")
    spec = {"align": "center", "blend": "normal", "material": "printed", "opacity": .88,
            "texture": .65, "border": 0, "shadow": 0, **deepcopy(spec)}
    _require(isinstance(spec.get("surface_id", "surface"), str) and
             re.fullmatch(r"[A-Za-z0-9_-]{1,40}", spec.get("surface_id", "surface")), "invalid surface id")
    facts = spec.get("fact_ids", [])
    _require(isinstance(facts, list) and all(isinstance(f, str) and f for f in facts), "invalid fact references")
    text = spec.get("text")
    _require(isinstance(text, str) and 0 < len(text) <= 240 and bool(text.strip()) and
             all(c == "\n" or ord(c) >= 32 for c in text), "invalid exact text")
    _require(isinstance(spec.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", spec["color"]), "invalid color")
    for key, bound in (("source_sha256", asset_sha), ("font_sha256", font_sha)):
        _require(isinstance(spec.get(key), str) and re.fullmatch(r"[0-9a-f]{64}", spec[key]) and
                 (bound is None or spec[key] == bound), key + " is missing or differs")
    _quad(spec.get("quad"))
    for key, lo, hi in (("reference_frame", 0, 1199), ("font_size", 8, 300),
                        ("border", 0, 3), ("shadow", 0, 3)):
        _require(type(spec.get(key)) is int and lo <= spec[key] <= hi, "invalid " + key)
    plane, interval = spec.get("plane"), spec.get("visibility")
    _require(isinstance(plane, list) and len(plane) == 2 and all(type(v) is int and 32 <= v <= 2048 for v in plane),
             "invalid glyph plane")
    _require(isinstance(interval, list) and len(interval) == 2 and all(type(v) is int for v in interval)
             and 0 <= interval[0] < interval[1] <= 1200, "invalid half-open source frame interval")
    _require(spec["align"] in ("left", "center", "right") and spec["blend"] in ("normal", "multiply")
             and spec["material"] in ("printed", "painted", "distressed"), "invalid material or blend")
    for key in ("opacity", "texture"):
        _require(type(spec[key]) in (float, int) and 0 <= spec[key] <= 1, "invalid " + key)
    if "tracking" in spec:
        track = spec["tracking"]
        _require(isinstance(track, dict) and set(track) == {str(i) for i in range(*interval)},
                 "authored tracking must cover every visible source frame")
        for quad in track.values():
            if quad is not None:
                _quad(quad)
    if "occlusion" in spec:
        mask = spec["occlusion"]
        _require(isinstance(mask, dict) and set(mask)=={"source_sha256", "frames"} and
                 mask["source_sha256"]==spec["source_sha256"] and isinstance(mask["frames"], dict) and
                 set(mask["frames"])=={str(i) for i in range(*interval)},
                 "semantic masks must bind to the exact source and cover the visible interval")
        _require(all(isinstance(v, str) and len(v)<=200_000 for v in mask["frames"].values()),
                 "invalid or oversized semantic mask")
    return spec


def validate_surfaces(value, **binding):
    """Continue accepting a legacy single specification alongside an explicit surface list."""
    rows = value if isinstance(value, list) else [value]
    _require(0 < len(rows) <= 3 and (len(rows) == 1 or all(
        isinstance(row, dict) and "surface_id" in row for row in rows)), "requires one to three identified surfaces")
    specs = [validate(row, **binding) for row in rows]
    _require(len({row.get("surface_id", "surface") for row in specs}) == len(specs), "duplicate surface id")
    return specs if isinstance(value, list) else specs[0]


def _corners(w, h):
    return np.float32([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]])


def _visible(points, width, height):
    if not np.isfinite(points).all() or not cv2.isContourConvex(points):
        return False
    area = cv2.contourArea(points, oriented=True)
    if area < 64 or area > width*height*1.2:
        return False
    intersection, _ = cv2.intersectConvexConvex(points, _corners(width, height))
    return intersection >= area*.65


class Surface:
    def __init__(self, spec, font, reference):
        self.spec = spec
        self.corners = _corners(*spec["plane"])
        self.reference_quad = _quad(spec["quad"])
        h, w = reference.shape[:2]
        _require(_visible(self.reference_quad, w, h), "reference surface is outside the source")
        self.reference_transform = cv2.getPerspectiveTransform(self.corners, self.reference_quad)
        color = tuple(bytes.fromhex(spec["color"][1:]))
        glyph = TextLayer(spec["text"], font, spec["font_size"], color, tuple(spec["plane"]), spec["align"],
                          margin=4+spec["border"]+spec["shadow"]).image
        if spec["shadow"]:
            glyph = TextShadow.apply(glyph, spec["shadow"])
        if spec["border"]:
            glyph = TextBorder.apply(glyph, spec["border"])
        self.glyph = glyph
        if "tracking" in spec:
            self.tracker = None
        else:
            rectified = cv2.warpPerspective(reference, np.linalg.inv(self.reference_transform), tuple(spec["plane"]))
            self.tracker = PlanarTracker(rectified, Part1Config())

    def apply(self, frame, number, *, background=None):
        background = frame if background is None else background
        spec = self.spec
        if not spec["visibility"][0] <= number < spec["visibility"][1]:
            return frame, None
        h, w = frame.shape[:2]
        if "tracking" in spec:
            value = spec["tracking"][str(number)]
            points = _quad(value) if value is not None else None
        elif number == spec["reference_frame"]:
            points = self.reference_quad
        else:
            _, corners, evidence = self.tracker.track(background)
            points = corners.reshape(4,2) if corners is not None and evidence["inliers"] >= .4*evidence["good"] else None
        if points is None or not _visible(points, w, h):
            return frame, {"state": "LOST"}
        foreground = None
        if "occlusion" in spec:
            from semantic.models import decode_uncompressed_rle
            foreground = decode_uncompressed_rle(spec["occlusion"]["frames"][str(number)], h, w)
        transform = cv2.getPerspectiveTransform(self.corners, points)
        out = warp_and_overlay(frame, self.glyph, transform, mode=spec["blend"], texture=spec["texture"],
                               distress={"printed": .1, "painted": .2, "distressed": .85}[spec["material"]],
                               opacity=spec["opacity"], foreground=foreground)
        occluded = False
        if foreground is not None:
            matte = cv2.warpPerspective(self.glyph[..., 3], transform, (w, h))
            occluded = bool(np.any(foreground & (matte >= 16)))
        return out, {"state": "TRACKED", "quad": points.tolist(), "occluded": occluded}


@contextmanager
def prepare_sources(timeline, output, timeout):
    """Bake source-local pixels only. Existing FFmpeg graph still owns edits and final export."""
    from core.execution import current_deadline
    from core.procs import BoundedWriter
    from ..assets import sha256_file
    from ..probe import ffprobe_json
    from ..render import write_json
    from ..tools import require_tool
    from ..trace import current

    targets = [(item, "asset") for item in timeline["video_track"] if item.get("environmental_text")]
    targets += [(item, "source") for item in timeline.get("editor_layers", []) if item.get("environmental_text")]
    font = timeline["_environment_font"]
    _require(sha256_file(Path(font["path"])) == font["sha256"], "approved font file changed")
    report = []
    with tempfile.TemporaryDirectory(prefix="surface-", dir=output.parent) as temp:
        for index, (item, key) in enumerate(targets):
            source = item[key]
            path = Path(source["path"])
            value = validate_surfaces(item["environmental_text"], asset_sha=source["sha256"], font_sha=font["sha256"])
            specs = value if isinstance(value, list) else [value]
            _require(sha256_file(path) == source["sha256"], "source bytes changed")
            video = next(v for v in ffprobe_json(path)["streams"] if v["codec_type"]=="video")
            fps = Fraction(video["avg_frame_rate"])
            count = int(video.get("nb_frames") or 0)
            w, h = video["width"], video["height"]
            _require(fps > 0 and fps == Fraction(video["r_frame_rate"]) and
                     0 < count <= 1200 and w*h <= 1920*1080 and
                     video.get("sample_aspect_ratio") in (None, "N/A", "1:1") and
                     not video.get("side_data_list"), "requires bounded CFR square-pixel source without rotation")
            _require(all(max(s["reference_frame"]+1, s["visibility"][1]) <= count for s in specs),
                     "source frame outside media")
            capture = cv2.VideoCapture(str(path))
            try:
                _require(capture.isOpened(), "cannot decode bound source")
                references = {}
                last = max(spec["reference_frame"] for spec in specs)
                for number in range(last + 1):
                    ok, frame = capture.read()
                    _require(ok, "cannot decode reference frame")
                    if any(spec["reference_frame"] == number for spec in specs):
                        references[number] = frame
                surfaces = [Surface(spec, font["path"], references[spec["reference_frame"]]) for spec in specs]
                capture.release()
                capture = cv2.VideoCapture(str(path))
                target = Path(temp) / f"source-{index}.nut"
                tr = current()
                limit = tr.effective_timeout(timeout) if tr is not None else timeout
                writer = BoundedWriter([require_tool("ffmpeg"), "-nostdin", "-v", "error", "-f", "rawvideo",
                    "-pixel_format", "bgr24", "-video_size", f"{w}x{h}", "-framerate", str(fps),
                    "-i", "pipe:0", "-an", "-c:v", "ffv1", "-threads:v", "2", "-f", "nut", str(target)],
                    timeout_s=limit, deadline=current_deadline(), operation="rendering.environmental")
                tracks = [{} for _ in specs]
                try:
                    for i in range(count):
                        ok, frame = capture.read()
                        _require(ok and frame.shape[:2]==(h,w), "source decoder stopped before declared frame count")
                        result = frame
                        for surface, frames in zip(surfaces, tracks, strict=True):
                            result, evidence = surface.apply(result, i, background=frame)
                            if evidence is not None:
                                frames[str(i)] = evidence
                        writer.write(result.tobytes())
                    writer.close()
                except BaseException:
                    writer.abort()
                    raise
                _require(sha256_file(path) == source["sha256"], "source changed during rendering")
                for spec, frames in zip(specs, tracks, strict=True):
                    report.append({"source_sha256": source["sha256"], "text": spec["text"],
                                   "shot_id": item.get("shot_id"), "surface_id": spec.get("surface_id", "surface"),
                                   "layer_id": item.get("id"), "source_fps": str(fps), "source_size": [w, h],
                                   "plane": spec["plane"], "frames": frames})
                item[key] = {**source, "path": str(target), "color_policy": None}
            finally:
                capture.release()
        write_json(output.parent/"environmental-text.json", report)
        _require(all(any(f["state"]=="TRACKED" for f in item["frames"].values()) for item in report),
                 "surface tracking was lost for the entire visible interval")
        yield
