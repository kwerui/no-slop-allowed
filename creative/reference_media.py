"""Bounded, deterministic observations of legally admitted reference media."""
from __future__ import annotations

import re

from .media import offload

FORMATS = {'image/jpeg':'jpeg_pipe', 'image/png':'png_pipe', 'image/webp':'webp_pipe',
           'video/webm':'matroska', 'video/mp4':'mov', 'video/ogg':'ogg',
           'audio/ogg':'ogg', 'audio/mpeg':'mp3', 'audio/wav':'wav'}


def analyze(path, mime, *, deadline):
    import cv2
    import numpy as np
    from core.procs import run_bounded
    from rendering.tools import require_tool
    from rendering.rhythm.features import analyze_scene_visuals
    from vision.media import detect_shots
    from vision.physics import track_frame_pair, fit_similarity

    ffmpeg = require_tool('ffmpeg')
    base = [ffmpeg,'-nostdin','-protocol_whitelist','file,pipe','-threads','1','-max_pixels','3686400',
            '-f',FORMATS[mime],'-i',str(path)]
    details = {}
    tools = {}
    streams = {'visual':'unavailable','audio':'unavailable'}
    def note(name, instruction, observation, metrics, component, *, interval=None, inferred=False):
        tools[name] = instruction
        details[name] = {'basis':'inferred' if inferred else 'observed', 'observation':observation,
                         'metrics':metrics, 'components':component, 'timecode_s':interval,
                         'timecode_basis':(metrics.get('timebase','decoded_video_pts')
                                           if interval is not None else None)}

    if not mime.startswith('audio/'):
        decoded = run_bounded([*base,'-t','4','-an','-filter_threads','1','-vf',
            r"select=isnan(prev_selected_t)+gte(t-prev_selected_t\,0.25),scale=160:90,showinfo",
            '-frames:v','16','-fps_mode','passthrough','-threads','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],
            deadline=deadline,timeout_s=5,max_capture=800_000)
        size = 160*90*3
        if not decoded.ok or not decoded.reaped or not decoded.stdout or len(decoded.stdout)%size:
            raise ValueError('Reference frames could not be decoded')
        frames = np.frombuffer(decoded.stdout,dtype=np.uint8).reshape(-1,90,160,3)
        times = [float(s) for s in re.findall(rb'\bpts_time:(-?\d+(?:\.\d+)?)\s',decoded.stderr)]
        timed = len(times)==len(frames) and all(b>a for a,b in zip(times,times[1:]))
        first_interval = [times[0],times[0]] if timed and mime.startswith('video/') else None
        streams['visual'] = 'sampled'
        first = frames[0]
        luma = cv2.cvtColor(first,cv2.COLOR_RGB2GRAY)
        spread = np.percentile(luma,[10,90])
        edges = np.abs(cv2.Laplacian(luma,cv2.CV_32F))
        if edges.sum() > 0:
            y,x = np.indices(edges.shape)
            px,py = float((x*edges).sum()/edges.sum()/159),float((y*edges).sum()/edges.sum()/89)
            note('edge-layout',f'Place the strongest surface detail near {px:.0%} across and {py:.0%} down the frame. Reduce competing edge detail around it.',
                 'Edge-energy center in the opening sampled frame. It is not a subject detection.',
                 {'edge_center_x':round(px,3),'edge_center_y':round(py,3)},['focus','camera_position','composition'],
                 interval=first_interval)
        # Uneven high-frequency contrast supports a focus cue, but cannot identify lens optics.
        tiles = edges.reshape(3,30,4,40).mean(axis=(1,3))
        strongest = int(np.argmax(tiles))
        tile_peak, tile_median = float(tiles.max()), float(np.median(tiles))
        if tile_peak > max(1.5,2.5*tile_median):
            horizontal = ('left edge','left center','right center','right edge')[strongest%4]
            vertical = ('upper','middle','lower')[strongest//4]
            note('focus-separation',f'Keep the intended detail crisp in the {vertical} {horizontal}. Use quieter surrounding planes to separate it.',
                 'High-frequency contrast is concentrated in one portion of the opening frame. Texture and optical blur cannot be separated from this evidence.',
                 {'tile_peak':round(tile_peak,3),'tile_median':round(tile_median,3)},['focus','depth_of_field'],
                 interval=first_interval,inferred=True)
        rgb = np.median(first.reshape(-1,3),axis=0).astype(int).tolist()
        density = analyze_scene_visuals([cv2.cvtColor(first,cv2.COLOR_RGB2BGR)],0)
        tone = ('a broad separation between shadow and highlights' if spread[1]-spread[0]>=95
                else 'restrained separation between shadow and highlights')
        note('light-texture',f'Use {tone}. Preserve small material edges inside that range.',
             'Opening sample luma percentiles and edge complexity. Light placement and grading process are unknown.',
             {'luma_p10':int(spread[0]),'luma_p90':int(spread[1]),'edge_complexity':round(density['complexity'],3)},
             ['lighting','dynamic_lighting','materials_and_textures'],interval=first_interval)
        if max(rgb)-min(rgb)>12:
            color = '#'+''.join(f'{c:02x}' for c in rgb)
            note('palette',f'Use {color} as an environmental midtone while preserving the approved product color.',
                 'Median decoded RGB color from the opening sample. It does not identify the grade or illuminant.',
                 {'median_rgb':rgb},['color_palette','visual_style','atmosphere'],interval=first_interval)
        if timed and len(frames)>1:
            shots = detect_shots(frames,times,list(range(len(frames))))
            last = shots[0].end_frame
            shifts = []
            center = np.array([80.,45.])
            gray_frames = [cv2.cvtColor(frame,cv2.COLOR_RGB2GRAY) for frame in frames[:last+1]]
            for previous,current in zip(gray_frames,gray_frames[1:]):
                points,moved,_ = track_frame_pair(previous,current)
                if len(points)>=18:
                    model,inliers = fit_similarity(points,moved,184)
                    if model is not None and float(inliers.mean())>=.65:
                        shifts.append(center@model[:,:2].T+model[:,2]-center)
            if len(shifts)>=max(2,.65*last):
                vectors = np.stack(shifts)
                dx,dy = vectors.sum(axis=0)
                axis = ('right' if dx>0 else 'left') if abs(dx)>abs(dy) else ('down' if dy>0 else 'up')
                denominator = float(np.linalg.norm(vectors,axis=1).sum())
                coherence = float(np.linalg.norm([dx,dy]))/denominator if denominator else 0.
                if coherence>=.8 and (abs(dx)>5 or abs(dy)>4):
                    note('screen-drift',f'Let the background drift {axis} across the frame while protecting the subject in the composition.',
                         'Dominant screen translation from adjacent feature correspondences. Pan, tracking subject and physical camera movement are unresolved.',
                         {'dx_px':round(float(dx),2),'dy_px':round(float(dy),2),
                          'qualified_pairs':len(shifts),'total_pairs':last,'direction_coherence':round(coherence,3)},
                         ['camera_trajectory','camera_speed','environmental_movement'],
                         interval=[times[0],times[last]],inferred=True)
            if len(shots)>1:
                prev,cut = shots[0].end_frame,shots[1].start_frame
                note('edit-contrast','Use a motivated cut between views with a clear change in framing and tonal distribution.',
                     'Abrupt image change bracketed by adjacent samples. The exact cut time and transition type are unverified.',
                     {'sample_interval_s':round(times[cut]-times[prev],3),'abrupt_changes_in_sample':len(shots)-1},
                     ['transition_preparation','visual_continuity'],interval=[times[prev],times[cut]],inferred=True)
    if not mime.startswith('image/'):
        audio = run_bounded([*base,'-vn','-map','0:a:0','-t','4','-ac','1','-ar','8000','-f','s16le','pipe:1'],
                            deadline=deadline,timeout_s=5,max_capture=70_000)
        if audio.ok and audio.reaped and len(audio.stdout)>=1600 and len(audio.stdout)%2==0:
            signal = np.frombuffer(audio.stdout,dtype='<i2').astype(np.float32)/32768
            windows = signal[:len(signal)//800*800].reshape(-1,800)
            energy = np.sqrt(np.mean(windows**2,axis=1))
            peak = int(np.argmax(energy))
            floor = float(np.median(energy))
            streams['audio'] = 'sampled'
            if energy[peak]>max(.008,2.5*floor):
                note('audio-accent','Leave headroom in the background and place one audible accent at the visible point of contact. Let it decay before the next beat.',
                     'A 100 ms energy peak relative to the median decoded audio window. Sound source and picture sync are unverified.',
                     {'peak_rms':round(float(energy[peak]),4),'median_rms':round(floor,4),
                      'timebase':'decoded_audio_sample_offset'},
                     ['sound_design','audio_synchronization'],interval=[peak/10,(peak+1)/10])
    if not tools:
        raise ValueError('No trustworthy reference technique could be extracted')
    return {'techniques':tools,'technique_evidence':details,'streams':streams,'sample_limit_s':4,
            'unknown':['physical focal length','camera height/position','lighting rig','grading process',
                       'physical camera vs subject motion','audio source identity']}


async def observations(path, mime, deadline):
    return await offload(analyze, deadline=deadline, operation='creative.research.reference.decode',
                         max_s=12, pass_deadline=True, path=path, mime=mime)
