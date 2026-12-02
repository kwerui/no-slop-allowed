"""Build one labelled offline animatic through the unchanged public Rendering Engine.

No model calls. Source: the repository's synthetic semantic-demo rectangle (not a
brand reference). Existing tone is a timing cue, not music. Run with --out and --work.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import cv2
from PIL import Image,ImageDraw,ImageFont,ImageOps
from agent.planner import read_brief
from .planning import ground_brief,select_concept,to_plan,digest
from .planning_examples import fixture_reference,fixture_concept
from rendering import render_storyboard


def build(out,work,*,root=None):
    root=Path(root or Path(__file__).resolve().parents[1]); out=Path(out); work=Path(work)
    out.mkdir(parents=True,exist_ok=True);work.mkdir(parents=True,exist_ok=True)
    brief=read_brief(root/'creative/fixtures/planning_product.md')
    ref=fixture_reference(root)
    direction=ground_brief(brief,references=[ref],duration_s=14)
    concept=fixture_concept(direction)
    chosen,selection=select_concept([concept],direction,purpose='offline_animatic')
    plan=to_plan(brief,chosen,direction,selection,17,purpose='offline_animatic')
    cap=cv2.VideoCapture(ref['path']);cap.set(cv2.CAP_PROP_POS_FRAMES,6);ok,frame=cap.read();cap.release()
    if not ok:raise RuntimeError('Cannot decode synthetic source fixture')
    source=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
    font_path=next((p for p in [Path('C:/Windows/Fonts/arial.ttf'),Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')] if p.is_file()),None)
    if font_path is None:raise RuntimeError('An explicit installed Arial/DejaVu font is required')
    def font(n):return ImageFont.truetype(str(font_path),n)
    frames=[]; assets=[]
    for i,shot in enumerate(plan.shots):
        image=Image.new('RGB',(640,360),'#171d23'); draw=ImageDraw.Draw(image)
        draw.text((24,14),'ANIMATIC / PREVIS — NO AI GENERATION',fill='#f6d540',font=font(14))
        draw.text((24,45),concept['name'],fill='white',font=font(25))
        crop=source.crop((25,16,75,54)) if i==0 else source.copy()
        size=[(350,185),(400,190),(170,112),(260,174)][i];crop=ImageOps.contain(crop,size,method=Image.Resampling.NEAREST)
        pos=[((640-crop.width)//2,86),((640-crop.width)//2,84),(438,122),((640-crop.width)//2,88)][i];image.paste(crop,pos)
        if i==2:
            draw.text((28,123),'One source.',fill='white',font=font(26));draw.text((28,156),'A deliberate pause.',fill='white',font=font(22))
        draw.text((24,281),f'S{i+1} | {shot.duration_s:g}s | CAMERA: HOLD | SUBJECT ACTION: NONE',fill='#c9d0d7',font=font(12))
        draw.text((24,299),'Intentional photography. Source fixture only. Sound: quiet timing tone.',fill='#c9d0d7',font=font(10))
        file=work/f's{i+1}.png';image.save(file);frames.append(image)
        assets.append({'asset_id':f's{i+1}-image','shot_id':shot.shot_id,'kind':'image','uri':str(file.resolve()),'sha256':digest(file),'model':'deterministic:offline-layout'})
    tone=root/'frontend/tests/fixtures/tone.wav'
    assets.append({'asset_id':'timing-tone','kind':'audio','uri':str(tone.resolve()),'sha256':digest(tone),'model':'deterministic:fixture-tone'})
    sb={'brief_id':brief.brief_id,'storyboard_id':'agent-b-r1-animatic','output':{'width':640,'height':360,'fps':'24/1'},
        'shots':[{'shot_id':s.shot_id,'asset_id':f'{s.shot_id}-image','duration_s':s.duration_s,'fit':'contain',
                  'on_screen_text':s.on_screen_text,'text_position':'bottom'} for s in plan.shots],
        'audio':{'music':{'asset_id':'timing-tone','gain_db':-28,'loop':True,'fade_in_s':.5,'fade_out_s':1},'on_missing':'none'}}
    (work/'storyboard.json').write_text(json.dumps(sb,indent=2),encoding='utf-8')
    (work/'assets.json').write_text(json.dumps({'schema':'0.1','assets':assets},indent=2),encoding='utf-8')
    art=render_storyboard(storyboard=str(work/'storyboard.json'),assets=str(work/'assets.json'),out_dir=str(work/'render'),
                          typography={'font_file':str(font_path)},timeout_s=120).to_dict()
    shutil.copyfile(art['video_path'],out/'agent-b-round1-animatic.mp4')
    contact=Image.new('RGB',(1280,720)); rendered=cv2.VideoCapture(str(out/'agent-b-round1-animatic.mp4'))
    for i,t in enumerate([1.5,5,9,12.5]):
        rendered.set(cv2.CAP_PROP_POS_MSEC,t*1000);ok,frame=rendered.read()
        if not ok:raise RuntimeError('Could not verify animatic contact frame')
        contact.paste(Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)),((i%2)*640,(i//2)*360))
    rendered.release()
    contact.save(out/'agent-b-round1-contact.jpg',quality=85)
    (out/'agent-b-round1-plan.json').write_text(plan.model_dump_json(indent=2),encoding='utf-8')
    record={'label':'OFFLINE ANIMATIC — NOT A FINISHED AI-GENERATED AD','duration_s':14,'source_reference':ref,
            'source_unchanged':digest(ref['path'])==ref['sha256'],'mp4_sha256':digest(out/'agent-b-round1-animatic.mp4'),
            'renderer':{'render_id':art.get('render_id'),'qc':art.get('qc'),'width':art.get('width'),'height':art.get('height'),'fps':art.get('fps')},
            'limits':['Synthetic geometric object, no approved LV/product photo','No generation or commercial realism','Test tone is not a music or sound-design evaluation',
                      'Held source images are intentional; annotations describe that intent','No pan/zoom/transition capability was added to renderer']}
    (out/'agent-b-round1-verification.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
    return record

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True);parser.add_argument('--work',required=True)
    parser.add_argument('--plan', help='Optional existing Plan JSON for a generic diagnostic animatic')
    parser.add_argument('--font-file', help='Explicit font for the generic plan path')
    parser.add_argument('--fps', default='24/1')
    args=parser.parse_args()
    if args.plan:
        if not args.font_file:
            parser.error('--plan requires --font-file')
        from .animatic_plan import render_plan_animatic
        plan=json.loads(Path(args.plan).read_text(encoding='utf-8'))
        result=render_plan_animatic(plan, workdir=Path(args.work)/'plan-animatic',
                                    out_dir=Path(args.out)/'plan-animatic',
                                    font_file=args.font_file, fps=args.fps)
    else:
        result=build(args.out,args.work)
    print(json.dumps(result,indent=2))
