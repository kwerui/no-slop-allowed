"""Verify direct media measurements on a known translated image and an abrupt cut."""
import asyncio
import subprocess

from PIL import Image
import numpy as np

from core.deadline import Deadline
from creative.reference_media import observations


def test_motion_and_cut_report_estimates_and_real_sample_bounds(tmp_path):
    rng = np.random.default_rng(4)
    tiles = rng.integers(15,85,(18,32),dtype=np.uint8)
    texture = np.repeat(np.repeat(tiles,5,axis=0),5,axis=1)
    original = np.stack([texture,texture,texture],axis=-1)
    after = np.full(original.shape,[235,225,55],dtype=np.uint8)
    for frame in range(40):
        pixels = np.roll(original,frame,axis=1) if frame<20 else after
        Image.fromarray(pixels).save(tmp_path/f'source-{frame:02}.png')
    path = tmp_path/'motion.mp4'
    subprocess.run(['ffmpeg','-v','error','-framerate','10','-i',str(tmp_path/'source-%02d.png'),
                    '-threads','1','-c:v','libx264','-pix_fmt','yuv420p',str(path)],check=True,timeout=15)
    evidence = asyncio.run(observations(path,'video/mp4',Deadline.after(15)))
    motion = evidence['technique_evidence']['screen-drift']
    assert motion['basis']=='inferred' and motion['metrics']['dx_px'] > 10
    assert 'right' in evidence['techniques']['screen-drift']
    cut = evidence['technique_evidence']['edit-contrast']
    assert cut['basis']=='inferred' and cut['timecode_s'][0] < 2 < cut['timecode_s'][1]
    assert cut['timecode_basis']=='decoded_video_pts'
    assert 'physical focal length' in evidence['unknown']
    assert evidence['streams']['audio']=='unavailable'
