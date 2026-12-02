"""Authored offline examples, not live model output or originality evidence."""
from copy import deepcopy
from pathlib import Path
from agent.planner import fallback_concept
from .planning import digest


def event_competition(direction):
    base=fallback_concept(direction)
    graphic=deepcopy(base)
    graphic.update(name='The brief is the stage',central_idea='A single page becomes a visual stage for decisions, not a simulated software demo',
                   narrative_device='single_visual_metaphor',story_logic='An empty page, a deliberate choice, the stakes, the named event',
                   message='A one-day creative AI hackathon turns briefs into finished videos',
                   emotional_intent='Creative possibility within a clear one-day constraint',production_complexity='low; deterministic graphic panels')
    graphic['art_direction'].update(palette='warm paper, charcoal, a single electric yellow accent',materials='paper rectangles and ink rules',
                                  composition='one page-shaped field at changing scale; type remains outside the generated scene',
                                  camera_language='held graphic compositions with motivated hard cuts',atmosphere='energetic restraint')
    descriptions=['One small empty page-shaped field surrounded by negative space',
                  'The same page now carries three deliberate abstract marks; not generated writing',
                  'A single accent rectangle expands the composition around a reserved factual prize overlay',
                  'Return to the page silhouette with generous room for the complete event identity']
    purposes=['Establish the blank brief as creative possibility','Make choosing an idea visually tangible',
              'State the stakes exactly','Identify the event without a synthetic interface']
    for shot,description,purpose in zip(graphic['shots'],descriptions,purposes):
        shot.update(keyframe=description,narrative_purpose=purpose,composition='A clear single visual focus and reserved type area')
    organizer=next(f for f in direction['facts'] if '36 Labs and fal' in f['text'])
    graphic['shots'][1]['overlays']=[{'text':'36 Labs and fal','role':'factual','fact_id':organizer['id']}]
    graphic['shots'][2]['overlays']=[{'text':'$4,000','role':'factual','fact_id':next(f['id'] for f in direction['facts'] if f['text']=='$4,000')}]
    graphic['shots'][3]['overlays']=[{'text':direction['advertised_identity'],'role':'brand'}]
    graphic['assessment'].update(brand_specificity=4,message_clarity=4,technical_feasibility=5,visual_storytelling=4,emotional_potential=3,originality=3)
    observational=deepcopy(base)
    observational.update(name='Decisions around one table',central_idea='Observe a team making different creative choices around one shared table',
                         narrative_device='observational_source_story',story_logic='Use genuine event footage to connect decisions with their results',
                         production_complexity='medium; approved location and people footage required')
    for shot in observational['shots']:
        shot.update(modality='source_footage',reference_ids=['ref:approved-event-footage'],capability_id='source:verified-edit',
                    keyframe='A genuine cleared event frame whose participants and location are documented',permitted_fallback='fail')
    observational['assessment'].update(brand_specificity=5,originality=3,visual_storytelling=4,technical_feasibility=4)
    ambitious=deepcopy(base)
    ambitious.update(name='A machine builds the room',central_idea='A complex machine assembles a hackathon venue from floating parts',
                     narrative_device='physical_transformation',story_logic='Mechanical assembly reveals the event',production_complexity='high; rejected before production')
    ambitious['shots'][0].update(modality='generative_motion',subject_actions=['assemble the venue','transform into a film'],permitted_fallback='fail',complexity=5)
    ambitious['assessment']=dict.fromkeys(ambitious['assessment'],5)
    return {'concepts':[graphic,observational,ambitious], 'fixture_notice':'Authored deterministic responses; ratings are illustrative, not human preference or model quality data'}


def fixture_reference(root):
    path=Path(root)/'outputs/semantic-demo/original.mp4'
    return {'id':'ref:synthetic-yellow-product','path':str(path.resolve()),'sha256':digest(path),'approval':'approved',
            'allowed_uses':['offline_animatic'],'kind':'product',
            'provenance':'Repository synthetic colored rectangle; semantic/demo.py run_demo, offline fixture only'}


def fixture_concept(direction):
    concept=fallback_concept(direction)
    concept.update(name='One form, three scales',central_idea='A consistent yellow form becomes recognizable through scale and negative space',
                   narrative_device='observational_detail',story_logic='A graphic detail becomes a recognizable whole and returns as a signature',
                   emotional_intent='Quiet recognition',production_complexity='low; fixed local source and deterministic layout')
    concept['art_direction'].update(palette='charcoal, warm white, source yellow',materials='unmodified synthetic source pixels in graphic frames',
        lighting='source fixture lighting only; no inferred photorealism',composition='alternate detail, wide view and negative space',
        camera_language='intentional held source photography; scale changes occur at cuts',
        typography='large concept label, medium exact brand copy, small production annotations',continuity='same hash-bound source frame throughout',atmosphere='quiet and deliberate')
    purposes=['Invite attention to one geometric detail','Reveal that the same form has not changed identity',
              'Use negative space to test immediate recognition','Resolve with exact fictional product identity']
    for i,s in enumerate(concept['shots']):
        s.update(narrative_purpose=purposes[i],modality='still_photography',use_source_reference=True,
                 reference_ids=['ref:synthetic-yellow-product'],requires_exact_identity=True,duration_s=[3,4,4,3][i],
                 keyframe=['Close view of the approved synthetic yellow form','Wide view of the same approved source frame',
                           'Small approved source frame at the right of generous negative space','Centered approved source frame under exact identity'][i],
                 subject='The same synthetic yellow rectangle',camera_movement='hold',end_state='The same approved form remains unchanged',
                 audio_intent='Optional quiet test tone as a timing placeholder; no final music or sound-design claim',
                 overlays=[{'text':['ONE FORM','SAME IDENTITY','ROOM TO RECOGNISE IT',direction['advertised_identity']][i],
                            'role':'brand' if i==3 else 'creative_label'}])
    concept['assessment'].update(brand_specificity=4,message_clarity=4,technical_feasibility=5,visual_storytelling=4)
    return concept
