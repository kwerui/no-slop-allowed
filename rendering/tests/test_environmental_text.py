import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from core.procs import BoundedWriter
from rendering import render_storyboard
from rendering.assets import sha256_file
from rendering.environmental import Surface, validate
from rendering.errors import CompileError
from rendering.tools import require_tool

WIDTH, HEIGHT, FPS, COUNT = 400, 240, 12, 24
PLANE = (270, 125)
CASES = ("wood", "key", "packaging", "occlusion", "lost")


def fixtures(case):
    rng = np.random.default_rng(22)
    colors = {"wood": (80, 153, 196), "key": (188, 210, 239), "packaging": (170, 213, 203)}
    color = np.asarray(colors.get(case, colors["wood"]))
    plane = np.broadcast_to(color, (PLANE[1], PLANE[0], 3)).astype(np.float32).copy()
    plane += rng.normal(0, 5, plane.shape[:2])[..., None]
    if case in ("wood", "occlusion", "lost"):
        plane += (9*np.sin(np.arange(PLANE[1])/2))[:, None, None]
    plane = plane.clip(0,255).astype(np.uint8)
    cv2.rectangle(plane,(2,2),(267,122),(66,80,91),2)
    if case == "key":
        cv2.circle(plane,(22,26),9,(60,82,94),5)
        cv2.rectangle(plane,(236,85),(260,110),(110,130,168),2)
    if case == "packaging":
        cv2.rectangle(plane,(1,87),(269,123),(120,169,155),-1)
        cv2.line(plane,(233,8),(260,33),(51,108,85),4)
    for _ in range(95):
        x, y = rng.integers([5,5],[263,121])
        cv2.circle(plane,(int(x),int(y)),int(rng.integers(1,4)),(55,80,92),-1)
    for i in range(COUNT):
        q=np.float32([[34+i*1.9,52],[338-i*.2,40+i*.85],[341-i*.6,164+i*.7],[47+i*1.1,183]])
        transform=cv2.getPerspectiveTransform(np.float32([[0,0],[269,0],[269,124],[0,124]]),q)
        raw=cv2.warpPerspective(plane,transform,(WIDTH,HEIGHT),borderValue=(31,35,39))
        mask=np.zeros((HEIGHT,WIDTH), bool)
        if case=="occlusion" and 7<=i<=17:
            x=75+13*(i-7)
            mask[39:200,x:x+50]=True
            raw[mask]=(181,89,63)
        if case=="lost" and i>=16:
            raw[:]=(31,35,39)
        yield raw,q,mask


def _rle(mask):
    bits = np.r_[False, mask.ravel(order="F"), ~mask[-1,-1]]
    indices = np.flatnonzero(bits[1:]!=bits[:-1])
    return " ".join(str(int(n)) for n in np.diff(np.r_[0, indices]))


def specification(case, font, source_sha="a"*64):
    first = next(fixtures(case))
    spec = {"text": {"wood": "NORTH PIER", "key": "HГ”TEL 27", "packaging": "FIELD NOTES"}.get(case, "NORTH PIER"),
            "source_sha256": source_sha, "font_sha256": sha256_file(Path(font)),
            "reference_frame": 0, "quad": first[1].tolist(), "plane": list(PLANE), "visibility": [0,COUNT],
            "color": "#172633", "font_size": 29, "material": "distressed" if case=="wood" else "printed"}
    if case=="occlusion":
        spec["occlusion"]={"source_sha256":source_sha,"frames":{str(i):_rle(mask)
                                for i,(_,_,mask) in enumerate(fixtures(case))}}
    return spec


def write_source(path, case):
    cmd=[require_tool("ffmpeg"),"-v","error","-f","rawvideo","-pixel_format","bgr24","-video_size",
         f"{WIDTH}x{HEIGHT}","-framerate",str(FPS),"-i","pipe:0","-c:v","libx264","-threads:v","2",
         "-crf","13","-pix_fmt","yuv420p",str(path)]
    writer=BoundedWriter(cmd,timeout_s=25)
    for frame,_,_ in fixtures(case):
        writer.write(frame.tobytes())
    writer.close()
    return path


@pytest.fixture
def font():
    from creative import _font
    result = _font()
    if not result:
        pytest.skip("local font unavailable")
    return result


@pytest.mark.parametrize("case", CASES)
def test_surface_tracks_and_changes_only_glyph_pixels(case, font):
    spec=validate(specification(case,font))
    surface=Surface(spec,font,next(fixtures(case))[0])
    for i,(frame, quad, mask) in enumerate(fixtures(case)):
        altered,evidence=surface.apply(frame,i)
        if case=="lost" and i>=16:
            assert evidence == {"state":"LOST"}
            assert np.array_equal(altered,frame)
            continue
        assert evidence["state"]=="TRACKED", (case,i)
        assert np.max(np.abs(np.asarray(evidence["quad"])-quad)) < 10, (case,i,evidence)
        changed=np.any(altered!=frame,axis=-1)
        assert 150 < changed.sum() < 4500
        assert not changed[mask].any()
        assert not changed[:40].any()


def test_geometry_hash_and_mask_binding(font):
    spec=specification("occlusion",font)
    with pytest.raises(CompileError,match="differs"):
        validate(spec,asset_sha="b"*64)
    spec["occlusion"]["frames"].pop("7")
    with pytest.raises(CompileError,match="cover"):
        validate(spec)


def test_real_render_uses_source_frames_with_trim_and_different_delivery_rate(tmp_path,font):
    source=write_source(tmp_path/"wood.mp4","wood")
    sha=sha256_file(source)
    spec=specification("wood",font,sha)
    spec["visibility"]=[5,22]
    board={"output":{"width":WIDTH,"height":HEIGHT,"fps":24},
           "shots":[{"shot_id":"wood","asset_id":"source","duration_s":1,"source_in_s":.5,
                     "environmental_text":spec}],"audio":{"on_missing":"silence"}}
    assets={"assets":[{"asset_id":"source","kind":"video","uri":str(source),"sha256":sha}]}
    artifact=render_storyboard(storyboard=board,assets=assets,assets_base_dir=tmp_path,
                              out_dir=tmp_path/"render",typography={"font_file":font},timeout_s=70)
    assert artifact.qc["technical_pass"] and artifact.frames==24
    timeline=json.loads(Path(artifact.reports["timeline"]).read_text())
    assert timeline["video_track"][0]["environmental_text"]["text"]=="NORTH PIER"
    assert timeline["video_track"][0]["source_in_ticks"]==12
    assert sha256_file(source)==sha
