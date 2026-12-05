"""Creative surface intent and late binding to approved semantic localization."""
import math
import re

from core.fileops import sha256_file


def validate_intents(rows, duration):
    if not isinstance(rows, list) or len(rows) > 3:
        raise ValueError("At most three surface text intents per shot")
    seen = set()
    fields = {"surface_id", "text", "target_object", "target_surface", "font", "material",
              "align", "color", "start_s", "end_s", "fact_ids"}
    for row in rows:
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError("Surface intent requires copy, target, appearance and timing; coordinates are measured later")
        key = row["surface_id"]
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", key) or key in seen:
            raise ValueError("Surface intent needs unique surface IDs")
        seen.add(key)
        for name in ("text", "target_object", "target_surface"):
            value = row[name]
            if not isinstance(value, str) or not value.strip() or len(value) > 120 or any(ord(c)<32 for c in value):
                raise ValueError("Invalid surface " + name)
        if (row["font"] != "configured" or row["material"] not in ("printed", "painted", "distressed")
                or row["align"] not in ("left", "center", "right") or not isinstance(row["color"], str)
                or not re.fullmatch(r"#[0-9a-fA-F]{6}", row["color"])):
            raise ValueError("Unsupported surface font, material, alignment or colour")
        a, b = row["start_s"], row["end_s"]
        if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (a, b))
                or not 0 <= a < b <= duration):
            raise ValueError("Surface visibility must fit the shot")
        if not isinstance(row["fact_ids"], list) or any(not isinstance(v, str) for v in row["fact_ids"]):
            raise ValueError("Invalid surface fact IDs")
    return rows


def bare_surface_cue(rows):
    return " ".join(f"Keep the {row['target_surface']} of the {row['target_object']} "
                    "visible, planar, well lit and free of lettering." for row in rows)


def _face(mask):
    import cv2
    import numpy as np
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    polygon = cv2.approxPolyDP(contour, .025*cv2.arcLength(contour, True), True)
    if len(polygon) != 4 or not cv2.isContourConvex(polygon) or cv2.contourArea(polygon) < 500:
        return None
    area = np.zeros(mask.shape, np.uint8)
    cv2.fillConvexPoly(area, polygon, 1)
    support = np.count_nonzero(mask & area.astype(bool)) / np.count_nonzero(mask | area.astype(bool))
    if support < .87:
        return None
    points = polygon.reshape((4, 2))
    # Keep object orientation via the planar tracker after this reference; reject
    # near-vertical or ambiguous reference faces rather than rotate their lettering.
    top = sorted(sorted(points.tolist(), key=lambda p:p[1])[:2])
    bottom = sorted(sorted(points.tolist(), key=lambda p:p[1])[2:])
    quad = np.float32([top[0], top[1], bottom[1], bottom[0]])
    if not cv2.isContourConvex(quad) or min(np.linalg.norm(quad-np.roll(quad, 1, axis=0),axis=1)) < 14:
        return None
    return quad


def _rle(mask):
    import numpy as np
    bits = np.r_[False, mask.ravel(order="F"), ~mask[-1,-1]]
    changes = np.flatnonzero(bits[1:] != bits[:-1])
    return " ".join(str(int(n)) for n in np.diff(np.r_[0, changes]))


def resolve(path, source_sha, rows, manifest, font, source_in, delivery_fps, deadline):
    """Resolve planned targets only from same-byte, locked semantic mask evidence."""
    import cv2
    from pathlib import Path
    from semantic.repair import load_layers
    from semantic.tracking import tracking_manifest
    from rendering.environmental import validate
    from rendering.environmental.glyphs import TextLayer
    from rendering.rational import seconds_to_ticks
    source_in = float(seconds_to_ticks(source_in, delivery_fps) / delivery_fps)

    if not manifest or not font or sha256_file(Path(path)) != source_sha:
        raise ValueError("NOT_VERIFIED: environmental text requires source-bound semantic masks and an approved font")
    manifest_path = Path(manifest["path"])
    if sha256_file(manifest_path) != manifest["sha256"]:
        raise ValueError("NOT_VERIFIED: surface semantic manifest hash differs")
    layers = load_layers(manifest_path)
    capture = cv2.VideoCapture(str(path))
    try:
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = capture.get(cv2.CAP_PROP_FPS)
    finally:
        capture.release()
    if not (0 < count <= 1200 and 0 < width*height <= 1920*1080 and fps > 0):
        raise ValueError("NOT_VERIFIED: source geometry outside environmental text support")
    bound = dict(source_sha256=source_sha, width=width, height=height, fps=fps, frame_count=count)
    font_sha = sha256_file(Path(font))
    result = []
    for row in rows:
        if deadline:
            deadline.admit("creative.surface_localization", min_s=.05)
        matching = [layer for layer in layers if layer.locked and layer.masks.binding is not None
                    and layer.metadata.get("target_object", "").casefold() == row["target_object"].casefold()
                    and layer.metadata.get("target_surface", "").casefold() == row["target_surface"].casefold()]
        if len(matching) != 1:
            raise ValueError("NOT_VERIFIED: no unique localized planar surface for " + row["surface_id"])
        layer = matching[0]
        layer.masks.binding.check(**bound)
        foreground = [other for other in layers if other.metadata.get("occludes") == layer.tracking_id]
        for other in foreground:
            if not other.locked or other.masks.binding is None:
                raise ValueError("NOT_VERIFIED: occlusion mask has no trusted source binding")
            other.masks.binding.check(**bound)
        first = max(0, math.ceil((source_in + row["start_s"])*fps - 1e-7))
        stop = min(count, math.ceil((source_in + row["end_s"])*fps - 1e-7))
        if stop <= first:
            raise ValueError("NOT_VERIFIED: tracked lettering lies outside the selected trim")
        obs = tracking_manifest(layer, fps)
        faces = {i: _face(layer.masks.frame(i)) if obs[i].state == "tracked" else None for i in range(first,stop)}
        candidates = [i for i, q in faces.items() if q is not None]
        if not candidates:
            raise ValueError("NOT_VERIFIED: masks do not establish a tracked quadrilateral for " + row["surface_id"])
        reference = candidates[0]
        quad = faces[reference]
        w = min(900, max(32, round(min(math.dist(quad[0],quad[1]),math.dist(quad[2],quad[3])))))
        h = min(500, max(32, round(min(math.dist(quad[1],quad[2]),math.dist(quad[3],quad[0])))))
        # Choose the largest fitting size within the creative placement, never stretch glyphs.
        size = min(120, round(h*.48))
        while size >= 8:
            try:
                TextLayer(row["text"], font, size, (0,0,0), (w,h), row["align"])
                break
            except ValueError:
                size -= 1
        if size < 8:
            raise ValueError("NOT_VERIFIED: exact surface copy does not fit")
        spec = {k:row[k] for k in ("text","surface_id","fact_ids","material","align","color")}
        spec.update(font_sha256=font_sha, source_sha256=source_sha, reference_frame=reference,
                    quad=quad.tolist(), plane=[w,h], font_size=size, visibility=[first,stop],
                    tracking={str(i):q.tolist() if q is not None else None for i,q in faces.items()})
        if foreground:
            import numpy as np
            spec["occlusion"] = {"source_sha256":source_sha,"frames":{
                str(i):_rle(np.logical_or.reduce([item.masks.frame(i) for item in foreground]))
                for i in range(first,stop)}}
        result.append(validate(spec, asset_sha=source_sha, font_sha=font_sha))
    return result
