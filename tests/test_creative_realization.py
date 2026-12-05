"""B1 control-flow and actual local media; no live model or artistic-quality scores."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from PIL import Image,ImageDraw
from core.schemas import Brief,Plan,Shot,MediaAsset
from core.deadline import Deadline
from core.evaluation import Analyzers,Judgement
from agent.planner import fallback_concept
from creative.planning import ground_brief,select_concept,to_plan,compile_instructions,ensure_generation_ready
from creative.media import digest,process
from creative.continuity import LABEL_H, PANEL_H, PANEL_W, assess


def panel_center(index):
    return (index % 2 * PANEL_W + PANEL_W // 2,
            index // 2 * (PANEL_H + LABEL_H) + LABEL_H + PANEL_H // 2)


def directed_plan():
    brief=Brief(brief_id='style-fixture',title='Flower Study',path='authored-fixture',
        text='# Flower Study\nPromote a local flower study.\nDelivery: 6 seconds, 16:9.')
    direction=ground_brief(brief);concept=fallback_concept(direction)
    return brief,direction,concept


def test_cr_010_art_direction_reaches_prompts_and_typed_rendering_without_universal_style():
    brief,direction,left=directed_plan();right=deepcopy(left)
    left['art_direction'].update(palette='#10251E #F5F1E7',composition='quiet negative space',
        camera_language='observational locked framing',typography='large restrained headings',
        rendering={'fit':'contain','overlay_y_fraction':.3,'overlay_size_scale':1.4,'end_card_max_frac':.12})
    right['art_direction'].update(palette='#F0CE26 #182447',composition='centered bold graphic field',
        camera_language='graphic orthographic framing',typography='compact lower aligned copy',
        rendering={'fit':'cover','overlay_y_fraction':.7,'overlay_size_scale':.7,'end_card_max_frac':.06})
    plans=[]
    for concept in [left,right]:
        concept['shots'][0].update(composition=concept['art_direction']['camera_language'],
                                   palette=concept['art_direction']['palette'])
        chosen,selection=select_concept([concept],direction);plans.append(to_plan(brief,chosen,direction,selection,1))
        instructions=compile_instructions(concept,concept['shots'][0])
        assert concept['art_direction']['camera_language'] in instructions['keyframe']
        assert instructions['audio']['mode']=='silence' and instructions['duration_s']==1.5
        assert 'cinematic' not in instructions['keyframe']
    assert plans[0].production_design['background']=='#10251E'
    assert plans[1].production_design['background']=='#F0CE26'
    assert plans[0].shots[0].overlays[0].y_fraction==.3
    assert plans[1].shots[0].overlays[0].size_scale==.7
    bad=plans[0].model_copy(update={'production_design':{'background':'#FFFFFF'}})
    with pytest.raises(ValueError,match='art direction'):ensure_generation_ready(bad,executor='modality-aware-v2')


def test_cr_010_real_distinct_style_edits_have_exact_frames_and_different_pixels(tmp_path,monkeypatch):
    from creative.production import render
    from creative import _font
    brief,_,_=directed_plan();results=[]
    source=Path(__file__).resolve().parents[1]/'creative/fixtures/flower-reference-start.jpg'
    reference={'id':'local-flower','path':str(source),'sha256':digest(source),'kind':'product','approval':'approved',
        'allowed_uses':['production'],'provenance':'Repository MDN CC0 derivative; no transfer permission implied'}
    direction=ground_brief(brief,references=[reference]);base=fallback_concept(direction)
    base['shots'][0].update(modality='still_photography',use_source_reference=True,reference_ids=['local-flower'])
    font=_font();assert font
    configuration=tmp_path/'creative.json'
    configuration.write_text(json.dumps({'approved_fonts':[{'id':'fixture-font','path':font,'sha256':digest(font),
        'approval':'approved','license':'Installed local font used only for local rendering; not redistributed',
        'provenance':'Explicit local regression configuration'}]}),encoding='utf-8')
    monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(configuration))
    async def execute():
        for index,(background,text,y,scale) in enumerate([('#10251E','#F5F1E7',.3,1.3),('#F0CE26','#182447',.7,.7)]):
            concept=deepcopy(base)
            concept['art_direction'].update(palette=background+' '+text,rendering={'overlay_y_fraction':y,'overlay_size_scale':scale})
            if index==0:concept['art_direction']['rendering']['font_id']='fixture-font'
            chosen,selection=select_concept([concept],direction)
            plan=to_plan(brief,chosen,direction,selection,1).model_copy(update={'production_output':{'width':320,'height':180,'fps':'12/1'}})
            candidate=await render(plan=plan,brief=brief,workdir=tmp_path/str(index),deadline=Deadline.after(45))
            assert candidate.params['render']['frames']==72 and candidate.params['render']['qc']['technical_pass']
            published=json.loads((Path(candidate.params['creative_dir'])/'storyboard.json').read_text(encoding='utf-8'))
            assert published['render_sha256']==candidate.sha256
            assert published['production_timeline']['duration_ticks']==72
            assert 'path' not in published['production_timeline']['text']['font']
            timeline=json.loads(Path(candidate.params['render']['reports']['timeline']).read_text(encoding='utf-8'))
            assert timeline['video_track'][1]['card']['background']==background
            assert timeline['canvas']['background']==background
            assert timeline['text']['style']['color']==text
            assert timeline['text']['items'][0]['y_fraction']==y
            if index==0:assert timeline['text']['font']['sha256']==digest(font)
            results.append({'sha256':candidate.sha256,'frames':72,'design':dict(plan.production_design)})
    asyncio.run(execute());assert results[0]['sha256']!=results[1]['sha256']
    (tmp_path/'style-proof.json').write_text(json.dumps({'kind':'REAL_LOCAL_DIAGNOSTIC_STYLE_NOT_AI_QUALITY','renders':results},indent=2),encoding='utf-8')


@pytest.fixture
def boundary(tmp_path):
    left=tmp_path/'left.png';right=tmp_path/'right.png'
    Image.new('RGB',(96,64),'red').save(left);Image.new('RGB',(96,64),'blue').save(right)
    def plan(mode):
        return Plan(brief_id='boundary-fixture',plan_id='boundary-plan',concept='Synthetic boundary check',format='fixture',
            duration_s=2,shots=[Shot(shot_id='s1',duration_s=1,description='fixture'),Shot(shot_id='s2',duration_s=1,description='fixture')],
            creative_planning={'selected_concept':{'shots':[{'shot_id':'s1'},{'shot_id':'s2','continuity_from_previous':{
                'mode':mode,'expectation':'Same synthetic red subject; action proceeds left to right without a reset'}}]}},production_output={'fps':'4/1'})
    def asset(path,aid):return MediaAsset(asset_id=aid,shot_id='s1' if aid=='left' else 's2',stage='keyframe',
        uri=str(path),sha256=digest(path),intended_media_type='image',actual_media_type='image')
    shots=[{'shot_id':'s1','asset_id':'left','duration_s':1},{'shot_id':'s2','asset_id':'right','duration_s':1}]
    async def execute(mode='same_identity',inspector=None,files=None):
        return await assess(plan=plan(mode),assets=files or [asset(left,'left'),asset(right,'right')],shots=shots,
            root=tmp_path,deadline=Deadline.after(15),analyzers=Analyzers(inspect_image=inspector))
    return SimpleNamespace(**locals())


def test_cr_023_boundary_identity_uses_actual_sampled_pixels_not_prompt_similarity(boundary):
    def synthetic_inspector(path,questions,**kw):
        with Image.open(path) as sheet:
            left=sheet.getpixel(panel_center(1));right=sheet.getpixel(panel_center(2))
        return {questions[0].question_id:Judgement(state='PASS' if left==right else 'FAIL',
            evidence=(f'Synthetic fixture center RGB: {left} vs {right}',),method='synthetic_pixel_fixture_not_general_identity')}
    result=asyncio.run(boundary.execute(inspector=synthetic_inspector))
    assert result[0]['state']=='FAIL' and result[0]['mandatory']
    assert len(result[0]['observed']['frames'])==4
    assert result[0]['observed']['source_hashes']['s1']==digest(boundary.left)
    matching=[boundary.asset(boundary.left,'left'),boundary.asset(boundary.left,'right')]
    assert asyncio.run(boundary.execute(inspector=synthetic_inspector,files=matching))[0]['state']=='PASS'


def test_cr_023_intentional_montage_and_missing_analyzer_are_not_false_success(boundary):
    def forbidden(*a,**kw):raise AssertionError('Intentional discontinuity must not request comparison')
    assert asyncio.run(boundary.execute(mode='intentional_discontinuity',inspector=forbidden))[0]['state']=='NOT_APPLICABLE'
    missing=asyncio.run(boundary.execute())
    assert missing[0]['state']=='NOT_VERIFIED' and missing[0]['reason']


def test_continuity_samples_the_quantized_outgoing_frame_from_local_video(boundary):
    from rendering.tools import run,require_tool
    frames=boundary.tmp_path/'frames';frames.mkdir()
    for index,color in enumerate(['red','red','red','blue','blue','blue']):
        Image.new('RGB',(96,64),color).save(frames/f'{index:02d}.png')
    video=boundary.tmp_path/'clock.mp4'
    assert run([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-framerate','12','-i',str(frames/'%02d.png'),
        '-c:v','libx264','-pix_fmt','yuv420p',str(video)],timeout=10).returncode==0
    left=boundary.asset(video,'left').model_copy(update={'stage':'motion','actual_media_type':'video'})
    right=boundary.asset(boundary.right,'right')
    shots=[{'shot_id':'s1','asset_id':'left','duration_s':.21,'source_in_s':.06},
           {'shot_id':'s2','asset_id':'right','duration_s':.18}]
    def inspect(path,questions,**_):
        with Image.open(path) as sheet:
            r,_,b=sheet.getpixel(panel_center(1))
        return {questions[0].question_id:Judgement(state='PASS' if b>r else 'FAIL',evidence=('offline pixel fixture',))}
    result=asyncio.run(assess(plan=boundary.plan('same_identity'),assets=[left,right],shots=shots,
        root=boundary.tmp_path,deadline=Deadline.after(20),analyzers=Analyzers(inspect_image=inspect),delivery_fps='12/1'))[0]
    assert result['state']=='PASS'
    assert [row['source_tick'] for row in result['observed']['frames']]==[1,3,0,1]
    from rendering import render_storyboard
    rendered=render_storyboard(storyboard={'output':{'width':96,'height':64,'fps':'12/1'},'shots':shots},
        assets={'assets':[{'asset_id':a.asset_id,'kind':a.actual_media_type,'uri':a.uri} for a in (left,right)]},
        assets_base_dir=boundary.tmp_path,out_dir=boundary.tmp_path/'render')
    last=boundary.tmp_path/'outgoing.png'
    assert run([require_tool('ffmpeg'),'-nostdin','-v','error','-i',str(rendered.video_path),
        '-vf',"select='eq(n,2)'",'-frames:v','1',str(last)],timeout=10).returncode==0
    with Image.open(last) as image:
        r,g,b=image.getpixel((48,32))
    assert b>r and rendered.frames==5 and rendered.qc['technical_pass']
    (boundary.tmp_path/'continuity-proof.json').write_text(json.dumps({
        'sha256':rendered.sha256,'frames':rendered.frames,'outgoing_rgb':[r,g,b],
        'sample_source_ticks':[row['source_tick'] for row in result['observed']['frames']]},indent=2),encoding='utf-8')


def test_cr_023_tampered_contact_cannot_keep_a_pass(boundary):
    def corrupt(path,questions,**kw):
        Path(path).write_bytes(b'changed')
        return {questions[0].question_id:Judgement(state='PASS',evidence=('MOCK PASS',),method='MOCK')}
    report=asyncio.run(boundary.execute(inspector=corrupt))
    assert report[0]['state']=='NOT_VERIFIED' and 'changed' in report[0]['reason']


def test_cr_023_actual_motion_boundary_detects_a_position_reset(tmp_path,boundary):
    from rendering.tools import require_tool
    folder=tmp_path/'frames';folder.mkdir()
    for index in range(8):
        frame=Image.new('RGB',(96,64),'black');ImageDraw.Draw(frame).rectangle((8+4*index,20,20+4*index,32),fill='red')
        frame.save(folder/f'{index:02}.png')
    video=tmp_path/'synthetic-motion.mp4'
    async def execute():
        await process([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-framerate','4','-i',str(folder/'%02d.png'),
            '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(video)],10)
        assets=[MediaAsset(asset_id=aid,shot_id=sid,stage='motion',uri=str(video),sha256=digest(video),
            intended_media_type='video',actual_media_type='video') for aid,sid in [('left','s1'),('right','s2')]]
        def inspect(path,questions,**kw):
            with Image.open(path) as sheet:
                positions=[]
                for x,y in map(panel_center, (1, 2)):
                    # The original 96x64 fixture is centered at native size, even in a large contact sheet.
                    panel=sheet.crop((x-48,y-32,x+48,y+32));points=[px for py in range(64) for px in range(96)
                        if (lambda rgb:rgb[0]>150 and rgb[1]<100 and rgb[2]<100)(panel.getpixel((px,py)))]
                    positions.append(sum(points)/len(points)/96)
            delta=positions[1]-positions[0]
            return {questions[0].question_id:Judgement(state='PASS' if 0<=delta<.1 else 'FAIL',
                evidence=(f'Synthetic red-marker boundary delta {delta:.4f} canvas widths',),method='synthetic_action_fixture_only')}
        shots=deepcopy(boundary.shots);shots[1]['source_in_s']=1
        good=await assess(plan=boundary.plan('continuous_action'),assets=assets,shots=shots,root=tmp_path,deadline=Deadline.after(20),analyzers=Analyzers(inspect_image=inspect))
        shots[1]['source_in_s']=0
        bad=await assess(plan=boundary.plan('continuous_action'),assets=assets,shots=shots,root=tmp_path,deadline=Deadline.after(20),analyzers=Analyzers(inspect_image=inspect))
        return good,bad
    good,bad=asyncio.run(execute())
    assert good[0]['state']=='PASS' and bad[0]['state']=='FAIL'


def test_new08_slow_boundary_cannot_starve_the_next_one(tmp_path,monkeypatch):
    import time
    import creative.continuity as continuity
    monkeypatch.setattr(continuity,'BOUNDARY_BUDGET_S',2)
    red=tmp_path/'r.png';Image.new('RGB',(96,64),'red').save(red)
    keep={'mode':'same_identity','expectation':'Same synthetic red subject'}
    plan=Plan(brief_id='b',plan_id='p3',concept='c',format='fixture',duration_s=3,
        shots=[Shot(shot_id=f's{i}',duration_s=1,description='fixture') for i in (1,2,3)],
        creative_planning={'selected_concept':{'shots':[{'shot_id':'s1'},{'shot_id':'s2','continuity_from_previous':keep},
            {'shot_id':'s3','continuity_from_previous':keep}]}},production_output={'fps':'4/1'})
    assets=[MediaAsset(asset_id=f'a{i}',shot_id=f's{i}',stage='keyframe',uri=str(red),sha256=digest(red),
        intended_media_type='image',actual_media_type='image') for i in (1,2,3)]
    shots=[{'shot_id':f's{i}','asset_id':f'a{i}','duration_s':1} for i in (1,2,3)]
    def inspector(path,questions,**kw):
        if questions[0].question_id.endswith('s1:s2'):time.sleep(2.5)       # the first comparison is slow
        return {questions[0].question_id:Judgement(state='PASS',evidence=('fixture',),method='fixture')}
    result=asyncio.run(assess(plan=plan,assets=assets,shots=shots,root=tmp_path,deadline=Deadline.after(30),
        analyzers=Analyzers(inspect_image=inspector)))
    states={r['check_id']:r['state'] for r in result}
    assert states['continuity:s2:s3']=='PASS', states
