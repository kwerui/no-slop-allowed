"""Single modality-aware executor using Core's gateway, deadline and media contracts.

Selectively restores 116f031's reference mapping, immutable media, verified cache
and exact repair targeting. Does not restore its independent provider scheduler.
Evaluation hook uses Core DefectEvidence; A2 adapter remains a named dependency.
"""
from __future__ import annotations
import base64
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import re
from core.execution import current_gateway, current_deadline
from core.schemas import Candidate, DefectEvidence, MediaAsset
from .media import digest, fingerprint, inspect_media, materialize, process
from .planning import ensure_generation_ready, instructions_for


@dataclass(frozen=True)
class ModelRoute:
    endpoint: str
    stage: str
    evidence_url: str
    reference_field: str | None = None
    max_references: int = 0
    arguments: dict = field(default_factory=dict)
    cost_estimate_usd: float | None = None

    def validate(self, stage, references):
        if self.stage != stage or not self.endpoint or not self.evidence_url:
            raise ValueError('Route lacks stage/capability evidence')
        if references and (not self.reference_field or len(references) > self.max_references):
            raise ValueError('Route cannot condition on required references')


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


def select_interval(shot, duration_s, reports):
    """Choose one continuous evaluated window containing the full required action."""
    requirement = f'motion:{shot.shot_id}'
    evidence = [d for d in reports if requirement in d.requirement_ids and d.state == 'PASS']
    windows = []
    for report in evidence:
        for interval in report.observed.get('usable_intervals', []):
            start, end = interval.get('start_s'), interval.get('end_s')
            action = interval.get('action_range_s')
            quality = interval.get('quality', 0)
            numbers = [start, end, quality, *(action or [])]
            if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in numbers):
                continue
            if not 0 <= start < end <= duration_s or end - start + 1e-6 < shot.duration_s:
                continue
            # No temporal crop may discard action onset/completion, including camera action.
            if not action or len(action) != 2 or not start <= action[0] <= action[1] <= end:
                continue
            low, high = max(start, action[1] - shot.duration_s), min(action[0], end - shot.duration_s)
            if low <= high + 1e-6:
                windows.append((quality, -low, low))
    if not windows:
        raise ValueError('No continuous usable interval preserves required action; targeted regeneration needed')
    return max(windows)[2]


async def evaluate(asset, shot, plan, evaluator, deadline):
    if evaluator is None:
        raise ValueError('NOT_VERIFIED: A2 asset evaluation adapter required')
    raw = await evaluator(asset=asset, shot=shot, plan=plan, deadline=deadline)
    reports = [d if isinstance(d, DefectEvidence) else DefectEvidence.model_validate(d) for d in raw]
    required = [f'technical:{asset.asset_id}']
    if shot.identity_ids:
        required.append(f'identity:{shot.shot_id}')
    if asset.stage == 'motion' and shot.motion_requirement not in {'none', 'unspecified'}:
        required.append(f'motion:{shot.shot_id}')
    for rid in required:
        checks = [d for d in reports if rid in d.requirement_ids]
        if not checks or any(d.state != 'PASS' or d.candidate_sha256 != asset.sha256 or
            d.stage != asset.stage or shot.shot_id not in d.shot_ids or not d.evidence_refs or
            d.confidence is None or d.confidence <= 0 for d in checks):
            raise ValueError('NOT_VERIFIED/FAIL required asset check: ' + rid)
    return reports


def _copy_verified(asset, root):
    source = Path(asset.uri)
    if not source.is_file() or not asset.sha256 or digest(source) != asset.sha256:
        raise ValueError('Cached asset integrity failure')
    destination = root / (asset.sha256 + source.suffix)
    if destination != source:
        destination.write_bytes(source.read_bytes())
    return asset.model_copy(update={'uri': str(destination), 'parent_asset_id': asset.asset_id})


def _reference_payload(refs, *, allow_reference_upload):
    if not allow_reference_upload:
        raise ValueError('External reference transfer not authorized')
    payload = []
    for ref in refs:
        path = Path(ref.uri)
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError('Reference too large for bounded inline conditioning')
        mime = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}.get(path.suffix.lower())
        if not mime:
            raise ValueError('Conditioning requires an approved image reference')
        payload.append('data:' + mime + ';base64,' + base64.b64encode(path.read_bytes()).decode())
    return payload


async def _generate(*, shot, stage, prompt, route, refs, source, root, gateway, deadline,
                    provider_authorized, allow_reference_upload, download_hosts, evaluate_asset, plan):
    if not provider_authorized or gateway is None:
        raise ValueError('Provider work not authorized or shared Gateway unavailable')
    inputs = refs if stage == 'keyframe' else [source]
    route.validate(stage, inputs)
    args = dict(route.arguments)
    args['prompt'] = prompt
    if inputs:
        # Both approved references and the generated anchor require explicit transfer authorization.
        values = _reference_payload(inputs, allow_reference_upload=allow_reference_upload)
        args[route.reference_field] = values if route.reference_field.endswith('s') else values[0]
    result = await gateway.call(route.endpoint, args, operation=f'creative.{stage}:{shot.shot_id}',
        endpoint_class='video' if stage == 'motion' else 'image', requested_model=route.endpoint,
        cost_estimate_usd=route.cost_estimate_usd, deadline=deadline)
    if not result.ok:
        raise ValueError(f'{shot.shot_id}:{stage}:{result.status}; no automatic retry or still substitution')
    output = result.output or {}
    media = (output.get('video') or {}) if stage == 'motion' else (output.get('images') or [{}])[0]
    uri = media.get('url')
    if not isinstance(uri, str):
        raise ValueError('Provider returned no media location')
    kind = 'video' if stage == 'motion' else 'image'
    destination = root / (fingerprint([shot.shot_id, stage, result.request_id, len(list(root.iterdir()))]) + ('.mp4' if kind == 'video' else '.png'))
    await materialize(uri, destination, deadline=deadline, allowed_hosts=download_hosts)
    meta = await inspect_media(destination, kind, deadline=deadline)
    asset = MediaAsset(shot_id=shot.shot_id, stage=stage, uri=str(destination), sha256=meta['sha256'],
        intended_media_type=kind, actual_media_type=kind, intended_modality=shot.modality,
        requested_model=route.endpoint, actual_model=result.actual_model,
        attempt_ids=[a.attempt_id for a in result.attempts],
        source_hashes=[source.sha256] if source else [], reference_hashes=[r.sha256 for r in refs],
        provider_request_id=result.request_id, metadata=meta)
    reports = await evaluate(asset, shot, plan, evaluate_asset, deadline)
    return asset.model_copy(update={'validation': 'PASS', 'evaluation': [d.model_dump(mode='json') for d in reports]})


async def render(*, plan, brief, workdir, feedback=None, parent=None, deadline=None, gateway=None,
                 routes=None, provider_authorized=False, allow_reference_upload=False,
                 evaluate_asset=None, download_hosts=(), render_fn=None, **kw):
    from rendering import render_storyboard
    from . import _font, _shot_prompt, _motion_prompt
    deadline = deadline or current_deadline()
    gateway = gateway or current_gateway()
    if deadline is None:
        raise ValueError('Production requires the authoritative run deadline')
    ensure_generation_ready(plan, executor='modality-aware-v2')
    if brief.brief_id != plan.brief_id:
        raise ValueError('Plan/brief mismatch')
    if any(not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', s.shot_id) for s in plan.shots):
        raise ValueError('Unsafe shot ID')
    scope = revision_scope(plan, feedback, parent)
    refs_by_shot = {s.shot_id: locked_references(plan, s) for s in plan.shots}
    routes = routes or {}
    if parent and any('audio' in stages for stages in scope.values()):
        raise ValueError('Audio replacement needs an explicit revised audio source; no implicit regeneration')
    root = Path(workdir).resolve() / ('creative-' + fingerprint([plan.plan_id, parent.candidate_id if parent else None,
        feedback.model_dump(mode='json') if feedback else None])[:20])
    root.mkdir(parents=True, exist_ok=True)
    previous = {(a.shot_id, a.stage): a for a in parent.assets} if parent else {}
    assets, board_shots = [], []
    cache_path = root / 'production.json'
    cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {'assets': []}
    cached = {a['cache_key']: MediaAsset.model_validate(a) for a in cache['assets'] if a.get('cache_key')}
    for shot in plan.shots:
        refs = refs_by_shot[shot.shot_id]
        spec = {'shot_id': shot.shot_id, 'duration_s': shot.duration_s, 'fit': 'contain', 'strict_source_duration': True}
        # Renderer currently supports one whole-shot caption. Reject unsupported layers rather than discard intent.
        if shot.overlays:
            if any(o.start_s not in (None, 0) or o.end_s not in (None, shot.duration_s) for o in shot.overlays):
                raise ValueError('Timed overlay layers require a supported renderer adapter')
            positions = {o.position or 'center' for o in shot.overlays}
            if len(positions) != 1:
                raise ValueError('Independent overlay positions require a supported renderer adapter')
            spec.update(on_screen_text='\n'.join(o.text for o in shot.overlays), text_position=positions.pop())
        elif shot.on_screen_text:
            spec.update(on_screen_text=shot.on_screen_text, text_position='bottom')
        stages = scope.get(shot.shot_id, set())
        if shot.modality in {'title_card', 'motion_graphic'}:
            if shot.modality == 'motion_graphic':
                # Small explicit preset; arbitrary animation prose is never silently treated as a still.
                if shot.action != 'fade_in':
                    raise ValueError('Unsupported deterministic graphic action (supported: fade_in)')
                from rendering.tools import require_tool
                path = root / (fingerprint([shot.shot_id, shot.action, shot.duration_s]) + '.mp4')
                await process([require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                    '-i', f'color=c=0x10251E:s=640x360:r=24:d={shot.duration_s}',
                    '-vf', 'drawbox=x=48:y=160:w=544:h=3:color=0xC8DEAC:t=fill,fade=t=in:d=0.5',
                    '-an', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', path],
                    deadline.admit('creative.graphics', min_s=.1, cap_s=20))
                meta = await inspect_media(path, 'video', deadline=deadline)
                asset = MediaAsset(shot_id=shot.shot_id, stage='motion', uri=str(path), sha256=meta['sha256'],
                    intended_media_type='video', actual_media_type='video', intended_modality='motion_graphic',
                    actual_model='deterministic:ffmpeg-fade-in-v1', validation='PASS', metadata=meta)
                assets.append(asset)
                spec['asset_id'] = asset.asset_id
                board_shots.append(spec)
                continue
            spec.update(end_card=True, background='#10251E')
            if not spec.get('on_screen_text'):
                raise ValueError('Title card needs exact text')
            board_shots.append(spec)
            continue
        stage = 'motion' if shot.modality in {'generated_video', 'source_video'} else 'keyframe'
        kind = 'video' if stage == 'motion' else 'image'
        final = None
        # Stage-aware reuse: motion repair preserves anchor; overlay/edit repair preserves every media byte.
        for wanted in (['keyframe', 'motion'] if shot.modality == 'generated_video' else [stage]):
            prior = previous.get((shot.shot_id, wanted))
            invalidated = wanted in stages or (wanted == 'motion' and 'keyframe' in stages)
            if prior and not invalidated:
                asset = _copy_verified(prior, root)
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
                asset = _copy_verified(asset, root)
            else:
                route = routes.get(shot.shot_id + ':' + wanted, routes.get(wanted))
                if route is None:
                    raise ValueError('Missing explicit model route: ' + wanted)
                prompt = _shot_prompt(plan, shot, feedback) if wanted == 'keyframe' else _motion_prompt(plan, shot, feedback)
                source = next((a for a in reversed(assets) if a.shot_id == shot.shot_id and a.stage == 'keyframe'), None)
                key = fingerprint({'shot': shot.model_dump(mode='json'), 'stage': wanted,
                    'prompt': prompt, 'route': asdict(route), 'references': [r.sha256 for r in refs],
                    'anchor': source.sha256 if source else None, 'seed': plan.seed,
                    'repair': feedback.model_dump(mode='json') if invalidated and feedback else None})
                asset = cached.get(key)
                if asset:
                    asset = _copy_verified(asset, root)
                    await inspect_media(asset.uri, 'video' if wanted == 'motion' else 'image', deadline=deadline)
                    # Cache never substitutes a stale quality decision for current evaluation.
                    reports = await evaluate(asset, shot, plan, evaluate_asset, deadline)
                    asset = asset.model_copy(update={'evaluation': [d.model_dump(mode='json') for d in reports]})
                else:
                    asset = await _generate(shot=shot, stage=wanted, prompt=prompt, route=route, refs=refs,
                        source=source, root=root, gateway=gateway, deadline=deadline,
                        provider_authorized=provider_authorized, allow_reference_upload=allow_reference_upload,
                        download_hosts=download_hosts, evaluate_asset=evaluate_asset, plan=plan)
                    asset = asset.model_copy(update={'cache_key': key})
            assets.append(asset)
            final = asset
            cache_path.write_text(json.dumps({'assets': [a.model_dump(mode='json') for a in assets]}, indent=2))
        meta = await inspect_media(final.uri, kind, deadline=deadline)
        if kind == 'video':
            reports = await evaluate(final, shot, plan, evaluate_asset, deadline)
            spec['source_in_s'] = select_interval(shot, meta['duration_s'], reports) if shot.motion_requirement != 'none' else 0
            if spec['source_in_s'] + shot.duration_s > meta['duration_s'] + 1e-6:
                raise ValueError('Source clip too short; freezing is prohibited')
        spec['asset_id'] = final.asset_id
        board_shots.append(spec)
    # Audio is an explicit approved local source. It is preserved on every visual repair.
    audio = getattr(plan, 'production_audio', None)
    audio_config = {'on_missing': 'none'}
    prior_audio = previous.get((None, 'audio'))
    if prior_audio:
        assets.append(_copy_verified(prior_audio, root))
        if not audio or digest(audio['path']) != prior_audio.sha256:
            raise ValueError('Unchanged audio source mismatch')
    elif audio:
        if audio.get('approval') != 'approved' or digest(audio['path']) != audio.get('sha256'):
            raise ValueError('Audio not approved/hash-locked')
        await inspect_media(audio['path'], 'audio', deadline=deadline)
        assets.append(_copy_verified(MediaAsset(stage='audio', uri=audio['path'], sha256=audio['sha256'],
            intended_media_type='audio', actual_media_type='audio', actual_model='source:approved', validation='PASS'), root))
    if audio:
        audio_config['music'] = {'asset_id': assets[-1].asset_id, 'gain_db': audio.get('gain_db', -6),
            'fade_in_s': .25, 'fade_out_s': .8, 'loop': False}
    output = getattr(plan, 'production_output', {'width': 1280, 'height': 720, 'fps': '24/1'})
    board = {'brief_id': brief.brief_id, 'storyboard_id': plan.plan_id,
             'output': output, 'shots': board_shots, 'audio': audio_config}
    manifest = {'schema': '0.1', 'assets': [dict(asset_id=a.asset_id, shot_id=a.shot_id,
        kind=a.actual_media_type, uri=a.uri, sha256=a.sha256, model=a.actual_model) for a in assets]}
    (root / 'storyboard.json').write_text(json.dumps(board, indent=2), encoding='utf-8')
    (root / 'assets.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    # Existing renderer bounds every subprocess using its own cap clipped to the run deadline.
    import asyncio
    allowance = deadline.admit('creative.edit', min_s=1, cap_s=180)
    artifact = await asyncio.to_thread(render_fn or render_storyboard, storyboard=board, assets=manifest,
        assets_base_dir=root, out_dir=root / 'render', timeout_s=allowance,
        typography={'font_file': _font()} if _font() else None,
        loudness={'target_lufs': -16, 'true_peak_dbtp': -1.5} if audio else None)
    result = artifact.to_dict()
    if not result.get('qc', {}).get('technical_pass'):
        raise ValueError('Final technical QC failed; candidate not submitted for acceptance')
    return Candidate(brief_id=brief.brief_id, plan_id=plan.plan_id, parent_id=parent.candidate_id if parent else None,
        round=parent.round + 1 if parent else 0, asset_uri=result['video_path'], sha256=result['sha256'],
        duration_s=result['duration_s'], assets=assets, model=None,
        attempt_ids=list(dict.fromkeys(i for a in assets for i in a.attempt_ids)),
        params={'creative_dir': str(root), 'repair_scope': {k: sorted(v) for k, v in scope.items()},
                'plan_snapshot': plan.model_dump(mode='json'),
                'render': result, 'evaluation_contract': 'Core DefectEvidence; A2 binding required'},
        producer='creative:modality-aware-v2')
