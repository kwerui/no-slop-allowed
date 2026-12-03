"""Reproducible fourteen-second LOCAL reference edit; no model calls or uploads.

Uses filmed CC0 flower footage documented in frontend/tests/fixtures/README.md.
Audio is a locally composed, deliberately sparse instrumental study, not licensed
commercial music or a model output. Reports prove technical execution, not ad quality.
"""
from __future__ import annotations
import argparse
import asyncio
from copy import deepcopy
import json
import math
from pathlib import Path
import shutil
import struct
import wave
from PIL import Image, ImageDraw, ImageFont
from agent.planner import read_brief, fallback_concept
from core.deadline import Deadline
from core.schemas import EvaluationReport, CheckResult, UsableInterval
from .media import digest, process
from .planning import ground_brief, select_concept, to_plan
from .production import render


def compose_audio(path):
    """Authored warm triads, separated bell accents and a final resolving fifth."""
    rate = 24000
    notes = [(0, 130.81, 5.5, .13), (0, 196, 5.5, .07), (3, 164.81, 5, .08),
             (6.8, 174.61, 4.5, .1), (6.8, 261.63, 4.5, .05),
             (11, 130.81, 3, .12), (11, 196, 3, .06),
             (3, 523.25, 1.4, .08), (7, 659.25, 1.5, .06), (11, 783.99, 1.5, .05)]
    samples = bytearray()
    for i in range(14 * rate):
        t = i / rate
        value = 0
        for start, hz, length, gain in notes:
            local = t - start
            if 0 <= local < length:
                envelope = min(local / .08, 1) * min((length-local) / .7, 1) * math.exp(-local / 2.8)
                value += gain * envelope * (math.sin(2 * math.pi * hz * local) + .18 * math.sin(4 * math.pi * hz * local))
        samples.extend(struct.pack('<h', round(max(-.95, min(.95, value)) * 32767)))
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes(samples)


def reference(path, rid, kind='product'):
    return {'id': rid, 'path': str(path.resolve()), 'sha256': digest(path), 'kind': kind,
            'approval': 'approved', 'allowed_uses': ['production', 'offline_animatic'],
            'provenance': 'Local derivative of documented MDN CC0 flower film; no MDN endorsement; no external transfer authorized'}


def concepts(direction):
    base = fallback_concept(direction)
    base.update(name='A story waiting to open', central_idea='The opening flower becomes a literal beginning for a filmmaker story',
        narrative_device='botanical visual metaphor', story_logic='Promise in the bud; movement reveals possibility; invite a new story',
        production_complexity='low: approved footage, one photograph and a deterministic end card')
    base['assessment'].update(brand_specificity=4, originality=3, message_clarity=5, emotional_potential=4,
                              visual_storytelling=4, technical_feasibility=5)
    base['art_direction'].update(palette='petal vermilion, leaf green and warm ivory', materials='real petals, translucent leaves, soft film grain already in source',
        lighting='existing soft daylight', composition='flower near centre; quiet margins for exact type',
        camera_language='held observation; no gratuitous zoom', typography='restrained sans serif; one short thought per shot',
        continuity='same flower and background throughout; opening progresses in time', atmosphere='quiet anticipation resolving into delight')
    durations = [3, 4, 4, 3]
    copy = ['Some stories', 'begin with', 'a little life.', 'MDN Flower\nOpen footage. New stories.']
    purposes = ['Create curiosity through a tightly framed bud', 'Reveal the first movement of the petals',
                'Resolve anticipation in the open blossom', 'Identify the source film and invite a new story']
    for i, shot in enumerate(base['shots']):
        shot.update(duration_s=durations[i], narrative_purpose=purposes[i],
            subject='The red flower in the MDN source film', subject_identity=direction['advertised_identity'],
            keyframe='The same red flower bud among green leaves' if i < 2 else 'The flower partly open' if i == 2 else 'Deep forest-green graphic field',
            composition='Central flower with negative space around it', lighting='Existing soft daylight',
            reference_ids=[['flower-detail'], ['flower-opening-a'], ['flower-opening-b'], []][i],
            modality='still_photography' if i == 0 else 'source_footage' if i in (1,2) else 'deterministic_graphics',
            use_source_reference=i == 0, requires_exact_identity=i < 3,
            subject_actions=['Petals open gently'] if i in (1,2) else [], camera_movement='hold',
            capability_id='observed-flower-source',
            permitted_fallback='fail' if i in (1,2) else 'hold_as_designed',
            end_state=['Red bud remains visible', 'Petals have begun opening', 'Red blossom is visibly open', 'Exact source name and invitation remain legible'][i],
            audio_intent='Sparse locally composed warm pad; bell at the reveal; gentle resolution',audio_mode='music',
            overlays=([{'text': 'MDN Flower', 'role': 'brand', 'y_fraction': .4, 'size_scale': 1.5},
                       {'text': 'Open footage. New stories.', 'role': 'creative_label', 'y_fraction': .59, 'size_scale': .7},
                       {'text': 'Independent creative study', 'role': 'creative_label', 'y_fraction': .84, 'size_scale': .5}]
                      if i == 3 else [{'text': copy[i], 'role': 'creative_label', 'position': 'bottom', 'size_scale': 1.15}]))
    # Entire last card is creative framing; exact required spans are independently grounded.
    variations = [base]
    second = deepcopy(base)
    second.update(name='The makers field notebook', central_idea='A botanical observation becomes a filmmaker field note with time marks and study labels',
                  narrative_device='field journal', story_logic='Observe, annotate, then invite a new edit')
    second['assessment'].update(originality=4, message_clarity=3, visual_storytelling=3)
    for i, label in enumerate(['OBSERVATION 01', 'Petals / first movement', 'Light / one continuous study']):
        second['shots'][i]['overlays'] = [{'text':label,'role':'creative_label','position':'top','size_scale':.6}]
        second['shots'][i]['narrative_purpose'] = ['Introduce an observational field note', 'Track a visible change in the petals', 'Connect the observation to an edit decision'][i]
    third = deepcopy(base)
    third.update(name='One colour travels', central_idea='Red petals motivate a sequence of abstract red graphic shapes before revealing the source film',
                 narrative_device='colour association', story_logic='A red form gains meaning when its filmed origin appears')
    third['assessment'].update(originality=4, brand_specificity=3, visual_storytelling=3)
    third['shots'][0].update(modality='deterministic_graphics', reference_ids=[], requires_exact_identity=False,
        subject='A flat red graphic field derived from the flower colour', keyframe='Flat vermilion graphic field',
        use_source_reference=False, background='#9C201A', narrative_purpose='Introduce a colour before revealing its origin',
        overlays=[{'text':'A colour.','role':'creative_label'}])
    third['shots'][1]['overlays'] = [{'text':'A source.','role':'creative_label','position':'bottom'}]
    third['shots'][2]['overlays'] = [{'text':'Your next story.','role':'creative_label','position':'bottom'}]
    variations.extend([second, third])
    return variations


async def build(out):
    from rendering.tools import require_tool
    from rendering.probe import ffprobe_json, summarize
    from rendering.color import conversion_filters, input_policy
    repo = Path(__file__).resolve().parents[1]
    out = Path(out).resolve(); out.mkdir(parents=True, exist_ok=False)
    media = out / 'source'; media.mkdir(exist_ok=True)
    source = repo / 'frontend/tests/fixtures/flower.mp4'
    ffmpeg = require_tool('ffmpeg')
    # Two ordered halves, each explicitly slowed from 2.5s to 4s. No invented or frozen tails.
    for name, start in [('opening-a', 0), ('opening-b', 2.5)]:
        await process([ffmpeg, '-nostdin', '-v', 'error', '-y', '-ss', str(start), '-i', source,
            '-t', '4', '-vf', 'trim=duration=2.5,setpts=1.6*(PTS-STARTPTS),fps=24',
            '-an', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', media / (name+'.mp4')], 30)
    color=input_policy(summarize(ffprobe_json(source,timeout=5)),'video')
    still_filters=[*conversion_filters(color),'crop=640:360:160:90',
                   f"scale=960:540:in_color_matrix={color['input_matrix']}:in_range={color['input_range']}",'format=rgb24']
    await process([ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', source,
        '-frames:v', '1', '-vf', ','.join(still_filters), media / 'detail.png'], 20)
    from core import modules
    # CR-003: synthesis runs on a Core-tracked worker, never on the event-loop thread
    await modules.call(lambda: compose_audio(media / 'score.wav'))
    brief = read_brief(repo / 'creative/fixtures/flower_promotion.md')
    refs = [reference(media/'detail.png', 'flower-detail'), reference(media/'opening-a.mp4', 'flower-opening-a'),
            reference(media/'opening-b.mp4', 'flower-opening-b')]
    direction = ground_brief(brief, references=refs)
    proposals = concepts(direction)
    capabilities = {'observed-flower-source': {'state': 'VERIFIED', 'evidence_ref': str(source),
        'modalities': ['source_footage'], 'actions': ['Petals open gently'], 'camera_moves': ['hold'],
        'limitation': 'Observed source footage only; no generative model capability assertion'}}
    chosen, selection = select_concept(proposals, direction, capabilities=capabilities)
    plan = to_plan(brief, chosen, direction, selection, 7, capabilities=capabilities)
    plan = plan.model_copy(update={'production_audio': {'path': str(media/'score.wav'), 'sha256': digest(media/'score.wav'), 'approval': 'approved'},
        'production_design': {'background':'#10251E','text_color':'#F5F1E7'},
        'production_output': {'width': 960, 'height': 540, 'fps': '24/1'}})
    # Explicit source-fixture adapter; these judgements are not independent perception evidence.
    async def local_fixture_evaluator(*, asset, shot, **_):
        checks = [CheckResult(check_id=cid,family=family,mandatory=True,state='PASS',
            shot_ids=[shot.shot_id],confidence=1,evidence=[str(source)],
            time_s=(0,4) if family=='action' else None,
            method='offline-source-fixture; not independent AI identity evaluation')
            for cid,family in [('technical:decode','technical'),('identity@'+shot.shot_id,'identity'),
                               ('action:'+shot.shot_id,'action')]]
        return EvaluationReport(kind='clip' if asset.stage=='motion' else 'keyframe',subject_uri=asset.uri,
            subject_sha256=asset.sha256,plan_id=plan.plan_id,shot_ids=[shot.shot_id],checks=checks,
            reference_hashes={r.reference_id:r.sha256 for r in plan.references if r.reference_id in shot.reference_ids},
            usable_intervals=[UsableInterval(start_s=0,end_s=4,action_state='PASS',
                action_evidence='Offline fixture source progression, no generated quality claim')],
            evaluator_version='OFFLINE_SOURCE_FIXTURE_A2')
    candidate = await render(plan=plan, brief=brief, workdir=out/'work', deadline=Deadline.after(180),
                             evaluate_asset=local_fixture_evaluator)
    shutil.copyfile(candidate.asset_uri, out/'flower-reference-edit.mp4')
    (out/'plan.json').write_text(plan.model_dump_json(indent=2), encoding='utf-8')
    (out/'concepts.json').write_text(json.dumps({'concepts': proposals, 'selection': selection}, indent=2), encoding='utf-8')
    (out/'verification.json').write_text(json.dumps({'kind': 'OFFLINE_REFERENCE_EDIT_NOT_AI_GENERATED',
        'source_sha256': digest(source), 'references': refs, 'candidate': candidate.model_dump(mode='json'),
        'limitations': ['A2 contract consumed; offline fixture judgements only, no independent perceptual certification', 'No live AI generation quality evidence',
                        'CC0 source is not an approved brand/product reference', 'Audio composed locally; not a professionally mastered music library asset']}, indent=2), encoding='utf-8')
    # Actual rendered frames, rather than a pre-render storyboard illustration.
    sheet = Image.new('RGB', (960, 540))
    for i, t in enumerate([1.5, 5, 9, 12.5]):
        frame = out / ('frame-' + str(i) + '.png')
        await process([ffmpeg, '-nostdin', '-v', 'error', '-y', '-ss', str(t), '-i', out/'flower-reference-edit.mp4',
                       '-frames:v', '1', frame], 10)
        with Image.open(frame) as im:
            sheet.paste(im.resize((480,270)), ((i%2)*480, (i//2)*270))
    sheet.save(out/'contact.jpg', quality=91)
    print(json.dumps({'video': str(out/'flower-reference-edit.mp4'), 'sha256': digest(out/'flower-reference-edit.mp4'),
                      'qc': candidate.params['render']['qc']}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    asyncio.run(build(parser.parse_args().out))
