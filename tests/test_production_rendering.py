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


def test_w4_real_overlay_child_preserves_source_and_audio_bytes(tmp_path):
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
            'production_audio':{'path':str(audio),'sha256':digest(audio),'approval':'approved'},
            'production_output':{'width':320,'height':180,'fps':'24/1'}})
        return p.model_copy(update={'plan_id':plan_id}) if plan_id else p
    async def execute():
        parent=await render(plan=make(concept),brief=brief,workdir=tmp_path/'cuts',deadline=Deadline.after(60))
        parent_snapshot=parent.model_dump(mode='json')
        revised=deepcopy(concept);revised['shots'][2]['overlays'][0]['text']='Independent local study'
        child=await render(plan=make(revised,parent.plan_id),brief=brief,workdir=tmp_path/'cuts',
            parent=parent,feedback=NextAction(route_to='creative',instructions='Correct this exact overlay',
                repair_targets=[RepairTarget(shot_ids=['s3'],stage='overlay')]),deadline=Deadline.after(60))
        assert parent.model_dump(mode='json')==parent_snapshot
        return parent,child
    parent,child=asyncio.run(execute())
    assert parent.sha256!=child.sha256 and parent.parent_id is None and child.parent_id==parent.candidate_id
    assert child.params['render']['frames']==144 and child.params['render']['qc']['technical_pass']
    assert child.params['derivation']['operation']=='correct_overlay'
    assert child.params['derivation']['changed_asset_ids']==[] and not child.params['derivation']['spatial_evidence_stale']
    assert [(a.asset_id,a.sha256) for a in child.assets]==[(a.asset_id,a.sha256) for a in parent.assets]
    assert all(digest(a.uri)==a.sha256 for a in parent.assets+child.assets)
    assert not parent.attempt_ids and not child.attempt_ids
    (tmp_path/'preservation-proof.json').write_text(json.dumps({'kind':'REAL_LOCAL_RENDER_NO_GENERATION',
        'parent':parent.model_dump(mode='json'),'child':child.model_dump(mode='json')},indent=2),encoding='utf-8')
