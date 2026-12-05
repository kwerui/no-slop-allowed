"""Rectify a tracked quadrilateral on the delivered video for each admitted OCR sample."""
from fractions import Fraction
import json
import math
from pathlib import Path

from core.fileops import sha256_file


class SurfaceUnavailable(ValueError):
    """The delivered pixels cannot support an independent surface reading."""


def tracking_receipt(candidate):
    from rendering.timeline import timeline_id

    render = candidate.params.get("render", {})
    paths = render.get("reports", {})
    path = paths.get("environmental_tracking")
    board = candidate.params.get("storyboard_snapshot", {})
    timeline = board.get("production_timeline") or {}
    if (not path or not candidate.sha256 or render.get("sha256") != candidate.sha256
            or board.get("render_sha256") != candidate.sha256
            or render.get("timeline_id") != timeline.get("timeline_id")
            or timeline.get("timeline_id") != timeline_id(timeline)):
        raise SurfaceUnavailable("no tracking receipt bound to the delivered render")
    if (sha256_file(Path(candidate.asset_uri)) != candidate.sha256
            or sha256_file(Path(path)) != paths.get("environmental_tracking_sha256")):
        raise SurfaceUnavailable("delivered video or tracking receipt has changed")
    return timeline, json.loads(Path(path).read_text(encoding="utf-8"))


def placement(timeline, rows, key, fraction):
    """Return the delivery tick and projected quad for a tracked source-frame sample."""
    shot_id, surface_id = key
    clips = timeline["video_track"]
    matches = [c for c in clips if c["shot_id"] == shot_id and c.get("environmental_text")]
    if len(matches) != 1:
        raise SurfaceUnavailable("surface has no unique compiled source clip")
    clip = matches[0]
    matches = [r for r in rows if r["shot_id"] == shot_id and r["surface_id"] == surface_id
               and r["source_sha256"] == clip["asset"]["sha256"]]
    if len(matches) != 1:
        raise SurfaceUnavailable("surface has no unique source-bound track")
    track = matches[0]
    source_fps = Fraction(track["source_fps"])
    delivery_fps = Fraction(timeline["fps"])
    ratio = source_fps / delivery_fps
    first = math.ceil(clip["source_in_ticks"] * ratio)
    incoming = clip["transition_in"]
    begin = incoming["duration_ticks"] if isinstance(incoming, dict) else 0
    end = clip["duration_ticks"] - clip.get("transition_handle_ticks", 0)
    visible = []
    for local in range(begin, end):
        # FFmpeg trims first, resets PTS, then the fps filter selects the last
        # input whose nearest-rounded output timestamp is at or below this tick.
        source = first + math.ceil((local + Fraction(1, 2)) * ratio) - 1
        evidence = track["frames"].get(str(source))
        if evidence is not None:
            visible.append((local, evidence))
    if not visible:
        raise SurfaceUnavailable("surface has no visible delivery frames")
    local, evidence = visible[min(len(visible)-1, int(len(visible)*fraction))]
    if evidence["state"] != "TRACKED" or evidence.get("occluded"):
        raise SurfaceUnavailable("sample is lost or foreground obstructs visible lettering")
    sw, sh = track["source_size"]
    width, height = (timeline["canvas"][k] for k in ("width", "height"))
    scale = (min if clip["fit"] == "contain" else max)(width/sw, height/sh)
    # The renderer scales before symmetric padding/cropping with a one-pixel
    # integer rounding allowance. Leaving the delivered canvas makes the read unsafe.
    x_offset, y_offset = (width-sw*scale)/2, (height-sh*scale)/2
    quad = [(x*scale+x_offset, y*scale+y_offset) for x, y in evidence["quad"]]
    if any(not (0 <= x < width and 0 <= y < height) for x, y in quad):
        raise SurfaceUnavailable("surface is cropped by the delivery canvas")
    return clip["timeline_in"] + local, delivery_fps, quad, track["plane"]


def rectify(video, receipt, key, fraction, out, *, deadline=None):
    import cv2
    import numpy as np
    from core.procs import run_bounded

    tick, fps, quad, plane = placement(*receipt, key, fraction)
    # Select by decoded frame index, avoiding timestamp-based seek ambiguity.
    run_bounded(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", video, "-vf",
                 f"select=eq(n\\,{tick})", "-frames:v", "1", "-threads:v", "1", str(out)],
                timeout_s=60, deadline=deadline, operation="textcheck.surface_frame", check=True)
    frame = cv2.imread(str(out))
    if frame is None:
        raise SurfaceUnavailable("cannot decode the selected delivery frame")
    w, h = plane
    scale = min(2, 1400 / max(w, h))
    w, h = round(w*scale), round(h*scale)
    corners = np.float32([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]])
    matrix = cv2.getPerspectiveTransform(np.float32(quad), corners)
    result = cv2.warpPerspective(frame, matrix, (w, h), flags=cv2.INTER_CUBIC)
    if not cv2.imwrite(str(out), result):
        raise SurfaceUnavailable("cannot write rectified delivery surface")
    return out, float(tick/fps)
