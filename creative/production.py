"""Single modality-aware executor using Core's gateway, deadline and media contracts.

Selectively restores 116f031's reference mapping, immutable media, verified cache
and exact repair targeting. Does not restore its independent provider scheduler.
Evaluation uses the published Core 2.1 EvaluationReport and usable-interval contract.
"""
from __future__ import annotations
import base64
import hashlib
import asyncio
from dataclasses import asdict, dataclass, field
import json
import math
from functools import partial
from pathlib import Path
import re
from core.execution import current_gateway, current_deadline
from core.schemas import Candidate, EvaluationReport, MediaAsset,thaw
from core.lineage import derive_child
from .media import digest, fingerprint, inspect_media, materialize, process, offload, copy_local, write_json,read_json
from .planning import ensure_generation_ready, instructions_for

EVALUATION_CHECKPOINT='5595466ddeeb8538657427a441118553278169dd'


class _ShotNotStarted(RuntimeError):
    """A preceding unexpected shot failure stopped new work admission."""


class _DrainExpired(TimeoutError):
    """A healthy in-flight shot was cancelled only because another shot's failure ended production."""


async def _collect_shots(shots, produce, *, deadline, max_parallel_shots, cancel_reserve=1):
    """Drain already-admitted independent shots after a local failure.

    Stop admitting queued shots on an unexpected error, but do not cancel
    healthy in-flight work or lose its verified cache. External cancellation
    and the shared deadline still take precedence.
    """
    slots = asyncio.Semaphore(max_parallel_shots)
    stopped = False

    async def admitted(shot):
        nonlocal stopped
        async with slots:
            if stopped:
                return _ShotNotStarted("not started after another shot failed")
            try:
                deadline.admit('creative.shot:'+shot.shot_id, min_s=.05)
                return await produce(shot)
            except Exception as exc:
                stopped = True
                return exc

    tasks = [asyncio.create_task(admitted(shot)) for shot in shots]
    expired = set()
    try:
        pending = set(tasks)
        while pending and not stopped:
            done,pending = await asyncio.wait(pending,return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()  # External cancellation must still propagate.
        if pending:
            _,expired = await asyncio.wait(pending,timeout=max(0,deadline.remaining()-cancel_reserve))
            for task in expired:
                task.cancel()
            await asyncio.gather(*expired,return_exceptions=True)
        return [_DrainExpired("admitted shot exceeded the recovery drain allowance")
                if task in expired else task.result() for task in tasks]
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


@dataclass(frozen=True)
class ModelRoute:
    endpoint: str
    stage: str
    evidence_url: str
    reference_field: str | None = None
    max_references: int = 0
    arguments: dict = field(default_factory=dict)
    cost_estimate_usd: float | None = None
    requires_references: bool = False
    qualification_sha256: str | None = None

    def validate(self, stage, references):
        if self.stage != stage or not self.endpoint or not self.evidence_url:
            raise ValueError('Route lacks stage/capability evidence')
        if references and (not self.reference_field or len(references) > self.max_references):
            raise ValueError('Route cannot condition on required references')
        if len(references)>1 and self.reference_field and not self.reference_field.endswith('s'):
            raise ValueError('Scalar route cannot preserve all required references')
        if self.requires_references and not references:
            raise ValueError('Route requires reference input')


def locked_references(plan, shot):
    indexed = {r.reference_id: r for r in plan.references}
    if len(indexed) != len(plan.references):
        raise ValueError('Duplicate reference IDs')
    refs = []
    if shot.identity_ids and not shot.reference_ids:
        raise ValueError('Exact identity requires approved references')
    for rid in shot.reference_ids:
        ref = indexed.get(rid)
        if not ref or not ref.approved or not ref.sha256 or not ref.provenance:
            raise ValueError('Missing/unauthorized reference: ' + rid)
        path = Path(ref.uri)
        if not path.is_file() or digest(path) != ref.sha256:
            raise ValueError('Reference bytes unavailable or changed: ' + rid)
        refs.append(ref)
    return refs


def revision_scope(plan, feedback, parent):
    ids = {s.shot_id for s in plan.shots}
    if parent is None:
        if feedback:
            raise ValueError('Repair requires a parent candidate')
        return {sid: {'keyframe', 'motion', 'overlay', 'edit'} for sid in ids}
    if parent.plan_id != plan.plan_id or parent.brief_id != plan.brief_id:
        raise ValueError('Parent plan/brief mismatch')
    if not feedback or feedback.route_to != 'creative':
        raise ValueError('Revision requires exact creative repair targets')
    scope = {}
    if feedback.repair_targets:
        for target in feedback.repair_targets:
            if target.stage not in {'keyframe', 'motion', 'overlay', 'audio', 'edit', 'full_cut'}:
                raise ValueError('Unsupported creative repair stage')
            if target.stage=='full_cut' and not target.full_cut:
                raise ValueError('Full-cut regeneration requires an explicit full_cut target')
            # Existing Core requests use an all-cut flag for replacing/remixing
            # the one global soundtrack. That path cannot regenerate visuals.
            global_audio=target.stage=='audio' and (not target.shot_ids or set(target.shot_ids)==ids)
            if target.full_cut and target.stage!='full_cut' and not global_audio:
                raise ValueError('The full_cut flag requires a full_cut target or a global audio-only operation')
            if target.stage=='full_cut' and not (target.instructions or feedback.instructions).strip():
                raise ValueError('Full-cut regeneration requires an explicit reason')
            targets = ids if target.full_cut else set(target.shot_ids)
            if not targets or not targets <= ids:
                raise ValueError('Unknown repair shot IDs')
            for sid in targets:
                scope.setdefault(sid, set()).update(
                    {'keyframe', 'motion', 'overlay', 'edit'} if target.stage == 'full_cut' else {target.stage})
    else:
        # Compatibility only for exact legacy shot/text targets; never guess from a defect label.
        for target in feedback.targets:
            sid = target.split(':', 1)[1] if target.startswith(('shot:', 'text:')) else target
            if sid not in ids:
                raise ValueError('Ambiguous repair target')
            scope[sid] = {'overlay'} if target.startswith('text:') else {'keyframe', 'motion'}
    if not scope:
        raise ValueError('Empty repair scope does not authorize a full reroll')
    return scope


def _with_parent_edit(plan, parent):
    """The plan with the parent's rendered rhythm-edit timing (unchanged when the parent was not edited)."""
    if parent is None:
        return plan
    from core.pipeline import adopt_edited_timing
    return adopt_edited_timing(plan, parent)


def verify_preservation(plan, parent, scope,*,allow_full_cut=False):
    if parent is None:
        return
    # A rhythm-edited parent keeps its admitted pre-edit plan: production re-derives the same edit from it, so
    # preservation is judged on the plan production receives, never on the retimed snapshot.
    previous = parent.params.get('planned_plan_snapshot') or parent.params.get('plan_snapshot')
    if not previous:
        raise ValueError('Parent lacks an immutable production plan snapshot')
    origin = parent.params.get('origin_plan_snapshot') or previous
    if previous.get('production_audio') != getattr(plan,'production_audio',None) and not all(
        'audio' in scope.get(shot.shot_id,set()) for shot in plan.shots):
        raise ValueError('Visual repair cannot change or add unaffected audio')
    for field in ('aspect_ratio','style','concept','production_output','production_design','production_environmental_text','production_visual_rhythm'):
        if previous.get(field)!=getattr(plan,field,None) and not allow_full_cut:
            raise ValueError('Repair changes unrequested global visual intent: '+field)
    for field in ('facts','must_keep'):
        if previous.get(field)!=plan.model_dump(mode='json').get(field):
            raise ValueError('Repair cannot replace protected brief facts: '+field)
    protected_refs=lambda refs:[{k:v for k,v in r.items() if k!='uri'} for r in refs]
    if protected_refs(previous.get('references',[]))!=protected_refs(plan.model_dump(mode='json').get('references',[])):
        raise ValueError('Repair cannot replace protected reference identities/hashes')
    from .continuity import boundary_intents
    if boundary_intents(previous.get('creative_planning',{}))!=boundary_intents(plan.creative_planning):
        raise ValueError('Repair cannot change the existing boundary continuity requirements')
    old = {s['shot_id']: s for s in previous['shots']}
    current = {s.shot_id: s.model_dump(mode='json') for s in plan.shots}
    original = {s['shot_id']: s for s in origin['shots']}
    if set(old) != set(current):
        raise ValueError('Targeted repair cannot add/drop unrequested shots')
    for sid, shot in current.items():
        stages = scope.get(sid,set())
        changed = {key for key in set(old[sid]) | set(shot) if old[sid].get(key) != shot.get(key)}
        allowed = set()
        if 'overlay' in stages:
            allowed |= {'overlays','on_screen_text'}
        if 'motion' in stages:
            allowed |= {'action','camera','end_state','motion_requirement'}
        if 'keyframe' in stages:
            allowed |= {'description','camera','reference_ids','identity_ids','background','action','end_state','motion_requirement'}
        if 'edit' in stages:
            allowed |= {'duration_s'}
        if 'audio' in stages:
            allowed |= {'audio','audio_intent'}
        if not changed <= allowed:
            raise ValueError('Repair changes unaffected shot/layers: ' + sid)
        # BUG-56: a targeted repair may re-express a shot, never weaken what it must show. Changing the required
        # action, end state, motion requirement or approved references/identities is a new creative revision.
        intent = changed & {'action','end_state','motion_requirement','reference_ids','identity_ids'}
        if intent and not allow_full_cut:
            raise ValueError('Repair cannot change mandatory creative intent of '+sid+': '+','.join(sorted(intent)))
        if not allow_full_cut and sid in original:
            drift = {k for k in changed & {'description','camera','background','duration_s'}
                     if old[sid].get(k) != original[sid].get(k) and shot.get(k) != original[sid].get(k)}
            if drift:
                raise ValueError('Sequential repair drifts from original shot intent: '+sid+': '+','.join(sorted(drift)))
    if [s['shot_id'] for s in previous['shots']] != [s.shot_id for s in plan.shots] and not all('edit' in scope.get(sid,set()) for sid in old) :
        raise ValueError('Reordering requires explicit edit scope')
    # BUG-41: the HAPE compiler also consumes canonical shot metadata (lighting,
    # composition, camera DSL, subject etc.) not represented in the typed Shot.
    # Validate that source of intent too, or a scoped repair can silently redefine it.
    if not allow_full_cut:
        previous_concept=thaw(previous.get('creative_planning',{}).get('selected_concept',{}))
        current_concept=thaw(plan.creative_planning.get('selected_concept',{}))
        if {k:v for k,v in previous_concept.items() if k!='shots'} != {
                k:v for k,v in current_concept.items() if k!='shots'}:
            raise ValueError('Repair changes unrequested canonical concept intent')
        old_specs={s['shot_id']:s for s in previous_concept.get('shots',[])}
        new_specs={s['shot_id']:s for s in current_concept.get('shots',[])}
        original_specs={s['shot_id']:thaw(s) for s in
                        origin.get('creative_planning',{}).get('selected_concept',{}).get('shots',[])}
        if set(old_specs)!=set(new_specs):
            raise ValueError('Repair changes canonical shot identities')
        allowed_by_stage={
            'overlay':{'overlays'},
            'motion':{'camera_movement','camera_dsl'},
            'keyframe':{'keyframe','background','composition','lighting','camera_movement','camera_dsl'},
            'edit':{'duration_s'},
            'audio':{'audio_intent','audio_mode'},
        }
        for sid,before in old_specs.items():
            after=new_specs[sid]
            allowed=set().union(*(allowed_by_stage.get(stage,set()) for stage in scope.get(sid,set())))
            changed={k for k in before.keys() | after.keys() if before.get(k)!=after.get(k)}
            if not changed<=allowed:
                raise ValueError('Repair changes unaffected canonical shot intent: '+sid)
            first=original_specs.get(sid,before)
            visual_fields=allowed_by_stage['keyframe'] | allowed_by_stage['edit']
            if any(before.get(k)!=first.get(k) and after.get(k)!=first.get(k) for k in changed & visual_fields):
                raise ValueError('Sequential repair drifts from original canonical shot intent: '+sid)


def stage_feedback(feedback, sid, stage):
    if not feedback or not feedback.repair_targets:
        return feedback
    targets = [t for t in feedback.repair_targets if
               (t.full_cut or sid in t.shot_ids) and t.stage in {stage,'full_cut'}]
    own = '\n'.join(t.instructions for t in targets if t.instructions)
    # A single exact target can use the legacy global instruction. A mixed-stage
    # summary has no defensible mapping to a blank target and must not leak into it.
    if not own and targets and len(feedback.repair_targets)==1:
        own=feedback.instructions
    return feedback.model_copy(update={'instructions':own})


def select_interval(shot, duration_s, report, *, fps=24, required_start=None, delivery_ticks=None, rhythm_phase=None, clear_start_ticks=0, avoid_start=None, outgoing_ticks=0, span=False):
    """Use A2 intervals; cropping additionally needs localized complete-action evidence.

    A global action PASS alone does not prove that an arbitrary crop retains it.
    observed.action_range_s is explicit complete-action evidence. time_s alone
    may only name sampled frames and cannot authorize a temporal crop.
    """
    length=shot.duration_s if delivery_ticks is None else delivery_ticks/fps
    handle=outgoing_ticks/fps
    if length<=0:raise ValueError('Shot is shorter than one delivery frame')
    required = ({'action','camera'} if shot.motion_requirement=='subject_and_camera' else
                {'camera'} if shot.motion_requirement=='camera' else {'action'})
    from core.clip_checks import intended_camera
    if shot.motion_requirement == 'subject_and_camera' and intended_camera(shot) == 'static':
        camera = next((c for c in report.checks if c.check_id == f'camera:{shot.shot_id}'), None)
        if camera is None or camera.state != 'PASS':
            raise ValueError('Locked camera must pass before choosing a subject-action interval')
        required = {'action'}
    ranges, seen = [], set()
    for check in report.checks:
        if check.family in required and check.state == 'PASS':
            value = check.observed.get('action_range_s')
            if isinstance(value,(list,tuple)) and len(value) == 2 and all(
                not isinstance(v,bool) and isinstance(v,(int,float)) and math.isfinite(v) for v in value
            ) and value[0] < value[1]:
                ranges.append(value)
                seen.add(check.family)
    if seen != required:
        ranges=[]
    event_checks=[c for c in report.checks if c.check_id.startswith(f'event:{shot.shot_id}:')]
    events_known=all(c.state=='PASS' and c.time_s is not None and c.evidence for c in event_checks)
    from core.temporal_events import valid_interval
    verified_events = [c.time_s for c in event_checks if c.state == "PASS" and valid_interval(c.time_s) and c.evidence]
    rhythm_phase=rhythm_phase if events_known else None
    targets={'hook':.35,'anticipation':.72,'build_up':.59,'impact':.25,'release':.40}
    phase_target=targets.get(rhythm_phase)
    windows = []
    for interval in report.usable_intervals:
        if interval.action_state != 'PASS' or not interval.action_evidence:
            continue
        start, end = interval.start_s, interval.end_s
        action = (min(r[0] for r in ranges),max(r[1] for r in ranges)) if ranges else None
        if action is None and start == 0 and handle == 0 and abs(duration_s-length) < 1e-6:
            action = (0,duration_s)  # no temporal crop at all
        numbers = [start,end,*(action or [])]
        if any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in numbers):
            continue
        if not 0 <= start < end <= duration_s + 1e-6 or end-start + 1e-6 < length+handle:
            continue
        if not action or not start <= action[0] <= action[1] <= end:
            continue
        low,high = max(start,action[1]-length),min(action[0]-clear_start_ticks/fps,end-length-handle)
        if verified_events:
            latest=max(math.floor(b*fps)+1 for _,b in verified_events)
            earliest=min(a for a,_ in verified_events)-clear_start_ticks/fps
            low,high=max(low,latest/fps-length),min(high,earliest)
        first,last = math.ceil(low*fps-1e-8),math.floor(high*fps+1e-8)
        if required_start is not None:
            tick=round(required_start*fps)
            if abs(tick/fps-required_start)>1e-8 or not first<=tick<=last:
                continue
            first=last=tick
        if first <= last:
            if phase_target is not None and required_start is None:
                from rendering.rhythm.progression import MAX_DEAD_ZONE_S
                recent=math.ceil((action[0]-MAX_DEAD_ZONE_S)*fps-1e-8)
                if first<=recent<=last:
                    first=recent
            anchor=(sum(action)/2-phase_target*length)*fps if phase_target is not None else first
            tick=min(last,max(first,round(anchor)))
            if avoid_start is not None and abs(tick/fps-avoid_start)<.5:
                bound= [t for t in (first,last) if abs(t/fps-avoid_start)>=.5]
                if not bound:
                    continue
                tick=min(bound,key=lambda t:abs(t-anchor))
            aligned=tick/fps
            windows.append((-len(interval.defects),interval.confidence or 0,-abs(tick-anchor),-aligned,aligned,first/fps,last/fps,end))
    if not windows:
        if required_start is not None:
            raise ValueError('Accepted source trim is no longer verified; explicit edit scope required')
        raise ValueError('No continuous usable interval preserves required action; targeted regeneration or localized evaluation needed')
    # span=True: every verified in-point of the chosen interval and that interval's end (for editors choosing a cut
    # point or measuring the outgoing handle). The default single in-point is unchanged.
    return max(windows)[5:] if span else max(windows)[4]


def _interval_check_id(shot):
    family = 'camera' if shot.motion_requirement == 'camera' else 'action'
    return f'{family}:usable_interval@{shot.shot_id}'


def selected_interval_start(shot, report):
    selected = next((check for check in report.checks if check.check_id == _interval_check_id(shot)), None)
    start = selected.observed.get('source_in_s') if selected is not None and selected.state == 'PASS' else None
    if type(start) not in (int, float) or not math.isfinite(start) or start < 0:
        raise ValueError(f'{shot.shot_id}: accepted source interval is unverified')
    return start


def interval_check(shot, duration_s, report, *, fps, delivery_ticks, outgoing_ticks=0, clear_start_ticks=0):
    """BUG-28: usable-interval validation is part of clip acceptance. The report gains one deterministic mandatory
    check (method production:select_interval, derived only from the evaluator's own usable intervals; not a new
    measurement): PASS when a window preserves the required action for the delivered length, else FAIL, so the
    clip is rejected and, where the plan authorizes it, enters the bounded same-stage repair."""
    if shot.motion_requirement == 'none':
        return report
    from core.schemas import CheckResult
    family = 'camera' if shot.motion_requirement == 'camera' else 'action'
    required = {'action', 'camera'} if shot.motion_requirement == 'subject_and_camera' else {family}
    from core.temporal_events import is_stage_check
    owners = [c.check_id for c in report.checks if c.mandatory
              and (c.family in required or is_stage_check(c.check_id)) and c.state != 'PASS'
              and 'usable_interval' not in c.check_id]
    start = None
    if owners:      # no action/camera PASS, so no window can exist: that defect is owned by the failing check
        state, reason = 'NOT_APPLICABLE', 'interval not judged; the defect is owned by ' + ', '.join(owners)
    else:
        try:
            start = select_interval(shot, duration_s, report, fps=fps, delivery_ticks=delivery_ticks,
                                    outgoing_ticks=outgoing_ticks, clear_start_ticks=clear_start_ticks)
            state, reason = 'PASS', ''
        except ValueError as exc:
            state, reason = 'FAIL', str(exc)
    derived = CheckResult(check_id=_interval_check_id(shot), family=family, mandatory=True,
        state=state, shot_ids=[shot.shot_id], method='production:select_interval',
        expected={'length_s': (delivery_ticks / fps) if delivery_ticks is not None else shot.duration_s},
        observed={'clip_duration_s': duration_s, 'source_in_s': start, 'usable_intervals': [
            [v.start_s, v.end_s, v.action_state] for v in report.usable_intervals]},
        evidence=["derived from the evaluator's usable intervals; not a new measurement"], reason=reason)
    return report.model_copy(update={'checks': [*[c for c in report.checks if c.check_id != derived.check_id], derived]})


def evaluation_intent(shot,plan, *, evaluator_fp=None):
    from core.evaluation import plan_hash
    from core.admission import mandatory_inventory
    return fingerprint({'shot_id':shot.shot_id,'plan_hash':plan_hash(plan),
        'evaluation_checkpoint':EVALUATION_CHECKPOINT,
        'mandatory_inventory_fingerprint':mandatory_inventory(plan,evaluator_fp=evaluator_fp)['inventory_fingerprint']})


class AssetRejected(ValueError):
    def __init__(self, asset, report, *, missing=()):
        self.asset, self.report = asset, report
        self.missing = tuple(missing)
        details = ('missing mandatory evidence '+','.join(self.missing) if self.missing
                   else ','.join(c.check_id for c in report.blocking))
        super().__init__('NOT_VERIFIED/FAIL required asset check: '+details)


class MalformedAssetEvidence(ValueError):
    """The measurement envelope is invalid, not a confirmed creative defect."""


def validate_report(raw,asset,shot,plan,version=None):
    try:
        report = raw if isinstance(raw,EvaluationReport) else EvaluationReport.model_validate(raw)
    except ValueError as error:
        raise MalformedAssetEvidence("NOT_VERIFIED: malformed asset evaluation") from error
    expected_kind = 'clip' if asset.stage == 'motion' else 'keyframe'
    expected_refs = {r.reference_id:r.sha256 for r in locked_references(plan,shot)}
    if report.kind != expected_kind or report.subject_sha256 != asset.sha256 or report.plan_id != plan.plan_id or report.shot_ids != [shot.shot_id] or report.reference_hashes != expected_refs:
        raise MalformedAssetEvidence('NOT_VERIFIED: A2 evaluation hash/plan/reference binding mismatch')
    from core.evaluation import asset_required_checks, plan_hash
    if version is not None and (report.evaluator_version != version or report.plan_hash != plan_hash(plan)):
        raise MalformedAssetEvidence('NOT_VERIFIED: asset evaluator version or canonical plan hash differs')
    if len({c.check_id for c in report.checks}) != len(report.checks):
        raise MalformedAssetEvidence('NOT_VERIFIED: duplicate asset check IDs')
    required = asset_required_checks(plan, shot, asset.stage)
    if asset.stage == 'motion':
        from core.temporal_events import is_stage_check, required_ids, stage_checks
        if required_ids(plan, shot.shot_id):
            checked = stage_checks(plan, shot, report.checks, duration=asset.metadata.get('duration_s'))
            report = report.model_copy(update={'checks':[
                *[c for c in report.checks if not is_stage_check(c.check_id)], *checked]})
        if shot.modality == 'generated_video':
            anchor = next((c for c in report.checks if c.check_id == 'provenance:keyframe@'+shot.shot_id), None)
            if anchor and anchor.state == 'PASS' and (not asset.source_hashes
                    or anchor.observed.get('keyframe_sha256') != asset.source_hashes[0]):
                raise ValueError('NOT_VERIFIED: accepted anchor hash differs from the assessed motion anchor')
    from core.evaluation import missing_asset_checks
    checks = {c.check_id:c for c in report.checks}
    missing = missing_asset_checks(report, required)
    if missing:
        raise AssetRejected(asset, report, missing=missing)
    if not report.eligible or any(checks[rid].state!='PASS' for rid in required):
        raise AssetRejected(asset, report)
    return report


async def evaluate(asset, shot, plan, evaluator, deadline, *, recovery_dir=None):
    if evaluator is None:
        raise ValueError('NOT_VERIFIED: configured A2 asset evaluator required')
    from core.evaluation import EVALUATOR_VERSION
    cached=getattr(asset,'evaluation',None)
    version=getattr(evaluator,'version',EVALUATOR_VERSION)
    from .evaluation_adapter import asset_remeasurement, require_known_outcomes, settle_unknown
    async def acquire():
        raw = await evaluator(asset=asset, shot=shot, plan=plan, deadline=deadline)
        return await offload(validate_report, deadline=deadline, operation='creative.evidence.bind',
            raw=raw, asset=asset, shot=shot, plan=plan, version=version)

    try:
        if cached and cached.get('evaluator_version')==version and getattr(asset,'evaluation_intent_hash',None)==evaluation_intent(shot,plan):
            # Exact bytes are re-inspected by the caller. Reuse only the same evaluator,
            # intent and approved reference ledger; no paid remeasurement of unchanged media.
            return await offload(validate_report, deadline=deadline, operation='creative.evidence.bind',
                raw=cached, asset=asset, shot=shot, plan=plan, version=version)
        return await acquire()
    except (AssetRejected, MalformedAssetEvidence) as rejected:
        report = rejected.report if isinstance(rejected, AssetRejected) else None
        # A confirmed mandatory defect is never retried until the evaluator
        # changes its mind. The existing HAPE path owns scoped defect repair.
        if report is not None and any(c.state == 'FAIL' for c in report.blocking):
            raise
        if report is not None and not rejected.missing and not any(c.state == 'NOT_VERIFIED' for c in report.blocking):
            raise
        if deadline.remaining() < .2:
            raise
        gateway = current_gateway()
        if gateway is not None and gateway.paid:
            await settle_unknown(gateway, deadline)
            require_known_outcomes(gateway)
        # Bind recovery to the exact input bytes and evaluation intent; no
        # changes to keyframe, motion, references or approved plan.
        identity = fingerprint([asset.sha256, shot.shot_id, asset.stage, evaluation_intent(shot,plan)])
        if recovery_dir is not None:
            await offload(write_json,deadline=deadline,operation='creative.remeasure.receipt',
                destination=recovery_dir / ('remeasure-' + identity + '.json'),
                value={'asset_sha256':asset.sha256,'shot_id':shot.shot_id,'stage':asset.stage,
                       'first_report':report.model_dump(mode='json') if report is not None else None,
                       'first_error':str(rejected),
                       'missing_mandatory_checks':list(getattr(rejected,'missing',()))})
        if await offload(digest,deadline=deadline,operation='creative.remeasure.hash',path=asset.uri) != asset.sha256:
            raise ValueError('Asset bytes changed before remeasurement')
        with asset_remeasurement(identity):
            return await acquire()


def _copy_verified(asset, root, deadline):
    source = Path(asset.uri)
    if not source.is_file() or not asset.sha256 or digest(source) != asset.sha256:
        raise ValueError('Cached asset integrity failure')
    # Identical approved bytes can belong to several concurrent shot stages.
    # Isolate publication paths so one Windows reader cannot lock another
    # stage's atomic replacement; hashes still establish content identity.
    destination = root / (asset.sha256+'-'+fingerprint([asset.shot_id,asset.stage])[:12]+source.suffix)
    if destination != source:
        copy_local(source, destination, deadline=deadline, expected_sha256=asset.sha256)
    return asset.model_copy(update={'uri': str(destination), 'parent_asset_id': asset.asset_id})


def _reference_payload(refs, *, allow_reference_upload):
    if not allow_reference_upload:
        raise ValueError('External reference transfer not authorized')
    payload = []
    for ref in refs:
        path = Path(ref.uri)
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError('Reference too large for bounded inline conditioning')
        data = path.read_bytes()
        # BUG-26: the exact bytes encoded here are the bytes approved (reference) or accepted (motion anchor).
        expected = getattr(ref, 'sha256', None)
        if not expected or hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Conditioning bytes changed or carry no verified hash: ' + str(getattr(ref, 'reference_id', None) or getattr(ref, 'asset_id', None) or path.name))
        mime = 'image/png' if data.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if data.startswith(b'\xff\xd8') else 'image/webp' if data[:4] == b'RIFF' and data[8:12] == b'WEBP' else None
        if not mime:
            raise ValueError('Conditioning requires an approved image reference')
        payload.append('data:' + mime + ';base64,' + base64.b64encode(data).decode())
    return payload


async def _generate(*, shot, stage, prompt, route, refs, source, root, gateway, deadline,
                    provider_authorized, allow_reference_upload, download_hosts, evaluate_asset, plan,
                    local_result_roots=(), compiled=None, replicate_id=None, interval=None, resample_of=None,
                    measure_ending=None, technical_only=False):
    if not provider_authorized or gateway is None:
        raise ValueError('Provider work not authorized or shared Gateway unavailable')
    if stage == 'motion':
        if source is None:
            raise ValueError('Motion requires a validated keyframe')
        anchor_meta = await inspect_media(source.uri, 'image', deadline=deadline)
        if anchor_meta.get('sha256') != source.sha256:
            raise ValueError('Motion anchor bytes changed after approval')
        if compiled is not None and compiled.anchor_sha256 != source.sha256:
            raise ValueError('Compiled motion prompt refers to a different approved keyframe')
        if not technical_only:
            await evaluate(source, shot, plan, evaluate_asset, deadline, recovery_dir=root)
    inputs = refs if stage == 'keyframe' else [source]
    route.validate(stage, inputs)
    if stage == 'motion':
        from .audio import VEO_AUDIO_ENDPOINT, foreground_cue
        cue = foreground_cue(shot)
        if cue and (route.endpoint != VEO_AUDIO_ENDPOINT
                                    or route.arguments.get('generate_audio') is not True):
            raise ValueError(f'{shot.shot_id}: native foreground audio requires an explicit audio-enabled Veo route')
        if not cue and route.arguments.get('generate_audio') is True:
            raise ValueError(f'{shot.shot_id}: generated audio was not requested')
    if compiled is None:
        args = dict(route.arguments)
        args['prompt'] = prompt
    else:
        # HAPE: verified compiled request; may add documented fields, never override the approved route.
        from creative.prompt_engine.session import merge_arguments
        args = merge_arguments(route.arguments, compiled, route.endpoint)
        if gateway.paid and any(key!='prompt' and key not in route.arguments for key in args):
            raise ValueError('Compiled paid arguments differ from the qualified and priced route controls')
    if inputs:
        # Both approved references and the generated anchor require explicit transfer authorization.
        values = await offload(_reference_payload, deadline=deadline, operation='creative.reference_payload',
            refs=inputs, allow_reference_upload=allow_reference_upload)
        args[route.reference_field] = values if route.reference_field.endswith('s') else values[0]
    from .provider_schema import validate_arguments
    schema_sha256=validate_arguments(route.endpoint,args,required=gateway.paid)
    if gateway.paid:
        from .evaluation_adapter import require_known_outcomes, settle_unknown
        await settle_unknown(gateway, deadline)
        require_known_outcomes(gateway)
    operation=f'creative.{stage}:{shot.shot_id}'
    if replicate_id is not None:operation+=f':replicate:{replicate_id}'
    # resample_of: the SHA-256 of a clip rejected by foreground listening; a new request, never a replay of it.
    if resample_of is not None:
        base_operation=operation
        operation+=f':resample:{resample_of[:16]}'
        # A resample of a stage this run may only replay (restart after a quoted run) is replay-only as well:
        # it is served from the journal or refused, never submitted outside the admitted quote.
        if base_operation in gateway.replay_only and operation not in gateway.replay_only:
            gateway.replay_only=(*gateway.replay_only,operation)
    result = await gateway.call(route.endpoint, args, operation=operation,
        endpoint_class='video' if stage == 'motion' else 'image', requested_model=route.endpoint,
        cost_estimate_usd=route.cost_estimate_usd, deadline=deadline,
        logical_id='creative:'+fingerprint([root.name,shot.shot_id,stage,route.endpoint,args,
                                            *([resample_of] if resample_of is not None else [])]))
    if not result.ok:
        raise ValueError(f'{shot.shot_id}:{stage}:{result.status}; no automatic retry or still substitution'
                         ' (resume with --retry-failed to authorise one new attempt of this request only)')
    output = result.output or {}
    media = (output.get('video') or {}) if stage == 'motion' else (output.get('images') or [{}])[0]
    uri = media.get('url')
    if not isinstance(uri, str):
        raise ValueError('Provider returned no media location')
    kind = 'video' if stage == 'motion' else 'image'
    destination = root / (fingerprint([shot.shot_id,stage,route.endpoint,result.request_id]) + ('.mp4' if kind == 'video' else '.png'))
    await materialize(uri, destination, deadline=deadline, allowed_hosts=download_hosts,
        allowed_local_roots=local_result_roots if not gateway.paid else ())
    meta = await inspect_media(destination, kind, deadline=deadline)
    asset = MediaAsset(shot_id=shot.shot_id, stage=stage, uri=str(destination), sha256=meta['sha256'],
        intended_media_type=kind, actual_media_type=kind, intended_modality=shot.modality,
        requested_model=route.endpoint, actual_model=result.actual_model,
        attempt_ids=[a.attempt_id for a in result.attempts],
        source_hashes=[source.sha256] if source else [], reference_hashes=[r.sha256 for r in refs],
        provider_request_id=result.request_id, metadata=meta, keyframe_uri=source.uri if source else None,
        provider_schema_sha256=schema_sha256,
        model_qualification_sha256=route.qualification_sha256,
        keyframe_asset_id=source.asset_id if source else None,
        conditioning={'mode':'validated_keyframe' if source else 'approved_references',
            'input_hashes':[item.sha256 for item in inputs],
            'input_ids':['asset:'+source.asset_id] if source else [r.reference_id for r in refs]})
    if technical_only:
        return asset.model_copy(update={'validation': 'PASS'})  # probe and decode only
    try:
        report = await evaluate(asset, shot, plan, evaluate_asset, deadline, recovery_dir=root)
    except AssetRejected as rejected:
        # BUG-28: a rejected clip carries the same interval verdict as an accepted one, so parent and repaired
        # child reports keep one mandatory inventory and stay comparable.
        if stage == 'motion' and interval is not None and not rejected.missing:
            raise AssetRejected(asset, interval(shot, meta.get('duration_s'), rejected.report)) from None
        raise
    if stage == 'motion' and interval is not None:
        report = interval(shot, meta.get('duration_s'), report)
        if report.eligible and measure_ending is not None:
            report = await measure_ending(asset=asset, report=report, start=selected_interval_start(shot, report))
        if not report.eligible:                      # BUG-28: no usable interval is an acceptance failure
            raise AssetRejected(asset, report)
    return asset.model_copy(update={'validation': 'PASS', 'evaluation': report.model_dump(mode='json'),
                                    'evaluation_intent_hash':evaluation_intent(shot,plan)})


async def verify_interval_ending(*, asset, report, start, shot, ticks, fps, analyzer, root, deadline):
    """Check the exact source frame the renderer maps to the last pure delivery frame."""
    from core.evaluation import Question, _ask
    from core.schemas import CheckResult, CorrectionSuggestion, RepairTarget
    from rendering.render import video_source_filters
    from rendering.tools import media_arg, require_tool

    start_tick = round(start * fps)
    end_tick = start_tick + ticks - 1
    cid = f'end_state:usable_interval@{shot.shot_id}'
    expected = {'source_sha256':asset.sha256, 'source_tick':end_tick, 'fps':str(fps)}
    prior = next((c for c in report.checks if c.check_id == cid and
                  all(c.observed.get(k) == v for k,v in expected.items()) and c.state == 'PASS'), None)
    if prior is not None:
        return report
    checks = [c for c in report.checks if c.check_id != cid]
    frame = root / ('ending-' + fingerprint([shot.shot_id,expected]) + '.png')
    question = Question(cid,'action',f'This exact delivery frame must visibly show the required ending: {shot.end_state}',
                        shot.shot_id)
    evaluate_by = deadline.child(25,name='creative.interval.ending')
    try:
        if await offload(digest, deadline=evaluate_by, operation='creative.ending.source', path=asset.uri) != asset.sha256:
            raise ValueError('source bytes changed')
        filters = [*video_source_filters(start_tick,fps),f"select='eq(n,{ticks-1})'",'scale=768:-2']
        await process([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-i',media_arg(Path(asset.uri)),
                       '-frames:v','1','-vf',','.join(filters),media_arg(frame)],
                      evaluate_by.admit('creative.ending.frame',min_s=.1,cap_s=10),deadline=evaluate_by)
        frame_hash = await offload(digest, deadline=evaluate_by, operation='creative.ending.frame.hash', path=frame)
        repair = CorrectionSuggestion(operation='regenerate_motion',
            target=RepairTarget(shot_ids=[shot.shot_id],stage='motion'))
        measured, _ = await offload(partial(_ask,analyzer), deadline=evaluate_by, operation='creative.ending.inspect',
            subject=[(float(end_tick/fps),frame)], questions=[question], pass_deadline=True,
            suggestion_for=lambda _: repair, label='selected interval ending')
        if await offload(digest, deadline=evaluate_by, operation='creative.ending.frame.recheck', path=frame) != frame_hash:
            raise ValueError('sampled frame bytes changed')
        check = measured[0].model_copy(update={'observed':{**expected,'frame_sha256':frame_hash}})
    except (ValueError, OSError, RuntimeError) as error:
        check = CheckResult(check_id=cid, family='action', mandatory=True, state='NOT_VERIFIED',
            shot_ids=[shot.shot_id], reason=str(error)[:250], observed=expected)
    return report.model_copy(update={'checks':[*checks,check]})


async def _prepare_audio(plan,previous,root,deadline,*,replace=False):
    audio=getattr(plan,'production_audio',None);prior=previous.get((None,'audio'))
    config={'on_missing':'none'}
    if not audio:
        if prior and not replace:raise ValueError('Unchanged audio source mismatch')
        if replace and any(s.audio_intent!='silence' for s in plan.shots):
            raise ValueError('Removing audio requires explicit silence intent')
        return None,config
    sha=await offload(digest,deadline=deadline,operation='creative.audio.hash',path=audio['path'])
    if audio.get('approval')!='approved' or sha!=audio.get('sha256'):
        raise ValueError('Audio not approved/hash-locked')
    if prior and not replace and sha!=prior.sha256:raise ValueError('Unchanged audio source mismatch')
    if prior and sha==prior.sha256:
        asset=await offload(_copy_verified,deadline=deadline,operation='creative.copy',asset=prior,root=root,pass_deadline=True)
    else:
        audio_metadata=await inspect_media(audio['path'],'audio',deadline=deadline)
        asset=await offload(_copy_verified,deadline=deadline,operation='creative.copy',root=root,pass_deadline=True,
            asset=MediaAsset(stage='audio',uri=audio['path'],sha256=sha,intended_media_type='audio',
                actual_media_type='audio',actual_model='source:approved',validation='PASS',metadata=audio_metadata))
    config['music']={'asset_id':asset.asset_id,'gain_db':audio.get('gain_db',-6),
        'fade_in_s':audio.get('fade_in_s',.25),'fade_out_s':audio.get('fade_out_s',.8),'loop':False}
    return asset,config


async def _check_full_length_audio(plan, audio, deadline):
    """Production music must cover the delivery; explicit and reused tracks obey the catalog rule."""
    if audio.get('approval')!='approved' or not audio.get('sha256'):
        raise ValueError('Audio not approved/hash-locked')
    measured=await inspect_media(audio['path'],'audio',deadline=deadline)
    duration=measured.get('duration_s')
    if (type(duration) not in (int,float) or not math.isfinite(duration)
            or duration<=0 or duration+1e-6<plan.duration_s):
        raise ValueError('Approved music is too short or duration unavailable; silence padding/implicit looping is not permitted')
    if measured.get('sha256')!=audio['sha256']:
        raise ValueError('Audio not approved/hash-locked')
    return measured


async def _resolve_audio_plan(plan,parent,scope,deadline,sources):
    if getattr(plan,'production_audio',None):
        await _check_full_length_audio(plan,plan.production_audio,deadline)
        return plan
    audio_repair=any('audio' in own for own in scope.values())
    if parent and not audio_repair and parent.params.get('audio_selection'):
        # Do not reselect on a visual repair, even if the catalog or ranking changed.
        audio=thaw(parent.params['plan_snapshot']['production_audio'])
        await _check_full_length_audio(plan,audio,deadline)
        return plan.model_copy(update={'production_audio':audio,
            'production_audio_selection':thaw(parent.params['audio_selection'])})
    if not (any(s.audio_intent == 'music' for s in plan.shots)
            or plan.creative_planning.get('soundtrack', {}).get('mode') == 'approved_score_under_whole_film'):
        return plan
    if any(s.audio_intent == 'silence' for s in plan.shots):
        raise ValueError('Full-length music cannot override an intentional silence cue')
    from .audio import configured_sources,select_music
    if sources is None:
        sources=await offload(configured_sources,deadline=deadline,operation='creative.audio.catalog')
    audio,selection=await offload(select_music,deadline=deadline,operation='creative.audio.select',plan=plan,sources=sources)
    measured=await _check_full_length_audio(plan,audio,deadline)
    selection['measured_duration_s']=measured['duration_s']
    return plan.model_copy(update={'production_audio':audio,'production_audio_selection':selection})


async def _publish_editor_board(board,result,root,deadline):
    if result.get('reports',{}).get('timeline'):
        compiled=await offload(read_json,deadline=deadline,operation='creative.editor.timeline',path=result['reports']['timeline'])
        def portable(value):
            if isinstance(value,dict):return {k:portable(v) for k,v in value.items() if k not in {'path','uri'}}
            if isinstance(value,list):return [portable(v) for v in value]
            return value
        board['production_timeline']=portable(compiled)
        board['render_sha256']=result['sha256']
        if result.get('reports',{}).get('qc'):
            report=await offload(read_json,deadline=deadline,operation='creative.editor.typography',path=result['reports']['qc'])
            board['text_layout']=report.get('text_layout',[])
        await offload(write_json,deadline=deadline,operation='creative.editor.publish',destination=root/'storyboard.json',value=board)


async def _audio_only(plan,brief,parent,scope,root,deadline,render_fn=None):
    from rendering import render_storyboard
    old=parent.params.get('render',{})
    if not old.get('reports',{}).get('timeline') or not parent.sha256:
        raise ValueError('Audio-only repair requires a verified parent render/timeline')
    timeline=await offload(read_json,deadline=deadline,operation='creative.parent.timeline',path=old['reports']['timeline'])
    if parent.params.get('storyboard_snapshot') is not None:
        board=thaw(parent.params['storyboard_snapshot'])
    else:
        board=await offload(read_json,deadline=deadline,operation='creative.parent.storyboard',
            path=Path(parent.params['creative_dir'])/'storyboard.json')
    if any((board.get('audio') or {}).get(role) for role in ('voiceover','sfx','ambience')):
        raise ValueError('Multi-track parent audio repair requires explicit source-layer binding; parent retained')
    from .audio import foreground_cue
    previous_shots = {row['shot_id']: row for row in parent.params['plan_snapshot']['shots']}
    foreground_shots = {row['shot_id'] for row in board['shots'] if row.get('foreground_audio')}
    for shot in plan.shots:
        if shot.shot_id in foreground_shots or foreground_cue(shot):
            previous_shot = previous_shots[shot.shot_id]
            if (shot.audio_intent, shot.audio) != (previous_shot.get('audio_intent'), previous_shot.get('audio')):
                raise ValueError('Soundtrack-only repair must preserve the existing foreground cue and source')

    for asset in parent.assets:
        if await offload(digest,deadline=deadline,operation='creative.preserve.hash',path=asset.uri)!=asset.sha256:
            raise ValueError('Parent source asset hash changed')
    previous={(a.shot_id,a.stage):a for a in parent.assets}
    audio,audio_config=await _prepare_audio(plan,previous,root,deadline,replace=True)
    assets=[a for a in parent.assets if (a.shot_id,a.stage)!=(None,'audio')]+([audio] if audio else [])
    board['audio']=audio_config
    rhythm=board.get('visual_rhythm')
    if rhythm and rhythm.get('music_analysis') and (audio is None or rhythm['music_analysis'].get('source_sha256')!=audio.sha256):
        rhythm.pop('music_analysis')
    manifest={'schema':'0.1','assets':[dict(asset_id=a.asset_id,shot_id=a.shot_id,kind=a.actual_media_type,
        uri=a.uri,sha256=a.sha256,model=a.actual_model,
        **{key:value for key,value in (getattr(a,'metadata',None) or {}).items() if key in {'width','height','duration_s','fps','has_audio','motion_graphic'}}) for a in assets]}
    for name,value in [('storyboard',board),('assets',manifest)]:
        await offload(write_json,deadline=deadline,operation='creative.audio.manifest',destination=root/(name+'.json'),value=value)
    typography=({**timeline['text']['style'],'font_file':timeline['text']['font']['path']} if timeline.get('text')
                else {'font_file':timeline['_environment_font']['path']} if timeline.get('_environment_font') else None)
    tracking_path = old['reports'].get('environmental_tracking')
    tracking = {'path':tracking_path,'sha256':old['reports'].get('environmental_tracking_sha256')} if tracking_path else None
    allowance=deadline.admit('creative.audio.edit',min_s=1,cap_s=120)
    artifact=await offload(render_fn or render_storyboard,deadline=deadline,operation='creative.audio.edit',max_s=allowance,
        storyboard=board,assets=manifest,assets_base_dir=root,out_dir=root/'render',timeout_s=allowance,
        typography=typography,loudness={'target_lufs':-16,'true_peak_dbtp':-1.5} if audio or any(s.get('foreground_audio') for s in board['shots']) else None,
        preserve_video_from={'uri':parent.asset_uri,'sha256':parent.sha256,'timeline':timeline,'timeline_id':old['timeline_id'],
                             'environmental_tracking':tracking},
        **({'progression_evidence':thaw(parent.params.get('clip_reports',[]))} if rhythm else {}))
    result=artifact.to_dict()
    if not result.get('qc',{}).get('technical_pass'):raise ValueError('Audio-only repair technical QC failed')
    await _publish_editor_board(board,result,root,deadline)
    prior=previous.get((None,'audio'))
    replacement=[] if audio is None or prior and audio.asset_id==prior.asset_id else [audio.model_copy(
        update={'parent_asset_id':prior.asset_id if prior else None})]
    operation='remix_audio' if audio and prior and audio.sha256==prior.sha256 else 'replace_audio'
    return await offload(partial(derive_child,operation=operation),deadline=deadline,operation='creative.audio.child',
        parent=parent,asset_uri=result['video_path'],producer='creative:modality-aware-v2',scope={k:sorted(v) for k,v in scope.items()},
        replaced_assets=replacement,removed_asset_ids=[prior.asset_id] if prior and audio is None else [],
        duration_s=result['duration_s'],geometric=False,params={'creative_dir':str(root),'render':result,
            'plan_snapshot':_with_parent_edit(plan,parent).model_dump(mode='json'),'storyboard_snapshot':board,
            'repair_scope':{k:sorted(v) for k,v in scope.items()},'editing':thaw(parent.params.get('editing')),
            'planned_plan_snapshot':thaw(parent.params.get('planned_plan_snapshot')),
            'origin_plan_snapshot':thaw(parent.params.get('origin_plan_snapshot') or parent.params.get('planned_plan_snapshot') or parent.params['plan_snapshot']),
            'clip_reports':thaw(parent.params.get('clip_reports',[])),
            'continuity_checks':thaw(parent.params.get('continuity_checks',[])),
            'progression_required':bool(rhythm),'audio_only':True,
            'preserved_video_source_sha256':parent.sha256,'evaluation_checkpoint':EVALUATION_CHECKPOINT})


def admit_paid_execution(gateway,admission,*,provider_authorized,allow_reference_upload):
    """Refuse unbounded or unsafe restart before a production transfer."""
    from types import SimpleNamespace
    from core.admission import admit_live
    if gateway.journal is None:
        raise ValueError('Paid production requires a durable Gateway journal')
    latest={attempt.attempt_id:attempt for attempt in gateway.attempts}
    if gateway.open_requests or any(a.state in {'submitted','unknown'} for a in latest.values()):
        raise ValueError('Reconcile unresolved provider attempts before production or deliberate replication')
    policy=gateway.spending
    if not allow_reference_upload or not policy.uploads_authorized:
        raise ValueError('External evaluator transfer not authorized')
    cap=policy.max_total_usd
    requests=policy.max_requests
    limits=SimpleNamespace(paid_authorized=provider_authorized and policy.paid_authorized,
        max_spend_usd=max(0,cap-gateway.spent_usd()) if cap is not None else 0,
        max_requests=max(0,requests-gateway.admitted_requests) if requests is not None else None)
    decision=admit_live(admission['exposure'],limits)
    single=policy.max_call_usd
    if cap is None or not decision['admitted']:
        raise ValueError('Production admission blocked: '+('; '.join(decision['reasons']) or 'finite spend cap required'))
    if single is not None and any(item['usd_each']>single for item in admission['request_items']):
        raise ValueError('Production admission blocked: per-request cost exceeds the Gateway cap')


def staging_judge_stages(plan, refresh_shots):
    """(shot, stage) preparations a declared same-intent staging may verify with the staging judge: one per
    stage it regenerates (motion, plus keyframe when it refreshes the anchor), at most one staging per shot."""
    from .shot_direction import execution_alternative
    concept = (getattr(plan, 'creative_planning', None) or {}).get('selected_concept') or {}
    out = []
    for spec in concept.get('shots', ()):
        if spec.get('shot_id') in refresh_shots and (alt := execution_alternative(spec)) is not None:
            out += [(spec['shot_id'], 'keyframe')] * alt.refresh_anchor + [(spec['shot_id'], 'motion')]
    return out


def _hape_admit(hape, generated, scope, gateway, admission, *, repair_shots=(), refresh_shots=(), plan=None):
    """HAPE-015: HAPE's extra LLM requests join the admitted production workload before any generation. Live
    work needs a verified price for every HAPE route and the combined bound within the run's USD/request caps."""
    from creative.prompt_engine.session import HapeBlocked
    pairs = [(s.shot_id, st) for s in generated for st in (['keyframe','motion'] if s.modality == 'generated_video'
             else ['keyframe']) if st in scope.get(s.shot_id, set()) or (st == 'motion' and 'keyframe' in scope.get(s.shot_id, set()))]
    pairs.extend(pair for pair in tuple(pairs) if pair[0] in repair_shots)
    pairs.extend((sid, stage) for sid in sorted(refresh_shots) for stage in ('keyframe', 'motion')
                 for _ in range(ANCHOR_REFRESH_GENERATIONS))
    pairs.extend((sid, 'keyframe') for sid in sorted(refresh_shots))  # refused keyframe patch then canonical prepare
    staging = staging_judge_stages(plan, refresh_shots) if plan is not None else []
    extra = hape.exposure(pairs, staging)
    if not gateway.paid:
        return extra
    if extra['usd_bound'] is None:
        raise HapeBlocked('NOT_VERIFIED: unknown HAPE exposure: ' + ','.join(extra['unknown_price_routes']))
    base = (admission or {}).get('exposure') or {'usd_bound': 0.0, 'requests_bound': 0}
    usd, requests = base['usd_bound'] + extra['usd_bound'], base['requests_bound'] + extra['requests_bound']
    cap, cap_requests = gateway.spending.max_total_usd, gateway.spending.max_requests
    if cap is not None and gateway.spent_usd() + usd > cap + 1e-9:
        raise HapeBlocked(f'production + HAPE exposure ${usd:.4f} exceeds the run limit ${cap:.4f}; nothing submitted')
    if cap_requests is not None and gateway.admitted_requests + requests > cap_requests:
        raise HapeBlocked(f'production + HAPE exposure {requests} requests exceeds the run limit {cap_requests}')
    return extra


def _hape_preflight(hape, plan, generated, scope, routes):
    """BUG-27: every HAPE stage this run will prepare is checked deterministically before the first submission."""
    from creative.prompt_engine.session import preflight
    from creative.shot_direction import execution_alternative
    concept = (getattr(plan, 'creative_planning', None) or {}).get('selected_concept') or {}
    specs = {s['shot_id']:s for s in concept.get('shots', ())}
    for s in generated:
        alternative = execution_alternative(specs[s.shot_id]) if s.shot_id in specs else None
        for st in (['keyframe', 'motion'] if s.modality == 'generated_video' else ['keyframe']):
            if st in scope.get(s.shot_id, set()) or (st == 'motion' and 'keyframe' in scope.get(s.shot_id, set())):
                route = routes.get(s.shot_id + ':' + st, routes.get(st))
                if route is not None:
                    preflight(hape, plan=plan, shot=s, stage=st, route=route)
                    if alternative is not None and (st == 'motion' or alternative.refresh_anchor):
                        preflight(hape, plan=plan, shot=s, stage=st, route=route, alternative=alternative)


def group_targets(targets, shot_id):
    """C1: compatible Core targets for one shot and stage (same stage, none a full-cut reroll) become ONE HAPE
    target: the union of their defect ids and instructions, narrowed to this shot. A target without defect ids
    already means every measured defect of the stage, so it absorbs the others. Different stages (e.g. audio vs
    motion) are never grouped: the caller selects one stage at a time."""
    if not targets:
        return None
    stages = {t.stage for t in targets}
    if len(stages) != 1 or any(t.full_cut for t in targets):
        raise ValueError('incompatible repair targets cannot be grouped: ' + ', '.join(sorted(stages)))
    defects = [] if any(not t.defect_ids for t in targets) else list(
        dict.fromkeys(d for t in targets for d in t.defect_ids))
    text = '; '.join(dict.fromkeys(t.instructions.strip() for t in targets if t.instructions.strip()))
    return targets[0].model_copy(update={'shot_ids': [shot_id], 'defect_ids': defects, 'instructions': text[:2000]})


async def _hape_prepare(hape, *, plan, shot, stage, route, source, prior, feedback, evidence, workdir, gateway, deadline,
                        delivery_cue='', rejected_anchor=None, alternative=None):
    """Parent prompt lineage for an invalidated stage: a Core target for exactly this shot/stage is a prompt
    repair; a dependent stage (motion after a keyframe repair) re-verifies the parent's exact prompt version."""
    from creative.prompt_engine.session import HapeBlocked, parent_version, prepare
    parent_v, target = None, None
    if rejected_anchor is not None:
        from core.schemas import RepairTarget
        from creative.prompt_engine.repair import component_for_check

        defects = [c.check_id for c in rejected_anchor.report.blocking
                   if c.state == 'FAIL' and component_for_check(c, 'keyframe')]
        if defects and rejected_anchor.asset.prompt_provenance:
            try:
                return await prepare(hape, plan=plan, shot=shot, stage='keyframe', route=route,
                    anchor_sha256=None, gateway=gateway, deadline=deadline, workdir=workdir,
                    parent_version=parent_version(rejected_anchor.asset, workdir=workdir),
                    repair_target=RepairTarget(shot_ids=[shot.shot_id], stage='keyframe', defect_ids=defects),
                    evidence=rejected_anchor.report)
            except HapeBlocked:
                # An unpatchable opening may be resampled from the same canonical, still-verified version.
                pass
    full_cut = bool(feedback and any(t.full_cut for t in feedback.repair_targets))
    if prior is not None and not full_cut:
        parent_v = parent_version(prior, workdir=workdir)
        own = [t for t in feedback.repair_targets if shot.shot_id in t.shot_ids and t.stage == stage]
        if own:
            target = group_targets(own, shot.shot_id)                       # narrow, never broaden
    return await prepare(hape, plan=plan, shot=shot, stage=stage, route=route,
        anchor_sha256=source.sha256 if source else None, gateway=gateway, deadline=deadline, workdir=workdir,
        parent_version=parent_v, repair_target=target, evidence=evidence, delivery_cue=delivery_cue,
        alternative=alternative)


async def _hape_bind(prepared, *, asset, prior, root, deadline):
    """Bind prompt version, compiled request, generated bytes and evaluation; keep the parent stage when the
    regenerated child is not a measured non-regression (the rejected attempt is retained on disk)."""
    from core.lineage import canonical_hash
    from creative.prompt_engine.repair import select_stage
    from creative.prompt_engine.session import HapeBlocked
    report = EvaluationReport.model_validate(thaw(asset.evaluation))
    provenance = {**prepared.provenance(), 'media_sha256': asset.sha256, 'asset_id': asset.asset_id,
                  'report_id': report.report_id, 'report_sha256': canonical_hash(report),
                  'evaluator_version': report.evaluator_version}
    if prepared.mode == 'patched' and prior is not None:
        selection = select_stage(EvaluationReport.model_validate(thaw(prior.evaluation)), report,
            parent_sha256=prior.sha256, child_sha256=asset.sha256, targeted=tuple(prepared.patch.defect_ids))
        provenance['selection'] = {'keep': selection.keep, 'reason': selection.reason,
            'regressions': list(selection.regressions), 'improved': list(selection.improved),
            'parent_asset_id': prior.asset_id, 'parent_media_sha256': prior.sha256}
        if selection.keep == 'parent':
            await offload(write_json, deadline=deadline, operation='creative.hape.rejection',
                destination=root / ('hape-rejected-' + asset.asset_id + '.json'),
                value={'child': asset.model_dump(mode='json'), 'provenance': provenance})
            raise HapeBlocked(f'{asset.shot_id}:{asset.stage} child prompt rejected, parent kept: {selection.reason}')
    return asset.model_copy(update={'prompt_provenance': provenance})


def permits_asset_repair(plan, shot):
    """BUG-02: bounded asset recovery is part of producing a generated shot, not an optional planner fallback.
    Only an explicit planner prohibition (`permitted_fallback: fail`) withholds it."""
    specs = [spec for spec in (getattr(plan,'creative_planning',None) or {}).get('selected_concept',{}).get('shots',[])
             if spec.get('shot_id')==shot.shot_id]
    return not any(spec.get('permitted_fallback')=='fail' for spec in specs)


# BUG-02/03: generations an admitted repair-eligible asset stage may use after its first sample was rejected:
# one prompt patch (HAPE) and one fresh sample of the unchanged validated request, or - when no patch is
# admissible (locked or already-stated component) - the fresh sample alone. creative.route_selection quotes
# exactly this many extra generations and evaluations; nothing beyond it is ever submitted.
ASSET_RECOVERY_GENERATIONS = 2
ANCHOR_REFRESH_GENERATIONS = 1


@dataclass
class ShotRecoveryState:
    """One scoped escalation after the local two-step recovery ladder."""
    rejected_anchor: AssetRejected | None = None
    alternative: object | None = None
    transition_sha: str | None = None

    def refresh(self, rejection, active_anchor, *, authorized):
        if (not authorized or self.transition_sha is not None or active_anchor is None
                or rejection.asset.stage != 'keyframe'
                or rejection.asset.asset_id != active_anchor.asset_id
                or rejection.asset.sha256 != active_anchor.sha256
                or recovery_class(rejection) != 'content'
                or not any(c.state == 'FAIL' for c in rejection.report.blocking)):
            return False
        self.rejected_anchor = rejection
        self.transition_sha = rejection.asset.sha256
        return True

    def restage(self, alternative, rejection, *, authorized):
        from .shot_direction import staging_defects

        if (not authorized or alternative is None or self.transition_sha is not None
                or recovery_class(rejection) != 'content'
                or not staging_defects(rejection).intersection(alternative.applicable_defects)):
            return False
        if rejection.asset.stage == 'keyframe' and not alternative.refresh_anchor:
            return False
        self.alternative = alternative
        self.transition_sha = rejection.asset.sha256
        return True


def shot_recovery_scopes(plan, generated, *, scope=None):
    repairable = {s.shot_id for s in generated if permits_asset_repair(plan, s)}
    refreshable = {s.shot_id for s in generated if s.modality == 'generated_video'
                   and s.shot_id in repairable and (scope is None or 'keyframe' in scope[s.shot_id])}
    return repairable, refreshable


def recovery_class(rejection) -> str:
    """'content' when the rejected bytes themselves were measured as defective or undecidable (a different
    sample can change the outcome); 'terminal' when evidence could not be acquired at all (missing mandatory
    evidence, analyzer unavailable or failed, no time): regenerating would spend money without a verdict."""
    if rejection.missing:
        return 'terminal'
    for c in rejection.report.blocking:
        if c.state == 'FAIL':
            continue
        if c.state == 'NOT_VERIFIED' and c.method:
            continue                     # an analyzer measured this content and could not decide
        return 'terminal'
    return 'content'


async def _generate_checked(*, hape, prepared, workdir, repair_eligible, cache_key=None, reuse=None,
                            cached_rejection=None, **args):
    """Keep rejected evidence and recover a rejected asset within the admitted bound (BUG-02/03).

    1. A confirmed defect the prompt can address gets one bound, same-stage HAPE repair. The repaired child is
       cached under its own identity (repaired prompt version, linked to the parent key), never the parent's.
    2. When no patch is admissible (e.g. a locked camera component), the patch is refused, or the patched child
       is rejected too, one fresh sample of the unchanged validated request is generated under a distinct,
       journaled request identity (`resample_of` the first rejected bytes). Protected intent (camera, subject,
       references, copy, duration, accepted keyframe) is unchanged by construction.
    3. Evidence that could not be acquired at all is terminal: no generation is spent on it.
    Every rejected asset and every decision is written next to the production cache.
    A cached asset that the current evaluation rejects (`cached_rejection`) enters the same ladder as a freshly
    generated one (B1): its rejection is the first step and no initial generation is spent."""
    from core.schemas import RepairTarget
    from creative.prompt_engine.repair import component_for_check
    from creative.prompt_engine.session import HapeBlocked, prepare
    shot, stage, deadline = args['shot'], args['stage'], args['deadline']

    async def preserve(rejection):
        asset, report = rejection.asset, rejection.report
        await offload(write_json, deadline=deadline, operation='creative.rejected_asset',
            destination=args['root']/f'rejected-{asset.asset_id}.json',
            value={'asset':asset.model_dump(mode='json'),'evaluation':report.model_dump(mode='json'),
                   'missing_mandatory_checks':list(rejection.missing)})

    async def set_state(used, state, reason):
        if used is None or hape is None:
            return
        from creative.prompt_engine import history
        from creative.prompt_engine.session import HISTORY_DIR
        await offload(history.set_version_state, deadline=deadline, operation='creative.hape.version_state',
            content_hash=used.version.content_hash(), state=state, workdir=Path(workdir).resolve()/HISTORY_DIR,
            reason=reason)

    async def reject_version(used, rejection):
        # BUG-23: only a version whose generated asset was rejected becomes REJECTED in the HAPE history
        if rejection.asset.stage == stage and any(c.state == 'FAIL' for c in rejection.report.blocking):
            await set_state(used, 'rejected', 'asset rejected: '+str(rejection)[:200])

    steps = []
    async def receipt(outcome):
        await offload(write_json, deadline=deadline, operation='creative.asset_recovery.receipt',
            destination=args['root']/f'asset-recovery-{shot.shot_id}-{stage}.json',
            value={'shot_id': shot.shot_id, 'stage': stage, 'parent_cache_key': cache_key,
                   'max_recovery_generations': ASSET_RECOVERY_GENERATIONS, 'steps': steps, 'outcome': outcome})

    if cached_rejection is not None:
        first = cached_rejection
        await preserve(first)
        await reject_version(prepared, first)
    else:
        try:
            return await _generate(**args), prepared, None
        except AssetRejected as rejected:
            await preserve(rejected)
            await reject_version(prepared, rejected)
            first = rejected
    if first.asset.stage != stage:
        steps.append({'step': 'dependency_invalid', 'stage': first.asset.stage,
                      'sha256': first.asset.sha256, 'blocking': [c.check_id for c in first.report.blocking]})
        await receipt('upstream_dependency_blocked')
        raise first
    if not repair_eligible or recovery_class(first) != 'content':
        raise first
    steps.append({'step': 'initial', 'asset_id': first.asset.asset_id, 'sha256': first.asset.sha256,
                  'cached': cached_rejection is not None,
                  'blocking': [[c.check_id, c.state] for c in first.report.blocking]})
    parent_asset = first.asset.model_copy(update={'evaluation': first.report.model_dump(mode='json')})
    blockers = first.report.blocking
    failed_events = {c.check_id for c in blockers if c.state=='FAIL' and c.check_id.startswith('event:')}
    defects = [c for c in blockers if not (
        c.check_id == f'temporal:order@{shot.shot_id}' and c.state=='NOT_VERIFIED'
        and set(c.observed.get('failed_events') or ()) == failed_events and failed_events)]
    used, last = 0, first
    patch_targets = [c.check_id for c in defects if c.state == 'FAIL'
                     and component_for_check(c, stage) is not None]
    patchable = prepared is not None and prepared.mode != 'patched' and patch_targets
    repair = None
    if patchable:
        target = RepairTarget(shot_ids=[shot.shot_id], stage=stage, defect_ids=patch_targets)
        source = args['source']
        try:
            repair = await prepare(hape, plan=args['plan'], shot=shot, stage=stage, route=args['route'],
                anchor_sha256=source.sha256 if source else None, gateway=args['gateway'], deadline=deadline,
                workdir=workdir, parent_version=prepared.version, repair_target=target, evidence=first.report)
        except HapeBlocked as blocked:
            steps.append({'step': 'prompt_patch', 'outcome': 'not_admissible', 'reason': str(blocked)[:300]})
    else:
        steps.append({'step': 'prompt_patch', 'outcome': 'not_applicable',
                      'reason': 'no confirmed defect a prompt component can address' if prepared is not None
                                else 'no prompt version to patch'})
    if repair is not None:
        child_key = repaired_cache_key(cache_key, repair)
        try:
            asset = await reuse(child_key) if reuse is not None and child_key is not None else None
            if asset is None:
                used += 1
                asset = await _generate(**{**args,'prompt':repair.compiled.prompt_text,'compiled':repair.compiled})
            if child_key is not None:
                asset = asset.model_copy(update={'cache_key': child_key})
            steps.append({'step': 'prompt_patch', 'outcome': 'accepted', 'sha256': asset.sha256})
            await receipt('recovered')
            return asset, repair, parent_asset
        except AssetRejected as child_rejection:
            await preserve(child_rejection)
            await reject_version(repair, child_rejection)
            steps.append({'step': 'prompt_patch', 'outcome': 'rejected', 'sha256': child_rejection.asset.sha256,
                          'blocking': [[c.check_id, c.state] for c in child_rejection.report.blocking]})
            last = child_rejection
            if child_rejection.asset.stage != stage or recovery_class(child_rejection) != 'content':
                await receipt('terminal')
                raise
    if used >= ASSET_RECOVERY_GENERATIONS:
        await receipt('exhausted')
        raise last
    # Fresh sample: the exact validated request (route, prompt version, references, accepted keyframe), a new
    # journaled request identity. Never a replay of the rejected response, never a changed requirement.
    resample_key = fingerprint({'resample_of': cache_key, 'rejected_sha256': first.asset.sha256}) \
        if cache_key is not None else None
    try:
        asset = await reuse(resample_key) if reuse is not None and resample_key is not None else None
        if asset is None:
            asset = await _generate(**{**args, 'resample_of': first.asset.sha256})
    except AssetRejected as alternative:
        await preserve(alternative)
        steps.append({'step': 'fresh_sample', 'outcome': 'rejected', 'sha256': alternative.asset.sha256,
                      'blocking': [[c.check_id, c.state] for c in alternative.report.blocking]})
        await receipt('exhausted')
        raise
    if resample_key is not None:
        asset = asset.model_copy(update={'cache_key': resample_key})
    steps.append({'step': 'fresh_sample', 'outcome': 'accepted', 'sha256': asset.sha256,
                  'resample_of': first.asset.sha256})
    # the unchanged version produced an accepted asset: record it (append-only transition, BUG-23 lifecycle)
    await set_state(prepared, 'prepared', 'fresh sample of the unchanged version accepted: ' + asset.sha256[:16])
    await receipt('recovered')
    return asset, prepared, parent_asset


def repaired_cache_key(parent_key, repair):
    """Cache identity of a locally repaired child: the parent identity plus the repaired prompt version."""
    if parent_key is None:
        return None
    # Bind the request content that determines the bytes (route, anchor and references are in parent_key).
    # Version, verification and compiled fingerprints are left out on purpose: they hash evidence-instance IDs
    # and timestamps (lineage, kept in prompt_provenance), so a restart could never match them.
    compiled, identity = repair.compiled, repair.cache_identity()
    return fingerprint({'repair_of': parent_key, 'endpoint': compiled.endpoint, 'parameters': compiled.parameters,
                        'prompt': compiled.prompt_text,
                        **{k: identity[k] for k in ('profile', 'schema', 'template', 'compiler')}})


def _hape_summary(hape, assets, workdir):
    from creative.prompt_engine.compiler import COMPILER_VERSION
    from creative.prompt_engine.session import HISTORY_DIR
    from creative.prompt_engine.templates import TEMPLATE_VERSION
    return {'enabled': True, 'intent_sha256': hape.intent.content_hash(), 'run_scope': hape.run_scope,
            'history_dir': str(Path(workdir).resolve() / HISTORY_DIR), 'template_version': TEMPLATE_VERSION,
            'compiler_version': COMPILER_VERSION,
            'stages': [{'asset_id': a.asset_id, 'shot_id': a.shot_id, 'stage': a.stage, 'media_sha256': a.sha256,
                        **thaw(a.prompt_provenance)} for a in assets if getattr(a, 'prompt_provenance', None)],
            'note': 'prompt provenance and fixture evidence only; no quality claim'}

def _prepare_root(*, workdir, name):
    root = Path(workdir).resolve() / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def _cached_stages(*, cache_path, generated, refs_by_shot):
    """Quote reuse only from the exact production namespace the executor actually opens."""
    found = set()
    wanted = {(s.shot_id, st): [r.sha256 for r in refs_by_shot[s.shot_id]] for s in generated
              for st in (['keyframe', 'motion'] if s.modality == 'generated_video' else ['keyframe'])}
    try:
        assets = _read_cache(path=cache_path).get('assets', [])
    except (OSError, ValueError):
        return []
    for a in assets:
        key = (a.get('shot_id'), a.get('stage'))
        if key not in wanted or key in found or a.get('validation') != 'PASS' or not a.get('cache_key'):
            continue
        if a.get('reference_hashes') != wanted[key]:
            continue
        uri = Path(a.get('uri') or '')
        if uri.is_file() and a.get('sha256') and digest(uri) == a['sha256']:
            found.add(key)
    return sorted(found)


def _read_cache(*, path):
    return read_json(path) if path.is_file() else {'assets': []}


def _visual_spec(shot, design):
    spec = {'shot_id':shot.shot_id,'duration_s':shot.duration_s,'fit':design.get('fit','contain'),
        'strict_source_duration':True,'narrative_purpose':shot.purpose,'audio_intent':shot.audio}
    spec.update(thaw(getattr(shot,'rendering',{})))
    # Preserve exact deterministic layers and their intended timing/hierarchy.
    if shot.overlays:
        spec['text_layers'] = [{'text': o.text, 'start_s': o.start_s or 0,
            'end_s': o.end_s if o.end_s is not None else shot.duration_s,
            'size_scale': getattr(o, 'size_scale', 1),
            **({'animation':thaw(o.animation)} if getattr(o,'animation',None) is not None else {}),
            'y_fraction': getattr(o, 'y_fraction', {'top': .18, 'center': .5, 'bottom': .84}.get(o.position or 'center'))}
            for o in shot.overlays]
        spec['on_screen_text'] = '\n'.join(o.text for o in shot.overlays)  # exact-copy manifest, not drawn twice
    elif shot.on_screen_text:
        spec.update(on_screen_text=shot.on_screen_text, text_position='bottom')
    return spec


def _preflight_storyboard(plan, output, design, font, root):
    from rendering.assets import validate_assets
    from rendering.timeline import compile_timeline
    # Geometry/timing-only skeleton. No resource or source evidence is certified here.
    shots = []
    for shot in plan.shots:
        spec = _visual_spec(shot, design)
        shots.append({key:value for key,value in spec.items() if key in
            {'shot_id','duration_s','on_screen_text','text_layers','text_position','transition_in','graphics'}})
        shots[-1]['graphic_card'] = True
        if shot.modality == 'title_card' and not spec.get('on_screen_text'):
            raise ValueError('Title card needs exact text')
        if shot.modality == 'motion_graphic' and (shot.action != 'fade_in' or not spec.get('graphics')):
            raise ValueError('Deterministic motion requires explicit bounded fade_in graphics')
    board = dict(output=output, shots=shots, audio={'on_missing':'none'})
    return compile_timeline(board, validate_assets({'schema':'0.1','assets':[]}, root),
                            typography={'font_file':font} if font else None)


async def _render_with_recovery(renderer, root, deadline, **inputs):
    """One local sharing/availability retry under the original render deadline."""
    import errno
    from core.providers import redact

    limit = deadline.child(deadline.admit('creative.edit', min_s=1, cap_s=180), name='creative.edit')
    attempts = []
    for index, folder in enumerate(('render', 'render-retry')):
        try:
            allowance = limit.admit('creative.edit', min_s=1)
            artifact = await offload(renderer, deadline=limit, operation='creative.edit',
                max_s=allowance, out_dir=root/folder, timeout_s=allowance, **inputs)
        except (OSError, TimeoutError) as error:
            transient = (getattr(error, 'winerror', None) in {32, 33}
                         or getattr(error, 'errno', None) in {errno.EAGAIN, errno.EBUSY})
            attempts.append({'output':folder, 'state':'FAILED', 'reason':redact(str(error),limit=320)})
            await offload(write_json, deadline=deadline, operation='creative.edit.receipt',
                          destination=root/'render-recovery.json', value={'attempts':attempts})
            if index or not transient or limit.remaining() < 1:
                raise
        else:
            if attempts:
                attempts.append({'output':folder, 'state':'RENDERED'})
                await offload(write_json, deadline=deadline, operation='creative.edit.receipt',
                    destination=root/'render-recovery.json', value={'attempts':attempts,
                        'source_hashes':{a['asset_id']:a['sha256'] for a in inputs['assets']['assets']}})
            return artifact


async def render(*, plan, brief, workdir, feedback=None, parent=None, deadline=None, gateway=None,
                 routes=None, provider_authorized=None, allow_reference_upload=None,
                 evaluate_asset=None, analyzers=None, download_hosts=None, render_fn=None,
                 local_result_roots=(), approved_audio_sources=None, max_parallel_shots=None, hape=None,
                 evidence=None, replicate_id=None, **kw):
    from rendering import render_storyboard
    from . import _font, _shot_prompt, _motion_prompt
    deadline = deadline or current_deadline()
    gateway = gateway or current_gateway()
    if download_hosts is None:
        from core.fetch import DEFAULT_ALLOWED_HOSTS
        download_hosts=DEFAULT_ALLOWED_HOSTS
    if gateway is not None and gateway.paid and (plan.creative_planning or {}).get('planner_mode')=='grounded_fallback':
        raise ValueError('Production needs a validated creative concept; factual fallback is diagnostic only')
    if replicate_id is not None and (not isinstance(replicate_id,str) or
            not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',replicate_id) or parent is not None or feedback is not None):
        raise ValueError('A deliberate replicate needs a stable explicit ID and a fresh cut, without repair feedback')
    if provider_authorized is None:
        provider_authorized = bool(gateway and gateway.spending.paid_authorized)
    if allow_reference_upload is None:
        allow_reference_upload = bool(gateway and gateway.spending.uploads_authorized)
    if gateway is not None:
        # Inline data URIs also transfer reference bytes. They cannot bypass A's upload policy.
        allow_reference_upload = allow_reference_upload and gateway.spending.uploads_authorized
    if deadline is None:
        raise ValueError('Production requires the authoritative run deadline')
    await offload(ensure_generation_ready, deadline=deadline, operation='creative.preflight',
        plan=plan, executor='modality-aware-v2')
    if render_fn is None or render_fn is render_storyboard:
        from rendering.tools import preflight_renderer
        await offload(preflight_renderer, deadline=deadline, operation='creative.renderer.preflight', max_s=20)
    if brief.brief_id != plan.brief_id:
        raise ValueError('Plan/brief mismatch')
    if any(not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', s.shot_id) for s in plan.shots):
        raise ValueError('Unsafe shot ID')
    if any(not s.intent_declared for s in plan.shots):
        raise ValueError('Legacy intent is unknown; explicitly plan modalities before production')
    if any(getattr(s,'depends_on',None) for s in plan.shots):
        raise ValueError('Cross-shot generated-input dependencies lack a supported binding')
    from .config import read_configuration
    configuration,config_root=await offload(read_configuration,deadline=deadline,operation='creative.config')
    if max_parallel_shots is None:
        max_parallel_shots=configuration.get('max_parallel_shots',2)
    if type(max_parallel_shots) is not int or not 1<=max_parallel_shots<=4:
        raise ValueError('max_parallel_shots must be an integer in [1, 4]')
    scope = revision_scope(plan, feedback, parent)
    if hape is not None:
        # HAPE is explicit and opt-in (ExecutionConfig.hape_enabled checked by HapeSession.open). It runs only
        # after the existing plan/route/reference preflight, inside generation stages; None = unchanged path.
        hape.admit(plan)
        from creative.prompt_engine.session import HapeBlocked
        if feedback is not None and not feedback.repair_targets:
            raise HapeBlocked('HAPE repairs need exact Core RepairTargets; legacy text targets are not prompt evidence')
        if evidence is not None:
            from core.evaluation import plan_hash
            if parent is None or evidence.subject_sha256 != parent.sha256 or evidence.plan_hash not in {
                    plan_hash(plan), plan_hash(_with_parent_edit(plan, parent))}:   # measured on the rendered edit
                raise HapeBlocked('stale or substituted evidence: the report is not bound to the parent candidate '
                                  'bytes and the current plan; remeasure before repairing')
    visual_rhythm=thaw(getattr(plan,'production_visual_rhythm',None))
    if visual_rhythm is None:
        visual_rhythm=configuration.get('visual_rhythm')
    # Visual reports bind to the admitted plan, before runtime soundtrack selection.
    evaluation_plan = plan
    plan=await _resolve_audio_plan(plan,parent,scope,deadline,approved_audio_sources)
    await offload(verify_preservation, deadline=deadline, operation='creative.preservation',
        plan=plan,parent=parent,scope=scope,allow_full_cut=bool(feedback and any(
        t.stage=='full_cut' and t.full_cut for t in feedback.repair_targets)))
    if parent is not None and scope and all(stages=={'audio'} for stages in scope.values()):
        if set(scope)!={s.shot_id for s in plan.shots}:
            raise ValueError('Global soundtrack repair requires all-shot audio scope; local SFX repair is unavailable')
        root=await offload(_prepare_root, deadline=deadline, operation='creative.workspace',
            workdir=workdir,name='creative-audio-'+fingerprint([parent.candidate_id,plan.model_dump(mode='json'),
            feedback.model_dump(mode='json')])[:20])
        return await _audio_only(plan,brief,parent,scope,root,deadline,render_fn)
    refs_by_shot = {s.shot_id: await offload(locked_references, deadline=deadline,
        operation='creative.references', plan=plan, shot=s) for s in plan.shots}
    if routes is None:
        if gateway is not None and gateway.paid:
            from .route_selection import select
            routes=await offload(select,deadline=deadline,operation='creative.route_selection',plan=plan,pass_deadline=True)
        else:
            from .routes import configured_routes
            routes = configured_routes(plan)
    paid=bool(gateway and gateway.paid)
    if evaluate_asset is None and analyzers is None and not paid:
        from core.analyzers import default
        analyzers = await offload(default, deadline=deadline, operation='creative.analyzers')
    required_continuity=any((s.get('continuity_from_previous') or {}).get('mode') in {'same_identity','continuous_action'}
        for s in plan.creative_planning.get('selected_concept',{}).get('shots',[]))
    if required_continuity and not paid and not getattr(analyzers,'inspect_image',None):
        raise ValueError('NOT_VERIFIED: required continuity comparison lacks an admitted evaluator; no generation submitted')
    from .art_direction import resolve_font
    selected_font=await offload(lambda: resolve_font(design=getattr(plan,'production_design',{}),fallback=_font()),
        deadline=deadline,operation='creative.typography.prerequisite')
    from .surface_direction import validate_intents
    surface_intents = {s.shot_id: validate_intents(getattr(s, 'surface_text', []), s.duration_s)
                       for s in plan.shots if getattr(s, 'surface_text', None)}
    mask_manifests = configuration.get('surface_mask_manifests', {})
    if surface_intents and not isinstance(mask_manifests, dict):
        raise ValueError('NOT_VERIFIED: invalid approved surface mask registry')
    if surface_intents and set(surface_intents) & set(getattr(plan, 'production_environmental_text', {}) or {}):
        raise ValueError('Cannot combine authored and automatically localized surfaces on one shot')
    if any(s.overlays or s.on_screen_text for s in plan.shots) or surface_intents or getattr(plan, 'production_environmental_text', None):
        if not selected_font:
            raise ValueError('Required deterministic typography font unavailable before generation')
    for shot in plan.shots:
        if not paid and shot.shot_id in surface_intents and shot.modality == 'source_video':
            if not any(ref.sha256 in mask_manifests for ref in refs_by_shot[shot.shot_id]):
                raise ValueError('NOT_VERIFIED: approved footage has no source-bound semantic surface manifest')
    if evaluate_asset is None and analyzers is not None and analyzers.inspect_image is not None:
        from .evaluation_adapter import asset_evaluator
        evaluate_asset = asset_evaluator(analyzers)
    generated = [s for s in plan.shots if s.modality in {'generated_still', 'generated_video'} and
                 ({'keyframe','motion'} & scope.get(s.shot_id,set()))]
    if generated and (not provider_authorized or gateway is None):
        raise ValueError('Provider work not authorized or shared Gateway unavailable')
    if generated and evaluate_asset is None and not paid:
        raise ValueError('NOT_VERIFIED: A2 asset evaluation adapter required before spending')
    if any(s.modality == 'generated_video' or s.reference_ids for s in generated) and not allow_reference_upload:
        raise ValueError('External reference transfer not authorized')
    for shot in generated:
        for stage in (['keyframe','motion'] if shot.modality == 'generated_video' else ['keyframe']):
            route = routes.get(shot.shot_id + ':' + stage, routes.get(stage))
            if route is None:
                raise ValueError('Missing explicit model route: ' + stage)
            route.validate(stage, refs_by_shot[shot.shot_id] if stage == 'keyframe' else [True])
            if stage == 'motion':
                try:
                    from .routes import route_duration_s
                    requested_duration = route_duration_s(route.arguments)
                except (KeyError,TypeError,ValueError):
                    raise ValueError('Motion route requires an explicit supported duration') from None
                if not math.isfinite(requested_duration) or requested_duration < shot.duration_s:
                    raise ValueError('Motion route duration is insufficient; freezing is prohibited')
        for ref in refs_by_shot[shot.shot_id]:
            await inspect_media(ref.uri, 'image', deadline=deadline)
    admission = None
    # BUG-02: every generated shot of an initial production may recover a rejected asset within the quoted bound
    # (HAPE prompt patch when available, otherwise a fresh sample); repairs of a parent are scoped by Core.
    repair_shots, refresh_shots = shot_recovery_scopes(plan, generated, scope=scope if parent is not None else None)
    from core.execution import current as run_context
    run = run_context()
    retained = run.retained_resume_assets if parent is None and replicate_id is None and run else {}
    refresh_shots -= {sid for sid, stage in retained if stage == 'keyframe'}
    namespace=[plan.plan_id, parent.candidate_id if parent else None,
               feedback.model_dump(mode='json') if feedback else None]
    if replicate_id is not None:namespace.extend(['replicate',replicate_id])
    root = await offload(_prepare_root,deadline=deadline,operation='creative.workspace',workdir=workdir,
        name='creative-' + fingerprint(namespace)[:20])
    cache_path = root / 'production.json'
    if paid and (generated or required_continuity or any(s.modality in {'source_video','generated_video'} for s in plan.shots)):
        from .route_selection import validate_paid_routes
        # BUG-12: settle what the journal can settle before admission judges unresolved requests.
        await gateway.reconcile_unresolved(deadline)
        # BUG-10: quote the remaining generation only; stages with verified cached bytes are not re-generated
        # (they are re-evaluated, so their evaluation stays quoted). A cache miss on an unquoted stage stops.
        cached_stages = await offload(_cached_stages, deadline=deadline, operation='creative.cache.read',
            cache_path=cache_path, generated=generated, refs_by_shot=refs_by_shot)
        # A generation whose paid response is persisted replays at $0: unquoted, and served replay-only so a
        # request that no longer matches it is refused instead of spending outside the quote.
        persisted = ({op for op in gateway.persisted_operations()
                      if op.startswith(('creative.keyframe:','creative.motion:'))}
                     if parent is None and replicate_id is None else set())
        replayed = sorted({(op.split(':',1)[1], op.split(':',1)[0].split('.',1)[1]) for op in persisted}
                          - set(cached_stages))
        replayed = [k for k in replayed if any(s.shot_id == k[0] for s in generated)]
        preserved = {(shot.shot_id, 'keyframe') for shot in generated
                     if parent is not None and 'keyframe' not in scope.get(shot.shot_id, set())}
        # A stage label cannot pay for a request using a replacement anchor. Re-admit this
        # authorized bounded pair conservatively and let the Gateway replay exact logical IDs.
        cached_stages = [key for key in cached_stages if key[0] not in refresh_shots]
        replayed = [key for key in replayed if key[0] not in refresh_shots]
        cached_stages = sorted(set(cached_stages) | set(replayed) | preserved | set(retained))
        admission = await offload(validate_paid_routes,deadline=deadline,operation='creative.production_admission',
            plan=plan,routes=routes,generated=generated,repair_shots=repair_shots,refresh_shots=refresh_shots,
            ending_edit_shots={sid for sid,stages in scope.items() if 'edit' in stages},
            cached_stages=cached_stages,
            pass_deadline=True)
        admit_paid_execution(gateway,admission,provider_authorized=provider_authorized,
                             allow_reference_upload=allow_reference_upload)
        # Parent responses with the same stage label do not authorize replay or waive a child request.
        replay_only = set(gateway.replay_only)
        if parent is not None or replicate_id is not None:
            replay_only.difference_update(f'creative.{st}:{shot.shot_id}' for shot in generated
                                          for st in ('keyframe', 'motion'))
        gateway.replay_only = tuple(sorted(replay_only | {f'creative.{st}:{sid}' for sid, st in replayed}))
        if analyzers is not None or evaluate_asset is not None:
            raise ValueError('A custom paid evaluator has no admitted request topology')
        from .evaluation_adapter import admitted_analyzers,asset_evaluator
        analyzers=admitted_analyzers(gateway,admission)
        evaluate_asset=asset_evaluator(analyzers)
    from .audio import foreground_cue
    from .foreground_audio import allowance as foreground_allowance, verify as verify_foreground
    foreground = (admission or {}).get('foreground_audio')
    if not paid and any(foreground_cue(shot) for shot in plan.shots):
        from .route_selection import catalog
        settings, qualifications = await offload(catalog, deadline=deadline, operation='creative.audio.config')
        foreground = await offload(foreground_allowance, deadline=deadline, operation='creative.audio.admission',
            config=settings, records=qualifications, plan=plan, pass_deadline=True)
    if foreground and (gateway is None or not provider_authorized or not allow_reference_upload):
        raise ValueError('NOT_VERIFIED: foreground listening requires the admitted Gateway and audio transfer')
    if hape is not None and generated:
        _hape_admit(hape, generated, scope, gateway, admission, repair_shots=repair_shots,
                    refresh_shots=refresh_shots, plan=plan)
        _hape_preflight(hape, plan, generated, scope, routes)
    if parent and any('audio' in stages for stages in scope.values()):
        raise ValueError('Mixed audio/visual repair must use separate scoped child operations')
    old_attempts = {a.attempt_id for a in gateway.attempts} if gateway else set()
    initial_spend = gateway.spent_usd() if gateway else 0.0
    previous = {(a.shot_id, a.stage): a for a in parent.assets} if parent else {}
    parent_board=parent.params.get('storyboard_snapshot',{}) if parent else {}
    parent_shots={s['shot_id']:s for s in parent_board.get('shots',[])}
    assets, board_shots, shot_reports = [], [], []
    cache = await offload(_read_cache,deadline=deadline,operation='creative.cache.read',path=cache_path)
    cached = {a['cache_key']: MediaAsset.model_validate(a) for a in cache['assets'] if a.get('cache_key')}
    design = getattr(plan, 'production_design', {})
    from .routes import delivery_output
    output = getattr(plan, 'production_output', None) or delivery_output(configuration, plan.aspect_ratio)
    output=dict(output)
    if design.get('background'):output.setdefault('background',design['background'])
    from rendering.rational import parse_fps, seconds_to_ticks
    from .shot_direction import delivery_windows, execution_alternative, motion_delivery_cue
    delivery_fps=parse_fps(output['fps'])
    windows = delivery_windows(plan, delivery_fps)
    delivery_ticks = {sid:ticks for sid,(ticks,_,_) in windows.items()}
    clear_starts = {sid:clear for sid,(_,clear,_) in windows.items()}
    outgoing = {sid:handle for sid,(_,_,handle) in windows.items()}
    motion_cues = {}
    alternatives = {}
    planning = getattr(plan, 'creative_planning', None) or {}
    canon = planning.get('selected_concept') or {}
    specs = {s['shot_id']:s for s in canon.get('shots', ())}
    direct = {a['shot_id']:a for a in planning.get('shot_amendments',())
              if a.get('kind') == 'direct_staging'} if parent is None else {}
    for shot in generated:
        if shot.modality == 'generated_video':
            ticks, clear, handle = windows[shot.shot_id]
            motion_cues[shot.shot_id] = motion_delivery_cue(shot, windows[shot.shot_id], delivery_fps)
            if shot.shot_id in specs:
                alternatives[shot.shot_id] = execution_alternative(specs[shot.shot_id],
                    start_s=float(clear/delivery_fps), finish_by_s=float((ticks-1)/delivery_fps))
            if shot.shot_id in direct:
                variant = alternatives.get(shot.shot_id)
                record = direct[shot.shot_id]
                if (shot.shot_id not in refresh_shots or hape is None or hape.staging_judge is None
                        or variant is None or not variant.refresh_anchor
                        or [variant.model_dump(mode='json')] != thaw(record.get('after',{}).get('execution_alternatives'))
                        or not re.fullmatch('[0-9a-f]{64}', record.get('rejected_sha256',''))):
                    raise ValueError(f'{shot.shot_id}: direct staging requires the recorded variant and admitted HAPE judge')
            from .routes import route_duration_s
            route = routes.get(shot.shot_id + ':motion', routes.get('motion'))
            if route_duration_s(route.arguments) + 1e-8 < float((ticks+handle)/delivery_fps):
                raise ValueError(f'{shot.shot_id}: motion route cannot cover the delivery frames and outgoing handle')
    await offload(_preflight_storyboard, deadline=deadline, operation='creative.render.preflight',
                  plan=plan, output=output, design=design, font=selected_font, root=root)
    cache_lock=asyncio.Lock()
    edit_evidence={}   # per-shot source evidence the rhythm editor may retime against (never re-evaluated here)
    async def produce_shot(shot, audio_retry=None):
        # audio_retry: SHA-256 of a motion clip whose generated foreground audio FAILED listening. The accepted
        # keyframe is reused from the cache and only the motion clip is sampled again (one bounded retry).
        own_assets,own_reports=[],[]
        motion_repaired=False
        refs = refs_by_shot[shot.shot_id]
        spec = _visual_spec(shot, design)
        if getattr(shot,'visual_intent',None):
            spec['visual_intent']=thaw(shot.visual_intent)
        elif visual_rhythm is not None:
            phase={'hook':'hook','evidence':'build_up','transformation':'impact','payoff':'release',
                   'end_card':'cta'}.get(shot.purpose)
            if phase:
                spec['visual_intent']={'phase':phase}
        stages = scope.get(shot.shot_id, set())
        if shot.modality in {'title_card', 'motion_graphic'}:
            if shot.modality == 'motion_graphic':
                # Small explicit preset; arbitrary animation prose is never silently treated as a still.
                if shot.action != 'fade_in':
                    raise ValueError('Unsupported deterministic graphic action (supported: fade_in)')
                prior = previous.get((shot.shot_id,'motion'))
                if parent and not ({'keyframe','motion'} & stages):
                    if prior is None:
                        raise ValueError('Missing unchanged graphic asset')
                    asset = await offload(_copy_verified, deadline=deadline, operation='creative.copy',
                        asset=prior, root=root, pass_deadline=True)
                else:
                    if not spec.get('graphics'):raise ValueError('Deterministic motion requires explicit bounded graphic instructions')
                    graphic=await offload(render_storyboard,deadline=deadline,operation='creative.graphics',
                        max_s=30,storyboard={'output':output,'shots':[{'shot_id':shot.shot_id,'duration_s':shot.duration_s,
                            'graphic_card':True,'background':design.get('background','#111111'),'graphics':spec['graphics']}],
                            'audio':{'on_missing':'none'}},assets={'schema':'0.1','assets':[]},assets_base_dir=root,
                        out_dir=root/('graphic-'+shot.shot_id),timeout_s=30)
                    if not graphic.qc['technical_pass']:raise ValueError('Deterministic graphic failed renderer QC')
                    path=Path(graphic.video_path)
                    meta = await inspect_media(path, 'video', deadline=deadline)
                    asset = MediaAsset(shot_id=shot.shot_id, stage='motion', uri=str(path), sha256=meta['sha256'],
                        intended_media_type='video', actual_media_type='video', intended_modality='motion_graphic',
                        actual_model='deterministic:existing-renderer-graphics-v1', validation='PASS', metadata=meta)
                own_assets.append(asset)
                spec.pop('graphics',None)  # already baked in this exact source; do not draw it twice
                spec['asset_id'] = asset.asset_id
                return own_assets,spec,own_reports,None
            spec.update(end_card=True, background=getattr(shot,'background',None) or design.get('background','#111111'))
            if not spec.get('on_screen_text'):
                raise ValueError('Title card needs exact text')
            return own_assets,spec,own_reports,None
        stage = 'motion' if shot.modality in {'generated_video', 'source_video'} else 'keyframe'
        kind = 'video' if stage == 'motion' else 'image'
        from core.requirements import subject_ending
        inspect_ending = getattr(analyzers, 'inspect_frames', None)
        ending = (partial(verify_interval_ending, shot=shot, ticks=delivery_ticks[shot.shot_id], fps=delivery_fps,
                          analyzer=inspect_ending, root=root, deadline=deadline)
                  if shot.modality == 'generated_video' and subject_ending(shot) and inspect_ending is not None else None)
        final = None
        recovery = ShotRecoveryState()
        if shot.shot_id in direct:
            recovery.alternative = alternatives[shot.shot_id]
            recovery.transition_sha = direct[shot.shot_id]['rejected_sha256']
        transition_path = root / f'shot-recovery-{shot.shot_id}.json'
        queue = ['keyframe', 'motion'] if shot.modality == 'generated_video' else [stage]
        # Stage-aware reuse: motion repair preserves anchor; overlay/edit repair preserves every media byte.
        while queue:
            wanted = queue.pop(0)
            upstream = recovery.rejected_anchor
            variant = recovery.alternative
            escalated = recovery.transition_sha is not None
            prior = previous.get((shot.shot_id, wanted))
            invalidated = wanted in stages or (wanted == 'motion' and 'keyframe' in stages)
            if parent is not None and not invalidated and prior is None:
                raise ValueError('Missing parent asset cannot broaden the requested repair stage')
            if prior and not invalidated:
                asset = await offload(_copy_verified, deadline=deadline, operation='creative.copy',
                    asset=prior, root=root, pass_deadline=True)
                if asset.reference_hashes != [r.sha256 for r in refs]:
                    raise ValueError('Unchanged asset reference lock changed')
            elif shot.modality.startswith('source_'):
                if len(refs) != 1:
                    raise ValueError('Source modality needs one explicit reference')
                path = Path(refs[0].uri)
                meta = await inspect_media(path, kind, deadline=deadline)
                asset = MediaAsset(shot_id=shot.shot_id, stage=wanted, uri=str(path), sha256=meta['sha256'],
                    intended_media_type=kind, actual_media_type=kind, intended_modality=shot.modality,
                    reference_hashes=[r.sha256 for r in refs], source_hashes=[r.sha256 for r in refs],
                    actual_model='source:approved', validation='PASS', metadata=meta)
                asset = await offload(_copy_verified, deadline=deadline, operation='creative.copy',
                    asset=asset, root=root, pass_deadline=True)
            else:
                route = routes.get(shot.shot_id + ':' + wanted, routes.get(wanted))
                if route is None:
                    raise ValueError('Missing explicit model route: ' + wanted)
                source = next((a for a in reversed(own_assets) if a.shot_id == shot.shot_id and a.stage == 'keyframe'), None)
                approved_reuse = retained.get((shot.shot_id,wanted)) if not audio_retry else None
                if approved_reuse is not None and (
                        approved_reuse.requested_model != route.endpoint
                        or approved_reuse.model_qualification_sha256 != route.qualification_sha256
                        or list(approved_reuse.reference_hashes) != [ref.sha256 for ref in refs]
                        or (wanted == 'motion' and (source is None or approved_reuse.keyframe_asset_id != source.asset_id
                            or list(approved_reuse.source_hashes) != [source.sha256]))):
                    raise ValueError(f'{shot.shot_id}:{wanted}: retained media route, references or anchor changed')
                if (wanted == 'motion' and source is not None and not escalated and not audio_retry
                        and shot.shot_id in refresh_shots and transition_path.is_file()):
                    saved = await offload(read_json, deadline=deadline, operation='creative.recovery.restore',
                                          path=transition_path)
                    if (saved.get('anchor_sha256') == source.sha256 and
                            saved.get('intent') == evaluation_intent(shot,evaluation_plan)):
                        from core.evaluation import EVALUATOR_VERSION
                        try:
                            await offload(validate_report, deadline=deadline, operation='creative.recovery.bind',
                                raw=saved['rejection'], asset=source, shot=shot, plan=evaluation_plan,
                                version=getattr(evaluate_asset,'version',EVALUATOR_VERSION))
                        except AssetRejected as recorded:
                            if recovery.refresh(recorded,source,authorized=True):
                                own_assets[:] = [a for a in own_assets if a.asset_id != source.asset_id]
                                own_reports[:] = [r for r in own_reports if r.get('subject_sha256') != source.sha256]
                                queue[:] = ['keyframe','motion']
                                continue
                prepared = None
                if approved_reuse is not None:
                    prompt = None
                elif hape is None:
                    own_feedback = stage_feedback(feedback,shot.shot_id,wanted)
                    prompt = _shot_prompt(plan, shot, own_feedback) if wanted == 'keyframe' else _motion_prompt(
                        plan, shot, own_feedback, delivery_cue=motion_cues.get(shot.shot_id, ''))
                else:
                    prepared = await _hape_prepare(hape, plan=evaluation_plan, shot=shot, stage=wanted, route=route,
                        source=source, prior=prior if invalidated and not escalated else None,
                        feedback=feedback, evidence=evidence,
                        workdir=workdir, gateway=gateway, deadline=deadline,
                        delivery_cue=motion_cues.get(shot.shot_id, '') if wanted == 'motion' else '',
                        rejected_anchor=upstream if wanted == 'keyframe' else None,
                        alternative=variant)
                    prompt = prepared.compiled.prompt_text
                identity = {'shot': shot.model_dump(mode='json'), 'stage': wanted,
                    'prompt': prompt, 'route': asdict(route), 'references': [r.sha256 for r in refs],
                    'anchor': source.sha256 if source else None, 'seed': plan.seed,
                    'repair': feedback.model_dump(mode='json') if invalidated and feedback else None}
                if prepared is not None:
                    identity['hape'] = prepared.cache_identity()   # intent/prompt/compiled/profile/schema/versions
                if replicate_id is not None:identity['replicate_id']=replicate_id
                if audio_retry and wanted == 'motion':identity['foreground_retry_of']=audio_retry
                if escalated:
                    identity['recovery_of'] = recovery.transition_sha
                    if variant is not None:
                        identity['execution_staging'] = variant.model_dump(mode='json')
                key = fingerprint(identity)
                interval_fn = (lambda sh, dur, rep: interval_check(sh, dur, rep, fps=float(delivery_fps),
                    delivery_ticks=delivery_ticks[sh.shot_id], outgoing_ticks=outgoing.get(sh.shot_id,0), clear_start_ticks=clear_starts.get(sh.shot_id,0)))
                async def reuse(cache_id, shot=shot, wanted=wanted):
                    hit = approved_reuse if cache_id == key and approved_reuse is not None else cached.get(cache_id)
                    if hit is None:
                        return None
                    hit = await offload(_copy_verified, deadline=deadline, operation='creative.copy',
                        asset=hit, root=root, pass_deadline=True)
                    meta = await inspect_media(hit.uri, 'video' if wanted == 'motion' else 'image', deadline=deadline)
                    # Cache never substitutes a stale quality decision for current evaluation.
                    try:
                        report = await evaluate(hit, shot, evaluation_plan, evaluate_asset, deadline, recovery_dir=root)
                    except AssetRejected as rejected:
                        # B1/B2: same acceptance as a fresh clip (one mandatory inventory, so the rejected cache
                        # hit and a recovered child stay comparable)
                        if wanted == 'motion' and not rejected.missing:
                            raise AssetRejected(hit, interval_fn(shot, meta.get('duration_s'), rejected.report)) from None
                        raise
                    if wanted == 'motion':                 # B2: real trim/handle check, as for a fresh clip
                        report = interval_fn(shot, meta.get('duration_s'), report)
                        if report.eligible and ending is not None:
                            report = await ending(asset=hit, report=report, start=selected_interval_start(shot, report))
                        if not report.eligible:
                            raise AssetRejected(hit, report)
                    return hit.model_copy(update={'evaluation': report.model_dump(mode='json'),
                        'evaluation_intent_hash':evaluation_intent(shot,evaluation_plan)})
                cached_rejection = None
                try:
                    asset = await reuse(key)
                except AssetRejected as rejected:       # B1: a rejected cache hit is recovered like a fresh one
                    if approved_reuse is not None:
                        raise
                    asset, cached_rejection = None, rejected
                if approved_reuse is not None and asset is None:
                    raise ValueError(f'{shot.shot_id}:{wanted}: audited media reuse could not be verified')
                if asset is None and admission is not None and (shot.shot_id, wanted) in admission.get('cached_stages', ())                         and f'creative.{wanted}:{shot.shot_id}' not in gateway.replay_only:
                    raise ValueError('Resume admission excluded cached '+shot.shot_id+':'+wanted+
                                     (' but the current evaluation rejected it' if cached_rejection is not None
                                      else ' but its cache entry no longer matches')+'; re-admit before generating')
                if asset is None:
                    try:
                        asset, prepared, rejected_asset = await _generate_checked(hape=hape, prepared=prepared, workdir=workdir,
                        cached_rejection=cached_rejection,
                        # the foreground-audio retry is itself the shot's one re-generation: it never enters the
                        # asset recovery ladder, so a cue motion executes at most 1 + ASSET_RECOVERY_GENERATIONS
                        repair_eligible=shot.shot_id in repair_shots and not audio_retry and not escalated,
                        cache_key=key, reuse=reuse,
                        shot=shot, stage=wanted, prompt=prompt, route=route, refs=refs,
                        source=source, root=root, gateway=gateway, deadline=deadline,
                        provider_authorized=provider_authorized, allow_reference_upload=allow_reference_upload,
                        download_hosts=download_hosts, evaluate_asset=evaluate_asset, plan=evaluation_plan,
                        local_result_roots=local_result_roots,
                        compiled=prepared.compiled if prepared is not None else None,replicate_id=replicate_id,
                        resample_of=recovery.transition_sha if escalated else (
                            audio_retry if wanted == 'motion' else None),
                        interval=interval_fn, measure_ending=ending)
                    except AssetRejected as rejection:
                        authorized = shot.shot_id in refresh_shots and not audio_retry
                        changed = recovery.restage(alternatives.get(shot.shot_id), rejection,
                            authorized=authorized and hape is not None and hape.staging_judge is not None)
                        if changed or (wanted == 'motion' and recovery.refresh(rejection, source, authorized=authorized)):
                            if recovery.rejected_anchor is not None:
                                await offload(write_json,deadline=deadline,operation='creative.recovery.checkpoint',
                                    destination=transition_path,value={'anchor_sha256':source.sha256,
                                        'intent':evaluation_intent(shot,evaluation_plan),
                                        'rejection':rejection.report.model_dump(mode='json')})
                            if changed and not recovery.alternative.refresh_anchor:
                                queue[:0] = ['motion']
                            else:
                                if source is not None:
                                    own_assets[:] = [a for a in own_assets if a.asset_id != source.asset_id]
                                    own_reports[:] = [r for r in own_reports if r.get('subject_sha256') != source.sha256]
                                queue[:] = ['keyframe', 'motion']
                            continue
                        raise
                    motion_repaired = motion_repaired or (wanted == 'motion' and escalated)
                    motion_repaired = motion_repaired or (wanted == 'motion' and rejected_asset is not None)
                    asset = asset.model_copy(update={'cache_key': key if rejected_asset is None else asset.cache_key,
                        **({'replicate_id':replicate_id} if replicate_id else {})})
                    if prepared is not None:
                        asset = await _hape_bind(prepared, asset=asset,
                            prior=rejected_asset or (prior if invalidated else None), root=root,deadline=deadline)
            own_assets.append(asset)
            if getattr(asset,'evaluation',None):
                own_reports.append(asset.evaluation)
            final = asset
            async with cache_lock:
                if getattr(asset,'cache_key',None):cached[asset.cache_key]=asset
                await offload(write_json, deadline=deadline, operation='creative.cache.publish',
                    destination=cache_path,value={'assets':[a.model_dump(mode='json') for _,a in sorted(cached.items())]})
        meta = await inspect_media(final.uri, kind, deadline=deadline)
        if kind == 'video':
            report = await evaluate(final, shot, evaluation_plan, evaluate_asset, deadline, recovery_dir=root)
            own_reports.append(report.model_dump(mode='json'))
            required_start=None
            if parent is not None and not {'edit','keyframe','motion'} & stages:
                old=parent_shots.get(shot.shot_id)
                if old is None or old.get('asset_id')!=final.asset_id or 'source_in_s' not in old:
                    raise ValueError('Accepted source trim is unavailable; explicit edit scope required')
                required_start=old['source_in_s']
            rhythm_phase=None
            if (visual_rhythm is not None and required_start is None
                    and not (shot.overlays or shot.on_screen_text or getattr(shot,'surface_text',None)
                             or shot.shot_id in (getattr(plan,'production_environmental_text',{}) or {})
                             or spec.get('protected_regions') or spec.get('graphics'))):
                rhythm_phase=(spec.get('visual_intent') or {}).get('phase')
            clear_start = clear_starts.get(shot.shot_id, 0)
            avoid_start=None
            if parent and feedback and any(t.stage=='edit' and shot.shot_id in t.shot_ids and
                                           'progression:physical' in t.defect_ids for t in feedback.repair_targets):
                avoid_start=parent_shots[shot.shot_id].get('source_in_s',0)
            spec['source_in_s'] = (select_interval(shot, meta['duration_s'], report,
                fps=float(delivery_fps),required_start=required_start,delivery_ticks=delivery_ticks[shot.shot_id],
                rhythm_phase=rhythm_phase, clear_start_ticks=clear_start, avoid_start=avoid_start,
                outgoing_ticks=outgoing.get(shot.shot_id,0))
                if shot.motion_requirement!='none' else (required_start or 0))
            if ending is not None and required_start is None:
                selected = await ending(asset=final, report=report, start=spec['source_in_s'])
                if not selected.eligible:
                    previous_ending = next((c for c in report.checks
                        if c.check_id == f'end_state:usable_interval@{shot.shot_id}' and c.state == 'PASS'),None)
                    if previous_ending is None or avoid_start is not None:
                        raise AssetRejected(final,selected)
                    spec['source_in_s'] = (previous_ending.observed['source_tick'] - delivery_ticks[shot.shot_id] + 1) / float(delivery_fps)
            spec['transition_handle_evidence']={'source_sha256':final.sha256,'evidence_ref':report.report_id,
                'usable_ranges_s':[[v.start_s,v.end_s] for v in report.usable_intervals
                    if v.action_state=='PASS' and v.action_evidence]}
            if spec['source_in_s'] + float(delivery_ticks[shot.shot_id]/delivery_fps) > meta['duration_s'] + 1e-6:
                raise ValueError('Source clip too short; freezing is prohibited')
            edit_evidence[shot.shot_id]={'report':report,'source_duration_s':meta['duration_s'],'uri':final.uri,
                'required_start':required_start,'kind':'video'}
        elif kind=='image':
            edit_evidence[shot.shot_id]={'kind':'image'}
        if foreground_cue(shot):
            try:
                evidence_audio, replacement = await verify_foreground(shot, final, root=root, gateway=gateway,
                    start_ticks=seconds_to_ticks(spec.get('source_in_s', 0), delivery_fps),
                    duration_ticks=delivery_ticks[shot.shot_id] + outgoing.get(shot.shot_id, 0),
                    fps=delivery_fps, approved=foreground, deadline=deadline, download_hosts=download_hosts,
                    local_result_roots=local_result_roots)
                fg = {'source_sha256': final.sha256, 'gain_db': -3, 'evidence': evidence_audio}
                if replacement:
                    sha = evidence_audio['replacement_sha256']
                    prior_audio = previous.get((shot.shot_id, 'audio'))
                    if prior_audio and prior_audio.sha256 == sha and prior_audio.source_hashes == [final.sha256]:
                        stem = prior_audio
                    else:
                        measured = await inspect_media(replacement, 'audio', deadline=deadline)
                        if measured['sha256'] != sha:
                            raise ValueError('NOT_VERIFIED: isolated foreground bytes changed')
                        stem = MediaAsset(shot_id=shot.shot_id, stage='audio', uri=str(replacement),
                            sha256=sha, validation='PASS', source_hashes=[final.sha256],
                            actual_media_type='audio', intended_media_type='audio',
                            actual_model='fal-ai/sam-audio/separate', metadata=measured)
                    own_assets.append(stem)
                    fg.update(audio_asset_id=stem.asset_id, audio_sha256=stem.sha256)
                spec['foreground_audio'] = fg
            except (ValueError, OSError, TimeoutError) as exc:
                from core.providers import redact
                return own_assets, spec, own_reports, {
                    'shot_id': shot.shot_id, 'stage': 'foreground_audio_assessment',
                    'source_sha256': final.sha256, 'reason': redact(str(exc), limit=320),
                    'motion_repaired': motion_repaired, 'retry_of': audio_retry}
        if shot.shot_id in surface_intents:
            from .surface_direction import resolve
            try:
                manifest = mask_manifests.get(final.sha256)
                if manifest and config_root:
                    manifest = {**manifest, 'path':str(config_root / manifest['path'])}
                if not manifest and (admission or {}).get('surface_localization'):
                    from .surface_direction import acquire
                    if parent and not ({'keyframe','motion'} & stages):
                        old_surface=parent_shots.get(shot.shot_id,{}).get('surface_mask_receipt')
                        if old_surface and old_surface.get('source_sha256')==final.sha256:
                            manifest=old_surface
                    if not manifest:
                        manifest=await offload(acquire,deadline=deadline,operation='creative.surface.acquire',
                            path=final.uri,source_sha=final.sha256,rows=surface_intents[shot.shot_id],
                            root=root,allowance=admission['surface_localization'],shot_id=shot.shot_id,pass_deadline=True)
                    spec['surface_mask_receipt']=manifest
                spec['environmental_text'] = await offload(
                    resolve, deadline=deadline, operation='creative.surface_evidence', pass_deadline=True,
                    path=final.uri, source_sha=final.sha256, rows=surface_intents[shot.shot_id],
                    manifest=manifest, font=selected_font, source_in=spec.get('source_in_s',0), delivery_fps=delivery_fps)
            except (ValueError, OSError, TimeoutError) as exc:
                from core.providers import redact
                return own_assets, spec, own_reports, {
                    'shot_id':shot.shot_id,'stage':'surface_localization','source_sha256':final.sha256,
                    'reason':redact(str(exc),limit=320)}
        spec['asset_id'] = final.asset_id
        return own_assets,spec,own_reports,None

    produced=await _collect_shots(plan.shots,produce_shot,deadline=deadline,
                                  max_parallel_shots=max_parallel_shots,
                                  cancel_reserve=gateway.cancel_timeout_s if gateway else 1)
    # Bounded automatic recovery for generated foreground audio (no manual step). A clip whose stream FAILED
    # listening (cue missing, unremovable music, unintelligible dialogue) is sampled once more. This is allowed
    # only where the visual asset repair did not use the second motion generation the quote reserves for every
    # foreground-cue shot (creative.route_selection.validate_paid_routes). NOT_VERIFIED (provider/evaluator) outcomes are never retried.
    for index, (shot, result) in enumerate(zip(plan.shots, produced, strict=True)):
        blocker = None if isinstance(result, Exception) else result[3]
        if (blocker and blocker['stage'] == 'foreground_audio_assessment' and blocker['reason'].startswith('FAIL:')
                and not blocker.get('motion_repaired') and not blocker.get('retry_of') and gateway is not None
                and (shot.shot_id, 'motion') not in {tuple(c) for c in (admission or {}).get('cached_stages', ())}
                and f'creative.motion:{shot.shot_id}' not in gateway.replay_only):
            await offload(write_json, deadline=deadline, operation='creative.audio.retry_receipt',
                          destination=root/f'foreground-retry-{shot.shot_id}.json', value=blocker)
            try:
                retried = await produce_shot(shot, audio_retry=blocker['source_sha256'])
            except Exception as exc:          # the first result stays the reported outcome
                retried = exc
            produced[index] = retried       # the failed clip stays on disk, named in the retry receipt
    blockers = []
    failed = []
    for shot, result in zip(plan.shots,produced,strict=True):
        if isinstance(result,Exception):
            failed.append((shot.shot_id,result))
            continue
        own_assets,spec,own_reports,blocker = result
        assets.extend(own_assets);board_shots.append(spec);shot_reports.extend(own_reports)
        if blocker:
            blockers.append(blocker)
    if failed:
        from core.providers import redact
        # The cache already contains successfully published stages of incomplete
        # shots as well as complete shots. Never claim that a partial cut passed.
        completed = {a.asset_id:a for a in [*cached.values(),*assets]}
        receipt = root / 'production-blocked.json'
        details = [{'shot_id':sid,'stage':'shot_production',
                    'state':'NOT_STARTED' if isinstance(exc,_ShotNotStarted) else 'FAILED',
                    'reason':redact(f'{type(exc).__name__}: {exc}',limit=320)}
                   for sid,exc in failed]
        try:
            await offload(write_json,deadline=deadline,operation='creative.blocked_receipt',
                destination=receipt,value={'status':'NOT_VERIFIED','blockers':details+blockers,
                    'completed_assets':[{'shot_id':a.shot_id,'stage':a.stage,'sha256':a.sha256,'uri':a.uri}
                                        for a in completed.values()]})
        except Exception:
            # A diagnostic write must not hide the actual production error.
            pass
        # Report the shot failure that ended production, not a sibling cancelled while draining (shot order is
        # not causal order); a drain expiry alone is still raised when nothing else failed.
        causes = [exc for _,exc in failed if not isinstance(exc,_ShotNotStarted)]
        raise next((exc for exc in causes if not isinstance(exc,_DrainExpired)), causes[0])
    audio_blockers = [blocker for blocker in blockers if blocker['stage'] == 'foreground_audio_assessment']
    if audio_blockers:
        await offload(write_json, deadline=deadline, operation='creative.audio.blocked_receipt',
            destination=root/'production-blocked.json', value={'status': 'NOT_VERIFIED', 'blockers': blockers,
                'completed_assets': [{'shot_id': a.shot_id, 'stage': a.stage, 'sha256': a.sha256, 'uri': a.uri}
                                     for a in assets]})
        raise ValueError(audio_blockers[0]['reason'])
    if blockers:
        from .surface_direction import SurfaceLocalizationBlocked
        receipt = root / 'surface-localization-blocked.json'
        await offload(write_json,deadline=deadline,operation='creative.surface.blocked_receipt',
            destination=receipt,value={'status':'NOT_VERIFIED','blockers':blockers,
                'completed_assets':[{'shot_id':a.shot_id,'stage':a.stage,'sha256':a.sha256,'uri':a.uri}
                                    for a in assets]})
        raise SurfaceLocalizationBlocked(
            f"surface_localization blocked for {', '.join(b['shot_id'] for b in blockers)}; "
            f"verified media preserved; see {receipt.name}: {blockers[0]['reason']}")
    # Rhythm-aware editing (opt-in `editing` configuration): retimes cuts to the approved music only within the
    # source intervals select_interval verifies, then continuity is assessed on the edited boundaries below.
    editing_record=None;planned_snapshot=None
    if configuration.get('editing'):
        planned_snapshot=plan.model_dump(mode='json')
        from .rhythm_production import apply_editing
        plan,board_shots,editing_assets,editing_record=await apply_editing(plan=plan,parent=parent,
            editing=configuration['editing'],board_shots=board_shots,evidence=edit_evidence,fps=delivery_fps,
            output=output,root=root,deadline=deadline,design=design,font=selected_font)
        assets.extend(editing_assets)
    from .continuity import assess as assess_continuity
    continuity_checks=await assess_continuity(plan=evaluation_plan,assets=assets,shots=board_shots,root=root,
        deadline=deadline,analyzers=analyzers,gateway=gateway,paid_admission=admission,delivery_fps=output['fps'])
    # Audio is an explicit approved local source. It is preserved on every visual repair.
    audio,audio_config=await _prepare_audio(plan,previous,root,deadline)
    if audio:assets.append(audio)
    board = {'brief_id': brief.brief_id, 'storyboard_id': plan.plan_id,
             'output': output, 'shots': board_shots, 'audio': audio_config}
    if visual_rhythm is not None:
        board['visual_rhythm']={**visual_rhythm}
        if audio and not visual_rhythm.get('music_analysis'):
            from rendering.rhythm.music import analyze_music
            board['visual_rhythm']['music_analysis']=await offload(
                analyze_music,deadline=deadline,operation='creative.music.rhythm',max_s=45,
                path=Path(audio.uri),cache_dir=root/'music-analysis',timeout=25)
    surfaces = thaw(getattr(plan, 'production_environmental_text', {}) or {})
    if surfaces:
        if not isinstance(surfaces, dict) or set(surfaces) - {s['shot_id'] for s in board_shots}:
            raise ValueError('Environmental text must identify existing shots')
        for spec in board_shots:
            if spec['shot_id'] in surfaces:
                spec['environmental_text'] = surfaces[spec['shot_id']]
    if editing_record:
        if editing_record.get('sfx_tracks'):audio_config['sfx']=editing_record['sfx_tracks']
        if editing_record.get('motion_graphics'):board['motion_graphics']=editing_record['motion_graphics']
    manifest = {'schema': '0.1', 'assets': [dict(asset_id=a.asset_id, shot_id=a.shot_id,
        kind=a.actual_media_type, uri=a.uri, sha256=a.sha256, model=a.actual_model,
        **{key:value for key,value in (getattr(a,'metadata',None) or {}).items() if key in {'width','height','duration_s','fps','has_audio','motion_graphic'}}) for a in assets]}
    await offload(write_json, deadline=deadline, operation='creative.storyboard.publish',
        destination=root/'storyboard.json', value=board)
    await offload(write_json, deadline=deadline, operation='creative.manifest.publish',
        destination=root/'assets.json', value=manifest)
    # Existing renderer bounds every subprocess using its own cap clipped to the run deadline.
    from .art_direction import typography_options
    artifact = await _render_with_recovery(render_fn or render_storyboard, root, deadline,
        storyboard=board, assets=manifest, assets_base_dir=root,
        typography=typography_options(design,selected_font) if selected_font else None,
        loudness={'target_lufs': -16, 'true_peak_dbtp': -1.5} if audio or any(s.get('foreground_audio') for s in board_shots) else None,
        **({'progression_evidence':shot_reports} if visual_rhythm is not None else {}))
    result = artifact.to_dict()
    if not result.get('qc', {}).get('technical_pass'):
        raise ValueError('Final technical QC failed; candidate not submitted for acceptance')
    await _publish_editor_board(board,result,root,deadline)
    degradations=['plan:diagnostic_grounded_fallback'] if plan.creative_planning.get('planner_mode')=='grounded_fallback' else []
    hape_params = _hape_summary(hape, assets, workdir) if hape is not None else None
    params={'creative_dir':str(root),'repair_scope':{k:sorted(v) for k,v in scope.items()},
        'plan_snapshot':plan.model_dump(mode='json'),'storyboard_snapshot':board,
        'origin_plan_snapshot':thaw(parent.params.get('origin_plan_snapshot') or parent.params.get('planned_plan_snapshot') or parent.params['plan_snapshot'])
            if parent is not None else evaluation_plan.model_dump(mode='json'),
        'audio_selection':getattr(plan,'production_audio_selection',None),'configured_parallel_shots':max_parallel_shots,
        'clip_reports':list({r['report_id']:r for r in shot_reports}.values()),
        'continuity_checks':continuity_checks,'progression_required':visual_rhythm is not None,'art_direction_realized':{'design':design,
            'font_policy':'Existing configured local font; no brand typeface approval inferred',
            'generation_style':'Prompt intent, not empirical confirmation of generated appearance'},
        'render':result,'editing':editing_record,'planned_plan_snapshot':planned_snapshot,'evaluation_contract':'2.1+W6','evaluation_checkpoint':EVALUATION_CHECKPOINT,
        'spend':gateway.spend_breakdown() if gateway else None,
        'cost_basis':'gateway conservative exposure; confirmed and estimated amounts separated in spend'}
    if hape_params is not None:
        params['hape'] = hape_params
    # Temporal choreography: progression measured on the final render; original plan vs actual output timing.
    from .progression_report import for_production as _progression
    params['progression']=await offload(_progression,deadline=deadline,operation='creative.progression',
        result=result,root=root,original_plan=planned_snapshot or params['plan_snapshot'],clip_reports=params['clip_reports'])
    if admission is not None:params['production_admission']=admission
    if replicate_id is not None:params['replicate_id']=replicate_id
    attempts=[a for a in (gateway.attempts if gateway else []) if a.attempt_id not in old_attempts]
    calls=[a.to_tool_call() for a in attempts]
    spend=gateway.spent_usd() if gateway else 0.0
    if parent is not None:
        parent_ids={a.asset_id for a in parent.assets}
        replaced=[a.model_copy(update={'parent_asset_id':previous[(a.shot_id,a.stage)].asset_id
            if (a.shot_id,a.stage) in previous else None}) for a in assets if a.asset_id not in parent_ids]
        stages={stage for own in scope.values() for stage in own}
        operation=('full_cut' if feedback and any(t.full_cut and t.stage=='full_cut' for t in feedback.repair_targets)
            else 'regenerate_keyframe' if 'keyframe' in stages else 'regenerate_motion' if 'motion' in stages
            else 'edit_timeline' if 'edit' in stages else 'replace_audio' if 'audio' in stages else 'correct_overlay')
        active_audio = {a.shot_id for a in assets if a.stage == 'audio' and a.shot_id}
        removed_stems = [a.asset_id for a in parent.assets if a.stage == 'audio' and a.shot_id
                         and a.shot_id not in active_audio]
        return await offload(partial(derive_child,operation=operation), deadline=deadline, operation='creative.child',
            parent=parent,asset_uri=result['video_path'],
            producer='creative:modality-aware-v2',scope=params['repair_scope'],params=params,
            replaced_assets=replaced,removed_asset_ids=removed_stems,tool_calls=calls,attempt_ids=[a.attempt_id for a in attempts],
            fal_request_ids=[a.provider_request_id for a in attempts if a.provider_request_id],
            cost_usd=max(0,spend-initial_spend),duration_s=result['duration_s'],
            degraded=[d for d in degradations if d not in parent.degraded])
    return Candidate(brief_id=brief.brief_id,plan_id=plan.plan_id,asset_uri=result['video_path'],
        sha256=result['sha256'],duration_s=result['duration_s'],assets=assets,model=None,
        attempt_ids=list(dict.fromkeys([*(i for a in assets for i in a.attempt_ids),*(a.attempt_id for a in attempts)])),
        fal_request_ids=list(dict.fromkeys([*(getattr(a,'provider_request_id',None) for a in assets if getattr(a,'provider_request_id',None)),
                                           *(a.provider_request_id for a in attempts if a.provider_request_id)])),
        cost_usd=spend,tool_calls=calls,params=params,degraded=degradations,producer='creative:modality-aware-v2')
