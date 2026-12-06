"""Single-pass editorial profile and production path through the canonical renderer."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from pathlib import Path

from core.admission import exposure_bound
from core.execution import RunContext, bind
from core.fetch import DEFAULT_ALLOWED_HOSTS
from core.pipeline import RunResult, _claim_output
from core.schemas import Plan, new_id
from .media import digest, inspect_media, offload, read_json, write_json


@dataclass(frozen=True)
class EditorialProfile:
    shots: int = 12
    source_s: float = 4.0
    shot_s: float = 1.5

    def __post_init__(self):
        if (type(self.shots) is not int or not 2 <= self.shots <= 24
                or type(self.shot_s) not in (int, float) or type(self.source_s) not in (int, float)
                or not .5 <= self.shot_s <= self.source_s <= 12 or not 6 <= self.duration <= 60):
            raise ValueError('Invalid single-pass editorial profile')

    @property
    def duration(self):
        return float(Fraction(str(self.shot_s)) * self.shots)

    @property
    def source_in(self):
        return (Fraction(str(self.source_s)) - Fraction(str(self.shot_s))) / 2

    @classmethod
    def configured(cls):
        from .config import read_configuration
        data, _ = read_configuration()
        value = data.get('single_pass', {})
        if not isinstance(value, dict) or set(value) - {'shots', 'source_s', 'shot_s'}:
            raise ValueError('single_pass accepts shots, source_s and shot_s')
        return cls(**value)


SCALES = {'establishing', 'wide', 'medium', 'close-up', 'extreme close-up', 'macro', 'pov', 'hero'}
CUES = {'leather', 'cloth', 'paper', 'step', 'metal', 'wood', 'air', 'water', 'silence'}
SUBJECT_KINDS = {'person', 'object', 'place'}
MOTION_TITLES = {'kinetic_title', 'lower_third', 'beat_pulse'}
SFX_ACCENTS = {'hit', 'impact', 'whoosh', 'riser', 'click', 'pop', 'ding', 'shutter'}
# A subject is the visible focal person, object or place, never the shot's editorial purpose.
_PURPOSE_SUBJECT = re.compile(r'^(?:to |establish|introduce|reveal|show|bring|underline|end on|open on|build|'
                              r'convey|express|emphasi[sz]e|demonstrate|highlight|transition|set up|move the story)\b')


def tool_catalog(profile):
    """The executable creative tools the single-pass planner may select. Production runs each choice once."""
    from rendering.color import LOOKS
    from rendering.production_intent import TRANSITIONS
    handle = min(1, float(profile.source_in))
    return f"""CREATIVE TOOL CATALOG. Every choice below is executed exactly once by production; nothing is evaluated,
regenerated or repaired afterwards, so choose deliberately.
- subject + subject_kind (person|object|place): subject names the visible focal person, object or place (never the
  shot's purpose). Camera DSL framing is worded for that kind.
- camera_dsl: one size (/EWS /WS /FS /MS /MCU /CU /ECU) plus at most one movement (/STATIC /PAN:L /PAN:R /TILT:UP
  /TILT:DOWN /DOLLYIN[:SLOW] /DOLLYOUT /TRACK). The keyframe receives only the opening framing; the motion receives the move.
- action_stages (optional, temporal choreography): 2..3 ordered stages of the ONE subject action, each
  {{stage_id, start_s, end_s, event (4+ words), optional start_state/end_state/depends_on}}, shot-relative inside
  0..{profile.shot_s:g} s. Production maps them onto the central interval of the {profile.source_s:g}-second source.
- rendering.transition_in: "cut" or {{type: {'|'.join(TRANSITIONS)}, duration_s <= {handle:g}}}. The first shot cuts.
- grade (concept level, optional per-shot override): {'|'.join(LOOKS)}, optionally
  {{look, contrast 0.8..1.3, saturation 0..1.5, warmth -0.2..0.2, exposure -0.2..0.2}}. Applied deterministically.
- motion_graphic (optional): {{template: kinetic_title|lower_third|beat_pulse, overlay_index (text templates: which
  of this shot's overlays animates), accent #RRGGBB}}. Titles are beat-timed to the score and stay editable.
- sound: sound_cue (local Foley) and audio_mode sound for native synchronized sound (Foley is used if the native
  stream is missing or silent); sound_pan -1..1 places the sound left..right; sfx_accent
  ({'|'.join(sorted(SFX_ACCENTS))}) marks the incoming cut. A room-tone bed always runs under the film.
- surface_text: scene-bound copy tracked on a physical surface (rules above).
- stabilise (optional, true): local intelligent stabilisation of the shot's generated source (conventional
  zoom-crop, synchronized sound kept). Not with surface_text, which is bound to the original pixels.
- fit (optional): cover|contain reframes the source to the delivery canvas (cover crops to fill, contain keeps
  the whole frame).
- visual_intent {{phase, cut_reason}} shapes the arc; reference_ids carry approved product/person identity.
"""


def planner_prompt(profile):
    from agent.planner import SYSTEM
    shared = SYSTEM[SYSTEM.index('Use the supplied fact ledger;'):SYSTEM.index('MACHINE CONTRACT.')]
    shared = shared[:shared.index('For a difficult generated subject action')] + shared[shared.index('audio_intent (description)'):]
    shared = shared.replace('shots (2..8)', f'shots (exactly {profile.shots})')
    start = shared.index('Every generative_motion shot needs capability_id')
    stop = shared.index('For adjoining shots', start)
    shared = shared[:start] + 'Use only approved reference IDs. Camera motion is a directed instruction.\n' + shared[stop:]
    return f"""Return a JSON object with exactly one concept in concepts. Plan the entire film in this one response.
{shared}
Use only generative_motion, permitted_fallback fail, with no execution alternatives.
Each shot is exactly {profile.shot_s:g} editorial seconds from the middle of its own {profile.source_s:g}-second source.
Write one simple action that completes inside the central interval. Keep the keyframe an opening image,
put the action in subject_actions, and put the ending pose in end_state. Add a camera_dsl command per shot.
For DSL actor labels, add camera_subjects mapping each label to its actual named subject.
For every shot include shot_scale (establishing|wide|medium|close-up|extreme close-up|macro|pov|hero),
camera_angle, audio_intent (a concrete synchronized sound cue), and sound_cue
(leather|cloth|paper|step|metal|wood|air|water|silence). Use audio_mode sound for native, action-synchronized sound with no generated music; use unspecified for local cues.
Specify the incoming edit in rendering.transition_in using the catalog transitions.
For a multi-stage execution of one action, optional action_stages entries carry stage_id, editorial
start_s, end_s and event, with optional start_state, end_state, subject_ids and depends_on.
Use different angles and camera movements across the film. Give each shot optional sound_offset_s within its edited interval for the key sound.
Use optional visual_intent {{phase,cut_reason}} to shape the arc (hook, anticipation, build_up, impact, release, rest, cta).
Make each narrative purpose, composition, focal subject/action pair and opening image distinct.
Use at least four scales where the shot count permits. Choose varied viewpoints, movements and story beats.
Describe recurring product, materials, light, people and settings consistently. Carry approved references where supplied.
Place exact copy in independent overlays. For genuinely scene-bound text, optional surface_text entries need
surface_id, text, target_object, target_surface, font ("configured"), material (printed|painted|distressed),
align (left|center|right), color (#RRGGBB), start_s, end_s and fact_ids. Leave the surface blank in its
opening image and do not add coordinates or a duplicate overlay. The first shot starts on a cut.
{tool_catalog(profile)}"""


def storyboard_plan(brief, response, direction, seed, profile, *, score=False):
    from .planning import to_plan
    drafts = response.get('concepts') if isinstance(response, dict) else None
    if not isinstance(drafts, list) or len(drafts) != 1 or not isinstance(drafts[0], dict):
        raise ValueError('Single-pass planner must return one complete concept')
    concept = drafts[0]
    validate_storyboard(concept.get('shots'), profile)
    if concept.get('grade') is not None:
        from rendering.color import normalise_grade
        normalise_grade(concept['grade'])
    selection = {'selected_index': 0, 'selection_reason': 'One directed storyboard requested', 'concepts': []}
    plan = to_plan(brief, concept, direction, selection, seed, purpose='single_pass')
    data = {**plan.creative_planning, 'single_pass': asdict(profile)}
    if score:
        data['soundtrack'] = {'mode': 'approved_score_under_whole_film'}
    return plan.model_copy(update={'creative_planning': data, 'planner': 'gateway:single-pass'})


def validate_storyboard(shots, profile):
    if not isinstance(shots, list) or len(shots) != profile.shots or not all(isinstance(s, dict) for s in shots):
        raise ValueError(f'Single-pass production needs exactly {profile.shots} directed shots')
    def text(value):
        return ' '.join(value.casefold().split()) if isinstance(value, str) else ''
    distinct = {name: set() for name in ('narrative_purpose', 'composition', 'keyframe', 'subject_action')}
    scales, angles, moves = set(), set(), set()
    for index, shot in enumerate(shots):
        sid = shot.get('shot_id')
        if not isinstance(sid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', sid):
            raise ValueError('Shot requires a safe stable ID')
        actions = shot.get('subject_actions')
        if (shot.get('modality') != 'generative_motion' or shot.get('duration_s') != profile.shot_s
                or shot.get('permitted_fallback') != 'fail' or 'execution_alternatives' in shot
                or not isinstance(actions, list) or len(actions) != 1 or not text(actions[0])):
            raise ValueError(f'{sid}: a timed motion action with no substitution or repair is required')
        if (shot.get('shot_scale') not in SCALES or not text(shot.get('camera_angle'))
                or not text(shot.get('camera_dsl')) or not text(shot.get('audio_intent'))
                or shot.get('sound_cue') not in CUES or shot.get('audio_mode', 'unspecified') not in {'unspecified', 'music', 'silence', 'sound'}):
            raise ValueError(f'{sid}: shot scale, angle, camera DSL and sound direction are required')
        subject = text(shot.get('subject'))
        if (shot.get('subject_kind') not in SUBJECT_KINDS or subject == text(shot.get('narrative_purpose'))
                or _PURPOSE_SUBJECT.match(subject)):
            raise ValueError(f'{sid}: subject must name the visible person, object or place, with subject_kind')
        incoming = shot.get('rendering', {}).get('transition_in', 'cut')
        if incoming != 'cut':
            from rendering.production_intent import TRANSITIONS
            if (index == 0 or not isinstance(incoming, dict) or incoming.get('type') not in TRANSITIONS
                    or set(incoming) - {'type', 'duration_s'}
                    or type(incoming.get('duration_s')) not in (int, float)
                    or not 0 < incoming['duration_s'] <= min(1, float(profile.source_in))):
                raise ValueError(f'{sid}: transition must fit the available outgoing source handle')
        _validate_tools(shot, sid)
        cue_time = shot.get('sound_offset_s', profile.shot_s / 3)
        if type(cue_time) not in (int, float) or not 0 <= cue_time < profile.shot_s:
            raise ValueError(f'{sid}: sound cue must occur within its edited interval')
        scales.add(shot['shot_scale'])
        angles.add(text(shot['camera_angle']))
        moves.add(text(shot.get('camera_movement')))
        for key, seen in distinct.items():
            value = (text(shot.get('subject')), text(actions[0])) if key == 'subject_action' else text(shot.get(key))
            if not value or (isinstance(value, tuple) and not all(value)) or value in seen:
                raise ValueError(f'{sid}: missing or repeated {key}')
            seen.add(value)
    if len(scales) < min(profile.shots, 4) or len(angles) < min(profile.shots, 3) or len(moves) < min(profile.shots, 3):
        raise ValueError('The storyboard must vary cinematic scale, angle and camera movement')


def _validate_tools(shot, sid):
    if shot.get('grade') is not None:
        from rendering.color import normalise_grade
        try:
            normalise_grade(shot['grade'])
        except ValueError as exc:
            raise ValueError(f'{sid}: {exc}') from None
    if shot.get('stabilise') not in (None, False, True):
        raise ValueError(f'{sid}: stabilise must be true or false')
    if shot.get('stabilise') and shot.get('surface_text'):
        raise ValueError(f'{sid}: stabilise cannot be combined with surface_text')
    if shot.get('fit') not in (None, 'cover', 'contain'):
        raise ValueError(f'{sid}: fit must be cover or contain')
    pan = shot.get('sound_pan', 0)
    if isinstance(pan, bool) or not isinstance(pan, (int, float)) or not -1 <= pan <= 1:
        raise ValueError(f'{sid}: sound_pan must be within -1..1')
    if shot.get('sfx_accent') is not None and shot['sfx_accent'] not in SFX_ACCENTS:
        raise ValueError(f'{sid}: sfx_accent must be one of {sorted(SFX_ACCENTS)}')
    title = shot.get('motion_graphic')
    if title is not None:
        overlays = shot.get('overlays') or []
        if (not isinstance(title, dict) or set(title) - {'template', 'overlay_index', 'accent'}
                or title.get('template') not in MOTION_TITLES):
            raise ValueError(f'{sid}: motion_graphic needs a catalog template')
        if title['template'] != 'beat_pulse':
            index = title.get('overlay_index', 0)
            if type(index) is not int or not 0 <= index < len(overlays):
                raise ValueError(f'{sid}: a text motion graphic animates one of the shot overlays')
        accent = title.get('accent')
        if accent is not None and not (isinstance(accent, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', accent)):
            raise ValueError(f'{sid}: motion_graphic accent must be #RRGGBB')


def _compile(session, plan, shot, stage, route, profile, *, anchor=None):
    from .prompt_engine.compiler import compile_prompt
    from .cinematic_direction import FIELDS, OPENING_FIELDS
    from .prompt_engine.expand import structure_prompt
    from .prompt_engine.schemas import PromptComponent
    from .prompt_engine.session import merge_arguments
    version = structure_prompt(intent=session.intent, plan=plan, shot=shot, stage=stage,
                               config=session.config, run_id=session.run_id, endpoint=route.endpoint)
    spec = next(s for s in plan.creative_planning['shots'] if s['shot_id'] == shot.shot_id)
    end = profile.source_in + Fraction(str(profile.shot_s))
    direction = plan.creative_planning.get('individual_directions', {}).get(shot.shot_id, {})
    cinema = {key: direction['components'][key] for key in FIELDS if direction
              and (stage == 'motion' or key in OPENING_FIELDS)
              and (key not in {'sound_design','audio_synchronization'} or 'native_audio' in direction['capabilities'])
              and isinstance(direction['components'][key], str)}
    closing = ("Continue subtle continuous motion through the closing handle without undoing the ending state"
               if direction else "Maintain the final state through the remaining source handle in one continuous take")
    components = []
    for component in version.components:
        if stage == 'keyframe' and component.name == 'camera':
            continue  # the camera DSL opening framing is carried by composition, not source motion
        if component.name == 'composition':
            component = component.model_copy(update={'text': f"{spec['shot_scale']}, {spec['camera_angle']}. {component.text}"})
        if component.name == 'motion':
            component = component.model_copy(update={'text':
                f"Opening state: {shot.description.rstrip('.')}. Subject action: {shot.action.rstrip('.')}. "
                f"Show the action clearly between {float(profile.source_in):g} and {float(end):g} seconds. "
                f"Ending state reached by {float(end):g} seconds: {shot.end_state.rstrip('.')}. "
                + closing})
        if stage == 'keyframe' and component.name == 'camera':
            continue   # the keyframe is the opening image; movement belongs only to the motion request
        components.append(component)
    if stage == 'motion':
        # One statement per fact: drop components the motion direction already states verbatim.
        motion = ' '.join(c.text.casefold() for c in components if c.name == 'motion')
        components = [c for c in components if c.name in ('motion', 'camera')
                      or c.text.strip().rstrip('.').casefold() not in motion]
    # Keep DSL framing in the keyframe even when the original plan supplies no composition component.
    if not any(c.name == 'composition' for c in components):
        components.append(PromptComponent(name='composition',
            text=f"{spec['shot_scale']}, {spec['camera_angle']}", origin='planner'))
    # Temporal stages are editorial-relative. Veo receives the equivalent source-clock stages (motion only).
    segments = [seg.model_copy(update={'start_s': round(float(profile.source_in) + seg.start_s, 4),
                                       'end_s': round(float(profile.source_in) + seg.end_s, 4)})
                for seg in version.temporal_segments] if stage == 'motion' else []
    version = version.model_copy(update={'components': components, 'cinematic_components': cinema,
        'temporal_segments': segments,
        'locked_components': [c.name for c in components if c.name in version.locked_components],
        'shot_duration_s': profile.source_s if stage == 'motion' else shot.duration_s})
    compiled = compile_prompt(version=version, verification=None, plan=plan, shot=shot, stage=stage,
        profile=session.profile(route.endpoint, stage), anchor_sha256=anchor,
        generation_duration_s=profile.source_s if stage == 'motion' else None)
    merge_arguments(route.arguments, compiled, route.endpoint)
    return compiled


async def run(brief, setup, planner, out_root, deadline, profile, *, local_result_roots=(),
              resume=False, resume_binding=None, retry_failed=False, stop_before_generation=False):
    """Plan once, submit each stage once, and publish only a technically valid edit."""
    run_id = new_id('run')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', brief.brief_id):
        raise ValueError('Unsafe brief ID')
    root, lock = _claim_output(out_root / brief.brief_id, run_id)
    gateway = setup.gateway
    checkpoint = root / 'single-pass-checkpoint.json'
    try:
        if lock is None:
            raise ValueError('Another process owns the production workspace')
        import hashlib
        import os
        config_path = os.environ.get('SLON_CREATIVE_CONFIG')
        binding = {'brief_sha256': hashlib.sha256(brief.text.encode('utf-8')).hexdigest(),
            'profile': asdict(profile), 'execution': setup.config.manifest(),
            'creative_config_sha256': digest(config_path) if config_path else None,
            'inputs': resume_binding}
        journal_identity = str(gateway.journal.resolve()) if gateway.journal is not None else None
        if resume:
            state = read_json(checkpoint)
            run_id = state.get('run_id', '')
            if (state.get('schema') != 'unflat.single-pass-checkpoint/1' or state.get('binding') != binding
                    or not re.fullmatch(r'run_[a-zA-Z0-9]+', run_id)):
                raise ValueError('Single-pass resume requires the original brief, configuration and authorization')
            if 'journal' in state and state['journal'] != journal_identity:
                raise ValueError('Single-pass resume requires the original provider journal')
        else:
            if checkpoint.exists():
                raise ValueError('Single-pass workspace already has a checkpoint; use --single-pass --resume')
            state = {'schema':'unflat.single-pass-checkpoint/1', 'run_id':run_id, 'binding':binding, 'stages':{}, 'planning_receipts':1,
                     'journal':journal_identity}
            write_json(checkpoint, state)
        work = root / 'work' / run_id
        work.mkdir(parents=True, exist_ok=True)
        trace = work / 'trace.json'
        status = {'run_id': run_id, 'state': 'RUNNING', 'mode': 'single_pass', 'profile': asdict(profile)}

        def stage(number, **receipt):
            state['stages'][f'{number:02}'] = receipt
            write_json(checkpoint, state)

        if stop_before_generation and (profile.shots != 12 or any(
                item.provider_request_id and item.operation!='plan.master' and not item.operation.startswith('plan.shot:')
                for item in gateway.attempts_for(run_id)) or '07' in state['stages']):
            raise ValueError('Debug stop requires a 12-shot run with no media submissions')
        with bind(RunContext(run_id, deadline, gateway, loop=asyncio.get_running_loop())):
            policy = gateway.spending
            if not policy.paid_authorized or not policy.uploads_authorized or policy.allow_unpriced:
                raise ValueError('Single-pass requires explicit generation and transfer authorization with bounded prices')
            stage(1, state='admitted', binding=binding)
            plan_path = work/'plan.json'
            expected = state['stages'].get('05', {}).get('sha256')
            if expected:
                if not plan_path.is_file() or digest(plan_path) != expected:
                    raise ValueError('No intact saved single-pass storyboard; resume refuses to replan')
                plan = Plan.model_validate(read_json(plan_path))
            else:
                if resume and state.get('planning_receipts') != 1:
                    raise ValueError('Incomplete legacy planning checkpoint has no request bindings; refusing new planning calls')
                if not resume and policy.max_requests is not None and policy.max_requests - gateway.admitted_requests < 1 + 3 * profile.shots:
                    raise ValueError('The admitted request limit cannot cover the storyboard and its single-pass assets')
                plan = await planner(brief=brief, seed=setup.config.seed, deadline=deadline,
                                     duration_s=profile.duration, single_pass_profile=profile,
                                     planning_dir=work/'direction', planning_resume=resume,
                                     capture_debug=stop_before_generation)
            if plan.brief_id != brief.brief_id or plan.creative_planning.get('single_pass') != asdict(profile):
                raise ValueError('The planner did not return a bound single-pass storyboard')
            validate_storyboard(plan.creative_planning['selected_concept']['shots'], profile)
            if not expected:
                write_json(plan_path, plan.model_dump(mode='json'))
                references = work/'direction'/'cinematic-references.json'
                stage(2, brief_sha256=binding['brief_sha256'], plan='plan.json', **(
                    {'research': 'direction/cinematic-references.json','research_sha256':digest(references)}
                    if references.is_file() else {}))
                master = work/'direction'/'master-direction.json'
                stage(3, concept=plan.concept, plan='plan.json', **(
                    {'master_direction': 'direction/master-direction.json', 'sha256': digest(master)}
                    if master.is_file() else {}))
                stage(4, plan='plan.json', art_direction='production_design')
                stage(5, plan='plan.json', sha256=digest(plan_path), shots=len(plan.shots), directions={
                    shot.shot_id: digest(work/'direction'/f'{shot.shot_id}-direction.json')
                    for shot in plan.shots if (work/'direction'/f'{shot.shot_id}-direction.json').is_file()})
            artifact = None
            receipt_path = work/'render-checkpoint.json'
            render_sha = state['stages'].get('12', {}).get('receipt_sha256')
            if resume and render_sha and receipt_path.is_file() and digest(receipt_path) == render_sha:
                artifact = _saved_render(receipt_path, work)
            if artifact is None:
                artifact = await render(brief, plan, work, profile, setup, deadline,
                                        local_result_roots=local_result_roots, record_stage=stage, resume=resume,
                                        retry_failed=retry_failed,
                                        stop_before_generation=stop_before_generation,
                                        preflight_receipt=state['stages'].get('06',{}))
                if stop_before_generation:
                    report_path = artifact['debug_report']
                    status.update(state='PAUSED_BEFORE_GENERATION', report=str(report_path))
                    return RunResult(brief.brief_id,None,trace,'paused after stage 06',None,0,
                                     state=status['state'],debug_report=report_path)
                _save_render(receipt_path, work, artifact)
                stage(12, receipt='render-checkpoint.json', receipt_sha256=digest(receipt_path),
                      sha256=artifact['sha256'])
            video = root/'final.mp4'
            if video.exists() and digest(video) != artifact['sha256']:
                video = work/'final.mp4'
            if not video.exists() or digest(video) != artifact['sha256']:
                await offload(_publish_video, deadline=deadline, operation='single_pass.publish',
                              src=Path(artifact['video_path']), dest=video)
            stage(13, video=str(video), sha256=artifact['sha256'])
            stage(14, project='project.json', sha256=digest(work/'project.json'))
            status.update(state='DELIVERED_UNASSESSED', output_video=str(video),
                          project_manifest=str(work/'project.json'), render=artifact)
            return RunResult(brief.brief_id, video, trace, 'delivered without artistic evaluation', None, 0,
                             state=status['state'])
    except BaseException as exc:
        from core.providers import redact
        if 'status' in locals():
            status.update(state='FAILED', error=redact(str(exc), limit=400))
        raise
    finally:
        try:
            if 'status' in locals():
                status['spend'] = gateway.spend_breakdown()
                status['attempts'] = [a.model_dump(mode='json') for a in gateway.attempts_for(run_id)]
                attempts = gateway.attempts_for(run_id)
                status.update(stages=state['stages'],provider_requests=[
                    {'operation': item.operation, 'endpoint':item.endpoint, 'status':item.state,
                     'request_id':item.provider_request_id, 'estimated_usd':item.cost_estimate_usd}
                    for item in attempts if item.provider_request_id])
                write_json(trace, status)
        finally:
            if lock is not None:
                lock.unlink(missing_ok=True)


BEAT_TOLERANCE_S = .05
SILENT_DB = -55.0


def beat_offset(beats, profile, fps, available):
    """Score start (frame-exact) that puts the most beats on the fixed cuts; earliest wins ties. Bounded search."""
    import bisect
    beats = sorted(float(b) for b in beats)
    cuts = [k * profile.shot_s for k in range(1, profile.shots)]
    limit = max(0, min(int(Fraction(8) * fps), int(available * fps) - 1)) if available > 0 else 0
    best = (-1, 0)
    for k in range(limit + 1):
        o = k / float(fps)
        hits = 0
        for c in cuts:
            j = bisect.bisect_left(beats, c + o - BEAT_TOLERANCE_S)
            hits += j < len(beats) and beats[j] <= c + o + BEAT_TOLERANCE_S
        if hits > best[0]:
            best = (hits, k)
    return Fraction(best[1], 1) / fps, max(0, best[0])


def audible_level(path, start, end):
    """Peak level (dBFS) of the audio stream over [start, end) source seconds; None when unmeasurable."""
    import subprocess
    run = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-ss', f'{max(0.0, start):.6f}', '-t',
                          f'{max(0.001, end - start):.6f}', '-i', str(path), '-vn', '-af', 'volumedetect', '-f', 'null',
                          '-'], capture_output=True, text=True, timeout=60)
    found = re.search(r'max_volume:\s*(-?[\d.]+|-inf) dB', run.stderr)
    if run.returncode or not found:
        return None
    return -200.0 if found.group(1) == '-inf' else float(found.group(1))


async def _stabilised(clip, root, deadline, executed):
    """The planner's stabilise choice, run once on the generated source (local; resumable by receipt)."""
    from core.schemas import MediaAsset
    receipt = root / 'stabilised' / f'{clip.shot_id}.json'
    if receipt.is_file():
        saved = MediaAsset.model_validate(read_json(receipt))
        if Path(saved.uri).is_file() and digest(saved.uri) == saved.sha256 and saved.source_hashes == [clip.sha256]:
            executed['shots'].setdefault(clip.shot_id, {})['stabilise'] = saved.metadata.get('stabilise')
            return saved
    from reframe.api import intelligent_stabilise
    result = await offload(intelligent_stabilise, deadline=deadline, operation='single_pass.stabilise', max_s=900,
                           source_video=clip.uri, out_dir=root / 'stabilised' / clip.shot_id, fill='crop')
    report = result['report']
    summary = {'jitter_reduction': report['jitter_reduction'], 'zoom_applied': report['zoom_applied'],
               'label': report['label']}
    out = Path(result['output']).resolve()
    asset = MediaAsset(shot_id=clip.shot_id, stage='edit', uri=str(out), sha256=digest(out),
                       intended_media_type='video', actual_media_type='video', source_hashes=[clip.sha256],
                       actual_model='local:reframe-intelligent-stabilise', validation='PASS',
                       metadata={**clip.metadata, 'stabilise': summary})
    write_json(receipt, asset.model_dump(mode='json'))
    executed['shots'].setdefault(clip.shot_id, {})['stabilise'] = summary
    return asset


async def _motion_title(spec, direction, index, profile, output, beats, font, root, deadline, generated, layers,
                        executed, omissions):
    """Render the planner's catalog title once (HyperFrames, local) and place it over the shot."""
    from core.schemas import MediaAsset
    from rendering import motion_graphics as mg
    title = direction['motion_graphic']
    template = title['template']
    start, length = index * profile.shot_s, profile.shot_s
    local_beats = [round(b - start, 4) for b in beats if start <= b < start + length]
    params = {'style': 'luxury', **({'accent': title['accent']} if title.get('accent') else {})}
    layer_text = None
    if template != 'beat_pulse':
        layers_ = spec.get('text_layers') or []
        position = title.get('overlay_index', 0)
        if position >= len(layers_):
            omissions.append({'shot_id': spec['shot_id'], 'feature': 'motion graphic', 'reason': 'overlay missing'})
            return
        layer_text = layers_[position]
        params.update(text=layer_text['text'], y_fraction=layer_text.get('y_fraction', .5))
    if template in ('kinetic_title', 'beat_pulse'):
        params['beats'] = local_beats
    try:
        meta = await offload(mg.render, deadline=deadline, operation='single_pass.motion_graphic', max_s=600,
                             template=template, params=params, width=output['width'], height=output['height'],
                             fps=str(output['fps']), duration_s=float(length), cache_dir=root / 'motion-cache',
                             font_file=font)
    except Exception as exc:   # noqa: BLE001 - keep the deterministic overlay; report the missing layer
        omissions.append({'shot_id': spec['shot_id'], 'feature': 'motion graphic',
                          'reason': f'{type(exc).__name__}: {exc}'[:220], 'fallback': 'static overlay kept'})
        return
    asset = MediaAsset(shot_id=spec['shot_id'], stage='overlay', uri=meta['uri'], sha256=meta['sha256'],
                       intended_media_type='video', actual_media_type='video', intended_modality='motion_graphic',
                       actual_model=f'deterministic:hyperframes@{mg.HYPERFRAMES_COMMIT[:7]}', validation='PASS',
                       metadata={'width': meta['width'], 'height': meta['height'], 'duration_s': meta['duration_s'],
                                 'motion_graphic': {k: meta[k] for k in ('schema', 'template', 'template_version',
                                                                         'params', 'params_sha256', 'font_sha256',
                                                                         'renderer')}})
    generated.append(asset)
    if layer_text is not None:
        # The exact copy moves into the title parameters; it is not drawn twice.
        spec['text_layers'] = [t for t in spec['text_layers'] if t is not layer_text]
        remaining = [t['text'] for t in spec['text_layers']]
        if remaining:
            spec['on_screen_text'] = '\n'.join(remaining)
        else:
            spec.pop('text_layers')
            spec.pop('on_screen_text', None)
        spec['motion_text'] = layer_text['text']
    layers.append({'id': f"title-{spec['shot_id']}", 'template': template, 'params': meta['params'],
                   'start_s': float(start), 'duration_s': float(length), 'asset_id': asset.asset_id})
    executed['motion_graphics'].append({'shot_id': spec['shot_id'], 'template': template,
                                        'beats': len(local_beats)})


async def _sfx_accents(selected, profile, fps, beats, root, deadline, generated, audio, executed):
    from core.schemas import MediaAsset
    from rendering.rational import seconds_to_ticks
    from rendering.rhythm.vendor.openkatana import sfx as library
    total = seconds_to_ticks(profile.duration, fps)
    for i, direction in enumerate(selected):
        name = direction.get('sfx_accent')
        if not name or i == 0:
            continue
        path = await offload(library.ensure, deadline=deadline, operation='single_pass.sfx',
                             root=root / 'sfx', name=name, variant=1 + i % library.VARIANTS)
        meta = await inspect_media(path, 'audio', deadline=deadline)
        cut = i * profile.shot_s
        lead = min(.3, float(meta['duration_s']) * .6) if library.LIBRARY[name][0] == 'transition' else 0
        at = cut - lead
        if beats and not lead:
            nearest = min(beats, key=lambda beat: abs(beat - cut))
            if abs(nearest - cut) <= .1:
                at = nearest
        start = seconds_to_ticks(max(0, at), fps)
        length = min(int(float(meta['duration_s']) * float(fps)), total - start)
        if length < 1:
            continue
        asset = MediaAsset(stage='audio', shot_id=direction['shot_id'], uri=str(path), sha256=meta['sha256'],
                           intended_media_type='audio', actual_media_type='audio',
                           actual_model='deterministic:openkatana-sfx', validation='PASS', metadata=meta)
        generated.append(asset)
        audio.setdefault('sfx', []).append({'asset_id': asset.asset_id, 'start_s': float(Fraction(start, 1) / fps),
                                            'duration_s': float(Fraction(length, 1) / fps),
                                            'gain_db': library.LIBRARY[name][2] - 4})
        executed['sfx_accents'].append({'shot_id': direction['shot_id'], 'sfx': name,
                                        'start_s': float(Fraction(start, 1) / fps)})


def _save_render(receipt, work, artifact):
    required = ('assets.json', 'storyboard.json', 'project.json', 'render/timeline.json', 'render/final.mp4')
    write_json(receipt, {'artifact': artifact, 'files': {name: digest(work/name) for name in required}})


def _saved_render(receipt, work):
    try:
        record = read_json(receipt)
        if any(digest(work/name) != sha for name, sha in record['files'].items()):
            return None
        if any(digest(row['uri']) != row['sha256'] for row in read_json(work/'assets.json')['assets']):
            return None
        artifact = record['artifact']
        if (artifact['qc']['technical_pass'] and Path(artifact['video_path']).resolve()
                == (work/'render/final.mp4').resolve()):
            return artifact
    except (ValueError, OSError, KeyError, TypeError):
        pass
    return None


def _publish_video(src, dest):
    import shutil
    from core.fileops import publish, temp_beside
    from contextlib import suppress
    tmp = temp_beside(dest)
    try:
        shutil.copyfile(src, tmp)
        publish(tmp, dest, sources=(src,))
    finally:
        with suppress(OSError):
            tmp.unlink()


def _music_in(analysis, profile, available):
    """Place score accents against the fixed picture grid without retiming source audio."""
    downbeats = analysis.get('downbeats', [])
    limit = min(4.0, max(0.0, available - profile.duration))
    choices = [0.0] + [beat for beat in downbeats if 0 < beat <= limit]
    beats = analysis['beats']
    # Prefer an opening downbeat and a landing near the final hero shot.
    boundary = [(i * profile.shot_s, 2 if i in (0, profile.shots - 1) else 1)
                for i in range(profile.shots)]
    return min(choices, key=lambda offset: (sum(weight * min(.25, min(abs(position+offset-b) for b in beats))
                                                for position, weight in boundary), offset))


async def render(brief, plan, root, profile, setup, deadline, *, local_result_roots=(),
                 record_stage, resume=False, retry_failed=False, stop_before_generation=False,
                 preflight_receipt=None):
    from core.execution import current
    from core.schemas import MediaAsset
    from rendering import render_storyboard
    from rendering.rational import parse_fps, seconds_to_ticks
    from rendering.tools import preflight_renderer
    from . import _font
    from .audio import foreground_cue
    from .art_direction import resolve_font, typography_options
    from .config import read_configuration
    from .prompt_engine.session import HapeSession, merge_arguments
    from .production import (_generate, _prepare_audio, _publish_editor_board, _resolve_audio_plan,
                             _visual_spec, admit_paid_execution, locked_references)
    from .provider_schema import validate_arguments
    from .route_selection import catalog, select
    from .routes import delivery_output
    from .surface_direction import acquire, localization_allowance, resolve

    gateway = setup.gateway
    permissions = gateway.spending
    if not permissions.paid_authorized or not permissions.uploads_authorized or permissions.allow_unpriced:
        raise ValueError('Single-pass generation requires explicit authorization, reference transfer and bounded prices')
    await offload(preflight_renderer, deadline=deadline, operation='single_pass.preflight')
    config, config_dir = read_configuration()
    output = delivery_output(config, plan.aspect_ratio)
    fps = parse_fps(output['fps'])
    if (Fraction(str(profile.shot_s)) * fps).denominator != 1:
        raise ValueError('The edit duration must be an exact integer number of output frames')
    routes = await offload(select, deadline=deadline, operation='single_pass.routes',
        plan=plan, pass_deadline=True, source_duration=profile.source_s)
    known = set()
    if resume and gateway.paid:
        from .evaluation_adapter import settle_unknown
        await settle_unknown(gateway, deadline)
        known = {a.operation for a in gateway.attempts_for(current().run_id)
                 if a.state == 'succeeded'}
        if retry_failed:
            from core.schemas import now_iso
            # One new attempt per definitely failed request; every succeeded asset stays reused by receipt.
            granted = gateway.authorize_retry(current().run_id)
            ledger = root / 'retry-authorizations.json'
            history = read_json(ledger) if ledger.is_file() else []
            write_json(ledger, history + [{'authorized_at': now_iso(), 'grants': granted}])
            if not granted:
                raise ValueError('--retry-failed: this run has no definitely failed provider request to retry')
    items = [{'kind': 'generation', 'route': route.endpoint, 'usd_each': route.cost_estimate_usd}
             for key, route in routes.items() if f'creative.{route.stage}:{key.rsplit(":", 1)[0]}' not in known]
    generation_items = list(items)
    surface = None
    omissions = []
    if gateway.paid and any(getattr(shot, 'surface_text', None) for shot in plan.shots):
        try:
            admitted, qualifications = await offload(catalog, deadline=deadline, operation='single_pass.surface_catalog')
            surface = localization_allowance(admitted, qualifications, plan, deadline)
            surface['max_attempts'] = 1
            count = sum(surface['targets'].values())
            items.extend([{'kind': 'other', 'route': surface['endpoint'], 'usd_each': surface['usd'], 'count': count},
                          {'kind': 'upload', 'route': 'upload', 'usd_each': 0.0, 'count': len(surface['targets'])}])
        except (OSError, ValueError) as exc:
            omissions.append({'feature': 'surface localization admission', 'reason': str(exc)[:220]})
            surface = None
    if gateway.paid and not stop_before_generation:
        try:
            admit_paid_execution(gateway, {'exposure': exposure_bound(items), 'request_items': items},
                                provider_authorized=True, allow_reference_upload=True)
        except ValueError as exc:
            if not surface:
                raise
            admit_paid_execution(gateway, {'exposure': exposure_bound(generation_items), 'request_items': generation_items},
                                provider_authorized=True, allow_reference_upload=True)
            surface = None
            omissions.append({'feature': 'surface localization exposure', 'reason': str(exc)[:220]})

    design = getattr(plan, 'production_design', {})
    font = resolve_font(design, _font())
    typography = typography_options(design, font) if font else None
    if typography is None and any(s.overlays or getattr(s, 'surface_text', None) for s in plan.shots):
        raise ValueError('Planned text requires a configured local font')
    preflight_path = root/'stage-06-request-bundle.json'
    saved_bundle = None
    checkpoint_hash = (preflight_receipt or {}).get('request_bundle_sha256')
    if checkpoint_hash:
        if not preflight_path.is_file() or digest(preflight_path)!=checkpoint_hash:
            raise ValueError('Saved stage-06 request bundle changed')
        saved_bundle = read_json(preflight_path,max_bytes=8_000_000)
        plan = Plan.model_validate(saved_bundle['plan'])
    else:
        plan = await _resolve_audio_plan(plan, None, {}, deadline, None)
    music, audio = await _prepare_audio(plan, {}, root, deadline)
    session = None if saved_bundle else HapeSession.open(config=replace(setup.config, hape_enabled=True),
                                                        brief=brief, plan=plan, run_id=current().run_id)
    refs = {}
    for shot in plan.shots:
        refs[shot.shot_id] = await offload(locked_references, deadline=deadline,
                                          operation='single_pass.references', plan=plan, shot=shot)
        for ref in refs[shot.shot_id]:
            await inspect_media(ref.uri, 'image', deadline=deadline)

    from .prompt_engine.schemas import CompiledPrompt
    from .prompt_engine.compiler import bind_compiled_anchor
    compiled_prompts, compiled_templates, prepared_arguments = {}, {}, {}
    for shot in plan.shots:
        for stage in ('keyframe', 'motion'):
            route = routes[f'{shot.shot_id}:{stage}']
            if (route.arguments.get('num_images', 1) != 1 or route.arguments.get('auto_fix') is True
                    or route.arguments.get('enable_prompt_expansion') is True):
                raise ValueError(f'{shot.shot_id}:{stage}: route must submit exactly one asset without automatic rewriting')
            inputs = refs[shot.shot_id] if stage == 'keyframe' else [True]
            route.validate(stage, inputs)
            slot = f'{shot.shot_id}:{stage}'
            compiled = (CompiledPrompt.model_validate(saved_bundle['templates'][slot]) if saved_bundle else
                        _compile(session, plan, shot, stage, route, profile,
                                 anchor=None if stage == 'keyframe' else '0'*64))
            compiled_templates[slot] = compiled
            args = merge_arguments(route.arguments, compiled, route.endpoint)
            if set(args) - {'prompt'} != set(route.arguments):
                raise ValueError(f'{shot.shot_id}:{stage}: compiler adds unpriced controls')
            prepared_arguments[slot] = dict(args)
            if inputs:
                prepared_arguments[slot][route.reference_field] = (
                    {'bind_asset':'generated keyframe','shot_id':shot.shot_id} if stage=='motion' else
                    {'bind_approved_references':[ref.reference_id for ref in refs[shot.shot_id]]})
                placeholder = 'https://anchor.invalid/placeholder.png'
                args[route.reference_field] = [placeholder] * len(inputs) if route.reference_field.endswith('s') else placeholder
            schema_sha = validate_arguments(route.endpoint,args,required=True)
            if saved_bundle and schema_sha!=compiled.schema_sha256:
                raise ValueError(f'{slot}: provider schema changed after stage 06')
            entry = {'endpoint':route.endpoint, 'prompt':compiled.prompt_text,
                     'arguments':route.arguments, 'anchor_binding':'generated keyframe' if stage == 'motion' else
                     [ref.reference_id for ref in refs[shot.shot_id]]}
            directions = plan.creative_planning.get('individual_directions',{})
            applications = directions.get(shot.shot_id,{}).get('reference_applications',{})
            if applications:
                from .cinematic_direction import OPENING_FIELDS, prompt_provenance
                entry['reference_applications'] = {field:ids for field,ids in applications.items()
                    if (stage == 'motion' or field in OPENING_FIELDS) and
                    (field not in {'sound_design','audio_synchronization'} or foreground_cue(shot))}
                research_operations = plan.creative_planning.get('cinematic_research',{}).get('research_operations',{})
                if 'web' in research_operations:
                    entry['reference_provenance'] = prompt_provenance(plan.creative_planning,shot.shot_id,
                        entry['reference_applications'],compiled.prompt_text)
            if saved_bundle and prepared_arguments[slot]!=saved_bundle['prepared_arguments'][slot]:
                raise ValueError(f'{slot}: route or prepared parameters changed after stage 06')
            compiled_prompts[slot] = entry
    compiled_path = root/'compiled-prompts.json'
    if resume and compiled_path.is_file() and read_json(compiled_path) != compiled_prompts:
        raise ValueError('Compiled request set differs from the saved checkpoint')
    if not saved_bundle:
        write_json(compiled_path,compiled_prompts)
    elif not compiled_path.is_file() or digest(compiled_path)!=(preflight_receipt or {}).get('prompts_sha256'):
        raise ValueError('Saved compiled prompts changed after stage 06')
    if stop_before_generation:
        transfer_count = len(plan.shots)+len({ref.sha256 for rows in refs.values() for ref in rows})
        transfers = {'kind':'upload','route':'upload','usd_each':0.,'count':transfer_count}
        quote = exposure_bound([*items,transfers])
        if not saved_bundle:
            write_json(preflight_path,{'plan':plan.model_dump(mode='json'),'prepared_arguments':prepared_arguments,
                'templates':{slot:compiled.model_dump(mode='json') for slot,compiled in compiled_templates.items()},
                'remaining_exposure':quote})
    if not saved_bundle:
        stage_06 = {'output':output,'requests':len(routes),'routes':{key:r.endpoint for key,r in routes.items()},
                   'prompts':'compiled-prompts.json','prompts_sha256':digest(compiled_path)}
        if stop_before_generation:
            stage_06['request_bundle_sha256'] = digest(preflight_path)
        record_stage(6,**stage_06)

    executed = {'animatic': None, 'shots': {}, 'music_alignment': None, 'sfx_accents': [], 'motion_graphics': [],
                'room_tone': False, 'progression_report': None}
    if font:
        from .animatic_plan import render_plan_animatic
        try:
            import shutil
            saved = root / 'animatic' / 'animatic_report.json'
            # Resume keeps a completed preview; a partial one from an interrupted attempt is rebuilt.
            if not saved.is_file():
                for stale in (root / 'animatic', root / 'animatic-work'):
                    shutil.rmtree(stale, ignore_errors=True)
            animatic = read_json(saved) if saved.is_file() else await offload(render_plan_animatic, deadline=deadline, operation='single_pass.animatic',
                                     max_s=180, plan=plan, workdir=root / 'animatic-work', out_dir=root / 'animatic',
                                     font_file=font)
            executed['animatic'] = str(Path(animatic['artifact']['video_path']).relative_to(root))
        except Exception as exc:   # noqa: BLE001 - the preview never blocks generation
            omissions.append({'feature': 'animatic preview', 'reason': f'{type(exc).__name__}: {exc}'[:220]})
    generated = []
    specs = []
    footage_dir = root / 'sources'
    footage_dir.mkdir(exist_ok=True)
    selected = plan.creative_planning['shots']
    source_in_ticks = seconds_to_ticks(profile.source_in, fps)
    source_in = Fraction(source_in_ticks, 1) / fps
    rhythm = getattr(plan, 'production_visual_rhythm', None) or config.get('visual_rhythm') or {'style': 'cinematic'}
    beats = []
    if rhythm and music and not rhythm.get('music_analysis'):
        from rendering.rhythm.music import analyze_music
        try:
            analysis = await offload(analyze_music, deadline=deadline, operation='single_pass.music_rhythm',
                                     max_s=30, path=Path(music.uri), cache_dir=root/'music-analysis', timeout=25)
            rhythm = {**rhythm, 'music_analysis': analysis}
        except (RuntimeError, ValueError, OSError) as exc:
            omissions.append({'feature': 'music rhythm', 'reason': type(exc).__name__})
            rhythm = {k: v for k, v in rhythm.items() if k != 'music_analysis'}
    music_offset = Fraction(0)
    if rhythm:
        source_beats = (rhythm.get('music_analysis') or {}).get('beats', [])
        if source_beats and music and audio.get('music'):
            # Music-driven editing on the fixed grid: start the score where its beats fall on the 1.5-second cuts.
            available = Fraction(str((music.metadata or {}).get('duration_s') or 0)) - Fraction(str(profile.duration))
            music_offset, hits = beat_offset(source_beats, profile, fps, available)
            audio['music']['source_in_s'] = float(music_offset)
            executed['music_alignment'] = {'source_in_s': float(music_offset), 'cuts_on_beat': hits,
                                           'cuts': profile.shots - 1, 'tolerance_s': BEAT_TOLERANCE_S}
        beats = [float(b - music_offset) for b in map(Fraction, map(str, source_beats))
                 if 0 <= b - music_offset <= Fraction(str(profile.duration))]

    if stop_before_generation:
        from .planning_debug import report
        path = root/'stage-06-debug.html'
        await offload(report,deadline=deadline,operation='single_pass.debug_report',path=path,plan=plan,profile=profile,
                      compiled=compiled_prompts,prepared=prepared_arguments,output=output,audio=audio,rhythm=rhythm,
                      exposure=saved_bundle['remaining_exposure'] if saved_bundle else quote,
                      attempts=gateway.attempts_for(current().run_id),
                      paid=gateway.paid)
        return {'debug_report':path}

    async def generate(shot, kind, source=None):
        route = routes[f'{shot.shot_id}:{kind}']
        receipt = footage_dir / f'{shot.shot_id}-{kind}.json'
        compiled = compiled_templates[f'{shot.shot_id}:{kind}']
        if source:
            compiled = bind_compiled_anchor(compiled,source.sha256,profile.source_s)
        prompt_path = footage_dir / f'{shot.shot_id}-{kind}-prompt.json'
        prompt = compiled.model_dump(mode='json')
        if compiled.prompt_text != compiled_prompts[f'{shot.shot_id}:{kind}']['prompt']:
            raise ValueError(f'{shot.shot_id}:{kind}: runtime prompt differs from admitted preflight')
        prior_operation = f'creative.{kind}:{shot.shot_id}'
        prior = [a for a in gateway.attempts_for(current().run_id) if a.operation == prior_operation
                 and a.provider_request_id] if resume and gateway.paid else []
        if prior and not prompt_path.is_file():
            raise ValueError(f'{shot.shot_id}:{kind}: provider history exists but its saved request is missing')
        if resume and prompt_path.is_file() and read_json(prompt_path) != prompt:
            raise ValueError(f'{shot.shot_id}:{kind}: compiled request differs from the saved checkpoint')
        if resume and receipt.is_file():
            if not prompt_path.is_file():
                raise ValueError(f'{shot.shot_id}:{kind}: saved request is missing')
            saved = MediaAsset.model_validate(read_json(receipt))
            if (saved.shot_id != shot.shot_id or saved.stage != kind or saved.requested_model != route.endpoint
                    or saved.source_hashes != ([source.sha256] if source else [])
                    or not Path(saved.uri).resolve().is_relative_to(footage_dir.resolve())):
                raise ValueError(f'{shot.shot_id}:{kind}: saved asset provenance mismatch')
            if Path(saved.uri).is_file() and digest(saved.uri) == saved.sha256:
                return saved
            if gateway.paid and not any(a.provider_request_id == saved.provider_request_id for a in prior):
                raise ValueError(f'{shot.shot_id}:{kind}: source and matching provider history are unavailable')
        write_json(prompt_path, prompt)
        asset = await _generate(shot=shot, stage=kind, prompt=compiled.prompt_text, route=route,
            refs=refs[shot.shot_id], source=source, root=footage_dir, gateway=gateway, deadline=deadline,
            provider_authorized=True, allow_reference_upload=True, download_hosts=DEFAULT_ALLOWED_HOSTS,
            evaluate_asset=None, plan=plan, local_result_roots=local_result_roots,
            compiled=compiled, technical_only=True)
        write_json(receipt, asset.model_dump(mode='json'))
        return asset

    # Two ordered waves. A technically failed source never submits its dependent motion.
    async def wave(stage, anchors=None):
        kind = 'image' if stage == 'keyframe' else 'video'
        limit = asyncio.Semaphore(setup.config.provider_limits.get(kind, 2))
        async def one(shot):
            async with limit:
                return await generate(shot, stage, anchors[shot.shot_id] if anchors else None)
        results = await asyncio.gather(*(one(shot) for shot in plan.shots), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
        return {asset.shot_id: asset for asset in results}

    anchors = await wave('keyframe')
    record_stage(7, assets={sid: asset.sha256 for sid,asset in anchors.items()})
    motions = await wave('motion', anchors)
    record_stage(8, assets={sid: asset.sha256 for sid,asset in motions.items()})
    concept = plan.creative_planning['selected_concept']
    motion_layers = []
    for i, (shot, direction) in enumerate(zip(plan.shots, selected)):
        anchor, clip = anchors[shot.shot_id], motions[shot.shot_id]
        generated.extend((anchor, clip))
        if direction.get('stabilise'):
            clip = await _stabilised(clip, root, deadline, executed)
            generated.append(clip)
        spec = _visual_spec(shot, design)
        spec.update(asset_id=clip.asset_id, source_in_s=str(source_in))
        done = executed['shots'].setdefault(shot.shot_id, {})
        if direction.get('fit'):
            spec['fit'] = done['fit'] = direction['fit']
        look = direction.get('grade', concept.get('grade'))
        if look is not None:
            from rendering.color import normalise_grade
            spec['grade'] = normalise_grade(look)
            done['grade'] = spec['grade']['look']
        if isinstance(spec.get('transition_in'), dict):
            done['transition_in'] = spec['transition_in']['type']
        if direction.get('action_stages'):
            done['action_stages'] = len(direction['action_stages'])
        if direction.get('motion_graphic'):
            await _motion_title(spec, direction, i, profile, output, beats, font, root, deadline, generated,
                                motion_layers, executed, omissions)
        if getattr(shot, 'visual_intent', None):
            from core.schemas import thaw
            spec['visual_intent'] = thaw(shot.visual_intent)
        specs.append(spec)
        if getattr(shot, 'surface_text', None):
            manifest = config.get('surface_mask_manifests', {}).get(clip.sha256)
            if manifest and config_dir:
                manifest = {**manifest, 'path': str((config_dir / manifest['path']).resolve())}
            try:
                if not manifest and surface:
                    manifest = await offload(acquire, deadline=deadline, operation='single_pass.surface.acquire',
                        pass_deadline=True, path=clip.uri, source_sha=clip.sha256, rows=shot.surface_text,
                        root=root, allowance=surface, shot_id=shot.shot_id)
                    spec['surface_mask_receipt'] = manifest
                spec['environmental_text'] = await offload(resolve, deadline=deadline,
                    operation='single_pass.surface', pass_deadline=True, path=clip.uri, source_sha=clip.sha256,
                    rows=shot.surface_text, manifest=manifest, font=font, source_in=float(source_in), delivery_fps=fps)
            except (RuntimeError, OSError, ValueError) as exc:
                omissions.append({'shot_id': shot.shot_id, 'feature': 'environmental text',
                                  'reason': str(exc)[:220]})
        cue = direction['sound_cue']
        pan = round(float(direction.get('sound_pan', 0)), 3) or None
        native = False
        if foreground_cue(shot):
            from rendering.probe import probe
            from .route_selection import outgoing_dissolves
            outgoing = outgoing_dissolves(plan).get(shot.shot_id, 0)
            end_ticks = seconds_to_ticks(profile.shot_s, fps) + seconds_to_ticks(outgoing, fps)
            end = source_in + Fraction(end_ticks, 1) / fps
            source_audio = await offload(probe, deadline=deadline, operation='single_pass.foreground_probe',
                                         path=Path(clip.uri))
            offset = source_audio.audio_video_start_delta
            covers = (source_audio.has_audio and source_audio.audio_duration is not None and offset is not None
                      and offset <= source_in and end <= source_audio.audio_duration + offset)
            level = await offload(audible_level, deadline=deadline, operation='single_pass.native_level',
                                  path=Path(clip.uri), start=float(source_in - offset), end=float(end - offset)) if covers else None
            if covers and level is not None and level > SILENT_DB:
                spec['foreground_audio'] = {'source_sha256': clip.sha256, 'gain_db': -3, **({'pan': pan} if pan else {})}
                native = True
                done['sound'] = {'native': True, 'peak_db': level}
            else:
                # Technical fallback, not a creative judgement: lay the planned local cue instead of silence.
                omissions.append({'shot_id': shot.shot_id, 'feature': 'native foreground audio',
                                  'reason': 'Audio stream cannot cover the edited source interval' if not covers else
                                  f'Native audio is silent over the edited interval (peak {level} dB)',
                                  'fallback': 'procedural foley' if cue != 'silence' else 'room tone only'})
        if not native and cue != 'silence':
            from .single_pass_sound import write_cue
            path = footage_dir / f'{shot.shot_id}-{cue}.wav'
            offset = direction.get('sound_offset_s', profile.shot_s / 3)
            length_ticks = min(seconds_to_ticks(.5, fps), seconds_to_ticks(profile.shot_s, fps)
                               - seconds_to_ticks(offset, fps))
            if length_ticks < 1:
                raise ValueError(f'{shot.shot_id}: sound cue is beyond the editable frame interval')
            length = float(Fraction(length_ticks, 1) / fps)
            await offload(write_cue, deadline=deadline, operation='single_pass.foley',
                          path=path, cue=cue, duration=length + float(1 / fps), seed=i)
            meta = await inspect_media(path, 'audio', deadline=deadline)
            effect = MediaAsset(stage='audio', shot_id=shot.shot_id, uri=str(path), sha256=meta['sha256'],
                intended_media_type='audio', actual_media_type='audio',
                actual_model='local:procedural-foley', validation='PASS', metadata=meta)
            generated.append(effect)
            start = i * profile.shot_s + offset
            if beats:
                nearest = min(beats, key=lambda beat: abs(beat - start))
                if abs(nearest - start) <= .10 and i*profile.shot_s <= nearest <= (i+1)*profile.shot_s-length:
                    start = nearest
            # A procedural cue is a sound effect, not the clip's own sound: it is never linked to a video layer.
            audio.setdefault('sfx', []).append({'asset_id': effect.asset_id, 'start_s': start,
                'duration_s': length, 'gain_db': -6, **({'pan': pan} if pan else {})})
            done['sound'] = {'native': False, 'foley': cue, 'start_s': start}
        if pan and done.get('sound'):
            done['sound']['pan'] = pan
    # Cut accents from the deterministic SFX library, placed on (or leading into) the incoming cut.
    await _sfx_accents(selected, profile, fps, beats, root, deadline, generated, audio, executed)
    if True:   # room-tone bed under the whole film keeps every cut and silent shot acoustically continuous
        from .single_pass_sound import write_cue
        executed['room_tone'] = True
        path = footage_dir/'room-tone.wav'
        await offload(write_cue, deadline=deadline, operation='single_pass.ambience',
                      path=path, cue='room', duration=profile.duration + float(1 / fps), seed=0)
        meta = await inspect_media(path, 'audio', deadline=deadline)
        asset = MediaAsset(stage='audio', uri=str(path), sha256=meta['sha256'], intended_media_type='audio',
            actual_media_type='audio', actual_model='local:procedural-ambience', validation='PASS', metadata=meta)
        generated.append(asset)
        audio['ambience'] = [{'asset_id': asset.asset_id, 'start_s': 0, 'duration_s': profile.duration, 'gain_db': -26}]
    if music:
        generated.append(music)

    board = {'brief_id': brief.brief_id, 'storyboard_id': plan.plan_id, 'output': output, 'shots': specs, 'audio': audio}
    if rhythm:
        board['visual_rhythm'] = rhythm
    if motion_layers:
        board['motion_graphics'] = motion_layers
    manifest = {'schema': '0.1', 'assets': [
        {'asset_id': a.asset_id, 'shot_id': a.shot_id, 'kind': a.actual_media_type, 'uri': a.uri,
         'sha256': a.sha256, 'model': a.actual_model,
         **({'motion_graphic': a.metadata['motion_graphic'], 'width': a.metadata['width'],
             'height': a.metadata['height'], 'duration_s': a.metadata['duration_s']}
            if (a.metadata or {}).get('motion_graphic') else {})} for a in generated]}
    write_json(root/'assets.json', manifest)
    write_json(root/'storyboard.json', board)
    record_stage(9, storyboard='storyboard.json', source_in_ticks=source_in_ticks, fps=output['fps'])
    record_stage(10, surface_shots=[spec['shot_id'] for spec in specs if 'environmental_text' in spec],
          omissions=omissions)
    record_stage(11, audio=audio, rhythm=bool(rhythm.get('music_analysis')))
    allowance = deadline.admit('single_pass.render', min_s=1)
    artifact = (await offload(render_storyboard, deadline=deadline, operation='single_pass.render',
        storyboard=board, assets=manifest, assets_base_dir=root, out_dir=root/'render', timeout_s=allowance,
        typography=typography, single_pass=True)).to_dict()
    if not artifact['qc']['technical_pass']:
        raise ValueError('Export failed technical integrity checks; sources and reports preserved')
    await _publish_editor_board(board, artifact, root, deadline)
    timeline = json.loads(Path(artifact['reports']['timeline']).read_text(encoding='utf-8'))
    # Diagnostic only: planned vs delivered progression. Never gates, rejects or regenerates.
    from .progression_report import for_production
    progression = await offload(for_production, deadline=deadline, operation='single_pass.progression',
                                result=artifact, root=root, original_plan=plan.model_dump(mode='json'), clip_reports=())
    executed['progression_report'] = {k: progression.get(k) for k in ('state', 'reason', 'path') if k in progression}
    # Post-export intelligence, report-only: local Vision diagnosis mapped to shots and recovery operations
    # (applied on request by `project_edit recover`), and the editable unflat.editor/1 project from the
    # frontend's own importer. Neither gates delivery; a failure is recorded as an omission.
    from .post_export import diagnose_project, editor_layers, editor_project
    from core.deadline import DeadlineExceeded
    diagnosis, editable = None, None
    try:
        diagnosis = await offload(diagnose_project, deadline=deadline, operation='single_pass.diagnose', root=root,
                                  render_dir='render', out='diagnostics.json')
        executed['vision_diagnostics'] = {'path': 'diagnostics.json', 'overall': diagnosis['scores']['overall'],
                                          'issues': sorted({f['code'] for f in diagnosis['findings']}),
                                          'local_recoveries': len(diagnosis['recovery']['local']),
                                          'approval_gated': len(diagnosis['recovery']['approval_gated'])}
    except DeadlineExceeded:
        raise
    except Exception as exc:
        omissions.append({'feature': 'post-export vision diagnostics', 'reason': f'{type(exc).__name__}: {exc}'[:220]})
    try:
        editable = await offload(editor_project, deadline=deadline, operation='single_pass.editor', root=root)
        executed['editor_project'] = {'path': 'editor-project.json', 'layers': len(editable['layers'])}
    except DeadlineExceeded:
        raise
    except Exception as exc:
        omissions.append({'feature': 'editor project', 'reason': f'{type(exc).__name__}: {exc}'[:220]})
    write_json(root/'project.json', {'schema': 'unflat.single-pass.project/1', 'profile': asdict(profile),
        'plan': 'plan.json', 'storyboard': 'storyboard.json', 'assets': 'assets.json',
        'timeline': 'render/timeline.json', 'video': 'render/final.mp4', 'sha256': artifact['sha256'],
        'text_layers': (timeline.get('text') or {}).get('items', []), 'audio_tracks': timeline['audio']['tracks'],
        'editor_project': 'editor-project.json' if editable else None,
        'editor_layers': editor_layers(editable) if editable else [],
        'diagnostics': 'diagnostics.json' if diagnosis else None,
        'surface_layers': [{'shot_id': spec['shot_id'], 'text': spec['environmental_text'],
                            'source_mask_receipt': spec.get('surface_mask_receipt')}
                           for spec in specs if 'environmental_text' in spec],
        'motion_graphics': timeline.get('motion_graphics', []),
        'grades': {clip['shot_id']: clip['grade'] for clip in timeline['video_track'] if clip.get('grade')},
        'executed_capabilities': executed,
        'compiled_prompts': 'compiled-prompts.json',
        'prompt_reference_provenance': {key:value['reference_provenance'] for key,value in compiled_prompts.items()
                                       if value.get('reference_provenance')},
        'reference_research': 'direction/cinematic-references.json' if plan.creative_planning.get('cinematic_research') else None,
        'reference_applications': {sid: item.get('reference_applications',{}) for sid,item in
                                   plan.creative_planning.get('individual_directions', {}).items()},
        'direction': 'direction' if plan.creative_planning.get('master_direction') else None,
        'selected_capabilities': {sid: item['capabilities'] for sid,item in
                                  plan.creative_planning.get('individual_directions', {}).items()},
        'omissions': omissions,
        'edit_tools': 'python -m creative.project_edit <project.json> --help',
        'creative_assessment': 'not_assessed'})
    from .project_edit import record_initial_version
    await offload(record_initial_version, deadline=deadline, operation='single_pass.version', project=root/'project.json',
                  typography=typography)
    return artifact
