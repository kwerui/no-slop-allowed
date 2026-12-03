"""B3 exact clocks, real decoded pixels and source-bound authored fixture boxes."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import pytest
from PIL import Image,ImageDraw
from creative import _font
from creative.media import digest
from rendering import render_storyboard,CompileError
from rendering.timeline import compile_timeline
from rendering.tests.test_timeline import report,BASE_ASSETS


def test_dissolve_preserves_nominal_timeline_and_uses_real_source_handles():
    board={'output':{'width':160,'height':90,'fps':'12/1'},'audio':{'on_missing':'none'},'shots':[
        {'shot_id':'a','duration_s':1,'asset_id':'vid1','strict_source_duration':True,
         'transition_handle_evidence':{'source_sha256':BASE_ASSETS[1].sha256,'evidence_ref':'MOCK SOURCE INTERVAL',
            'usable_ranges_s':[[0,2]]}},
        {'shot_id':'b','duration_s':1,'asset_id':'img1','transition_in':{'type':'dissolve','duration_s':.25}}]}
    timeline=compile_timeline(board,report(*BASE_ASSETS))
    assert timeline['duration_ticks']==24
    assert timeline['video_track'][0]['duration_ticks']==15
    assert timeline['video_track'][1]['timeline_in']==12
    assert timeline['video_track'][0]['freeze_tail_ticks']==0
    board['shots'][0]['transition_handle_evidence']['usable_ranges_s']=[[0,1]]
    with pytest.raises(CompileError,match='verified usable'):compile_timeline(board,report(*BASE_ASSETS))
    board['shots'][0]['transition_handle_evidence']['usable_ranges_s']=[[0,2]]
    board['shots'][0]['source_in_s']=1
    with pytest.raises(CompileError,match='real outgoing source handles'):compile_timeline(board,report(*BASE_ASSETS))


@pytest.mark.parametrize('transition',['wipe',{'type':'wipe','duration_s':.2},{'type':'dissolve','duration_s':0},{'type':'dissolve','duration_s':2}])
def test_unsupported_transition_never_silently_becomes_cut(transition):
    board={'shots':[{'shot_id':'a','duration_s':1,'asset_id':'img1'},
        {'shot_id':'b','duration_s':1,'asset_id':'img2','transition_in':transition}]}
    with pytest.raises(CompileError):compile_timeline(board,report(*BASE_ASSETS))


def test_protected_box_mapping_binds_bytes_geometry_and_complete_interval():
    from rendering.production_intent import regions,obstructions
    clip={'asset':{'sha256':'bound'},'source_size':[100,100],'fit':'contain','kind':'video',
        'source_in_ticks':12,'duration_ticks':12,'timeline_in':0,'shot_id':'s'}
    region={'source_sha256':'bound','source_size':[100,100],'box_xywh':[25,25,50,50],
        'kind':'logo','method':'AUTHORED_OFFLINE_FIXTURE','evidence_ref':'fixture-box',
        'coverage':'whole_interval','source_range_s':[1,2]}
    mapped=regions({'protected_regions':[region]},clip,200,100,Fraction(12))
    assert mapped[0]['box_xywh']==[73,23,54,54]
    assert obstructions([{'id':'x','start_tick':0,'end_tick':12}],[{'id':'x','x':80,'y':40,'width':10,'height':10}],mapped)
    for update in ({'source_sha256':'wrong'},{'source_size':[200,100]},{'source_range_s':[1,1.5]},{'coverage':'sampled_only'}):
        with pytest.raises(CompileError):regions({'protected_regions':[{**region,**update}]},clip,200,100,Fraction(12))
    with pytest.raises(CompileError,match='unavailable'):regions({'protected_regions_required':True},clip,200,100,Fraction(12))
    cropped={**clip,'source_size':[100,200],'fit':'cover'}
    with pytest.raises(CompileError,match='crops'):
        regions({'protected_regions':[{**region,'source_size':[100,200],'box_xywh':[0,0,100,100]}]},cropped,200,100,Fraction(12))


def authored_product(tmp_path):
    path=tmp_path/'authored-product.png';image=Image.new('RGB',(320,180),'#10251E')
    draw=ImageDraw.Draw(image);draw.rounded_rectangle((132,45,188,125),radius=10,fill='#F5F1E7')
    draw.rectangle((145,32,175,48),fill='#808080');draw.ellipse((149,73,171,95),fill='#204080');image.save(path)
    region={'source_sha256':digest(path),'source_size':[320,180],'box_xywh':[130,30,60,98],
        'kind':'product','method':'AUTHORED_GEOMETRY_NOT_COMPUTER_VISION','evidence_ref':'authored_product fixture',
        'coverage':'whole_interval'}
    return path,region


def test_actual_b3_edit_has_exact_frames_dissolve_graphic_and_exact_type(tmp_path):
    from rendering.tools import run,require_tool,media_arg
    source,region=authored_product(tmp_path)
    board={'output':{'width':320,'height':180,'fps':'12/1'},'audio':{'on_missing':'silence'},'shots':[
        {'shot_id':'product','duration_s':1.5,'asset_id':'product','fit':'contain',
            'protected_regions_required':True,'protected_regions':[region]},
        {'shot_id':'graphic','duration_s':1.5,'graphic_card':True,'background':'#F0CE26',
            'transition_in':{'type':'dissolve','duration_s':.5},
            'graphics':[{'type':'rectangle_fade_in','box_xywh':[20,130,280,6],'color':'#204080','fade_s':.5}],
            'text_layers':[{'text':'UNFLAT','y_fraction':.42,'start_s':.5,'animation':{'type':'fade_in','duration_s':.5}}]}]}
    artifact=render_storyboard(storyboard=board,assets={'schema':'0.1','assets':[
        {'asset_id':'product','kind':'image','uri':str(source),'sha256':digest(source)}]},assets_base_dir=tmp_path,
        out_dir=tmp_path/'render',typography={'font_file':_font(),'box_opacity':0},timeout_s=35)
    assert artifact.qc['technical_pass'] and artifact.frames==36
    timeline=json.loads(Path(artifact.reports['timeline']).read_text(encoding='utf-8'))
    assert timeline['video_track'][1]['transition_in']['duration_ticks']==6
    assert timeline['text']['items'][0]['text']=='UNFLAT'
    assert timeline['text']['items'][0]['animation']['duration_ticks']==6
    assert timeline['text']['items'][0]['start_tick']==24  # product remains protected throughout dissolve
    assert timeline['graphics'][0]['start_tick']==18
    assert digest(source)==region['source_sha256']
    frames=tmp_path/'decoded';frames.mkdir()
    result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-i',media_arg(Path(artifact.video_path)),
        '-vf',"select='eq(n,18)+eq(n,21)+eq(n,25)'",'-fps_mode','vfr',str(frames/'%02d.png')],timeout=10)
    assert result.returncode==0
    samples=[]
    for path in sorted(frames.glob('*.png')):
        with Image.open(path) as image:samples.append({'corner':image.getpixel((10,10)),'rule':image.getpixel((160,133))})
    assert len(samples)==3
    assert samples[0]['corner'][0]<samples[1]['corner'][0]<samples[2]['corner'][0]
    assert all(abs(actual-expected)<=5 for actual,expected in zip(samples[2]['corner'],(240,206,38))), samples[2]
    assert samples[2]['rule'][2]>samples[2]['corner'][2]+40
    proof={'kind':'REAL_LOCAL_AUTHORED_FIXTURE_NOT_AI_QUALITY','video_sha256':artifact.sha256,'frames':artifact.frames,
        'source_sha256':digest(source),'decoded_samples':samples,'qc':artifact.qc,'timeline':timeline}
    (tmp_path/'b3-proof.json').write_text(json.dumps(proof,indent=2),encoding='utf-8')


def test_contain_padding_matches_authored_rgb_in_decoded_output(tmp_path):
    from rendering.tools import run,require_tool
    source=tmp_path/'square.png'
    Image.new('RGB',(64,64),'#D02450').save(source)
    board={'output':{'width':160,'height':90,'fps':'12/1','background':'#F0CE26'},'shots':[
        {'shot_id':'image','asset_id':'square','duration_s':.5,'fit':'contain'}]}
    artifact=render_storyboard(storyboard=board,assets={'assets':[
        {'asset_id':'square','kind':'image','uri':str(source)}]},assets_base_dir=tmp_path,out_dir=tmp_path/'out')
    frame=tmp_path/'decoded.png'
    assert run([require_tool('ffmpeg'),'-nostdin','-v','error','-i',str(artifact.video_path),'-frames:v','1',str(frame)],timeout=10).returncode==0
    with Image.open(frame) as image:
        padding=image.getpixel((8,45));subject=image.getpixel((80,45))
    assert artifact.frames==6 and artifact.qc['technical_pass']
    assert all(abs(a-b)<=5 for a,b in zip(padding,(240,206,38))),padding
    assert all(abs(a-b)<=5 for a,b in zip(subject,(208,36,80))),subject


def test_rotated_source_cannot_pass_coded_pixel_protection_as_display_geometry(tmp_path):
    from rendering.tools import run,require_tool
    from rendering.probe import ffprobe_json
    ffmpeg=require_tool('ffmpeg')
    plain=tmp_path/'plain.mp4';rotated=tmp_path/'rotated.mp4'
    assert run([ffmpeg,'-nostdin','-v','error','-y','-f','lavfi','-i','color=red:s=128x64:r=12:d=1',
                '-c:v','libx264',str(plain)],timeout=10).returncode==0
    assert run([ffmpeg,'-nostdin','-v','error','-y','-display_rotation:v:0','90','-i',str(plain),'-c','copy',
                str(rotated)],timeout=10).returncode==0
    measured=ffprobe_json(rotated)['streams'][0]
    assert any(side.get('rotation') in (-90,90) for side in measured['side_data_list'])
    region={'source_sha256':digest(rotated),'source_size':[128,64],'kind':'logo','method':'authored fixture',
            'evidence_ref':'coded pixels','coverage':'whole_interval','source_range_s':[0,1],'box_xywh':[8,8,16,16]}
    with pytest.raises(CompileError,match='display geometry'):
        render_storyboard(storyboard={'output':{'width':160,'height':90,'fps':'12/1'},'shots':[
            {'shot_id':'rotated','asset_id':'source','duration_s':1,'protected_regions':[region]}]},
            assets={'assets':[{'asset_id':'source','kind':'video','uri':str(rotated)}]},
            assets_base_dir=tmp_path,out_dir=tmp_path/'out')


def test_actual_source_bound_product_cannot_be_obscured_by_type(tmp_path):
    source,region=authored_product(tmp_path)
    with pytest.raises(CompileError,match='obstruct'):
        render_storyboard(storyboard={'output':{'width':320,'height':180,'fps':'12/1'},'shots':[
            {'shot_id':'s','duration_s':1,'asset_id':'product','protected_regions_required':True,
             'protected_regions':[region],'text_layers':[{'text':'UNFLAT','y_fraction':.5}]}]},
            assets={'schema':'0.1','assets':[{'asset_id':'product','kind':'image','uri':str(source),'sha256':digest(source)}]},
            assets_base_dir=tmp_path,out_dir=tmp_path/'blocked',typography={'font_file':_font()},timeout_s=20)
    assert not (tmp_path/'blocked/final.mp4').exists()


@pytest.mark.parametrize('value',[{'type':'slide','duration_s':.2},{'type':'fade_in','duration_s':0},
    {'type':'fade_in','duration_s':2},{'type':'fade_in','duration_s':.01}])
def test_animation_limits_are_checked_before_render(value):
    from rendering.production_intent import animation
    with pytest.raises(CompileError):animation(value,12,Fraction(12))


@pytest.mark.parametrize('field',['graphics','protected_regions'])
def test_audio_copy_fingerprint_cannot_ignore_new_visual_layers_or_protection(field):
    from rendering.timeline import visual_timeline_id
    original=compile_timeline({'shots':[{'shot_id':'s','duration_s':1,'asset_id':'img1'}]},report(*BASE_ASSETS))
    changed=deepcopy(original);changed[field]=[{'explicit':'changed intent/evidence'}]
    assert visual_timeline_id(original)!=visual_timeline_id(changed)
