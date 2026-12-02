"""Small deterministic compiler regressions and one bounded real overlay render."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from PIL import Image
from rendering import render_storyboard, CompileError
from rendering.tests.test_timeline import BASE_SB, BASE_ASSETS, report
from rendering.timeline import compile_timeline
from creative import _font
import asyncio


def test_motion_required_source_cannot_freeze_tail():
    board=deepcopy(BASE_SB)
    board['shots'][1]['strict_source_duration']=True
    with pytest.raises(CompileError,match='storyboard') as error:
        compile_timeline(board,report(*BASE_ASSETS))
    assert 'freezing prohibited' in str(error.value.details)


def test_layer_timing_and_exact_currency_are_compiled():
    board={'shots':[{'shot_id':'s1','duration_s':3,'end_card':True,
        'text_layers':[{'text':'$4,000','start_s':.5,'end_s':2.5,'size_scale':1.5,'y_fraction':.4}]}],
        'output':{'width':640,'height':360,'fps':'24/1'}}
    timeline=compile_timeline(board,report(),typography={'font_file':_font()})
    item=timeline['text']['items'][0]
    assert item['text']=='$4,000' and item['start_tick']==12 and item['end_tick']==60
    assert item['size_scale']==1.5 and item['y_fraction']==.4


@pytest.mark.parametrize('update',[{'end_s':4},{'start_s':-1},{'size_scale':5},{'y_fraction':0},{'text':''}])
def test_invalid_overlay_fails_before_encoding(update):
    layer={'text':'Exact copy','start_s':0,'end_s':3};layer.update(update)
    with pytest.raises(CompileError):
        compile_timeline({'shots':[{'shot_id':'s1','duration_s':3,'end_card':True,'text_layers':[layer]}]},
            report(),typography={'font_file':_font()})


def test_real_render_preserves_currency_hierarchy_and_timing(tmp_path, monkeypatch):
    from rendering import typography
    original = typography._write_text
    consumed = []
    def capture(work, name, value):
        if name == 't000.txt':
            consumed.append(value)
        return original(work, name, value)
    monkeypatch.setattr(typography, '_write_text', capture)
    text='$4,000';board={'output':{'width':320,'height':180,'fps':'12/1'},
        'shots':[{'shot_id':'s1','duration_s':1,'end_card':True,'background':'#10251E',
            'text_layers':[{'text':text,'size_scale':1.8,'y_fraction':.36},
                           {'text':'Exact factual copy','size_scale':.7,'y_fraction':.68}]}],
        'audio':{'on_missing':'none'}}
    result=render_storyboard(storyboard=board,assets={'schema':'0.1','assets':[]},assets_base_dir=tmp_path,
        out_dir=tmp_path/'render',timeout_s=30,typography={'font_file':_font(),'box_opacity':0})
    assert result.qc['technical_pass']
    timeline=json.loads(Path(result.reports['timeline']).read_text())
    assert [i['text'] for i in timeline['text']['items']]==[text,'Exact factual copy']
    # Read the actual safe UTF-8 drawtext file consumed by FFmpeg.
    assert text in consumed  # renderer safely removes its private files after encoding


@pytest.mark.parametrize('aspect,expected',[('16:9',(1280,720)),('9:16',(720,1280)),('1:1',(1024,1024))])
def test_cr_018_default_production_format_is_verified_on_real_media(tmp_path,aspect,expected):
    from core.schemas import Brief
    from core.deadline import Deadline
    from agent.planner import template_plan
    from creative import render
    brief=Brief(brief_id='format-fixture',path='explicit-offline-fixture',title='Format fixture',
        text=f'# Format fixture\nA fictional format check.\nDelivery: 6 seconds, {aspect}.')
    plan=template_plan(brief,seed=1)
    candidate=asyncio.run(render(plan=plan,brief=brief,workdir=tmp_path,deadline=Deadline.after(90)))
    result=candidate.params['render']
    assert (result['width'],result['height'])==expected
    assert result['frames']==144 and result['duration_s']==6 and result['qc']['technical_pass']
    assert candidate.producer=='creative:modality-aware-v2' and not candidate.attempt_ids


@pytest.mark.parametrize('repair',['overlay','audio','audio-remix'])
def test_w4_real_overlay_child_preserves_source_and_audio_bytes(tmp_path,repair,monkeypatch):
    """Real decoding/rendering evidence only; no perception model or artistic gate is simulated."""
    from core.schemas import Brief,NextAction,RepairTarget
    from core.deadline import Deadline
    from agent.planner import fallback_concept
    from creative.planning import ground_brief,select_concept,to_plan
    from creative.production import render
    from creative.media import digest
    from creative.reference_edit import compose_audio
    source=Path(__file__).resolve().parents[1]/'creative/fixtures/flower-reference-start.jpg'
    audio=tmp_path/'authored-score.wav';compose_audio(audio)
    catalog_config=tmp_path/'creative-config.json'
    catalog_config.write_text(json.dumps({'approved_audio_sources':[{'id':'authored-study',
        'path':audio.name,'sha256':digest(audio),'kind':'music','approval':'approved',
        'allowed_uses':['production'],'provenance':'Locally authored via creative.reference_edit.compose_audio',
        'license':'Repository-authored test score','tags':['flower','instrumental','study']}]}),encoding='utf-8')
    if repair=='overlay':monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(catalog_config))
    brief=Brief(brief_id='local-repair',path='authored-offline-fixture',title='Flower Study',
        text='# Flower Study\nPromote a local flower study.\nDelivery: 6 seconds, 16:9.')
    ref={'id':'flower','path':str(source),'sha256':digest(source),'kind':'product',
        'approval':'approved','allowed_uses':['production'],'provenance':'Local MDN CC0 derivative; fixture README documents rights'}
    direction=ground_brief(brief,references=[ref]);concept=fallback_concept(direction)
    concept['shots'][0].update(modality='still_photography',use_source_reference=True,reference_ids=['flower'])
    for s in concept['shots']:s.update(audio_mode='music',audio_intent='Locally authored instrumental study')
    def make(c,plan_id=None):
        chosen,selection=select_concept([c],direction)
        p=to_plan(brief,chosen,direction,selection,1).model_copy(update={
            'production_audio':None if repair=='overlay' else {'path':str(audio),'sha256':digest(audio),'approval':'approved'},
            'production_output':{'width':320,'height':180,'fps':'24/1'}})
        return p.model_copy(update={'plan_id':plan_id}) if plan_id else p
    async def execute():
        parent=await render(plan=make(concept),brief=brief,workdir=tmp_path/'cuts',deadline=Deadline.after(60))
        parent_snapshot=parent.model_dump(mode='json')
        revised=deepcopy(concept);revised['shots'][2]['overlays'][0]['text']='Independent local study'
        revised_plan=make(revised,parent.plan_id)
        targets=[RepairTarget(shot_ids=['s3'],stage='overlay')]
        if repair in {'audio','audio-remix'}:
            import math,struct,wave
            replacement=tmp_path/'authored-test-signal.wav'
            with wave.open(str(replacement),'wb') as stream:
                stream.setparams((1,2,24000,0,'NONE','not compressed'))
                stream.writeframes(b''.join(struct.pack('<h',round(3000*math.sin(2*math.pi*880*i/24000))) for i in range(6*24000)))
            revised_plan=make(concept,parent.plan_id).model_copy(update={'production_audio':{
                'path':str(replacement),'sha256':digest(replacement),'approval':'approved'}})
            if repair=='audio-remix':
                revised_plan=make(concept,parent.plan_id).model_copy(update={'production_audio':{
                    'path':str(audio),'sha256':digest(audio),'approval':'approved','fade_in_s':1,'fade_out_s':.5}})
            targets=[RepairTarget(stage='audio',full_cut=True)]
        child=await render(plan=revised_plan,brief=brief,workdir=tmp_path/'cuts',
            parent=parent,feedback=NextAction(route_to='creative',instructions='Exact '+repair+' repair',
                repair_targets=targets),deadline=Deadline.after(60))
        assert parent.model_dump(mode='json')==parent_snapshot
        return parent,child
    parent,child=asyncio.run(execute())
    assert parent.sha256!=child.sha256 and parent.parent_id is None and child.parent_id==parent.candidate_id
    assert child.params['render']['frames']==144 and child.params['render']['qc']['technical_pass']
    assert not child.params['derivation']['spatial_evidence_stale']
    if repair=='overlay':
        assert parent.params['audio_selection']['id']=='authored-study'
        assert parent.params['audio_selection']==child.params['audio_selection']
        assert child.params['derivation']['operation']=='correct_overlay'
        assert child.params['derivation']['changed_asset_ids']==[]
        assert [(a.asset_id,a.sha256) for a in child.assets]==[(a.asset_id,a.sha256) for a in parent.assets]
    else:
        from rendering.tools import run,require_tool
        assert child.params['derivation']['operation']==('remix_audio' if repair=='audio-remix' else 'replace_audio')
        assert child.params['audio_only']
        assert len(child.params['derivation']['changed_asset_ids'])==(0 if repair=='audio-remix' else 1)
        if repair=='audio-remix':
            assert [(a.asset_id,a.sha256) for a in child.assets]==[(a.asset_id,a.sha256) for a in parent.assets]
        assert [(a.asset_id,a.sha256) for a in child.assets if a.stage!='audio']==[(a.asset_id,a.sha256) for a in parent.assets if a.stage!='audio']
        hashes=[]
        for candidate in [parent,child]:
            result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-i',candidate.asset_uri,
                '-map','0:v:0','-c:v','copy','-f','streamhash','-hash','sha256','-'],timeout=10)
            assert result.returncode==0;hashes.append(result.stdout.strip())
        assert hashes[0]==hashes[1]
    assert all(digest(a.uri)==a.sha256 for a in parent.assets+child.assets)
    assert not parent.attempt_ids and not child.attempt_ids
    (tmp_path/'preservation-proof.json').write_text(json.dumps({'kind':'REAL_LOCAL_RENDER_NO_GENERATION',
        'parent':parent.model_dump(mode='json'),'child':child.model_dump(mode='json')},indent=2),encoding='utf-8')


def test_cr_025_renderer_audio_repair_preserves_coded_video_and_rejects_visual_change(tmp_path):
    from creative.reference_edit import compose_audio
    from creative.media import digest
    from rendering.tools import run,require_tool
    audio=tmp_path/'score.wav';compose_audio(audio)
    board={'output':{'width':160,'height':90,'fps':'12/1'},'shots':[{
        'shot_id':'s1','duration_s':1,'end_card':True,'on_screen_text':'Preserve visuals'}],
        'audio':{'on_missing':'none'}}
    manifest={'schema':'0.1','assets':[{'asset_id':'music','kind':'audio','uri':str(audio),'sha256':digest(audio)}]}
    parent=render_storyboard(storyboard=board,assets=manifest,assets_base_dir=tmp_path,
        out_dir=tmp_path/'parent',timeout_s=30,typography={'font_file':_font()})
    timeline=json.loads(Path(parent.reports['timeline']).read_text(encoding='utf-8'))
    preserve={'uri':parent.video_path,'sha256':parent.sha256,'timeline':timeline,'timeline_id':parent.timeline_id}
    revised=deepcopy(board);revised['audio']={'music':{'asset_id':'music','gain_db':-6,'fade_in_s':.1,'fade_out_s':.2},'on_missing':'none'}
    child=render_storyboard(storyboard=revised,assets=manifest,assets_base_dir=tmp_path,
        out_dir=tmp_path/'audio-child',timeout_s=30,typography={'font_file':_font()},
        preserve_video_from=preserve,loudness={'target_lufs':-16,'true_peak_dbtp':-1.5})
    def video_hash(path):
        result=run([require_tool('ffmpeg'),'-nostdin','-v','error','-i',str(path),'-map','0:v:0',
            '-c:v','copy','-f','streamhash','-hash','sha256','-'],timeout=10)
        assert result.returncode==0
        return result.stdout.strip()
    assert video_hash(parent.video_path)==video_hash(child.video_path)
    assert parent.sha256!=child.sha256 and child.frames==12 and child.qc['technical_pass']
    silence=render_storyboard(storyboard=board,assets=manifest,assets_base_dir=tmp_path,
        out_dir=tmp_path/'silence-child',timeout_s=30,typography={'font_file':_font()},
        preserve_video_from={'uri':child.video_path,'sha256':child.sha256,
            'timeline':json.loads(Path(child.reports['timeline']).read_text(encoding='utf-8')),'timeline_id':child.timeline_id})
    assert video_hash(child.video_path)==video_hash(silence.video_path) and silence.audio_codec is None
    original_timeline=Path(parent.reports['timeline']).read_bytes()
    with pytest.raises(CompileError,match='parent video/reports'):
        render_storyboard(storyboard=revised,assets=manifest,assets_base_dir=tmp_path,
            out_dir=tmp_path/'parent',timeout_s=30,typography={'font_file':_font()},preserve_video_from=preserve)
    assert Path(parent.reports['timeline']).read_bytes()==original_timeline
    with pytest.raises(CompileError,match='parent hash'):
        render_storyboard(storyboard=revised,assets=manifest,assets_base_dir=tmp_path,
            out_dir=tmp_path/'wrong-parent-hash',timeout_s=30,typography={'font_file':_font()},
            preserve_video_from={**preserve,'sha256':'0'*64})
    revised['shots'][0]['on_screen_text']='Unrequested visual change'
    with pytest.raises(CompileError,match='visual'):
        render_storyboard(storyboard=revised,assets=manifest,assets_base_dir=tmp_path,
            out_dir=tmp_path/'blocked-visual',timeout_s=30,typography={'font_file':_font()},preserve_video_from=preserve)
    assert digest(parent.video_path)==parent.sha256


@pytest.mark.parametrize('mode',['collision','intentional','different_times'])
def test_ren_new_008_real_text_collision_is_not_a_passing_layout(tmp_path,mode):
    layers=[{'text':'First heading','y_fraction':.5},{'text':'Second heading','y_fraction':.5}]
    if mode=='intentional':
        for layer in layers:layer.update(allow_overlap=True,overlap_reason='Deliberate layered type study')
    if mode=='different_times':
        layers[0].update(start_s=0,end_s=.5);layers[1].update(start_s=.5,end_s=1)
    result=render_storyboard(storyboard={'output':{'width':320,'height':180,'fps':'12/1'},
        'shots':[{'shot_id':'s1','duration_s':1,'end_card':True,'text_layers':layers}],
        'audio':{'on_missing':'none'}},assets={'schema':'0.1','assets':[]},assets_base_dir=tmp_path,
        out_dir=tmp_path/'render',timeout_s=30,typography={'font_file':_font(),'box_opacity':0})
    assert result.qc['technical_pass']==(mode!='collision')
    assert result.frames==12
    (tmp_path/'collision-qc.json').write_text(json.dumps(result.to_dict(),indent=2),encoding='utf-8')
