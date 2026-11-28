"""Offline HTTP smoke on an existing real video: ingest -> save -> renderer export.

Missing decomposition is reported, never replaced by synthetic masks on the source.
"""

import argparse
import hashlib
import http.client
import json
from pathlib import Path
import threading
import time

from .adapters import media_info
from .http import Server
from .service import Service, TERMINAL


def run(source, root, *, mute=False, owner_local=False):
    source = Path(source).resolve()
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    service = Service(root, {'decomposition_callable': 'backend.owner_adapters:decompose_local',
                             'decomposition_requires_paid': False, 'compositor_callable': 'backend.owner_adapters:decompose_export',
                             'decomposition_resume_safe': True} if owner_local else None)
    service.start()
    server = Server(('127.0.0.1', 0), service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=60)
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers = {'Content-Type': 'application/json', **(headers or {})}
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        value = json.loads(response.read())
        connection.close()
        if response.status >= 400:
            raise RuntimeError(value)
        return value

    def wait(job_id):
        end = time.monotonic() + 120
        while time.monotonic() < end:
            job = request('GET', '/api/jobs/' + job_id)
            if job['state'] in TERMINAL:
                return job
            time.sleep(.1)
        raise TimeoutError('Smoke job timed out')

    try:
        project = request('POST', '/api/projects', {'brief': {'text': 'Existing filmed media backend smoke; no AI generation'}})
        endpoint = '/api/projects/' + project['id']
        asset = request('POST', endpoint + '/assets?filename=existing-video.mp4', source.read_bytes(), {'Content-Type': 'video/mp4'})
        job = request('POST', endpoint + '/jobs', {'kind': 'ingest', 'source_asset_id': asset['id'], 'timeout_s': 60})
        ingested = wait(job['id'])
        if ingested['state'] != 'completed':
            raise RuntimeError(ingested)
        decomposition = wait(ingested['result']['decomposition_job_id'])
        version = request('GET', endpoint + '/manifest')
        seconds = min(.5, float(media_info(source)['duration_s']))
        version['manifest']['storyboard']['shots'][0]['duration_s'] = seconds
        version['manifest']['storyboard']['duration_s'] = seconds
        if mute:
            version['manifest']['storyboard']['audio'] = {'on_missing': 'silence'}
        version['manifest']['editor'] = {'notes': 'Real existing clip, explicit trim, no semantic transformations'}
        saved = request('PUT', endpoint + '/manifest', {'base_version': version['id'], 'manifest': version['manifest']})
        export = request('POST', endpoint + '/jobs', {'kind': 'export', 'base_version': saved['id'], 'timeout_s': 60})
        exported = wait(export['id'])
        if exported['state'] != 'completed':
            raise RuntimeError(exported)
        final = service.store.asset_path(project['id'], exported['result']['asset_id'])
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
        report = {'source_name': source.name, 'source_sha256': original_hash, 'source_unchanged': True,
            'project_id': project['id'], 'saved_version': saved['id'], 'generation_performed': False,
            'decomposition_state': decomposition['state'], 'decomposition_error': decomposition['error'],
            'synthetic_masks_used': False, 'output': str(final), 'output_sha256': hashlib.sha256(final.read_bytes()).hexdigest(),
            'owner_local': owner_local, 'layers': len(version['manifest']['layers']),
            'audio_policy': 'explicit_silence' if mute else 'preserve_source_audio',
            'output_metadata': media_info(final), 'technical_qc': exported['result']['technical_qc'],
            'paid_calls': 0, 'quality_acceptance': 'pending_core', 'events': len(service.store.events(export['id']))}
        (service.root / 'smoke-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        return report
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        service.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--mute', action='store_true', help='Explicitly request a silent AAC output; source stays immutable')
    parser.add_argument('--owner-local', action='store_true', help='Invoke the installed owner LocalDiscoverer; never a paid model')
    args = parser.parse_args()
    result = run(args.source, args.root, mute=args.mute, owner_local=args.owner_local)
    print(json.dumps({'project_id': result['project_id'], 'output': result['output'],
                      'technical_pass': result['technical_qc']['technical_pass'],
                      'decomposition_state': result['decomposition_state'], 'paid_calls': 0}))


if __name__ == '__main__':
    main()
