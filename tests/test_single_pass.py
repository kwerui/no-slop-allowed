"""Exercise actual planning, routing, acquisition, FFmpeg and export with only provider transport substituted."""
import asyncio
from functools import partial
from dataclasses import replace
import json
import os
import subprocess
from pathlib import Path

from PIL import Image
import pytest

from core.config import ExecutionConfig
from core.entry import execute, prepare
from core.providers import TransportResult
from core.schemas import Brief
from creative.cinematic_direction import FIELDS, LOCKED, MASTER_FIELDS
from creative.planning import ground_brief
from creative.single_pass import EditorialProfile, validate_storyboard


def example(brief, profile):
    direction = ground_brief(brief, duration_s=profile.duration)
    identity = direction['advertised_identity']
    ids = [direction['facts'][0]['id']]
    scales = ('establishing', 'wide', 'medium', 'close-up', 'macro', 'pov')
    dsl = ('/EWS', '/WS', '/MS', '/CU', '/ECU', '/POV')
    beats = [
        ('atelier threshold', 'light changes on the doorway', 'establish the workshop'),
        ('window and workbench', 'the curtain lifts', 'bring daylight onto the bench'),
        ('artisan at the table', 'the artisan leans toward the table', 'introduce the maker'),
        ('leather edge', 'a fingertip follows the edge', 'reveal the finish'),
        ('needle eye', 'the thread slides through the needle', 'show a precise craft detail'),
        ('work from the artisan viewpoint', 'the hand lowers the needle', 'bring the viewer into the work'),
        ('trunk by the window', 'the lid lifts', 'reveal the interior'),
        ('atelier passage', 'a traveller steps into the passage', 'move the story to travel'),
        ('bag beside the door', 'a hand lifts the bag', 'show the bag in use'),
        ('brass fastener', 'a finger clicks the clasp', 'underline the finishing touch'),
        ('grain around the handle', 'the handle gently settles', 'read the material through touch'),
        ('finished trunk from the maker viewpoint', 'light travels across the leather', 'end on the finished object'),
    ]
    concept = {'name': 'From Workbench to Journey', 'advertised_identity': identity,
        'central_idea': 'Follow one object from the atelier to its next journey',
        'narrative_device': 'A sequence of tactile gestures', 'story_logic': 'Setting, craft, then movement',
        'message': 'Care accompanies the object', 'emotional_intent': 'Attentive warmth', 'brand_fact_ids': ids,
        'claims': [], 'art_direction': {k: 'Warm editorial light' for k in
            ('palette','materials','lighting','composition','camera_language','typography','continuity','atmosphere')},
        'shots': []}
    concept['art_direction']['identity'] = identity
    for i, (subject, action, purpose) in enumerate(beats[:profile.shots]):
        concept['shots'].append({'shot_id': f's{i}', 'narrative_purpose': purpose, 'subject': subject,
            'subject_identity': identity, 'brand_link': 'The same atelier and leather', 'fact_ids': ids,
            'composition': f'Frame {subject} at the {scales[i%6]} scale', 'lighting': 'Warm window light',
            'modality': 'generative_motion', 'duration_s': profile.shot_s, 'camera_movement': ('static', 'pan right', 'slow push in')[i%3],
            'end_state': f'{subject} settles in frame', 'keyframe': f'Opening view of {subject} under window light',
            'subject_actions': [action], 'permitted_fallback': 'fail', 'audio_intent': 'A tactile contact',
            'audio_mode': 'unspecified', 'sound_cue': ('wood','cloth','leather','metal','paper','step')[i%6],
            'shot_scale': scales[i%6], 'camera_angle': ('eye level','high angle','over the shoulder')[i%3],
            'camera_dsl': dsl[i%6] + ('', ' /PAN:R', ' /DOLLYIN:SLOW')[i%3], 'overlays': []})
    concept['shots'][1]['rendering'] = {'transition_in': {'type': 'dissolve', 'duration_s': .2}}
    concept['shots'][0]['action_stages'] = [
        {'stage_id':'approach','start_s':0,'end_s':.6,'event':'The light approaches the doorway'},
        {'stage_id':'settle','start_s':.6,'end_s':1.5,'event':'The frame settles into warm light',
         'depends_on':'approach'}]
    concept['shots'][-1]['audio_mode'] = 'sound'
    concept['shots'][-1]['overlays'] = [{'text': identity, 'role': 'brand'}] + [
        {'text': word, 'role': 'creative_label'} for word in direction['mandatory_copy'] if word != identity]
    return direction, {'concepts': [concept], 'master_direction': {
        name: f'Warm tactile anticipation and release for {name}' for name in MASTER_FIELDS}}


def shot_response(shot):
    sid = shot['shot_id']
    components = {key: f'{sid} {key.replace("_", " ")} in warm window light' for key in FIELDS}
    components.update({key: shot[field] for key, field in LOCKED.items()})
    components['secondary_objects'] = {'not_applicable': 'The opening view isolates the shot subject.'}
    components['subject_movement'] = shot['subject_actions'][0] + ' with continuous natural development'
    components['camera_trajectory'] = 'Hold attention on the developing action at the focal plane'
    components['lens'] = f'{sid} spherical lens with gentle edge falloff'
    selected = ['native_audio' if shot['audio_mode'] == 'sound' else 'foley']
    for condition, capability in (
        (shot.get('action_stages'), 'temporal_choreography'),
        (shot.get('rendering', {}).get('transition_in'), 'creative_transition'),
        (shot.get('overlays'), 'deterministic_text'),
    ):
        if condition:
            selected.append(capability)
    execution = {}
    if sid == 's2':
        selected += ['motion_graphics', 'visual_rhythm']
        execution['graphics'] = [{'type': 'rectangle_fade_in', 'box_xywh': [20, 140, 280, 6],
                                  'color': '#204080', 'fade_s': .5}]
        execution['visual_intent'] = {'phase': 'anticipation', 'cut_reason': 'Bring attention to the maker'}
    return {'shot_id': sid, 'components': components, 'capabilities': selected, 'execution': execution}


class FixtureTransport:
    paid = False
    supports_cancel = True

    def __init__(self, response, sources, *, malformed=False):
        self.response = response
        self.sources = sources
        self.requests = []
        self.counters = {}
        self.malformed = malformed
        self.active = self.peak = 0
        self.web_research = False

    async def submit(self, endpoint, arguments):
        if 'text-to-image' in endpoint or 'image-to-video' in endpoint:
            work, = (self.sources.parent/'output'/'atelier'/'work').glob('*')
            prompts = json.loads((work/'compiled-prompts.json').read_bytes())
            assert (work/'direction'/'cinematic-references.json').is_file()
            assert len(prompts) == 24 and len(list((work/'direction').glob('*-direction.json'))) == 13
            assert (endpoint, arguments['prompt']) in {(row['endpoint'], row['prompt']) for row in prompts.values()}
        self.requests.append((endpoint, arguments))
        return str(len(self.requests))

    async def result(self, endpoint, request_id):
        i = self.counters.get(endpoint, 0)
        self.counters[endpoint] = i + 1
        if endpoint == 'openrouter/router':
            if self.malformed:
                return TransportResult({'output': '{'})
            payload = json.loads(self.requests[int(request_id)-1][1]['prompt'])
            if 'assigned_shot' in payload:
                self.active += 1
                self.peak = max(self.peak, self.active)
                await asyncio.sleep(.03)
                self.active -= 1
                proposal = shot_response(payload['assigned_shot'])
                ids = [tid for ref in payload['cinematic_references'] for tid in ref['techniques']]
                assert 'met-excusado:low-angle' in ids
                proposal['reference_applications'] = {'camera_position':['met-excusado:low-angle']}
                proposal['components']['camera_position'] = 'Set camera below the object midpoint and favor its edge highlight'
                if self.web_research and payload['assigned_shot']['shot_id'] == 's0':
                    ref = next(ref for ref in payload['cinematic_references'] if ref['id']=='commons-101')
                    technique = ref['technique_evidence']['commons-101:edge-layout']
                    x = technique['metrics']['edge_center_x']
                    proposal['reference_applications']['focus'] = ['commons-101:edge-layout']
                    proposal['components']['focus'] = f'Keep the door hardware crisp near {x:.0%} across the opening frame'
                if self.web_research and payload['assigned_shot']['shot_id'] == 's11':
                    proposal['reference_applications']['sound_design'] = ['commons-101:audio-accent']
                    proposal['components']['sound_design'] = 'Keep ambience low, then sound one close contact as the handle settles'
                if payload['assigned_shot']['shot_id'] == 's2':
                    assert payload['required_techniques'] == ['honda-cog:causal-reveal']
                    proposal['reference_applications']['sound_design'] = ['honda-cog:causal-reveal']
                    proposal['components']['sound_design'] = 'Place a close leather contact at the moment the hand reaches the bench'
                    proposal['execution']['sound_offset_s'] = .45
                return TransportResult({'output':json.dumps(proposal),'reasoning':'PRIVATE-RATIONALE-DO-NOT-EXPOSE'},cost_usd=.03)
            assert 15 <= len(payload['cinematic_research']['references']) <= 20
            assert {row['kind'] for row in payload['cinematic_research']['references']} >= {
                'film','campaign','fashion_film','music_video','photography'}
            techniques = {tid for row in payload['cinematic_research']['references'] for tid in row['techniques']}
            assert 'met-excusado:low-angle' in techniques
            extra = []
            if self.web_research:
                clip = next(row for row in payload['cinematic_research']['references'] if row['id']=='commons-101')
                assert clip['analysis']['streams'] == {'visual':'sampled','audio':'sampled'}
                assert clip['technique_evidence']['commons-101:audio-accent']['basis'] == 'observed'
                assert clip['technique_evidence']['commons-101:edge-layout']['timecode_s'] is not None
                extra = [
                    {'technique_id':'commons-101:edge-layout','target':'shot:s0',
                     'application':'Lead attention to the hardware with local detail in the opening.'},
                    {'technique_id':'commons-101:audio-accent','target':'shot:s11',
                     'application':'Use one close sound accent to complete the reveal.'}]
            return TransportResult({'output': json.dumps({**self.response, 'reference_influences':[
                {'technique_id':'met-excusado:low-angle','target':'art_direction',
                 'application':'Give familiar leatherwork a sculptural silhouette with a low foreground perspective.'},
                {'technique_id':'honda-cog:causal-reveal','target':'shot:s2',
                 'application':'Time the tactile sound to the maker making first contact with the material.'}
            ]+extra}),'reasoning':'PRIVATE-RATIONALE-DO-NOT-EXPOSE'},cost_usd=.03)
        if 'text-to-image' in endpoint:
            return TransportResult({'images': [{'url': str(self.sources/f'{i}.png')}]})
        if 'image-to-video' in endpoint:
            return TransportResult({'video': {'url': str(self.sources/f'{i}.mp4')}})
        raise AssertionError(f'Unexpected request to {endpoint}')

    async def cancel(self, endpoint, request_id):
        return True


def fixture(tmp_path, monkeypatch, *, malformed=False):
    from creative.experiments.production_config import build
    sources = tmp_path/'fixtures'
    sources.mkdir()
    from creative.single_pass_sound import write_cue
    from core.fileops import sha256_file
    (sources/'references.json').write_text('[]')
    music = sources/'score.wav'
    write_cue(music, 'room', 18.1, 4)
    (sources/'audio-sources.json').write_text(json.dumps([{'id': 'offline-score', 'kind': 'music',
        'path': music.name, 'sha256': sha256_file(music), 'approval': 'approved',
        'license': 'local test fixture', 'provenance': 'procedural test cue', 'allowed_uses': ['production']}]))
    cfg_path = Path(build(sources, tmp_path/'config')['config'])
    data = json.loads(cfg_path.read_bytes())
    data['cinematic_web_research'] = False
    data['production_output'] = {'width': 320, 'height': 180, 'fps': '30/1'}
    cfg_path.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setenv('SLON_CREATIVE_CONFIG', str(cfg_path))
    brief = Brief(brief_id='atelier', path='atelier.md', title='Atelier Field', text='Brand: Atelier Field\nFacts:\n- Atelier Field makes leather trunks.')
    profile = EditorialProfile()
    _, response = example(brief, profile)
    transport = FixtureTransport(response, sources, malformed=malformed)
    config = ExecutionConfig(budget_s=2400, paid_authorized=True, uploads_authorized=True,
        max_spend_usd=50, max_call_usd=4, max_requests=37, planning_model='anthropic/claude-sonnet-5.5')
    return brief, profile, sources, transport, prepare(config, transport=transport, journal=tmp_path/'journal.jsonl')


def test_fresh_single_pass_mp4_and_project(tmp_path, monkeypatch):
    brief, profile, sources, transport, setup = fixture(tmp_path, monkeypatch)
    for i in range(profile.shots):
        color = (20*i, 20, 130)
        Image.new('RGB',(160,90), color).save(sources/f'{i}.png')
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=30:d=4',
            '-f','lavfi','-i','sine=frequency=240:duration=4', '-vf',f'hue=h={i*20}',
            '-threads','1','-c:v','libx264','-c:a','aac',str(sources/f'{i}.mp4')], check=True, timeout=15)
    from creative import single_pass, research
    from urllib.parse import parse_qs, urlsplit
    reference_video = sources/'reference.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=30:d=4',
        '-f','lavfi','-i','sine=frequency=240:duration=4',
        '-af',"volume='if(between(t,1.3,1.5),1,0.05)':eval=frame",'-threads','1','-c:v','libx264',
        '-pix_fmt','yuv420p','-c:a','aac',str(reference_video)],check=True,timeout=15)
    website_calls = []
    def page(sid, name, path, mime, license_name='CC BY-SA 4.0'):
        return {'pageid':sid,'title':'File:'+name,'imageinfo':[{'mime':mime,'width':160,'height':90,
            'descriptionurl':'https://commons.wikimedia.org/wiki/File:'+name,
            'url':'https://upload.wikimedia.org/wikipedia/commons/local/'+name+'?utm_source=commons.wikimedia.org',
            'size':path.stat().st_size,
            'extmetadata':{'LicenseShortName':{'value':license_name},
                'ImageDescription':{'value':'Leather short film commercial' if mime=='video/mp4' else 'Leather photograph'},
                'LicenseUrl':{'value':'https://creativecommons.org/licenses/by-sa/4.0/'},
                'Artist':{'value':'Offline fixture author'}}}]}
    async def public_get(url, **kw):
        website_calls.append(url)
        route = urlsplit(url)
        if route.hostname == 'commons.wikimedia.org':
            query = parse_qs(route.query)['gsrsearch'][0].split(' filetype:',1)[0]
            assert 'Atelier Field' not in query and 'makes' not in query
            if query.endswith('short film'):
                unrelated = page(104,'unrelated.mp4',reference_video,'video/mp4')
                unrelated['imageinfo'][0]['extmetadata']['ImageDescription']['value'] = 'Unrelated camera test'
                rows = [unrelated,page(101,'reference.mp4',reference_video,'video/mp4')]
            elif query.endswith('photograph'):
                image = page(102,'0.png',sources/'0.png','image/png')
                image['imageinfo'][0].update(width=4000,height=2000,size=9_000_000,thumbwidth=160,
                    thumbheight=90,thumbmime='image/png',thumburl='https://thumb.wikimedia.org/wikipedia/commons/thumb/0.png?utm_source=commons.wikimedia.org')
                rows = [image]
            elif query.endswith('music video'):
                raise OSError('fixture unavailable public search')
            else:
                rows = [page(103,'denied.mp4',reference_video,'video/mp4','CC BY-NC 4.0')]
            return json.dumps({'query':{'pages':rows}}).encode()
        assert not route.query
        if route.path.endswith('/reference.mp4'):
            return reference_video.read_bytes()
        if route.path.endswith('/0.png'):
            return (sources/'0.png').read_bytes()
        raise AssertionError(f'Unlicensed or unexpected source download: {url}')
    monkeypatch.setattr(research,'fetch_bytes',public_get)
    config_path = Path(os.environ['SLON_CREATIVE_CONFIG'])
    configuration = json.loads(config_path.read_bytes())
    configuration['cinematic_web_research'] = True
    config_path.write_text(json.dumps(configuration),encoding='utf-8')
    transport.web_research = True
    import rendering
    from core.fileops import sha256_file
    from creative import media
    real_write = media.write_json
    original_compile = single_pass._compile
    def write_without_master(path, value):
        if path.name == 'master-response.json' and path.parent.name == 'direction':
            raise OSError('interrupted saving master response')
        return real_write(path,value)

    def interrupt_shot(path, value):
        if path.name == 's2-direction.json' and path.parent.name == 'direction':
            raise OSError('interrupted saving shot direction')
        return real_write(path,value)

    def interrupt_compilation(*_, **__):
        raise OSError('interrupted HAPE compilation')

    def execute_at_checkpoint(resume, stop=True):
        fresh_setup = prepare(setup.config, transport=transport, journal=tmp_path/'journal.jsonl')
        return asyncio.run(execute(brief, fresh_setup, tmp_path/'output', editorial_profile=profile,
                            planner=partial(fresh_setup.planner, soundtrack=True),
                            resume=resume, local_result_roots=(sources,), stop_before_generation=stop))

    monkeypatch.setattr(media, 'write_json', write_without_master)
    with pytest.raises(OSError, match='interrupted saving master'):
        execute_at_checkpoint(False)
    assert len(transport.requests) == 1
    wrong_journal = prepare(setup.config, transport=transport, journal=tmp_path/'other.jsonl')
    with pytest.raises(ValueError, match='original provider journal'):
        asyncio.run(execute(brief, wrong_journal, tmp_path/'output', editorial_profile=profile,
                            resume=True, local_result_roots=(sources,)))
    assert len(transport.requests) == 1
    monkeypatch.setattr(media, 'write_json', interrupt_shot)
    with pytest.raises(OSError, match='interrupted saving shot'):
        execute_at_checkpoint(True)
    assert len(transport.requests) == 13
    monkeypatch.setattr(media, 'write_json', real_write)
    monkeypatch.setattr(single_pass, '_compile', interrupt_compilation)
    with pytest.raises(OSError, match='interrupted HAPE'):
        execute_at_checkpoint(True)
    assert len(transport.requests) == 13
    monkeypatch.setattr(single_pass, '_compile', original_compile)
    paused = execute_at_checkpoint(True)
    assert paused.state=='PAUSED_BEFORE_GENERATION' and paused.final_video is None
    assert len(transport.requests)==13
    debug_html = paused.debug_report.read_text(encoding='utf-8')
    assert 'PRIVATE-RATIONALE-DO-NOT-EXPOSE' not in debug_html
    assert 'Complete public LLM response' in debug_html and 'Reference Intelligence' in debug_html
    assert debug_html.count('Complete public LLM response')==13
    assert 'bind_asset' in debug_html and '&quot;generated keyframe&quot;' in debug_html
    assert 'confirmed_planning_usd' in debug_html and '0.39' in debug_html
    checkpoint = tmp_path/'output'/'atelier'/'single-pass-checkpoint.json'
    assert set(json.loads(checkpoint.read_bytes())['stages'])=={'01','02','03','04','05','06'}
    bundle = paused.debug_report.parent/'stage-06-request-bundle.json'
    saved_bundle = bundle.read_bytes()
    assert len(json.loads(saved_bundle)['templates'])==24
    bundle.write_bytes(saved_bundle+b' ')
    with pytest.raises(ValueError,match='Saved stage-06 request bundle changed'):
        execute_at_checkpoint(True,stop=False)
    bundle.write_bytes(saved_bundle)
    assert len(transport.requests)==13
    monkeypatch.setattr(single_pass,'_compile',interrupt_compilation)
    real_render = rendering.render_storyboard
    def interrupted_render(**_):
        raise OSError('fixture FFmpeg failure before render')
    monkeypatch.setattr(rendering, 'render_storyboard', interrupted_render)
    with pytest.raises(OSError, match='fixture FFmpeg failure'):
        execute_at_checkpoint(True, stop=False)
    checkpoint = tmp_path/'output'/'atelier'/'single-pass-checkpoint.json'
    first = json.loads(checkpoint.read_bytes())
    work = checkpoint.parent/'work'/first['run_id']
    originals = {p.name: sha256_file(p) for p in (work/'sources').glob('*')
                 if p.suffix.lower() in ('.png', '.mp4')}
    assert len(originals) == 24 and '08' in first['stages'] and '12' not in first['stages']
    # Reopen the journal rather than relying on the recovered Gateway's memory.
    setup = prepare(setup.config, transport=transport, journal=tmp_path/'journal.jsonl')
    monkeypatch.setattr(rendering, 'render_storyboard', real_render)
    real_publish = single_pass._publish_video
    def interrupted_publish(src, dest):
        raise OSError('fixture disk interruption after render')
    monkeypatch.setattr(single_pass, '_publish_video', interrupted_publish)
    with pytest.raises(OSError, match='fixture disk interruption'):
        asyncio.run(execute(brief, setup, tmp_path/'output', editorial_profile=profile,
                            resume=True, local_result_roots=(sources,)))
    original = json.loads(checkpoint.read_bytes())
    assert original['run_id'] == first['run_id']
    master = work/'render'/'final.mp4'
    assert {name: sha256_file(work/'sources'/name) for name in originals} == originals
    master_hash = sha256_file(master)
    assert '12' in original['stages'] and '13' not in original['stages']
    monkeypatch.setattr(single_pass, '_publish_video', real_publish)
    result = asyncio.run(execute(brief, setup, tmp_path/'output', editorial_profile=profile,
                                resume=True, local_result_roots=(sources,)))
    assert sha256_file(result.final_video) == master_hash
    assert len(json.loads(checkpoint.read_bytes())['stages']) == 14
    assert result.state == 'DELIVERED_UNASSESSED' and result.final_video.exists()
    calls = [endpoint for endpoint, _ in transport.requests]
    assert calls.count('openrouter/router') == 13
    assert transport.peak >= 2
    master = json.loads((work/'direction'/'master-direction.json').read_bytes())
    assert set(master['direction']) == set(MASTER_FIELDS)
    for index in range(12):
        direction = json.loads((work/'direction'/f's{index}-direction.json').read_bytes())
        assert set(direction['components']) == set(FIELDS)
    prompts = json.loads((work/'compiled-prompts.json').read_bytes())
    assert 's0 spherical lens' in prompts['s0:keyframe']['prompt']
    assert all('camera below the object midpoint' in record['prompt'] for record in prompts.values())
    assert all('Excusado' not in record['prompt'] and 'met-excusado' not in record['prompt'] for record in prompts.values())
    assert prompts['s2:keyframe']['reference_applications'] == {'camera_position':['met-excusado:low-angle']}
    assert 'sound_design' not in prompts['s2:motion']['reference_applications']
    assert len(master['reference_influences']) == 4
    assert len(website_calls) == len(set(website_calls)) == 7
    new_evidence = [item for item in prompts['s0:keyframe']['reference_provenance'] if item['technique_id'].startswith('commons-')]
    source, = new_evidence
    assert source['basis'] == 'observed' and source['timecode_s'] == [0.,0.]
    keyframe_payload = next(arguments for endpoint,arguments in transport.requests
                            if 'text-to-image' in endpoint and source['prompt_instruction'] in arguments['prompt'])
    assert source['prompt_instruction'] in keyframe_payload['prompt']
    motion_source = next(item for item in prompts['s11:motion']['reference_provenance']
                         if item['technique_id']=='commons-101:audio-accent')
    assert any(motion_source['prompt_instruction'] in arguments['prompt'] and arguments['generate_audio']
               for endpoint,arguments in transport.requests if 'image-to-video' in endpoint)
    from core.schemas import Plan
    from creative.prompt_engine.session import HapeSession
    from creative.route_selection import select

    plan = Plan.model_validate(json.loads((work/'plan.json').read_bytes()))
    routes = select(plan=plan,deadline=setup.config.deadline(),source_duration=profile.source_s)
    baseline_shots = {shot['shot_id']:shot for shot in master['concept']['shots']}
    planning = plan.model_dump(mode='json')['creative_planning']
    comparison = {}
    for slot, field in (('s0:keyframe','focus'),('s11:motion','sound_design')):
        sid, stage = slot.split(':')
        before = shot_response(baseline_shots[sid])['components'][field]
        planning['individual_directions'][sid]['components'][field] = before
        control = plan.model_copy(update={'creative_planning':planning})
        session = HapeSession.open(config=replace(setup.config,hape_enabled=True),brief=brief,plan=control,
                                   run_id=first['run_id'])
        shot = next(shot for shot in control.shots if shot.shot_id==sid)
        compiled = original_compile(session,control,shot,stage,routes[slot],profile,
                                        anchor='0'*64 if stage=='motion' else None)
        record = prompts[slot]
        arguments = next(args for endpoint,args in transport.requests
                         if endpoint==record['endpoint'] and args['prompt']==record['prompt'])
        assert compiled.prompt_text != arguments['prompt']
        comparison[slot] = {'before':compiled.prompt_text,'provider_payload':arguments,
                            'provenance':record['reference_provenance']}
    from creative.media import write_json
    write_json(work/'reference-prompt-comparison.json',comparison)

    assert 'with continuous natural development' not in prompts['s0:keyframe']['prompt']
    assert 'with continuous natural development' in prompts['s0:motion']['prompt']
    assert 'daylight onto the bench' in master['concept']['shots'][1]['narrative_purpose']
    assert calls.count('blackforestlabs/flux-3.1/text-to-image') == 12
    assert calls.count('fal-ai/veo3.1/image-to-video') == 12
    assert len(calls) == 37
    assert len({args['prompt'] for endpoint, args in transport.requests if 'text-to-image' in endpoint}) == 12
    assert any('Intended shot interval 1.25 to 1.85 seconds' in args['prompt']
               for endpoint, args in transport.requests if 'image-to-video' in endpoint)
    assert all(args['duration'] == '4s' for endpoint, args in transport.requests if 'image-to-video' in endpoint)
    timeline = json.loads((result.trace_path.parent/'render/timeline.json').read_bytes())
    assert timeline['duration_ticks'] == 540
    assert len(timeline['video_track']) == 12
    assert all(row['duration_ticks']-row.get('transition_handle_ticks', 0)==45 and
               row['source_in_ticks']==38 and row['freeze_tail_ticks']==0 for row in timeline['video_track'])
    assert timeline['video_track'][1]['transition_in']['duration_ticks'] == 6
    assert timeline['graphics'][0]['shot_id'] == 's2'
    assert any(row['shot_id'] == 's2' and row['phase'] == 'anticipation' for row in timeline['visual_rhythm']['shots'])
    assert timeline['audio']['ducking']['method'] == 'foreground_intervals'
    native = next(track for track in timeline['audio']['tracks'] if track.get('shot_id') == 's11')
    assert native['asset']['asset_id'] == timeline['video_track'][-1]['asset']['asset_id']
    assert native['source_in_ticks'] == 38 and native['duration_ticks'] == 45
    assert sum(args.get('generate_audio') is True for endpoint, args in transport.requests if 'image-to-video' in endpoint) == 1
    project = json.loads((result.trace_path.parent/'project.json').read_bytes())
    assert len(project['audio_tracks']) == 14 and project['text_layers']
    assert project['creative_assessment'] == 'not_assessed'
    assert project['reference_applications']['s2']['sound_design'] == ['honda-cog:causal-reveal']
    assert project['prompt_reference_provenance']['s0:keyframe']==prompts['s0:keyframe']['reference_provenance']
    trace = json.loads(result.trace_path.read_bytes())
    assert len({item['request_id'] for item in trace['provider_requests']}) == 37
    subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(result.final_video),'-f','null','-'], check=True, timeout=20)


def test_invalid_response_does_not_retry(tmp_path, monkeypatch):
    brief, profile, sources, transport, setup = fixture(tmp_path, monkeypatch, malformed=True)
    with pytest.raises(ValueError):
        asyncio.run(execute(brief, setup, tmp_path/'output', editorial_profile=profile,
                            local_result_roots=(sources,)))
    assert [endpoint for endpoint, _ in transport.requests] == ['openrouter/router']


def test_invalid_shot_direction_preserves_other_directions_and_blocks_media(tmp_path, monkeypatch):
    brief, profile, sources, transport, setup = fixture(tmp_path, monkeypatch)
    original = shot_response

    def incomplete(shot):
        reply = original(shot)
        if shot['shot_id'] == 's0':
            del reply['components']['lens']
        return reply

    monkeypatch.setitem(globals(), 'shot_response', incomplete)
    with pytest.raises(ValueError, match='exactly 34 components'):
        asyncio.run(execute(brief, setup, tmp_path/'output', editorial_profile=profile,
                            local_result_roots=(sources,)))
    assert [endpoint for endpoint, _ in transport.requests] == ['openrouter/router'] * 13
    work, = (tmp_path/'output'/'atelier'/'work').glob('*')
    assert len(list((work/'direction').glob('s*-direction.json'))) == 11
    assert not (work/'compiled-prompts.json').exists()


def test_repeated_composition_is_not_a_distinct_storyboard():
    brief = Brief(brief_id='atelier', path='atelier.md', title='Atelier Field', text='Brand: Atelier Field\nFacts:\n- Atelier Field makes leather trunks.')
    p = EditorialProfile()
    _, response = example(brief, p)
    shots = response['concepts'][0]['shots']
    shots[1]['composition'] = shots[0]['composition']
    with pytest.raises(ValueError, match='repeated composition'):
        validate_storyboard(shots, p)



def test_entire_request_floor_is_admitted_before_planning(tmp_path, monkeypatch):
    brief, profile, sources, transport, setup = fixture(tmp_path, monkeypatch)
    setup.gateway.spending = replace(setup.gateway.spending, max_requests=36)
    with pytest.raises(ValueError, match='request limit'):
        asyncio.run(execute(brief, setup, tmp_path/'output', editorial_profile=profile,
                            local_result_roots=(sources,)))
    assert transport.requests == []


def test_cinematic_research_preserves_usable_sources_when_provider_fails(tmp_path, monkeypatch):
    from creative import research
    from core.deadline import Deadline

    catalog = json.loads(Path(research.__file__).with_name('cinematic_sources.json').read_bytes())
    catalog = [
        {**catalog[1], 'id':'unavailable', 'snapshot':{'approval':'approved',
            'sha256':'0'*64, 'allowed_hosts':['www.metmuseum.org']}},
        {**catalog[1], 'id':'invalid', 'url':'file:///local.evidence'},
    ]
    config = tmp_path/'research.json'
    config.write_text(json.dumps({'cinematic_reference_catalog':catalog,'cinematic_web_research':False}),encoding='utf-8')
    monkeypatch.setenv('SLON_CREATIVE_CONFIG',str(config))

    async def unavailable(*_, **__):
        raise OSError('fixture research transport unavailable')

    monkeypatch.setattr(research,'fetch_bytes',unavailable)
    brief = Brief(brief_id='atelier',path='atelier.md',title='Luxury atelier',
                  text='Leather trunks for an audience interested in craft.')
    research_plan = asyncio.run(research.cinematic_references(brief,deadline=Deadline.after(20)))
    assert {row['id'] for row in research_plan['references']} >= {'met-excusado','criterion-mood'}
    assert {row['source_id'] for row in research_plan['limitations']} == {'unavailable','invalid'}
    assert research_plan['research_operations']['remote_snapshot_reads_bound'] == 1
    assert research_plan['research_operations']['creative_llm_requests'] == 0
