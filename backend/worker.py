"""One supervised job per process. All supplied algorithms are delegated to adapters."""

import argparse
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

from core.fileops import sha256_file
from core.trace import scrub

from .adapters import invoke, media_info
from .store import APIError, Store


class Context:
    def __init__(self, root, job_id, lease, settings):
        self.store = Store(root, initialize=False)
        self.store.quota_bytes = settings.get('project_quota_bytes')     # generated assets share the quota (BE-022)
        self.job = self.store.job(job_id)
        self.project_id, self.job_id, self.lease = self.job['project_id'], job_id, lease
        self.settings = settings
        self.workdir = self.store.root / 'jobs' / job_id / f"attempt-{self.job['attempt']}"
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.manifest = self.store.version(self.project_id, self.job['base_version'])['manifest']

    def progress(self, stage, state='running', **data):
        self.store.event(self.job_id, stage, state, data, lease=self.lease)

    def cancelled(self):
        return self.store.job(self.job_id)['state'] != 'running'

    def verified_path(self, asset_id, expected_sha256=None):
        """Path of a registered asset whose bytes still match its registered (and, if given, the admitted)
        SHA-256 (BE-024); streamed, never read whole (BE-037)."""
        asset = self.store.asset(self.project_id, asset_id)
        path = self.store.asset_path(self.project_id, asset_id)
        if expected_sha256 is not None and asset['sha256'] != expected_sha256:
            raise APIError('asset_integrity', 'Registered asset differs from the one admitted with this job')
        if sha256_file(path) != asset['sha256']:
            raise APIError('asset_integrity', 'Registered asset no longer matches its SHA-256')
        return asset, path

    def references(self):
        """The references snapshotted when the job was admitted (BE-032), each re-verified (BE-024)."""
        snapshot = self.job['request'].get('references')
        if snapshot is None:                              # jobs admitted before the snapshot existed
            snapshot = [{'asset_id': a['id'], 'sha256': a['sha256']} for a in self.store.assets(self.project_id)
                        if a['metadata'].get('role') == 'reference']
        out = []
        for ref in snapshot:
            asset, path = self.verified_path(ref['asset_id'], ref['sha256'])
            out.append({'asset_id': asset['id'], 'path': str(path), 'sha256': asset['sha256'],
                        'mime': asset['mime'], 'name': asset['name']})
        return out

    def file(self, raw, *, base=None):
        if not isinstance(raw, (str, Path)) or str(raw).startswith(('http:', 'https:', 'file:')):
            raise APIError('unsafe_artifact', 'Adapter outputs must be local paths, not URLs')
        path = Path(raw)
        path = (Path(base or self.workdir) / path).resolve() if not path.is_absolute() else path.resolve()
        registered = {self.store.asset_path(self.project_id, asset['id']) for asset in self.store.assets(self.project_id)}
        if not (path.is_relative_to(self.workdir) or path in registered) or not path.is_file():
            raise APIError('unsafe_artifact', 'Artifact is outside this job or the project registered assets')
        return path

    def document(self, raw):
        if isinstance(raw, dict):
            return deepcopy(raw), self.workdir
        path = self.file(raw)
        return json.loads(path.read_text(encoding='utf-8')), path.parent

    def register(self, raw, **kwargs):
        path = self.file(raw)
        return self.store.register_file(self.project_id, path, **kwargs)

    def media_entry(self, asset, kind, *, asset_id=None, extra=None):
        return {'asset_id': asset_id or asset['id'], 'backend_asset_id': asset['id'], 'kind': kind,
                'uri': asset['url'], 'sha256': asset['sha256'], **(extra or {})}


def single_clip(context, asset, metadata, shot_id):
    """Child manifest whose source is `asset`, exposed as ONE clip; its decomposition is pending."""
    manifest = deepcopy(context.manifest)
    manifest.update(source_asset_id=asset['id'], preview_asset_id=asset['id'], layers=[], semantic={'status': 'pending'})
    manifest['assets'] = [context.media_entry(asset, 'video', extra=metadata)]
    manifest['storyboard'] = {'schema_version': '0.1', 'brief_id': context.project_id,
        'storyboard_id': context.job_id, 'duration_s': metadata['duration_s'],
        'output': {'width': metadata['width'], 'height': metadata['height'], 'fps': metadata['fps']},
        'shots': [{'shot_id': shot_id, 'asset_id': asset['id'], 'duration_s': metadata['duration_s']}],
        'audio': {'on_missing': 'silence'}}
    if metadata.get('has_audio'):
        audio_id = asset['id'] + '-source-audio'
        manifest['assets'].append(context.media_entry(asset, 'audio', asset_id=audio_id))
        manifest['storyboard']['audio']['music'] = {'asset_id': audio_id, 'gain_db': 0, 'loop': False,
                                                   'fade_in_s': 0, 'fade_out_s': 0}
    return manifest


def generated(context):
    context.progress(context.job['kind'], 'running', fixture=context.settings['fixture'])
    if context.job['kind'] == 'ingest':
        source_id = context.job['request'].get('source_asset_id')
        if not source_id:
            raise APIError('source_missing', 'ingest requires a registered source_asset_id')
        output = {'video_path': str(context.store.asset_path(context.project_id, source_id)),
                  'provenance': {'generator': 'existing_media_ingest', 'generation_performed': False}}
    else:
        output = invoke(context.settings['generation_callable'], kind='generation', context=context)
    video = context.file(output['video_path'])
    metadata = media_info(video)
    if not metadata.get('has_video') or not metadata.get('duration_s'):
        raise APIError('invalid_generated_media', 'Generation returned no valid video')
    asset = context.register(video, metadata={**metadata, 'role': 'source', 'fixture': context.settings['fixture']})
    manifest = single_clip(context, asset, metadata, 'generated-cut')
    manifest.update(editor={}, provenance={**output.get('provenance', {}), 'fixture': context.settings['fixture'],
                                           'generation_job_id': context.job_id})
    # Preserve the creative owner's actual storyboard/assets when supplied; otherwise expose the
    # already-generated cut as one editable clip, not an invented shot/concept plan.
    if output.get('storyboard_path') and output.get('assets_path'):
        board, _ = context.document(output['storyboard_path'])
        assets, base = context.document(output['assets_path'])
        entries = []
        for item in assets['assets']:
            path = context.file(item['uri'], base=base)
            if sha256_file(path) != item['sha256']:
                raise APIError('asset_integrity', 'Creative manifest hash mismatch')
            registered = context.register(path, metadata={'role': 'generation_asset', 'owner_asset_id': item['asset_id']})
            entries.append({**item, 'backend_asset_id': registered['id'], 'uri': registered['url']})
        manifest.update(storyboard=board, assets=entries)
        manifest['provenance']['storyboard_source'] = 'creative'
    else:
        # no production storyboard: the cut is exposed as ONE flattened clip and labelled as such, so it is
        # never mistaken for the creative's shot structure (BE-033)
        manifest['provenance']['storyboard_source'] = ('ingested_media' if context.job['kind'] == 'ingest'
                                                       else 'flattened_generated_cut')
    if output.get('trace_path'):
        trace = context.register(output['trace_path'], mime='application/json', metadata={'role': 'trace'})
        manifest['trace_asset_id'] = trace['id']
    result = {'source_asset_id': asset['id'], 'preview_url': asset['url']}
    core = output.get('core')
    if isinstance(core, dict):
        # the job completed (a video exists); whether Core accepted it is a separate, explicit fact (BE-029)
        manifest['quality'] = core
        result['core'] = {key: core.get(key) for key in ('state', 'success', 'accepted', 'verdict', 'evaluation_verdict')}
    spend = core.get('estimated_cost_usd') if isinstance(core, dict) else None
    context.store.finish(context.job_id, context.lease, manifest=manifest, result=result,
                         spend_usd=spend if isinstance(spend, (int, float)) and not isinstance(spend, bool) else None)


def decomposed(context):
    base_source = context.manifest.get('source_asset_id')
    source_id = context.job['request'].get('source_asset_id') or base_source
    if not source_id:
        raise APIError('source_missing', 'No generated source video is available', 409)
    if source_id != base_source:
        # masks attach to the base version, so they must be computed on exactly its source (BE-034)
        raise APIError('source_version_mismatch', 'Decomposition source must be the base version source video', 409)
    source, path = context.verified_path(source_id)
    metadata = media_info(path)
    context.progress('decomposition', 'running', fixture=context.settings['fixture'])
    if not context.settings['decomposition_callable']:
        raise APIError('decomposition_unavailable', 'Claude automatic decomposition callable/contract is not configured', 409)
    output = invoke(context.settings['decomposition_callable'], kind='decomposition', source_video=path,
        source_sha256=source['sha256'], workdir=context.workdir, metadata=metadata,
        progress=context.progress, cancelled=context.cancelled, context=context)
    if sha256_file(path) != source['sha256']:
        raise APIError('source_modified', 'Decomposition owner adapter modified immutable source media')
    document, base = context.document(output.get('manifest', output))
    if document.get('source_sha256') != source['sha256'] or not isinstance(document.get('layers'), list):
        raise APIError('decomposition_contract', 'Decomposition must identify the exact source SHA-256 and layer array')
    if (document.get('frame_count') != metadata['nb_frames'] or
            Fraction(str(document.get('fps'))) != Fraction(str(metadata['fps']))):
        raise APIError('decomposition_alignment', 'Layer manifest must match exact source frame count and FPS')
    manifest = deepcopy(context.manifest)
    owner_assets = []
    for item in document.get('assets', []):
        registered = context.register(context.file(item['path'], base=base),
                                      metadata={'role': 'layer_asset', 'owner_asset_id': item['asset_id']})
        owner_assets.append(context.media_entry(registered, item.get('kind', 'mask'), asset_id=item['asset_id'],
                                                extra={'owner_path': item.get('owner_path')}))
    ids = [layer.get('layer_id') for layer in document['layers'] if isinstance(layer, dict)]
    if len(ids) != len(document['layers']) or any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
        raise APIError('decomposition_contract', 'Layers must have unique explicit layer_id values')
    # the child version's active layer assets are exactly this decomposition's; earlier versions keep theirs
    previous = set((context.manifest.get('semantic') or {}).get('layer_asset_ids') or [])
    manifest['assets'] = [entry for entry in manifest.get('assets', [])
                          if entry.get('asset_id') not in previous and 'owner_path' not in entry] + owner_assets
    manifest['layers'] = document['layers']
    manifest['semantic'] = {'status': 'ready', 'fixture': context.settings['fixture'],
        'adapter': context.settings['decomposition_callable'], 'owner_manifest': document,
        'source_asset_id': source_id, 'source_sha256': source['sha256'],
        'layer_asset_ids': [entry['asset_id'] for entry in owner_assets]}
    context.store.finish(context.job_id, context.lease, manifest=manifest,
                         result={'layers': len(ids), 'source_asset_id': source_id})


def semantic_repaired(context):
    """FE-033 typed scoped semantic repair: semantic.repair replaces only the background around the requested
    locked layers of the base version's OWN decomposition (masks the decompose job verified against these exact
    source bytes, frame count and FPS), using a registered background video. Local, unpaid, no new engine. The
    result is a child version with the repaired cut as its source; the base version and its source stay intact."""
    from types import SimpleNamespace

    import numpy as np
    from core.schemas import Candidate
    from semantic.models import MaskSequence, SemanticLayer
    from semantic.repair import bind_to_source, repair

    manifest, options = context.manifest, context.job['request']['options']
    semantic, source_id = manifest.get('semantic') or {}, manifest.get('source_asset_id')
    if semantic.get('status') != 'ready' or not source_id or semantic.get('source_asset_id') != source_id:
        raise APIError('semantic_layers_missing', 'Scoped repair needs a ready decomposition of the base source', 409)
    source, path = context.verified_path(source_id, semantic.get('source_sha256'))
    background, background_path = context.verified_path(options['background_asset_id'])
    owner = {layer.get('layer_id'): layer for layer in (semantic.get('owner_manifest') or {}).get('layers', [])
             if isinstance(layer, dict)}
    entries = {entry.get('asset_id'): entry for entry in manifest.get('assets', []) if isinstance(entry, dict)}
    layers = []
    for layer_id in options['protected_layer_ids']:
        layer = owner.get(layer_id)
        if layer is None:
            raise APIError('unknown_layer', 'protected_layer_ids must name layers of the base decomposition', 409)
        mask_id = layer.get('mask_asset_id')
        if layer.get('locked') is not True or mask_id not in (semantic.get('layer_asset_ids') or []) or mask_id not in entries:
            raise APIError('semantic_masks_unsupported', 'Only locked layers with a decomposition frame-mask asset can be protected', 409)
        _, mask_path = context.verified_path(entries[mask_id]['backend_asset_id'], entries[mask_id].get('sha256'))
        try:
            masks = np.load(mask_path, allow_pickle=False)
        except (OSError, ValueError):
            masks = None
        if not isinstance(masks, np.ndarray) or masks.ndim != 3 or masks.shape[0] != semantic['owner_manifest'].get('frame_count'):
            raise APIError('semantic_masks_unsupported', 'Layer masks must be one boolean frame per source frame', 409)
        tracking = str(layer.get('tracking_id') or layer_id)
        layers.append(SemanticLayer(tracking, str(layer.get('name') or tracking), MaskSequence(tracking, list(masks)), locked=True))
    # the decompose job already proved these masks belong to exactly these bytes (sha256, frame count, fps)
    layers = bind_to_source(layers, path)
    candidate = Candidate(brief_id=context.project_id, plan_id='backend-semantic-repair', asset_uri=str(path),
                          producer='backend.semantic_repair',
                          params={'semantic_repair': {'protected_objects': [layer.tracking_id for layer in layers]}})
    context.progress('semantic_repair', 'running', layers=len(layers), paid_calls=0)
    try:
        child = repair(candidate=candidate, report=None, action=SimpleNamespace(targets=['background']), plan=None,
                       brief=None, workdir=context.workdir, layers=layers, background_asset_uri=str(background_path))
    except ValueError as error:
        raise APIError('semantic_repair_rejected', str(error)[:300], 409) from None
    if sha256_file(path) != source['sha256'] or sha256_file(background_path) != background['sha256']:
        raise APIError('source_modified', 'Semantic repair modified immutable input media')
    video = context.file(child.asset_uri)
    metadata = media_info(video)
    asset = context.register(video, metadata={**metadata, 'role': 'semantic_repair', 'parent_source_asset_id': source_id})
    repaired = single_clip(context, asset, metadata, 'semantic-repair')
    repaired['provenance'] = {**(manifest.get('provenance') or {}), 'semantic_repair': {
        'job_id': context.job_id, 'tool': 'semantic.repair', 'edit_targets': ['background'],
        'parent_version': context.job['base_version'], 'parent_source_asset_id': source_id,
        'parent_source_sha256': source['sha256'], 'background_asset_id': background['id'],
        'protected_layer_ids': list(options['protected_layer_ids']), 'fixture': bool(semantic.get('fixture')),
        'paid_calls': 0}}
    context.store.finish(context.job_id, context.lease, manifest=repaired,
                         result={'source_asset_id': asset['id'], 'preview_url': asset['url'],
                                 'parent_source_asset_id': source_id, 'acceptance': 'pending_core'})


QC_PROBE_KEYS = ('width', 'height', 'nb_frames', 'video_codec')


def verify_external_qc(artifact, path):
    """An externally produced QC certifies only the file it measured (BE-036): it must come from the
    renderer artifact schema, name the checked file, carry its probe measurements, and those measurements
    must equal a fresh probe of THIS file. Stale or borrowed QC is rejected."""
    from rendering.api import ARTIFACT_SCHEMA
    qc = artifact['qc']
    probe = (qc.get('measurements') or {}).get('probe') if isinstance(qc.get('measurements'), dict) else None
    if artifact.get('schema') != ARTIFACT_SCHEMA or not isinstance(probe, dict) or not qc.get('checked_file'):
        raise APIError('compositor_contract', 'External QC needs the renderer artifact schema, checked_file and probe measurements')
    if Path(qc['checked_file']).name != Path(path).name:
        raise APIError('stale_qc', 'External QC was measured on a different file')
    actual = media_info(path)
    for key in QC_PROBE_KEYS:
        if probe.get(key) != actual.get(key):
            raise APIError('stale_qc', f'External QC measurement {key} does not match the delivered file')
    try:
        if abs(float(probe.get('duration_s')) - float(actual.get('duration_s'))) > 0.05:
            raise APIError('stale_qc', 'External QC duration does not match the delivered file')
    except (TypeError, ValueError):
        raise APIError('stale_qc', 'External QC duration is missing') from None


def exported(context):
    from rendering import render_storyboard
    manifest = context.manifest
    editor = manifest.get('editor', {})
    artifact = None
    needs_compositor = bool(editor.get('layer_edits')) or bool(set(editor) - {'layer_edits', 'selected_layer_id', 'notes'})
    if needs_compositor:
        if not context.settings['compositor_callable']:
            raise APIError('compositor_unavailable', 'Layer edits are saved but need the owner compositor adapter for export', 409)
        context.progress('compositing', 'running')
        adapted = invoke(context.settings['compositor_callable'], kind='compositor', context=context,
                         manifest=deepcopy(manifest), workdir=context.workdir,
                         progress=context.progress, cancelled=context.cancelled)
        if adapted.get('artifact'):
            artifact = adapted['artifact']
            path = context.file(artifact.get('video_path'))
            if sha256_file(path) != artifact.get('sha256'):
                raise APIError('compositor_integrity', 'Owner renderer artifact SHA-256 does not match actual output')
            if not isinstance(artifact.get('qc'), dict) or not isinstance(artifact['qc'].get('technical_pass'), bool):
                raise APIError('compositor_contract', 'Owner artifact must include actual renderer technical QC')
            verify_external_qc(artifact, path)
        else:
            if not adapted.get('storyboard') or not adapted.get('assets'):
                raise APIError('compositor_contract', 'Compositor adapter must return renderer storyboard/assets or RenderArtifact')
            board, _ = context.document(adapted['storyboard'])
            assets, base = context.document(adapted['assets'])
            for item in assets['assets']:
                item['uri'] = str(context.file(item['uri'], base=base))
    else:
        board = deepcopy(manifest.get('storyboard'))
        if board is None:
            raise APIError('source_missing', 'No storyboard is available for export', 409)
        assets = {'schema_version': '0.1', 'assets': [
            {**item, 'uri': str(context.verified_path(item['backend_asset_id'])[1])}
            for item in manifest['assets'] if item.get('kind') in ('image', 'video', 'audio')]}
    options = context.job['request'].get('options', {})
    typography = {'font_file': context.settings['font_file']} if context.settings['font_file'] else None
    if artifact is None:
        if any(shot.get('on_screen_text') for shot in board.get('shots', [])) and not typography:
            raise APIError('font_missing', 'Server font_file is required for text export', 409)
        context.progress('rendering', 'running')
        artifact = render_storyboard(storyboard=board, assets=assets, assets_base_dir=context.workdir, out_dir=context.workdir / 'render',
            timeout_s=max(1, context.job['timeout_s'] - 2), typography=typography,
            output=options.get('output'), loudness=options.get('loudness')).to_dict()
    asset = context.register(artifact['video_path'], metadata={'role': 'export', 'technical_qc': artifact['qc']})
    report = context.workdir / 'artifact.json'
    report.write_text(json.dumps(artifact), encoding='utf-8')
    report_asset = context.register(report, mime='application/json', metadata={'role': 'render_report'})
    passed = artifact['qc']['technical_pass']
    context.store.finish(context.job_id, context.lease, state='completed' if passed else 'blocked',
        error=None if passed else {'code': 'export_qc_failed', 'message': 'Renderer technical QC did not pass; inspect technical_qc and report_asset_id'},
        result={'asset_id': asset['id'], 'preview_url': asset['url'],
        'report_asset_id': report_asset['id'], 'technical_qc': artifact['qc'], 'version_id': context.job['base_version'],
        'acceptance': 'pending_core'})


WATCHDOG_MAX_ERRORS = 30          # consecutive failed checks (~30 s) = supervision lost


def should_stop(context, heartbeat, *, now=None):
    """Why this worker must stop now, or None (BE-038): its lease is gone or replaced (cancel, timeout,
    retry, recovery), or the supervisor heartbeat is stale."""
    state, lease = context.store.lease(context.job_id)
    if state in ('completed', 'failed', 'blocked'):
        return 'finished'
    if state != 'running' or lease != context.lease:
        return 'lease_lost'
    now = time.time() if now is None else now
    if not heartbeat.exists() or now - heartbeat.stat().st_mtime > 15:
        return 'supervisor_stale'
    return None


def _terminate_self():
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/PID', str(os.getpid()), '/T', '/F'], timeout=10,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        except (subprocess.TimeoutExpired, OSError):
            pass
    else:
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os._exit(125)


def watchdog(context, owner, done, *, terminate=_terminate_self, interval=1):
    heartbeat = context.store.root / (owner + '.heartbeat')
    errors = 0
    while not done.wait(interval):
        try:
            reason = should_stop(context, heartbeat)
            errors = 0
        except Exception as error:
            errors += 1
            reason = 'watchdog_unavailable' if errors >= WATCHDOG_MAX_ERRORS else None
            if reason is None:
                continue
            print(json.dumps({'watchdog': reason, 'error_type': type(error).__name__}), flush=True)
        if reason == 'finished':
            return
        if reason:
            print(json.dumps({'watchdog': reason}), flush=True)
            return terminate()


SECRET_ENV = ('FAL_KEY', 'UNFLAT_BACKEND_TOKEN', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'OPENROUTER_API_KEY',
              'GX10_TOKEN', 'GX10_URL')


def redact_diagnostic(error, limit=4000):
    """Worker log diagnostic through the shared Core scrub (BE-039): known secret values, bearer/key tokens
    and signed-URL queries are removed, plus every credential variable the worker was given."""
    text = str(error)
    for key in SECRET_ENV:
        value = os.environ.get(key)
        if value and len(value) >= 4:
            text = text.replace(value, '[REDACTED]')
    return str(scrub(text))[:limit]


def check_admitted_config(settings):
    """AG-006: the worker uses only the creative configuration bytes the service admitted."""
    from core.admission import AdmissionError, verify_admitted
    if not settings.get('creative_config_sha256'):
        raise AdmissionError('creative configuration was not admitted by the service')
    verify_admitted(settings['creative_config'], settings['creative_config_sha256'])


def main():
    parser = argparse.ArgumentParser()
    for name in ('root', 'job', 'lease', 'owner', 'settings'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    settings = json.loads(Path(args.settings).read_text(encoding='utf-8'))
    context = Context(args.root, args.job, args.lease, settings)
    if settings.get('creative_config'):
        from core.admission import AdmissionError
        try:
            check_admitted_config(settings)
        except (AdmissionError, OSError) as error:
            context.store.finish(args.job, args.lease, state='blocked', manifest=None,
                                 error={'code': 'config_not_admitted', 'message': str(error)[:300]})
            return
        os.environ['SLON_CREATIVE_CONFIG'] = str(Path(settings['creative_config']).resolve())
    done = threading.Event()
    threading.Thread(target=watchdog, args=(context, args.owner, done), daemon=True).start()
    try:
        {'generate': generated, 'ingest': generated, 'decompose': decomposed, 'export': exported,
         'semantic_repair': semantic_repaired}[context.job['kind']](context)
    except APIError as error:
        if not context.cancelled():
            manifest = None
            if context.job['kind'] == 'decompose':
                manifest = deepcopy(context.manifest)
                manifest['semantic'] = {'status': 'blocked', 'code': error.code}
            context.store.finish(args.job, args.lease, state='blocked', manifest=manifest,
                                 error={'code': error.code, 'message': error.message})
    except Exception as error:
        print(json.dumps({'error_type': type(error).__name__, 'detail': redact_diagnostic(error)}), flush=True)
        if not context.cancelled():
            manifest = None
            if context.job['kind'] == 'decompose':
                manifest = deepcopy(context.manifest)
                manifest['semantic'] = {'status': 'failed', 'code': 'adapter_failed'}
            context.store.finish(args.job, args.lease, state='failed',
                error={'code': 'adapter_failed', 'message': type(error).__name__}, manifest=manifest)
    finally:
        done.set()


if __name__ == '__main__':
    main()
