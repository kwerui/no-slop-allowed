"""Read-only offline audit; bounded sequential decoding, no providers or generation.
Run from repository root. Writes JSON and small JPEG contact sheets under docs/recovery/critical.
Every subprocess has a timeout; threads=1; each input is capped at 25 seconds/900 frames.
"""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[4]
DEST = ROOT / 'docs/recovery/critical'
EVIDENCE = DEST / 'evidence'
cv2.setNumThreads(1)


def run(args, timeout=50):
    return subprocess.run(args, capture_output=True, timeout=timeout)


def intervals(mask, fps, min_s=0):
    arr = np.concatenate(([False], mask, [False])).astype(np.int8)
    edges = np.diff(arr)
    starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
    return [{'start_s': round(a / fps, 4), 'end_s': round(b / fps, 4), 'duration_s': round((b-a)/fps, 4)}
            for a, b in zip(starts, ends) if (b-a)/fps >= min_s]


def pct(values):
    return {k: round(float(v), 6) for k, v in zip(('min','p10','median','p90','p99','max'), np.percentile(values, [0,10,50,90,99,100]))}


def db(value):
    return round(20 * math.log10(max(float(value), 1e-12)), 3)


def audit(path):
    probe = run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)])
    assert probe.returncode == 0, 'ffprobe failed'
    meta = json.loads(probe.stdout)
    v = next(s for s in meta['streams'] if s['codec_type'] == 'video')
    audios = [s for s in meta['streams'] if s['codec_type'] == 'audio']
    rate_num, rate_den = map(int, v['avg_frame_rate'].split('/'))
    fps = rate_num/rate_den
    duration = float(meta['format']['duration'])
    assert duration <= 25, 'Input exceeds bounded audit limit'
    width = 192
    height = round(width * v['height']/v['width']/2)*2
    decode = run(['ffmpeg','-v','error','-xerror','-threads','1','-i',str(path),'-t','25','-an','-sn',
                  '-vf',f'scale={width}:{height}','-filter_threads','1','-fps_mode','passthrough','-frames:v','900',
                  '-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
    assert decode.returncode == 0, decode.stderr.decode(errors='replace')
    frames = np.frombuffer(decode.stdout, dtype=np.uint8).reshape(-1,height,width,3)
    n = len(frames)
    assert n >= 2 and n == int(v['nb_frames']) and n < 900
    diffs = np.abs(frames[1:].astype(np.int16)-frames[:-1].astype(np.int16))
    mad = diffs.mean(axis=(1,2,3))
    exact = (diffs == 0).all(axis=(1,2,3))
    fraction_changed = (diffs.max(axis=3)>3).mean(axis=(1,2))
    # Independent hard-cut candidates. At least 0.25s apart; not derived from plan.
    cuts=[]
    for idx in np.where(mad > 12)[0]+1:
        if not cuts or (idx-cuts[-1])/fps >= .25:
            cuts.append(int(idx))
    noncut = np.ones(n-1,dtype=bool)
    for cut in cuts:
        noncut[cut-1] = False
    bounds=[0,*cuts,n]
    luma = .2126*frames[:,:,:,0]+.7152*frames[:,:,:,1]+.0722*frames[:,:,:,2]
    black = (luma.mean(axis=(1,2))<8) & ((luma<16).mean(axis=(1,2))>.98)
    trace_path=path.parent/'traces.json'
    trace=json.loads(trace_path.read_text(encoding='utf-8'))
    plan=next((s.get('outputs',{}).get('plan') for s in trace['steps'] if s.get('outputs',{}).get('plan')),None)
    board=next((s.get('inputs',{}).get('storyboard') for s in trace['steps'] if s.get('inputs',{}).get('storyboard')),None)
    shots=(plan or board)['shots']
    planned=[]; start=0
    for shot in shots:
        planned.append({'shot_id':shot['shot_id'],'start_s':round(start,4),'duration_s':shot['duration_s'],
                        'description':shot.get('description'), 'camera':shot.get('camera'), 'overlay':shot.get('on_screen_text','')})
        start+=shot['duration_s']
    observed=[]; sample_targets=[]
    for index,(a,b) in enumerate(zip(bounds,bounds[1:])):
        mid=(a+b)//2
        local=mad[a:b-1]
        image=frames[mid]
        y=luma[mid]
        observed.append({'shot_index':index+1,'start_s':round(a/fps,4),'end_s':round(b/fps,4),
                         'duration_s':round((b-a)/fps,4),'noncut_rgb_mad':pct(local),
                         'mean_luma_0_255':round(float(y.mean()),3),
                         'shadow_fraction_below_16':round(float((y<16).mean()),5),
                         'highlight_fraction_above_235':round(float((y>235).mean()),5),
                         'mean_rgb': [round(float(x),2) for x in image.mean(axis=(0,1))]})
        sample_targets.extend([min(b-1,a+round((b-a)*f)) for f in (.1,.5,.9)])
    # Full-resolution source seek for readable visual inspection, bounded 3 per detected shot.
    cap=cv2.VideoCapture(str(path)); thumbs=[]
    for idx in sample_targets:
        cap.set(cv2.CAP_PROP_POS_FRAMES,idx); ok,frame=cap.read(); assert ok
        im=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
        im.thumbnail((360,240)); thumbs.append((idx,im.copy()))
    cap.release()
    sheet=Image.new('RGB',(1080,280*((len(thumbs)+2)//3)), '#eeeeee'); draw=ImageDraw.Draw(sheet)
    for i,(idx,im) in enumerate(thumbs):
        x=(i%3)*360; y=(i//3)*280
        sheet.paste(im,(x,y)); draw.text((x+4,y+243),f'{path.parent.name} shot {i//3+1} | frame {idx} | {idx/fps:.3f}s',fill='black')
    sheet_path=EVIDENCE/f'03_{path.parent.name}_contact.jpg'; sheet.save(sheet_path,quality=77,optimize=True)
    audio={'listened':False,'perceptual_quality':None,'streams':[]}
    for s in audios:
        audio['streams'].append({k:s.get(k) for k in ('index','codec_name','sample_rate','channels','channel_layout','duration','start_time','bit_rate')})
    if audios:
        pcm=run(['ffmpeg','-v','error','-xerror','-threads','1','-i',str(path),'-t','25','-vn','-ac','2','-ar','16000','-f','f32le','pipe:1'])
        assert pcm.returncode == 0
        samples=np.frombuffer(pcm.stdout,dtype='<f4').reshape(-1,2)
        # 50ms RMS blocks combining channel energies, avoids downmix phase cancellation.
        size=800; windows=samples[:len(samples)//size*size].reshape(-1,size,2)
        rms=np.sqrt((windows.astype(np.float64)**2).mean(axis=(1,2)))
        rms_db=np.array([db(x) for x in rms])
        onset_indices=[]
        for i in np.where((np.diff(rms_db)>=3)&(rms_db[1:]>-35))[0]+1:
            if not onset_indices or i-onset_indices[-1]>=4:
                onset_indices.append(int(i))
        onset_times=[i*.05 for i in onset_indices]
        loud=run(['ffmpeg','-hide_banner','-nostats','-threads','1','-i',str(path),'-t','25','-vn','-af',
                  'loudnorm=I=-14:TP=-1:LRA=11:print_format=json','-filter_threads','1','-f','null','-'])
        assert loud.returncode == 0
        log=loud.stderr.decode(errors='replace'); raw=log[log.rfind('{'):log.rfind('}')+1]; lm=json.loads(raw)
        audio.update({'decode_returncode':pcm.returncode,'decode_errors':pcm.stderr.decode(errors='replace'),
                      'decoded_samples_per_channel':len(samples),'decoded_duration_s':round(len(samples)/16000,4),
                      'combined_channel_rms_dbfs':db(np.sqrt((samples.astype(np.float64)**2).mean())),
                      'sample_peak_dbfs':db(np.max(np.abs(samples))),
                      'rms_50ms_dbfs':pct(rms_db),'silence_below_minus_50_dbfs_fraction':round(float((rms_db<-50).mean()),6),
                      'silence_intervals_min_100ms':intervals(rms_db<-50,20,.1),
                      'input_loudness':{k:float(lm[k]) for k in ('input_i','input_tp','input_lra','input_thresh')},
                      'amplitude_rise_times_s':onset_times,
                      'cut_to_nearest_amplitude_rise_s':[round(min((abs(c/fps-t) for t in onset_times),default=25),3) for c in cuts],
                      'sync_measurement_note':'Amplitude rises are not verified beats or semantic sync; no auditory inspection.'})
    visual_reports=[s.get('outputs',{}).get('report',{}) for s in trace['steps'] if s['name']=='measure_visual']
    brief_name='louis-vuitton' if path.parent.name.startswith('louis-vuitton') else 'no-slop-allowed' if path.parent.name.startswith('no-slop-allowed') else 'drake'
    return {'id':path.parent.name,'brief_path':f'briefs/hidden/{brief_name}.md','video_path':path.relative_to(ROOT).as_posix(),
            'video_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size,
            'trace_path':trace_path.relative_to(ROOT).as_posix(),'trace_sha256':hashlib.sha256(trace_path.read_bytes()).hexdigest(),
            'container_duration_s':duration,'video_stream':{k:v.get(k) for k in ('codec_name','pix_fmt','width','height','r_frame_rate','avg_frame_rate','nb_frames','duration','start_time')},
            'integrity':{'ffprobe_returncode':probe.returncode,'ffmpeg_decode_returncode':decode.returncode,'decoded_video_frames':n,'decode_errors':decode.stderr.decode(errors='replace')},
            'planned_shots':planned,'observed_shots':observed,'cut_times_s':[round(c/fps,4) for c in cuts],
            'motion':{'sample_width':width,'sample_height':height,'adjacent_pairs':n-1,'exact_duplicate_pair_ratio':round(float(exact.mean()),6),
                      'near_duplicate_pair_ratio_rgb_mad_lt_0_1':round(float((mad<.1).mean()),6),
                      'noncut_near_duplicate_pair_ratio_rgb_mad_lt_0_1':round(float((mad[noncut]<.1).mean()),6),
                      'all_pair_rgb_mad':pct(mad),'noncut_rgb_mad':pct(mad[noncut]),'changed_pixel_fraction_above_3':pct(fraction_changed[noncut]),
                      'threshold_sensitivity_noncut_ratio':{str(t):round(float((mad[noncut]<t).mean()),6) for t in (.05,.1,.5,1.4025)},
                      'near_static_pair_intervals_min_500ms':intervals(mad<.1,fps,.5)},
            'black_frames':{'count':int(black.sum()),'intervals':intervals(black,fps)},'audio':audio,
            'contact_sheet':sheet_path.relative_to(ROOT).as_posix(),
            'inspection':{'visual':'contact sheets, three full-source seeks per independently detected shot','heard':False,'full_playback':False,
                          'representative_frame_times_s':[round(idx/fps,4) for idx in sample_targets]},
            'internal':{'source_kind':trace.get('source_kind'),'final':trace.get('final'),
                        'visual_checks':[r.get('checks',[]) for r in visual_reports],
                        'semantic_reports':[{k:r.get(k) for k in ('brief_coverage','engagement','notes')}
                          for s in trace['steps'] if s['name']=='measure_semantic'
                          for r in [s.get('outputs',{}).get('report')] if r is not None]}}


EVIDENCE.mkdir(parents=True,exist_ok=True)
data={'schema_version':'unflat.independent-video-baseline/1','baseline_sha':'8af2b9faed9efc7d3626ee6f505db953b5022a79',
      'audit_date':'2026-12-01','analysis_limits':{'sequential':True,'ffmpeg_threads':1,'max_seconds_per_input':25,'subprocess_timeout_s':50,
      'paid_calls':0,'new_generation':False,'audio_listened':False,'professional_reference_media_compared':False},
      'tool_versions':{'python':sys.version.split()[0],'opencv':cv2.__version__,'numpy':np.__version__,
                       'ffmpeg':run(['ffmpeg','-version']).stdout.decode(errors='replace').splitlines()[0]},
      'source_inventory':{'competition_mp4_count':6,'competition_trace_count':6,'original_keyframes_available':False,
                          'original_provider_clips_available':False,'standalone_competition_asset_manifests_available':False,
                          'embedded_storyboards_available_for_renderer_only_traces':True,
                          'other_media':'frontend/tests/fixtures and outputs/semantic-demo are editing fixtures, not authenticated competition sources'},
      'videos':[]}
for video in sorted((ROOT/'outputs').glob('*/final.mp4')):
    print('Auditing',video.parent.name,flush=True)
    data['videos'].append(audit(video))
assert len(data['videos'])==6
review_file=EVIDENCE/'03_review.json'
if review_file.exists():
    data['independent_review']=json.loads(review_file.read_text(encoding='utf-8'))
destination=DEST/'video_baseline.json'; destination.write_text(json.dumps(data,indent=2,ensure_ascii=True)+'\n',encoding='utf-8')
print('Wrote',destination,flush=True)
