"""Extract approved local source frames and prepare a specification. Never submit/upload."""
import argparse
import asyncio
from dataclasses import asdict
import json
from pathlib import Path
from PIL import Image
from creative.media import digest, process
from creative.routes import motion_comparison_routes, reference_keyframe_route


async def prepare(directory):
    from rendering.tools import require_tool
    repo = Path(__file__).resolve().parents[2]
    directory = Path(directory).resolve(); directory.mkdir(parents=True,exist_ok=True)
    source = repo/'frontend/tests/fixtures/flower.mp4'
    references=[]
    for label, time_s in [('start',0),('middle',2.5)]:
        png=directory/(label+'.png'); image=directory/('flower-reference-'+label+'.jpg')
        await process([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-ss',str(time_s),'-i',source,'-frames:v','1',png],15)
        with Image.open(png) as frame:frame.convert('RGB').save(image,quality=92,optimize=True)
        references.append({'reference_id':'flower-'+label,'uri':'creative/fixtures/'+image.name,
            'sha256':digest(image),'source_uri':'frontend/tests/fixtures/flower.mp4',
            'source_sha256':digest(source),'source_time_s':time_s,
            'rights_evidence':'frontend/tests/fixtures/README.md (MDN CC0)',
            'scope':'local reference study; external transfer NOT AUTHORIZED',
            'brand_approval':'NOT_APPLICABLE: real CC0 subject, no commercial product identity claim'})
    shots=[{'shot_id':'s2','reference_id':'flower-start','edit_duration_s':4,
        'keyframe':'Same closed red bud, purple-edged green leaves, original stem and background. Use approved start reference, preserving petal shape, pigment and leaf proportions. No lettering.',
        'motion':'One continuous locked-camera time-lapse: red bud gently begins to uncurl. Start: closed bud from approved keyframe. End by 4 seconds: small open cup of the same flower. Preserve the stem, leaves, proportions and materials. No camera move or additional blooms. Deliver 5 seconds with complete action inside a continuous 4-second usable interval.'},
        {'shot_id':'s3','reference_id':'flower-middle','edit_duration_s':4,
        'keyframe':'Same red flower at the intermediate cup stage, using approved middle reference. Retain stem, purple-edged green leaves and background. No lettering.',
        'motion':'One continuous locked-camera time-lapse: partly open red flower opens into a full blossom. Start: approved intermediate cup. End by 4 seconds: full red blossom with visible yellow centre. Preserve the same flower identity, leaf arrangement and background. Deliver 5 seconds with complete action inside a continuous 4-second usable interval.'}]
    brief=repo/'creative/fixtures/flower_promotion.md'
    spec={'status':'PREPARED_NOT_EXECUTED_NOT_AUTHORIZED','prepared_on':'2026-12-01',
        'brief':brief.read_text(encoding='utf-8'),'brief_sha256':digest(brief),
        'promoted_subject':'Real MDN CC0 flower source film; independently authored promotion, no MDN commission or endorsement',
        'concepts_evidence':'creative/reference_edit.py:concepts (three authored directions)',
        'selected_concept':'A story waiting to open',
        'selection_reason':'One flower makes the message visible: a beginning becomes a story. Simple progression, clear source invitation, executable offline edit.',
        'storyboard':[{'shot_id':'s1','duration_s':3,'modality':'source_photo','copy':'Some stories'},
            {'shot_id':'s2','duration_s':4,'modality':'generated_video','copy':'begin with'},
            {'shot_id':'s3','duration_s':4,'modality':'generated_video','copy':'a little life.'},
            {'shot_id':'s4','duration_s':3,'modality':'title_card','copy':['MDN Flower','Open footage. New stories.','Independent creative study']}],
        'references':references,'shots':shots,'keyframe_route':asdict(reference_keyframe_route()),
        'motion_routes':{k:asdict(v) for k,v in motion_comparison_routes().items()},
        'comparison':'Same two accepted keyframe byte hashes, prompts and 5s request duration on both routes. Record different native resolutions; normalize viewing canvas only. Randomize blind route labels. No superiority claim before results.',
        'maximum_requests':{'planning':0,'keyframes':2,'motion':4,'evaluation_invocations':6,'evaluation_provider_requests':24,'total_provider_requests':30,'automatic_retries':0,'full_ad_additional_generation':0},
        'financial_exposure':{'currently_authorized_usd':0,'proposed_hard_cap_usd':3,'video_estimate_usd':1.0,
            'keyframe_estimate_usd':'approximately 0.04 for two edits at 0.012 USD/processed MP; input and output counted; confirm rounding',
            'evaluation_estimate_usd':None,'estimated_total_usd':None,
            'enforcement':'Use Agent A SpendingPolicy on the shared Gateway, maximum total USD 3 and conservative per-call pricing. Resolve unknown evaluation/account prices before authorization; no separate spending counter.',
            'limitations':'Public prices are approximate and may vary by resolution. Recheck account-specific prices before authorization.'},
        'pricing_sources':[{'url':'https://fal.ai/pricing','observation':'Kling v2.5 turbo pro I2V 0.07 USD/output second; H3 Max I2V 0.03 USD/output second, normalized public figures'},
            {'url':'https://fal.ai/learn/tools/flux-image-generation-api','observation':'FLUX.2 dev/edit 0.012 USD/processed MP; edits count input and output pixels'}],
        'mandatory_evaluation':['Decode/dimensions valid and all reference/output hashes recorded',
            'A2 technical and identity PASS before animating keyframes; missing reports block',
            'Continuous >=4s interval contains full action and visible intended end state',
            'No extra flowers, unstable stem, petal melting or scene discontinuity',
            'Identity/action failures cannot be compensated by artistic scores',
            'Exact deterministic text; final edit 14s; no frozen tails'],
        'independent_protocol':'Three blinded reviewers compare identity, action, composition, continuity and story usefulness against the same brief/reference frames. Record individual timestamped categorical findings. No fabricated preference statistics. Ties/insufficient evidence remain inconclusive.',
        'artistic_rubric':['specificity','originality','narrative clarity','cinematography','rhythm','typography','sound design','emotional effect'],
        'acceptance':'Both motion shots pass every mandatory check. Only eligible clips enter a 14s edit. Independent review finds no critical defect and clear progression; Agent A owns final acceptance.',
        'stop_conditions':['No paid/upload authorization','Missing configured A2 perception or authoritative financial admission',
            'Rejected keyframe: stop this initial pilot; no additional regeneration requests',
            'Unknown submission/timeout: retain record and stop, never automatically resubmit',
            'No suitable interval: fail route/shot rather than freeze or substitute still',
            'Unknown cost or unenforceable cap: stop before submission'],
        'capability_status':'API input support verified; actual identity/action quality NOT_VERIFIED',
        'offline_reference_edit':'python -m creative.reference_edit --out <local-directory>; filmed-footage edit, not AI quality evidence'}
    spec['execution_checkpoint_consumed']='af978ff7321383c7c8dbdc56dfaa970cb1cb485a'
    spec['evaluation_request_accounting']='Six evaluation invocations may contain up to 24 provider requests, total pilot maximum 30; an invocation is not one paid request.'
    spec['evaluation_checkpoint_consumed']='c2f8adabb6a6499b58f89d352c801291c32384a3'
    spec['required_action_localization']='A2 CheckResult.time_s or observed.action_range_s bounds the complete required action before trimming; global action PASS alone is insufficient.'
    (directory/'round2-flower-pilot.json').write_text(json.dumps(spec,indent=2),encoding='utf-8')
    print(json.dumps({'directory':str(directory),'references':references},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',required=True)
    asyncio.run(prepare(parser.parse_args().out))
