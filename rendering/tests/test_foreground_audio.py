"""Foreground mix measurements on decoded local clips, with real native export."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
from types import SimpleNamespace
import time

import numpy as np
import pytest

from rendering import render_storyboard
from rendering.assets import sha256_file
from rendering.editor_adapter import compose
from rendering.tools import require_tool, run


def _ffmpeg(*args):
    result = run([require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y', *map(str, args)], timeout=20)
    assert result.returncode == 0, result.stderr
    return result.stdout


def _fixture(tmp_path):
    music = tmp_path / 'music.wav'
    _ffmpeg('-f', 'lavfi', '-i', 'aevalsrc=0.20*sin(2*PI*331*t):s=48000:d=4', music)
    for asset, freq, start, end, color in [('a', 719, .5, .95, 'white'), ('b', 1091, .35, 1.35, 'red')]:
        _ffmpeg('-f', 'lavfi', '-i',
            f"color=black:s=160x90:r=20:d=2,drawbox=color={color}:t=fill:enable='between(t,{start},{end})'",
            '-f', 'lavfi', '-i', f"aevalsrc=0.28*sin(2*PI*{freq}*t)*between(t\\,{start}\\,{end}):s=48000:d=2",
            '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', tmp_path / f'{asset}.mp4')
    paths = {'music': music, **{key: tmp_path / f'{key}.mp4' for key in ('a', 'b')}}
    hashes = {key: sha256_file(path) for key, path in paths.items()}
    assets = {'schema': '0.1', 'assets': [
        dict(asset_id=key, kind='audio' if key == 'music' else 'video', uri=str(path), sha256=hashes[key])
        for key, path in paths.items()]}
    board = {'output': {'width': 160, 'height': 90, 'fps': '20/1'}, 'shots': [
        {'shot_id': 'intro', 'duration_s': .5, 'graphic_card': True},
        {'shot_id': 'a', 'duration_s': 1, 'asset_id': 'a', 'source_in_s': .25,
         'foreground_audio': {'source_sha256': hashes['a']},
         'transition_handle_evidence': {'source_sha256': hashes['a'], 'evidence_ref': 'local-fixture',
                                        'usable_ranges_s': [[0, 2]]}},
        {'shot_id': 'b', 'duration_s': 1, 'asset_id': 'b', 'source_in_s': .25,
         'foreground_audio': {'source_sha256': hashes['b']},
         'transition_in': {'type': 'dissolve', 'duration_s': .25}},
        {'shot_id': 'outro', 'duration_s': .5, 'graphic_card': True}],
        'audio': {'music': {'asset_id': 'music', 'gain_db': -6, 'fade_in_s': 0, 'fade_out_s': 0}}}
    return board, assets, paths, hashes


def _samples(video, temporary):
    _ffmpeg('-i', video, '-map', '0:a:0', '-ac', 1, '-ar', 48000, '-f', 'f32le', temporary)
    return np.fromfile(temporary, dtype='<f4')


def _tone(signal, rate, start, end, freq):
    samples = signal[round(start*rate):round(end*rate)]
    times = np.arange(samples.size) / rate
    return float(2 * abs(np.dot(samples, np.exp(-2j*np.pi*freq*times))) / len(samples))


def _editor_project(timeline):
    layers = []
    for video in timeline['video_track']:
        aid = (video['asset'] or {}).get('asset_id')
        layer = dict(id=video['shot_id'], type='video' if aid else 'shape', visible=True, locked=False,
            start=video['timeline_in'], duration=video['duration_ticks'], volume=1,
            transform=dict(x=80, y=45, width=160, height=90, rotation=0), **{'in': video['source_in_ticks']})
        if aid:
            layer.update(assetId=aid, linkedGroupId='link-'+aid)
        else:
            layer['color'] = video['card']['background']
        if isinstance(video['transition_in'], dict):
            layer['opacityFadeIn'] = video['transition_in']['duration_ticks']
        layers.append(layer)
    for track in timeline['audio']['tracks']:
        aid = track['asset']['asset_id']
        track_layer = dict(id='audio-'+aid, type='audio', assetId=aid, visible=True, locked=False,
            start=track['timeline_in'], duration=track['duration_ticks'], volume=10**(track['gain_db']/20),
            fadeIn=track['fade_in_ticks'], fadeOut=track['fade_out_ticks'], loop=False,
            role='Music' if aid == 'music' else 'Original audio', sourceRole=track['role'],
            **{'in': track['source_in_ticks']})
        if aid != 'music':
            track_layer['linkedGroupId'] = 'link-'+aid
        layers.insert(0, track_layer)
    duck = timeline['audio']['ducking']
    return dict(schema='unflat.editor/1', width=160, height=90, fps=20, layers=layers,
                ducking=dict(duckDb=duck['duck_db'], ramp=duck['ramp_ticks']))


def _measure(video, temporary, *, compare_background):
    samples = _samples(video, temporary)
    got = {}
    for freq, start, end in [(719, .85, 1.08), (1091, 1.84, 2.1)]:
        fg = _tone(samples, 48000, start, end, freq)
        bed = _tone(samples, 48000, start, end, 331)
        got[str(freq)] = 20*np.log10(fg/bed)
        assert got[str(freq)] >= 15
    # First cue is at 0.50 in source, enters the cut at 0.75 after the trim.
    assert _tone(samples, 48000, .61, .70, 719) < .005
    assert _tone(samples, 48000, .79, .89, 719) > .04
    # Incoming cue begins inside the dissolve, after its own source trim.
    assert _tone(samples, 48000, 1.47, 1.55, 1091) < .005
    assert _tone(samples, 48000, 1.69, 1.75, 1091) > .025
    if compare_background:
        recovery = _tone(samples, 48000, 2.77, 2.93, 331)
        assert 20*np.log10(recovery / _tone(samples, 48000, .9, 1.1, 331)) >= 14
    peak_dbfs = float(20*np.log10(np.max(np.abs(samples))))
    assert peak_dbfs < -0.91
    got['sample_peak_dbfs'] = peak_dbfs
    # The picture flash and original audio onset must agree on both exports.
    from PIL import Image
    frame = temporary.with_suffix('.png')
    for time_s, visible in [(.7, False), (.8, True)]:
        _ffmpeg('-ss', time_s, '-i', video, '-frames:v', 1, frame)
        with Image.open(frame) as image:
            assert (image.getpixel((80,45))[0] > 200) is visible
    return got


def test_trim_dissolve_foreground_repair_and_native_export(tmp_path):
    board, assets, paths, hashes = _fixture(tmp_path)
    render = dict(storyboard=board, assets=assets, assets_base_dir=tmp_path, timeout_s=45,
                  loudness={'target_lufs': -16, 'true_peak_dbtp': -1.5})
    parent = render_storyboard(**render, out_dir=tmp_path/'production')
    assert parent.frames == 60 and parent.qc['technical_pass']
    timeline = json.loads(Path(parent.reports['timeline']).read_text(encoding='utf-8'))
    assert [(t['source_in_ticks'], t['duration_ticks'], t['fade_in_ticks'], t['fade_out_ticks'])
            for t in timeline['audio']['tracks'] if t['role'] == 'foreground'] == [(5, 25, 0, 5), (5, 20, 5, 0)]
    assert timeline['audio']['ducking']['intervals'] == [[10, 50]]
    production_db = _measure(parent.video_path, tmp_path/'production.f32', compare_background=True)
    revised = deepcopy(board)
    revised['audio']['music']['gain_db'] = -12
    child = render_storyboard(**{**render, 'storyboard': revised}, out_dir=tmp_path/'audio-repair',
        preserve_video_from={'uri': parent.video_path, 'sha256': parent.sha256, 'timeline': timeline,
                             'timeline_id': parent.timeline_id})
    assert child.qc['technical_pass'] and child.sha256 != parent.sha256
    hash_video = lambda movie: _ffmpeg('-i', movie, '-map', '0:v:0', '-c:v', 'copy', '-f', 'streamhash', '-')
    assert hash_video(child.video_path) == hash_video(parent.video_path)
    # Commit to a server-shaped saved editor graph and reopen the JSON before native export.
    p = tmp_path/'project.json'
    p.write_text(json.dumps({'editor': {'project': _editor_project(timeline)}}), encoding='utf-8')
    def verified(asset_id, expected=None):
        assert expected is None or expected == hashes[asset_id]
        path = paths[asset_id]
        return {'sha256': hashes[asset_id], 'mime': 'audio/wav' if asset_id == 'music' else 'video/mp4'}, path
    context = SimpleNamespace(verified_path=verified, settings={}, job={'timeout_s': 45, 'started': time.time()})
    native = compose(context=context, manifest=json.loads(p.read_text(encoding='utf-8')), workdir=tmp_path/'native',
                     progress=lambda *args, **kw: None, cancelled=lambda: False)['artifact']
    assert native['qc']['technical_pass'] and native['frames'] == parent.frames
    native_db = _measure(native['video_path'], tmp_path/'native.f32', compare_background=True)
    assert all(abs(production_db[k]-native_db[k]) < 1 for k in production_db)
    assert sha256_file(parent.video_path) == parent.sha256
    assert all(sha256_file(path) == hashes[aid] for aid, path in paths.items())
    (tmp_path/'mix-proof.json').write_text(json.dumps({'production_db': production_db, 'native_db': native_db,
        'frames': parent.frames, 'preserved_coded_video': hash_video(parent.video_path), 'source_sha256': hashes},
        indent=2), encoding='utf-8')


def test_native_audio_preserves_a_delayed_stream_and_rejects_a_truncated_track(tmp_path):
    from rendering.errors import CompileError

    media = tmp_path/'offset.mp4'
    _ffmpeg('-f','lavfi','-i','color=black:s=160x90:r=20:d=2',
        '-itsoffset','0.25','-f','lavfi','-i',r'aevalsrc=0.28*sin(2*PI*719*t)*between(t\,.25\,.55):s=48000:d=1.5',
        '-c:v','libx264','-threads','1','-c:a','aac',media)
    sha = sha256_file(media)
    shot = {'shot_id':'a','duration_s':1.5,'source_in_s':.1,'asset_id':'a',
            'foreground_audio':{'source_sha256':sha}}
    board = {'output':{'width':160,'height':90,'fps':'20/1'},'shots':[shot]}
    assets = {'schema':'0.1','assets':[dict(asset_id='a',kind='video',uri=str(media),sha256=sha)]}
    kwargs = dict(storyboard=board, assets=assets, assets_base_dir=tmp_path, timeout_s=20)
    cut = render_storyboard(**kwargs, out_dir=tmp_path/'offset')
    samples = _samples(cut.video_path,tmp_path/'offset.f32')
    # A cue at audio time .25 plays at source video time .50 and cut time .40.
    assert _tone(samples,48000,.30,.35,719) < .005
    assert _tone(samples,48000,.46,.51,719) > .10
    shot['duration_s'] = 1.85
    with pytest.raises(CompileError) as error:
        render_storyboard(**kwargs, out_dir=tmp_path/'truncated')
    assert any('aligned foreground audio' in issue for issue in error.value.details)


# ------------------------------------------------------------------ autonomous assessment: dialogue + delivered mix
def _source_wav(path, *, source, seconds, volume=1.0, delay_s=0.0):
    from rendering.tools import require_tool, run as run_tool
    chain = f'volume={volume}' + (f',adelay={round(delay_s * 1000)}:all=1' if delay_s else '')
    result = run_tool([require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                       source + f':r=24000:d={seconds}', '-af', chain + ',apad=whole_dur=5',
                       '-ac', '1', '-c:a', 'pcm_s16le', str(path)], timeout=30)
    assert result.returncode == 0, result.stderr


def _mix(path, *parts, seconds):
    from rendering.tools import require_tool, run as run_tool
    args = [require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y']
    for part in parts:
        args += ['-i', str(part)]
    graph = ''.join(f'[{i}:a]' for i in range(len(parts))) + f'amix=inputs={len(parts)}:normalize=0[a]'
    result = run_tool(args + ['-filter_complex', graph, '-map', '[a]', '-t', str(seconds), '-c:a', 'aac',
                              '-b:a', '192k', str(path)], timeout=30)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('score_volume,delay_s,expect', [(.05, 0, 'PASS'), (.9, 0, 'quiet'), (.05, .08, 'late')])
def test_delivered_mix_balance_and_sync_are_measured_on_decoded_audio(tmp_path, score_volume, delay_s, expect):
    from creative.foreground_audio import MAX_SYNC_S, MIN_FOREGROUND_DB, mix_balance
    excerpt, score, fg_on_timeline, delivered = (tmp_path / n for n in ('fg.wav', 'score.wav', 'fgt.wav', 'mix.m4a'))
    _source_wav(excerpt, source='anoisesrc=c=pink:seed=7', seconds=2, volume=.5)
    _source_wav(score, source='sine=f=233', seconds=5, volume=score_volume)
    _source_wav(fg_on_timeline, source='anoisesrc=c=pink:seed=7', seconds=2, volume=.5, delay_s=1.5 + delay_s)   # clip starts at 1.5 s
    _mix(delivered, fg_on_timeline, score, seconds=5)
    m = mix_balance(delivered, excerpt, timeline_in_s=1.5, length_s=2, cue_s=[.25, 1.75])
    passed = abs(m['lag_s']) <= MAX_SYNC_S and m['foreground_to_background_db'] >= MIN_FOREGROUND_DB
    assert passed == (expect == 'PASS'), m
    if expect == 'late':
        assert abs(m['lag_s'] - .08) < .002
    if expect == 'quiet':
        assert m['foreground_to_background_db'] < MIN_FOREGROUND_DB


def test_dialogue_must_be_intelligible_and_effects_carry_no_words():
    import json as _json
    from creative.foreground_audio import ForegroundBlocked, _verdict

    def reply(**kw):
        base = dict(cue='PRESENT', music='ABSENT', interference='ABSENT', intelligible='YES', confidence=.95,
                    reason='heard', cue_s=[.1, .9])
        return {'output': _json.dumps({**base, **kw})}
    from creative.foreground_audio import _clean
    assert _clean(_verdict(reply(), 1.0, voice=True))
    assert not _clean(_verdict(reply(intelligible='NO'), 1.0, voice=True))        # never accepted as is
    with pytest.raises(ForegroundBlocked, match='NOT_VERIFIED: invalid or inconclusive dialogue'):
        _verdict(reply(intelligible='UNCERTAIN'), 1.0, voice=True)
    with pytest.raises(ForegroundBlocked, match='intelligibility'):
        _verdict(reply(), 1.0, voice=False)                   # an effect cue claims words
    assert _verdict(reply(intelligible='N/A'), 1.0, voice=False)['cue'] == 'PRESENT'


def test_core_cut_check_measures_the_listened_excerpt_inside_the_delivered_mix(tmp_path):
    """A real production render: the excerpt the listener approved (fixture verdict) is found in the decoded
    delivered mix, in sync and above the ducked score; a louder score or a stale render is never PASS."""
    from core.schemas import Candidate, Plan, Shot
    from creative.foreground_audio import RATE, cut_checks
    board, assets, paths, hashes = _fixture(tmp_path)
    render = dict(storyboard=board, assets=assets, assets_base_dir=tmp_path, timeout_s=45,
                  loudness={'target_lufs': -16, 'true_peak_dbtp': -1.5})

    def candidate_for(storyboard, out):
        cut = render_storyboard(**{**render, 'storyboard': storyboard}, out_dir=tmp_path / out)
        timeline = json.loads(Path(cut.reports['timeline']).read_text(encoding='utf-8'))
        clip = next(c for c in timeline['video_track'] if c['shot_id'] == 'a')
        start, length = clip['source_in_ticks'] / 20, clip['duration_ticks'] / 20
        excerpt = tmp_path / f'{out}-excerpt.wav'
        _ffmpeg('-ss', start, '-t', length, '-i', paths['a'], '-map', '0:a:0', '-ac', 1, '-ar', RATE,
                '-c:a', 'pcm_s16le', excerpt)
        listened = dict(cue='PRESENT', music='ABSENT', interference='ABSENT', intelligible='N/A', confidence=.95,
                        reason='FIXTURE listener verdict', cue_s=[.25, .70])
        snapshot = deepcopy(storyboard)
        snapshot['shots'][1]['foreground_audio']['evidence'] = dict(
            status='PASS', cue='a 719 Hz tone', source_sha256=hashes['a'], shot_id='a', listen=listened,
            source_in_s=str(Fraction(clip['source_in_ticks'], 20)), duration_s=str(Fraction(clip['duration_ticks'], 20)),
            excerpt_uri=str(excerpt), excerpt_sha256=sha256_file(excerpt))
        snapshot.update(production_timeline=timeline, render_sha256=cut.sha256)
        return cut, Candidate(brief_id='b', plan_id='p', asset_uri=cut.video_path,
                              params={'storyboard_snapshot': snapshot})

    plan = Plan(brief_id='b', concept='MOCK', format='MOCK', duration_s=3, shots=[
        Shot(shot_id='a', duration_s=1, description='MOCK', modality='generated_video', motion_requirement='none',
             audio_intent='sound', audio='a 719 Hz tone')])
    cut, candidate = candidate_for(board, 'mix')
    [check] = cut_checks(plan, candidate, cut.sha256, cut.video_path)
    assert check.state == 'PASS', check.reason
    measured = check.observed['delivered_mix']
    assert abs(measured['lag_s']) <= .002 and measured['foreground_to_background_db'] >= 12, measured
    [stale] = cut_checks(plan, candidate, 'f' * 64, cut.video_path)
    assert stale.state == 'NOT_VERIFIED'
    loud = deepcopy(board)
    loud['audio']['music'].update(gain_db=12)
    loud['audio']['ducking'] = {'enabled': False}
    cut2, candidate2 = candidate_for(loud, 'loud')
    [buried] = cut_checks(plan, candidate2, cut2.sha256, cut2.video_path)
    assert buried.state == 'FAIL' and 'dB above the rest' in buried.reason, buried
