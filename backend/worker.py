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

from .adapters import invoke, media_info
from .store import APIError, Store


class Context:
    def __init__(self, root, job_id, lease, settings):
        self.store = Store(root, initialize=False)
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

    def references(self):
        return [{'asset_id': asset['id'], 'path': str(self.store.asset_path(self.project_id, asset['id'])),
                 'sha256': asset['sha256'], 'mime': asset['mime'], 'name': asset['name']}
                for asset in self.store.assets(self.project_id) if asset['metadata'].get('role') == 'reference']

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


def generated(context):
    context.progress(context.job['kind'], 'running', fixture=context.settings['fixture'])
    if context.job['kind'] == 'ingest':
        source_id = context.job['request'].get('source_asset_id')
        if not source_id:
            raise APIError('source_missing', 'ingest requires a registered source_asset_id')
        output = {'video_path': str(context.store.asset_path(context.project_id, source_id)),
                  'provenance': {'generator': 'existing_media_ingest', 'generation_performed': False}}
    else:
        output = invoke(context.settings['generation_callable'], context=context)
    video = context.file(output['video_path'])
    metadata = media_info(video)
    if not metadata.get('has_video') or not metadata.get('duration_s'):
        raise APIError('invalid_generated_media', 'Generation returned no valid video')
    asset = context.register(video, metadata={**metadata, 'role': 'source', 'fixture': context.settings['fixture']})
    manifest = deepcopy(context.manifest)
    manifest.update(source_asset_id=asset['id'], preview_asset_id=asset['id'], layers=[],
                    semantic={'status': 'pending'}, editor={},
                    provenance={**output.get('provenance', {}), 'fixture': context.settings['fixture'],
                                'generation_job_id': context.job_id})
    manifest['assets'] = [context.media_entry(asset, 'video', extra=metadata)]
    manifest['storyboard'] = {'schema_version': '0.1', 'brief_id': context.project_id,
        'storyboard_id': context.job_id, 'duration_s': metadata['duration_s'],
        'output': {'width': metadata['width'], 'height': metadata['height'], 'fps': metadata['fps']},
        'shots': [{'shot_id': 'generated-cut', 'asset_id': asset['id'], 'duration_s': metadata['duration_s']}],
        'audio': {'on_missing': 'silence'}}
    if metadata.get('has_audio'):
        audio_id = asset['id'] + '-source-audio'
        manifest['assets'].append(context.media_entry(asset, 'audio', asset_id=audio_id))
        manifest['storyboard']['audio']['music'] = {'asset_id': audio_id, 'gain_db': 0, 'loop': False,
                                                   'fade_in_s': 0, 'fade_out_s': 0}
    # Preserve the creative owner's actual storyboard/assets when supplied; otherwise expose the
    # already-generated cut as one editable clip, not an invented shot/concept plan.
    if output.get('storyboard_path') and output.get('assets_path'):
        board, _ = context.document(output['storyboard_path'])
        assets, base = context.document(output['assets_path'])
        entries = []
        for item in assets['assets']:
            path = context.file(item['uri'], base=base)
            if hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
                raise APIError('asset_integrity', 'Creative manifest hash mismatch')
            registered = context.register(path, metadata={'role': 'generation_asset', 'owner_asset_id': item['asset_id']})
            entries.append({**item, 'backend_asset_id': registered['id'], 'uri': registered['url']})
        manifest.update(storyboard=board, assets=entries)
    if output.get('trace_path'):
        trace = context.register(output['trace_path'], mime='application/json', metadata={'role': 'trace'})
        manifest['trace_asset_id'] = trace['id']
    context.store.finish(context.job_id, context.lease, manifest=manifest,
                         result={'source_asset_id': asset['id'], 'preview_url': asset['url']})


def decomposed(context):
    source_id = context.job['request'].get('source_asset_id') or context.manifest.get('source_asset_id')
    if not source_id:
        raise APIError('source_missing', 'No generated source video is available', 409)
    source = context.store.asset(context.project_id, source_id)
    path = context.store.asset_path(context.project_id, source_id)
    if hashlib.sha256(path.read_bytes()).hexdigest() != source['sha256']:
        raise APIError('asset_integrity', 'Source video no longer matches its registered SHA-256')
    metadata = media_info(path)
    context.progress('decomposition', 'running', fixture=context.settings['fixture'])
    if not context.settings['decomposition_callable']:
        raise APIError('decomposition_unavailable', 'Claude automatic decomposition callable/contract is not configured', 409)
    output = invoke(context.settings['decomposition_callable'], source_video=path,
        source_sha256=source['sha256'], workdir=context.workdir, metadata=metadata,
        progress=context.progress, cancelled=context.cancelled, context=context)
    if hashlib.sha256(path.read_bytes()).hexdigest() != source['sha256']:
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
    manifest['assets'] += owner_assets
    manifest['layers'] = document['layers']
    manifest['semantic'] = {'status': 'ready', 'fixture': context.settings['fixture'],
        'adapter': context.settings['decomposition_callable'], 'owner_manifest': document}
    context.store.finish(context.job_id, context.lease, manifest=manifest,
                         result={'layers': len(ids), 'source_asset_id': source_id})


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
        adapted = invoke(context.settings['compositor_callable'], context=context,
                         manifest=deepcopy(manifest), workdir=context.workdir,
                         progress=context.progress, cancelled=context.cancelled)
        if adapted.get('artifact'):
            artifact = adapted['artifact']
            path = context.file(artifact.get('video_path'))
            if hashlib.sha256(path.read_bytes()).hexdigest() != artifact.get('sha256'):
                raise APIError('compositor_integrity', 'Owner renderer artifact SHA-256 does not match actual output')
            if not isinstance(artifact.get('qc'), dict) or not isinstance(artifact['qc'].get('technical_pass'), bool):
                raise APIError('compositor_contract', 'Owner artifact must include actual renderer technical QC')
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
            {**item, 'uri': str(context.store.asset_path(context.project_id, item['backend_asset_id']))}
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


def watchdog(context, owner, done):
    heartbeat = context.store.root / (owner + '.heartbeat')
    while not done.wait(1):
        try:
            state = context.store.job(context.job_id)['state']
            if state in ('completed', 'failed', 'blocked'):
                return
            stale = not heartbeat.exists() or time.time() - heartbeat.stat().st_mtime > 15
            if state not in ('running', 'queued') or stale:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(os.getpid()), '/T', '/F'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    os.killpg(os.getpgrp(), signal.SIGKILL)
                os._exit(125)
        except Exception:
            continue


def main():
    parser = argparse.ArgumentParser()
    for name in ('root', 'job', 'lease', 'owner', 'settings'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    settings = json.loads(Path(args.settings).read_text(encoding='utf-8'))
    context = Context(args.root, args.job, args.lease, settings)
    if settings.get('creative_config'):
        os.environ['SLON_CREATIVE_CONFIG'] = str(Path(settings['creative_config']).resolve())
    done = threading.Event()
    threading.Thread(target=watchdog, args=(context, args.owner, done), daemon=True).start()
    try:
        {'generate': generated, 'ingest': generated, 'decompose': decomposed, 'export': exported}[context.job['kind']](context)
    except APIError as error:
        if not context.cancelled():
            manifest = None
            if context.job['kind'] == 'decompose':
                manifest = deepcopy(context.manifest)
                manifest['semantic'] = {'status': 'blocked', 'code': error.code}
            context.store.finish(args.job, args.lease, state='blocked', manifest=manifest,
                                 error={'code': error.code, 'message': error.message})
    except Exception as error:
        diagnostic = str(error)
        for key in ('FAL_KEY', 'UNFLAT_BACKEND_TOKEN', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY'):
            if os.environ.get(key):
                diagnostic = diagnostic.replace(os.environ[key], '[REDACTED]')
        print(json.dumps({'error_type': type(error).__name__, 'detail': diagnostic[:4000]}), flush=True)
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
