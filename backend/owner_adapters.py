"""Thin binding to Claude's actual decompose package; its algorithms remain owner-owned."""

from copy import deepcopy
import hashlib
from pathlib import Path
import shutil

from .store import APIError
from core.fileops import sha256_file


def _owner():
    try:
        import decompose
    except ImportError:
        raise APIError('decomposition_unavailable', 'Install/configure Claude decompose package before enabling this adapter', 409) from None
    return decompose


def decompose_local(*, source_video, source_sha256, workdir, metadata, progress, **kw):
    owner = _owner()
    directory = Path(workdir) / 'decomposition'
    progress('owner_decomposition', 'running', discoverer='local', paid_calls=0)
    # Explicit LocalDiscoverer: no FAL_KEY-driven switch to the owner's optional paid path.
    project = owner.decompose_video(source_video, directory, discoverer=owner.LocalDiscoverer(), max_side=960, previews=True)
    if project['source']['sha256'] != source_sha256:
        raise APIError('decomposition_contract', 'Owner project source hash mismatch')
    assets = []
    for path in sorted(directory.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(directory).as_posix()
        kind = 'mask' if path.suffix == '.npz' or relative.endswith('.rle.json') else 'layer_media'
        assets.append({'asset_id': 'owner-' + hashlib.sha256(relative.encode()).hexdigest()[:20],
                       'kind': kind, 'path': str(path), 'owner_path': relative})
    for step in project['decomposition'].get('trace', []):
        progress(step['name'], 'completed', duration_ms=step.get('duration_ms'), outputs=step.get('outputs', {}))
    return {'manifest': {'schema': 'unflat.backend.owner-binding/0.1',
        'source_sha256': source_sha256, 'fps': project['source']['fps'],
        'frame_count': project['source']['frame_count'], 'layers': project['layers'], 'assets': assets,
        'owner_schema': project['schema'], 'owner_version': owner.__version__, 'owner_project': project,
        'discovery_mode': 'local motion/saliency; not a claim of verified semantic identity',
        'work_canvas': project['canvas']}}


def decompose_export(*, context, manifest, workdir, progress, **kw):
    owner = _owner()
    editor = manifest.get('editor', {})
    if set(editor) - {'layer_edits', 'selected_layer_id', 'notes'}:
        raise APIError('frontend_export_unavailable', 'Native frontend graph needs its own export binding; owner ops are not a replacement', 409)
    native = deepcopy(manifest.get('semantic', {}).get('owner_manifest', {}).get('owner_project'))
    if not native or native.get('schema') != 'unflat.project/0.1':
        raise APIError('owner_project_missing', 'Export requires Claude source-bound unflat.project/0.1 decomposition', 409)
    if context.job['request'].get('options', {}).get('output'):
        raise APIError('owner_output_override_unavailable', 'Owner export currently fixes output to its source geometry', 409)
    directory = Path(workdir) / 'owner-project'
    directory.mkdir()
    for asset in manifest['assets']:
        relative = asset.get('owner_path')
        if not relative:
            continue
        target = (directory / relative).resolve()
        if not target.is_relative_to(directory.resolve()):
            raise APIError('unsafe_artifact', 'Owner media path escapes project directory')
        source = context.store.asset_path(context.project_id, asset['backend_asset_id'])
        if sha256_file(source) != asset['sha256']:
            raise APIError('asset_integrity', 'Stored decomposition asset changed')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    source = context.store.asset_path(context.project_id, manifest['source_asset_id'])
    source_hash = sha256_file(source)
    if source_hash != native['source']['sha256']:
        raise APIError('asset_integrity', 'Owner source video changed')
    native['source']['video_uri'] = str(source)
    native['source']['decompose_input_uri'] = str(source)
    for op in editor.get('layer_edits', []):
        op = deepcopy(op)
        if op.get('op') == 'replace':
            asset_id = op.pop('backend_asset_id', None)
            if not asset_id or 'asset_uri' in op:
                raise APIError('unsafe_replacement', 'Use registered backend_asset_id for replacement media, not a filesystem path')
            op['asset_uri'] = str(context.store.asset_path(context.project_id, asset_id))
        try:
            owner.edit(native, op)
        except ValueError:
            raise APIError('owner_edit_rejected', 'Owner rejected this operation or lock/target state', 409) from None
    progress('owner_compositing', 'running', owner_schema=native['schema'])
    summary = owner.export(directory, Path(workdir) / 'owner-export', project=native,
        font_file=context.settings['font_file'], loudness=context.job['request'].get('options', {}).get('loudness'),
        timeout_s=max(1, context.job['timeout_s'] - 2))
    if sha256_file(source) != source_hash:
        raise APIError('source_modified', 'Owner export modified immutable source')
    artifact = dict(summary['artifact'])
    # Backend certifies the full renderer QC of the delivered file, not RenderArtifact's convenience summary.
    report = Path(artifact['reports']['qc'])
    if report.stat().st_size > 4 * 1024 * 1024:
        raise APIError('compositor_contract', 'QC report exceeds bounded size', 409)
    import json
    artifact['qc'] = json.loads(report.read_text(encoding='utf-8'))
    return {'artifact': artifact}
