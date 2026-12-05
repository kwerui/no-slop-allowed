"""Master registry renderer reproductions; synthetic metadata is not model evidence."""
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
import pytest
from rendering.errors import ProbeError, RenderTimeout
from rendering.probe import summarize
from rendering.render import build_command
from rendering.timeline import compile_timeline
from rendering.trace import Trace
from rendering.tests.test_timeline import BASE_ASSETS, report


def test_ren_new_012_zero_deadline_never_means_unlimited():
    with pytest.raises(RenderTimeout):
        Trace(0).effective_timeout(10)


def test_ren_new_008_collision_requires_both_temporal_and_spatial_overlap():
    from rendering.typography import text_collisions
    items=[{'id':'a','start_tick':0,'end_tick':10},{'id':'b','start_tick':5,'end_tick':12}]
    boxes=[{'id':'a','x':0,'y':0,'width':20,'height':20},{'id':'b','x':10,'y':10,'width':20,'height':20}]
    result=text_collisions(items,boxes)
    assert result==[{'ids':['a','b'],'start_tick':5,'end_tick':10,'intersection_px':[10,10,10,10],
        'intentional':False,'reasons':[]}]
    assert text_collisions([{**items[0],'end_tick':5},items[1]],boxes)==[]
    assert text_collisions(items,[boxes[0],{**boxes[1],'x':20}])==[]
    items[0].update(allow_overlap=True,overlap_reason='Deliberate')
    assert text_collisions(items,boxes)[0]['intentional'] is False
    items[1].update(allow_overlap=True,overlap_reason='Deliberate')
    assert text_collisions(items,boxes)[0]['intentional'] is True


@pytest.mark.parametrize('value', [-1, float('nan'), float('inf')])
def test_ren_new_012_invalid_deadline_rejected(value):
    with pytest.raises(ValueError):
        Trace(value)


def test_renderer_uses_w1_bounded_process_tree_and_shared_deadline(monkeypatch):
    import sys
    from core import procs,execution
    from core.deadline import Deadline
    from rendering.tools import run
    calls=[]
    def fake(args,**kw):
        calls.append(kw)
        return procs.ProcResult(args=args,returncode=0,stdout=b'SHARED_W1_PROCESS')
    monkeypatch.setattr(procs,'run_bounded',fake)
    deadline=Deadline.after(5)
    with execution.stage(deadline):
        result=run([sys.executable,'-c','print("OLD_RENDER_PROCESS")'],timeout=20)
    assert result.stdout=='SHARED_W1_PROCESS' and calls[0]['deadline'] is deadline


def test_renderer_maps_w1_timeout_without_hiding_unreaped_work(monkeypatch):
    import sys
    from core import procs
    from rendering.tools import run
    monkeypatch.setattr(procs,'run_bounded',lambda args,**kw:
        procs.ProcResult(args=args,returncode=None,timed_out=True,reaped=False))
    with pytest.raises(RenderTimeout,match='unreaped'):
        run([sys.executable,'-c','pass'],timeout=5)


def test_ren_new_002_audio_duration_cannot_extend_video_availability():
    info=summarize({'format':{'format_name':'mov,mp4','duration':'8'},'streams':[
        {'codec_type':'video','codec_name':'h264','width':96,'height':64,'avg_frame_rate':'12/1','duration':'1','nb_frames':'12'},
        {'codec_type':'audio','codec_name':'aac','duration':'8'}]})
    assert info.duration == Fraction(1)


def test_ren_new_003_unknown_frame_count_is_not_a_single_still():
    info=summarize({'format':{'format_name':'avi','duration':'2'},'streams':[
        {'codec_type':'video','codec_name':'mjpeg','width':96,'height':64,'avg_frame_rate':'12/1','duration':'2'}]})
    assert info.nb_frames is None and not info.is_still


def test_ren_new_004_strict_video_does_not_add_unrequested_clone_frames():
    board={'output':{'width':160,'height':90,'fps':'30/1'},
        'shots':[{'shot_id':'s2','duration_s':1,'asset_id':'vid1','strict_source_duration':True}],
        'audio':{'on_missing':'none'}}
    timeline=compile_timeline(board,report(*BASE_ASSETS))
    assert timeline['video_track'][0]['freeze_tail_ticks']==0
    args=build_command(timeline,Path('unused.mp4'))
    assert 'tpad=' not in args[args.index('-filter_complex')+1]


def test_ren_new_010_cumulative_boundaries_preserve_total_duration():
    board={'output':{'width':160,'height':90,'fps':'24/1'},
        'shots':[{'shot_id':f's{i}','duration_s':'0.15','asset_id':'img1'} for i in range(10)],
        'audio':{'on_missing':'none'}}
    timeline=compile_timeline(board,report(*BASE_ASSETS))
    assert timeline['duration_ticks']==36
    assert sum(c['duration_ticks'] for c in timeline['video_track'])==36


def test_ren_new_011_failed_signal_process_is_never_a_valid_measurement(monkeypatch):
    import rendering.qc as qc
    monkeypatch.setattr(qc,'run',lambda *a,**k:SimpleNamespace(returncode=1,
        stderr='Summary:\n I: -14.0 LUFS\n LRA: 1.0 LU\n True peak:\n Peak: -1.0 dBFS\n'))
    with pytest.raises(ProbeError):
        qc.measure_signal(Path('mock-source.mp4'),has_audio=True)


def test_ren_new_002_real_short_video_long_audio_cannot_authorize_padding(tmp_path):
    from rendering import render_storyboard,CompileError
    from rendering.probe import probe
    from rendering.tools import require_tool,run
    from rendering.assets import sha256_file
    source=tmp_path/'short-video-long-audio.mp4'
    result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-f','lavfi','-i',
        'testsrc2=size=96x64:rate=12:duration=1','-f','lavfi','-i',
        'sine=frequency=440:sample_rate=48000:duration=3','-c:v','libx264','-threads','1',
        '-c:a','aac',str(source)],timeout=20)
    assert result.returncode==0
    before=sha256_file(source)
    assert probe(source,count_frames=True).duration==1
    with pytest.raises(CompileError):
        render_storyboard(storyboard={'output':{'width':96,'height':64,'fps':'12/1'},
            'shots':[{'shot_id':'s','duration_s':1.5,'asset_id':'v','strict_source_duration':True}],
            'audio':{'on_missing':'none'}},assets={'schema':'0.1','assets':[
                {'asset_id':'v','shot_id':'s','kind':'video','uri':str(source),'sha256':before}]},
            assets_base_dir=tmp_path,out_dir=tmp_path/'blocked',timeout_s=20)
    assert sha256_file(source)==before


def test_ren_new_010_real_fractional_cut_has_exact_frame_count(tmp_path):
    from rendering import render_storyboard
    from PIL import Image
    image=tmp_path/'explicit-still-fixture.png'
    Image.new('RGB',(96,64),'#52774A').save(image)
    result=render_storyboard(storyboard={'output':{'width':96,'height':64,'fps':'24/1'},
        'shots':[{'shot_id':f's{i}','duration_s':'0.15','asset_id':'still'} for i in range(10)],
        'audio':{'on_missing':'none'}},assets={'schema':'0.1','assets':[
            {'asset_id':'still','kind':'image','uri':str(image)}]},assets_base_dir=tmp_path,
        out_dir=tmp_path/'fractional-render',timeout_s=25)
    assert result.frames==36 and result.duration_s==1.5 and result.qc['technical_pass']


def test_ren_new_005_tagged_hdr_input_is_blocked_before_sdr_relabel(tmp_path):
    from rendering import render_storyboard,CompileError
    from rendering.tools import require_tool,run
    from rendering.assets import sha256_file
    source=tmp_path/'tagged-hdr-policy-fixture.mp4'
    result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-f','lavfi','-i',
        'testsrc2=size=96x64:rate=12:duration=1','-c:v','libx264','-threads','1',
        '-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc',str(source)],timeout=20)
    assert result.returncode==0
    before=sha256_file(source)
    with pytest.raises(CompileError,match='assets failed validation'):
        render_storyboard(storyboard={'output':{'width':96,'height':64,'fps':'12/1'},
            'shots':[{'shot_id':'s','duration_s':1,'asset_id':'v','strict_source_duration':True}],
            'audio':{'on_missing':'none'}},assets={'schema':'0.1','assets':[
                {'asset_id':'v','kind':'video','uri':str(source),'sha256':before}]},
            assets_base_dir=tmp_path,out_dir=tmp_path/'blocked',timeout_s=20)
    import json
    report=json.loads((tmp_path/'blocked/asset_report.json').read_text(encoding='utf-8'))
    assert any(item['code']=='unsupported_color_profile' for item in report['issues'])
    assert sha256_file(source)==before and not (tmp_path/'blocked/final.mp4').exists()


@pytest.mark.parametrize('metadata',[{'color_transfer':'arib-std-b67'},{'color_primaries':'smpte432'},
    {'color_space':'bt2020nc'},{'color_transfer':'iec61966-2-1'}])
def test_ren_new_005_unsupported_profile_is_never_silently_tagged_bt709(metadata):
    from rendering.color import input_policy
    from rendering.probe import MediaInfo
    with pytest.raises(ValueError,match='Unsupported input color profile'):
        input_policy(MediaInfo(**metadata),'video')


def test_ren_new_005_input_range_and_matrix_are_explicit_and_unknown_is_disclosed():
    from rendering.color import input_policy
    from rendering.probe import MediaInfo
    from rendering.render import _fit_filters
    policy=input_policy(MediaInfo(color_space='bt709',color_primaries='bt709',
        color_transfer='bt709',color_range='pc'),'video')
    assert policy['state']=='VERIFIED_TAGGED_SDR'
    assert 'in_color_matrix=bt709:in_range=pc' in _fit_filters('contain',160,90,'black',policy)[0]
    assert input_policy(MediaInfo(),'image')['state']=='ASSUMED_SDR_UNTAGGED'


def test_ren_new_005_real_sdr_601_source_is_converted_with_primaries_and_transfer(tmp_path):
    import json
    from rendering import render_storyboard
    from rendering.probe import probe
    source=Path(__file__).resolve().parents[2]/'frontend/tests/fixtures/flower.mp4'
    result=render_storyboard(storyboard={'output':{'width':160,'height':90,'fps':'12/1'},
        'shots':[{'shot_id':'s','duration_s':1,'asset_id':'v','strict_source_duration':True}],
        'audio':{'on_missing':'none'}},assets={'schema':'0.1','assets':[{'asset_id':'v','kind':'video','uri':str(source)}]},
        assets_base_dir=tmp_path,out_dir=tmp_path/'converted',timeout_s=25)
    assert result.qc['technical_pass'] and result.frames==12
    info=probe(Path(result.video_path))
    assert (info.color_space,info.color_primaries,info.color_transfer,info.color_range)==('bt709','bt709','bt709','tv')
    from rendering.render import build_command
    timeline=json.loads(Path(result.reports['timeline']).read_text(encoding='utf-8'))
    args=build_command(timeline,tmp_path/'unused.mp4');graph=args[args.index('-filter_complex')+1]
    assert 'colorspace=all=bt709:range=tv:format=yuv420p:fast=0:ispace=smpte170m:iprimaries=smpte170m:itrc=smpte170m:irange=tv' in graph


def test_ren_new_013_unconfigured_path_variable_is_explicit(monkeypatch,tmp_path):
    from rendering.batch import _resolve,ProfileError
    monkeypatch.delenv('UNFLAT_TEST_UNCONFIGURED',raising=False)
    with pytest.raises(ProfileError,match='Unconfigured environment'):
        _resolve(tmp_path,'${UNFLAT_TEST_UNCONFIGURED}/storyboard.json')


@pytest.mark.parametrize('font_ref',['fonts/explicit.ttf','${UNFLAT_TEST_FONT}'])
def test_ren_new_013_portable_batch_resolves_font_from_jobs_base(tmp_path,monkeypatch,font_ref):
    import json,shutil
    from creative import _font
    from rendering.batch import run_job
    font=_font()
    if not font:pytest.skip('No local font available for actual rendering')
    folder=tmp_path/'inputs';folder.mkdir();(folder/'fonts').mkdir()
    shutil.copyfile(font,folder/'fonts/explicit.ttf')
    monkeypatch.setenv('UNFLAT_TEST_FONT',str(folder/'fonts/explicit.ttf'))
    (folder/'storyboard.json').write_text(json.dumps({'output':{'width':160,'height':90,'fps':'12/1'},
        'shots':[{'shot_id':'s','duration_s':1,'end_card':True,'on_screen_text':'Portable batch'}],
        'audio':{'on_missing':'none'}}),encoding='utf-8')
    (folder/'assets.json').write_text('{"schema":"0.1","assets":[]}',encoding='utf-8')
    result=run_job({'job_id':'portable','storyboard_path':'storyboard.json','assets_path':'assets.json',
        'out_dir':'../result','profile':'offline-preview','output':{'width':160,'height':90,'fps':'12/1'},
        'typography':{'font_file':font_ref},'timeout_s':20},base_dir=folder)
    assert result['status']=='rendered',result
    assert result['artifact']['frames']==12
    assert Path(result['settings']['typography']['font_file'])==(folder/'fonts/explicit.ttf').resolve()


def test_ren_new_007_timed_sfx_and_ambience_are_compiled_instead_of_ignored():
    board={'output':{'width':160,'height':90,'fps':'24/1'},'shots':[{'shot_id':'s1','duration_s':3}],
        'audio':{'on_missing':'none','sfx':[{'asset_id':'vo','start_s':1.25,'source_in_s':.25,'duration_s':.5}],
                 'ambience':[{'asset_id':'music','start_s':0,'duration_s':3,'gain_db':-20}]}}
    timeline=compile_timeline(board,report(*BASE_ASSETS))
    assert [t['role'] for t in timeline['audio']['tracks']]==['sfx','ambience']
    effect=timeline['audio']['tracks'][0]
    assert (effect['timeline_in'],effect['source_in_ticks'],effect['duration_ticks'])==(30,6,12)


@pytest.mark.parametrize('changes',[{'start_s':-1},{'start_s':3},{'source_in_s':2},
    {'duration_s':2},{'loop':'yes'},{'fade_in_s':2},{'start_seconds':1}])
def test_ren_new_007_invalid_effect_intervals_never_pad_or_default_silently(changes):
    from rendering.errors import CompileError
    effect={'asset_id':'vo','start_s':1,'source_in_s':.25,'duration_s':.5,**changes}
    with pytest.raises(CompileError):
        compile_timeline({'shots':[{'shot_id':'s1','duration_s':3}],
            'audio':{'on_missing':'none','sfx':[effect]}},report(*BASE_ASSETS))


def test_ren_new_007_effects_do_not_create_voiceover_ducking_and_tracks_are_bounded():
    from rendering.errors import CompileError
    audio={'music':{'asset_id':'music'},'sfx':[{'asset_id':'vo','start_s':1,'duration_s':.5}]}
    timeline=compile_timeline({'shots':[{'shot_id':'s1','duration_s':3}],'audio':audio},report(*BASE_ASSETS))
    assert timeline['audio']['ducking'] is None
    audio['sfx']*=17
    with pytest.raises(CompileError) as error:
        compile_timeline({'shots':[{'shot_id':'s1','duration_s':3}],'audio':audio},report(*BASE_ASSETS))
    assert any('at most 16' in problem for problem in error.value.details)


def test_ren_new_007_real_effect_onset_and_looped_ambience(tmp_path):
    import json
    from PIL import Image
    from rendering import render_storyboard
    from rendering.tools import run,require_tool
    from rendering.tests.test_integration import band_levels,mean_db,WINDOW
    from rendering.assets import sha256_file
    image=tmp_path/'intentional-still.png';Image.new('RGB',(160,90),'#446642').save(image)
    effect=tmp_path/'effect.wav';bed=tmp_path/'ambience.wav'
    for path,frequency,duration in [(effect,1000,1),(bed,200,.5)]:
        result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-f','lavfi','-i',
            f'sine=frequency={frequency}:sample_rate=48000:duration={duration}',str(path)],timeout=10)
        assert result.returncode==0
    source_hashes={p.name:sha256_file(p) for p in (image,effect,bed)}
    art=render_storyboard(storyboard={'output':{'width':160,'height':90,'fps':'24/1'},
        'shots':[{'shot_id':'s','duration_s':3,'asset_id':'still'}],
        'audio':{'on_missing':'none','sfx':[{'asset_id':'effect','start_s':1.25,'source_in_s':.25,
            'duration_s':.5,'fade_in_s':.05,'fade_out_s':.05,'gain_db':-3}],
            'ambience':[{'asset_id':'bed','start_s':0,'duration_s':3,'gain_db':-20,'loop':True}]}},
        assets={'schema':'0.1','assets':[{'asset_id':key,'kind':kind,'uri':str(path),'sha256':sha256_file(path)}
            for key,kind,path in [('still','image',image),('effect','audio',effect),('bed','audio',bed)]]},
        assets_base_dir=tmp_path,out_dir=tmp_path/'render',timeout_s=40,loudness={'target_lufs':-16,'true_peak_dbtp':-1.5})
    assert art.audio_codec=='aac' and art.frames==72 and art.qc['technical_pass']
    high=band_levels(Path(art.video_path),'highpass=f=800,highpass=f=800,lowpass=f=1400')
    low=band_levels(Path(art.video_path),'lowpass=f=300,lowpass=f=300')
    active=[i for i,v in enumerate(high) if v>-45]
    assert active and abs(active[0]*WINDOW-1.25)<=.1 and abs((active[-1]+1)*WINDOW-1.75)<=.1
    assert mean_db(high,1.3,1.6)>mean_db(high,.2,.8)+25
    assert abs(mean_db(low,.2,.8)-mean_db(low,2.0,2.8))<3
    assert all(sha256_file(path)==source_hashes[path.name] for path in (image,effect,bed))
    (tmp_path/'sfx-proof.json').write_text(json.dumps({'kind':'REAL_LOCAL_RENDER_SYNTHETIC_AUDIO_NO_AI',
        'sha256':art.sha256,'frames':art.frames,'source_hashes':source_hashes,'technical_pass':art.qc['technical_pass'],
        'effect_active_range_s':[active[0]*WINDOW,(active[-1]+1)*WINDOW],
        'effect_band_levels_dbfs':high,'ambience_band_levels_dbfs':low,'loudness':art.qc['loudness']},indent=2),encoding='utf-8')


def test_b_new_003_normalization_cannot_conceal_truncated_input_audio(tmp_path):
    from rendering.tools import run,require_tool
    from rendering.loudness import normalize_loudness,LoudnessTarget
    from rendering.assets import sha256_file
    from rendering.errors import RenderFailed
    source=tmp_path/'short-audio.mp4'
    result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-f','lavfi','-i',
        'color=c=green:s=32x32:r=12:d=3','-f','lavfi','-i','sine=frequency=400:sample_rate=48000:duration=1',
        '-c:v','libx264','-threads','1','-c:a','aac',str(source)],timeout=15)
    assert result.returncode==0;before=sha256_file(source)
    with pytest.raises(RenderFailed,match='Pre-normalization audio duration'):
        normalize_loudness(source,{'duration_ticks':36,'fps':'12/1','audio':{'mode':'mix','sample_rate':48000}},
            LoudnessTarget(target_lufs=-16,true_peak_dbtp=-1.5))
    assert sha256_file(source)==before


@pytest.mark.parametrize('offset',[-1,0,1])
def test_final_frame_gate_requires_the_exact_compiled_frame_count(monkeypatch,offset):
    import rendering.qc as qc
    monkeypatch.setattr(qc,'ffprobe_json',lambda *a,**kw:{'format':{'format_name':'mov,mp4'},'streams':[
        {'codec_type':'video','codec_name':'h264','pix_fmt':'yuv420p','width':160,'height':90,
         'avg_frame_rate':'24/1','duration':'1','nb_read_frames':str(24+offset)}]})
    monkeypatch.setattr(qc,'decode_errors',lambda *a,**kw:[])
    monkeypatch.setattr(qc,'measure_signal',lambda *a,**kw:{'black_segments':[]})
    result=qc.run_qc(Path('EXPLICIT_MOCK_METADATA.mp4'),{'fps':'24/1','duration_ticks':24,
        'audio':{'mode':'none'},'canvas':{'width':160,'height':90}})
    assert result['technical_pass']==(offset==0)

@pytest.mark.parametrize("mode", ["timeout", "empty", "failed"])
def test_failed_encode_does_not_replace_previous_output(tmp_path, monkeypatch, mode):
    import rendering.render as renderer
    from rendering.errors import RenderFailed
    target = tmp_path / "final.mp4"
    target.write_bytes(b"previous verified output")
    stale = tmp_path / "final.partial.mp4"
    stale.write_bytes(b"stale")
    attempts = []
    def build(timeline, output, **kwargs):
        attempts.append(output)
        return ["ffmpeg", str(output)]
    def encode(args, **kwargs):
        if mode == "timeout":
            Path(args[-1]).write_bytes(b"partial")
            raise RenderTimeout("simulated timeout")
        return SimpleNamespace(returncode=1 if mode == "failed" else 0, stderr="")
    monkeypatch.setattr(renderer, "build_command", build)
    monkeypatch.setattr(renderer, "run", encode)
    with pytest.raises(RenderTimeout if mode == "timeout" else RenderFailed):
        renderer.render_video({}, target)
    assert target.read_bytes() == b"previous verified output"
    assert stale.read_bytes() == b"stale"
    assert len(attempts) == 1 and attempts[0] != stale and not attempts[0].exists()


def test_windows_publication_lock_retries_rename_not_encode(tmp_path, monkeypatch):
    import rendering.render as renderer
    target = tmp_path / "final.mp4"
    calls, replacements = [], []
    def encode(args, **kwargs):
        calls.append(args)
        Path(args[-1]).write_bytes(b"new encode")
        return SimpleNamespace(returncode=0, stderr="")
    monkeypatch.setattr(renderer, "build_command", lambda timeline, output, **kw: ["ffmpeg", str(output)])
    monkeypatch.setattr(renderer, "run", encode)
    original = renderer.os.replace
    def replace(source, dest):
        replacements.append(source)
        if len(replacements) == 1:
            error = PermissionError("sharing violation")
            error.winerror = 32
            raise error
        return original(source, dest)
    monkeypatch.setattr(renderer.os, "replace", replace)
    renderer.render_video({}, target)
    assert target.read_bytes() == b"new encode"
    assert len(calls) == 1 and len(replacements) == 2


def test_renderer_preflight_checks_both_binaries(monkeypatch):
    import rendering.tools as tools
    from rendering.errors import RenderFailed
    calls = []
    monkeypatch.setattr(tools, "require_tool", lambda name: name)
    def version(args, **kwargs):
        calls.append(args[0])
        return SimpleNamespace(returncode=0 if args[0]=="ffmpeg" else 1, stdout="version")
    monkeypatch.setattr(tools, "run", version)
    with pytest.raises(RenderFailed, match="ffprobe"):
        tools.preflight_renderer()
    assert calls == ["ffmpeg", "ffprobe"]
