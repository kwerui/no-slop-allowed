from copy import deepcopy
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

from backend.http import Server
from backend.service import Service, TERMINAL
from backend.store import APIError, Store

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'outputs/semantic-demo/original.mp4'
SETTINGS = {'generation_callable': 'backend.tests.fixture_adapters:generation',
    'decomposition_callable': 'backend.tests.fixture_adapters:decompose',
    'generation_requires_paid': False, 'decomposition_requires_paid': False,
    'generation_resume_safe': True, 'decomposition_resume_safe': True, 'fixture': True}


class APITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='UNFLAT backend & spaces ')
        self.addCleanup(self.temporary.cleanup)
        self.service = Service(self.temporary.name, SETTINGS)
        self.service.start()
        self.server = Server(('127.0.0.1', 0), self.service)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        status, self.project = self.request('POST', '/api/projects', {'brief': {'text': 'Fixture product commercial', 'aspect': '16:9'}})
        self.assertEqual(status, 201)
        self.pid = self.project['id']
        self.path = '/api/projects/' + self.pid

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.service.close()

    def request(self, method, path, body=None, headers=None, *, raw=False):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=15)
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers = {'Content-Type': 'application/json', **(headers or {})}
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data, status, received_headers = response.read(), response.status, dict(response.getheaders())
        connection.close()
        if raw:
            return status, data, received_headers
        return status, json.loads(data) if data else None

    def wait(self, job_id, timeout=20):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            _, job = self.request('GET', '/api/jobs/' + job_id)
            if job['state'] in TERMINAL:
                if job['state'] == 'failed':
                    logs = list((self.service.root / 'jobs' / job_id).glob('worker-*.log'))
                    job['_fixture_diagnostics'] = [path.read_text(encoding='utf-8', errors='replace') for path in logs]
                return job
            time.sleep(.05)
        self.fail('Job did not finish: ' + job_id)

    def generate(self):
        status, job = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'timeout_s': 30})
        self.assertEqual(status, 202)
        generation = self.wait(job['id'])
        self.assertEqual(generation['state'], 'completed', generation)
        decomposition = self.wait(generation['result']['decomposition_job_id'])
        self.assertEqual(decomposition['state'], 'completed', decomposition)
        return generation, decomposition

    def test_full_generation_decomposition_save_load_restore_export(self):
        generation, decomposition = self.generate()
        _, version = self.request('GET', self.path + '/manifest')
        self.assertEqual(version['manifest']['semantic']['status'], 'ready')
        self.assertTrue(version['manifest']['semantic']['fixture'])
        self.assertEqual(len(version['manifest']['layers']), 1)
        _, layers = self.request('GET', self.path + '/layers')
        mask = next(asset for asset in layers['assets'] if asset['kind'] == 'mask')
        _, mask_bytes, _ = self.request('GET', mask['uri'], raw=True)
        self.assertEqual(hashlib.sha256(mask_bytes).hexdigest(), mask['sha256'])
        changed = deepcopy(version['manifest'])
        changed['editor'] = {'selected_layer_id': 'fixture-product', 'notes': 'Saved by fixture editor'}
        changed['storyboard']['shots'][0]['duration_s'] = .5
        changed['storyboard']['duration_s'] = .5
        status, saved = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': changed})
        self.assertEqual(status, 201)
        _, loaded = self.request('GET', self.path + '/manifest')
        self.assertEqual(loaded['manifest'], changed)
        _, history = self.request('GET', self.path + '/versions')
        self.assertEqual(len(history['versions']), 4)
        status, export = self.request('POST', self.path + '/jobs', {'kind': 'export', 'base_version': saved['id'], 'timeout_s': 30})
        self.assertEqual(status, 202)
        exported = self.wait(export['id'])
        self.assertEqual(exported['state'], 'completed', exported)
        self.assertTrue(exported['result']['technical_qc']['technical_pass'])
        self.assertEqual(exported['result']['acceptance'], 'pending_core')
        status, media, headers = self.request('GET', exported['result']['preview_url'], headers={'Range': 'bytes=0-31'}, raw=True)
        self.assertEqual(status, 206)
        self.assertEqual(len(media), 32)
        self.assertIn('Content-Range', headers)
        status, restored = self.request('POST', self.path + '/versions/' + version['id'] + '/restore', {'base_version': saved['id']})
        self.assertEqual(status, 201)
        self.assertEqual(restored['manifest'], version['manifest'])
        self.assertNotEqual(restored['id'], version['id'])

    def test_uploaded_real_media_ingest_automatically_requests_decomposition(self):
        payload = FIXTURE.read_bytes()
        status, asset = self.request('POST', self.path + '/assets?filename=reference.mp4', payload, {'Content-Type': 'video/mp4'})
        self.assertEqual(status, 201)
        self.assertEqual(asset['sha256'], hashlib.sha256(payload).hexdigest())
        status, job = self.request('POST', self.path + '/jobs', {'kind': 'ingest', 'source_asset_id': asset['id'], 'timeout_s': 30})
        self.assertEqual(status, 202)
        imported = self.wait(job['id'])
        self.assertEqual(imported['state'], 'completed', imported)
        self.assertEqual(self.wait(imported['result']['decomposition_job_id'])['state'], 'completed')

    def test_missing_decomposition_keeps_video_and_reports_blocker(self):
        self.service.settings['decomposition_callable'] = None
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'timeout_s': 30})
        generated = self.wait(job['id'])
        child = self.wait(generated['result']['decomposition_job_id'])
        self.assertEqual(child['state'], 'blocked', child)
        self.assertEqual(child['error']['code'], 'decomposition_unavailable')
        _, version = self.request('GET', self.path + '/manifest')
        self.assertEqual(version['manifest']['semantic']['status'], 'blocked')
        self.assertEqual(self.request('GET', generated['result']['preview_url'], raw=True)[0], 200)

    def test_live_disabled_despite_environment_or_request(self):
        self.service.settings['generation_requires_paid'] = True
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'generate'})
        self.assertEqual(self.wait(job['id'])['error']['code'], 'paid_not_authorized')
        status, _ = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'allow_paid': True})
        self.assertEqual(status, 400)

    def test_native_editor_graph_round_trips_without_a_second_schema(self):
        _, version = self.request('GET', self.path + '/manifest')
        native = {'schema': 'unflat.editor/1', 'id': 'round-trip', 'width': 96, 'height': 64, 'fps': 12,
                  'assets': [], 'layers': [], 'customOwnerField': {'kept': True}}
        status, _ = self.request('PUT', self.path + '/editor', {'base_version': version['id'], 'project': native})
        self.assertEqual(status, 201)
        _, loaded = self.request('GET', self.path + '/editor')
        self.assertEqual(loaded['project'], native)
        self.assertEqual(self.request('GET', '/api/client.js', raw=True)[0], 200)

    def test_edit_during_generation_is_not_overwritten_and_idempotency_survives_versions(self):
        self.service.settings['generation_callable'] = 'backend.tests.fixture_adapters:delayed_generation'
        request = {'kind': 'generate', 'timeout_s': 30}
        _, job = self.request('POST', self.path + '/jobs', request, {'Idempotency-Key': 'generation-once'})
        _, version = self.request('GET', self.path + '/manifest')
        version['manifest']['editor'] = {'notes': 'Concurrent editor save'}
        _, saved = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': version['manifest']})
        generated = self.wait(job['id'])
        self.assertFalse(generated['result']['activated'])
        self.wait(generated['result']['decomposition_job_id'])
        _, current = self.request('GET', self.path + '/manifest')
        self.assertEqual(current['id'], saved['id'])
        _, duplicate = self.request('POST', self.path + '/jobs', request, {'Idempotency-Key': 'generation-once'})
        self.assertEqual(duplicate['id'], job['id'])

    def test_auth_and_nonfinite_json(self):
        self.server.token = 'fixture-authentication'
        self.assertEqual(self.request('GET', '/api/health')[0], 401)
        self.assertEqual(self.request('GET', '/api/health', headers={'Authorization': 'Bearer fixture-authentication'})[0], 200)
        self.server.token = None
        self.assertEqual(self.request('POST', '/api/projects', b'{"brief":{"text":"fixture","duration":NaN}}', {'Content-Type': 'application/json'})[0], 400)

    def test_cancellation_and_timeout(self):
        self.service.settings['generation_callable'] = 'backend.tests.fixture_adapters:slow'
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'timeout_s': 30})
        until = time.monotonic() + 5
        while time.monotonic() < until:
            _, events = self.request('GET', '/api/jobs/' + job['id'] + '/events')
            if any(event['stage'] == 'fixture_child' for event in events['events']):
                break
            time.sleep(.05)
        self.assertTrue(any(event['stage'] == 'fixture_child' for event in events['events']))
        child_pid = next(event['data']['pid'] for event in events['events'] if event['stage'] == 'fixture_child')
        self.assertEqual(self.request('POST', '/api/jobs/' + job['id'] + '/cancel', {})[1]['state'], 'cancelled')
        if os.name == 'nt':
            import ctypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x100000, False, child_pid)  # SYNCHRONIZE
            if handle:
                kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
                kernel.CloseHandle.argtypes = [ctypes.c_void_p]
                try:
                    self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0)
                finally:
                    kernel.CloseHandle(handle)
        _, timed = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'timeout_s': .5})
        self.assertEqual(self.wait(timed['id'])['state'], 'timed_out')

    def test_version_conflicts_and_immutable_source(self):
        _, version = self.request('GET', self.path + '/manifest')
        changed = deepcopy(version['manifest'])
        changed['editor'] = {'notes': 'one'}
        status, _ = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': changed})
        self.assertEqual(status, 201)
        self.assertEqual(self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': changed})[0], 409)
        _, current = self.request('GET', self.path + '/manifest')
        current['manifest']['layers'] = [{'layer_id': 'fabricated'}]
        self.assertEqual(self.request('PUT', self.path + '/manifest', {'base_version': current['id'], 'manifest': current['manifest']})[0], 409)

    def test_idempotency_errors_and_event_cursor(self):
        self.service.settings['generation_callable'] = 'backend.tests.fixture_adapters:failure'
        request = {'kind': 'generate'}
        _, first = self.request('POST', self.path + '/jobs', request, {'Idempotency-Key': 'same'})
        self.assertEqual(self.wait(first['id'])['state'], 'failed')
        _, second = self.request('POST', self.path + '/jobs', request, {'Idempotency-Key': 'same'})
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(self.request('POST', self.path + '/jobs', {'kind': 'export'}, {'Idempotency-Key': 'same'})[0], 409)
        _, events = self.request('GET', '/api/jobs/' + first['id'] + '/events')
        self.assertEqual(self.request('GET', '/api/jobs/' + first['id'] + '/events?after=' + str(events['next_cursor']))[1]['events'], [])

    def test_origin_asset_isolation_ranges_and_limits(self):
        self.assertEqual(self.request('GET', '/api/projects', headers={'Origin': 'https://untrusted.invalid'})[0], 403)
        self.assertEqual(self.request('GET', '/api/projects', headers={'Host': 'untrusted.invalid'})[0], 403)
        _, asset = self.request('POST', self.path + '/assets?filename=reference.mp4', FIXTURE.read_bytes(), {'Content-Type': 'video/mp4'})
        _, other = self.request('POST', '/api/projects', {'brief': {'text': 'Other project'}})
        self.assertEqual(self.request('GET', '/api/projects/' + other['id'] + '/assets/' + asset['id'] + '/media', raw=True)[0], 404)
        self.assertEqual(self.request('GET', asset['url'], headers={'Range': 'bytes=999999-'}, raw=True)[0], 416)
        self.assertEqual(self.request('GET', '/api/projects/../state.sqlite3', raw=True)[0], 404)
        self.service.settings['max_upload_bytes'] = 2
        self.assertEqual(self.request('POST', self.path + '/assets', b'oversized')[0], 413)

    def test_layer_edits_are_not_silently_ignored(self):
        self.service.settings['compositor_callable'] = None   # owner layer edits with no layer compositor
        self.generate()
        _, version = self.request('GET', self.path + '/manifest')
        version['manifest']['editor'] = {'layer_edits': [{'layer_id': 'fixture-product', 'op': 'replace_background'}]}
        _, saved = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': version['manifest']})
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'export', 'base_version': saved['id'], 'timeout_s': 30})
        blocked = self.wait(job['id'])
        self.assertEqual(blocked['error']['code'], 'compositor_unavailable')

    def test_decomposition_source_binding_is_verified(self):
        self.service.settings['decomposition_callable'] = 'backend.tests.fixture_adapters:mismatch'
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'timeout_s': 30})
        generated = self.wait(job['id'])
        child = self.wait(generated['result']['decomposition_job_id'])
        self.assertEqual(child['error']['code'], 'decomposition_contract')

    def test_decomposition_paid_gate_updates_manifest_without_losing_preview(self):
        self.service.settings['decomposition_requires_paid'] = True
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'generate', 'timeout_s': 30})
        generated = self.wait(job['id'])
        child = self.wait(generated['result']['decomposition_job_id'])
        self.assertEqual(child['error']['code'], 'paid_not_authorized')
        _, version = self.request('GET', self.path + '/manifest')
        self.assertEqual(version['manifest']['semantic']['status'], 'blocked')
        self.assertTrue(version['manifest']['preview_asset_id'])

    def test_ingested_source_audio_reaches_existing_renderer(self):
        from rendering.fixtures.make_fixtures import _ff
        target = Path(self.temporary.name) / 'audio-fixture.mp4'
        _ff(['-i', str(FIXTURE), '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
             '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-t', '1', str(target)])
        _, asset = self.request('POST', self.path + '/assets?filename=audio-fixture.mp4', target.read_bytes(), {'Content-Type': 'video/mp4'})
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'ingest', 'source_asset_id': asset['id'], 'timeout_s': 30})
        ingested = self.wait(job['id'])
        self.assertEqual(ingested['state'], 'completed', ingested)
        self.wait(ingested['result']['decomposition_job_id'])
        _, export = self.request('POST', self.path + '/jobs', {'kind': 'export', 'timeout_s': 30})
        exported = self.wait(export['id'])
        self.assertEqual(exported['state'], 'completed', exported)
        self.assertTrue(exported['result']['technical_qc']['technical_pass'])
        from backend.adapters import media_info
        output = self.service.store.asset_path(self.pid, exported['result']['asset_id'])
        self.assertTrue(media_info(output)['has_audio'])

    def test_failed_qc_keeps_review_media_but_does_not_report_success(self):
        from rendering.fixtures.make_fixtures import _ff
        target = Path(self.temporary.name) / 'silent-audio-fixture.mp4'
        _ff(['-i', str(FIXTURE), '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
             '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-t', '1', str(target)])
        _, asset = self.request('POST', self.path + '/assets?filename=silent-audio-fixture.mp4', target.read_bytes(), {'Content-Type': 'video/mp4'})
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'ingest', 'source_asset_id': asset['id'], 'timeout_s': 30})
        ingested = self.wait(job['id'])
        self.wait(ingested['result']['decomposition_job_id'])
        _, export = self.request('POST', self.path + '/jobs', {'kind': 'export', 'timeout_s': 30})
        blocked = self.wait(export['id'])
        self.assertEqual(blocked['state'], 'blocked')
        self.assertEqual(blocked['error']['code'], 'export_qc_failed')
        self.assertFalse(blocked['result']['technical_qc']['technical_pass'])
        self.assertEqual(self.request('GET', blocked['result']['preview_url'], raw=True)[0], 200)

    def test_existing_semantic_apply_then_existing_renderer(self):
        self.service.settings['compositor_callable'] = 'backend.tests.fixture_adapters:compose'
        self.generate()
        _, version = self.request('GET', self.path + '/manifest')
        version['manifest']['editor'] = {'layer_edits': [{'layer_id': 'fixture-product', 'op': 'fixture_background'}]}
        _, saved = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': version['manifest']})
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'export', 'base_version': saved['id'], 'timeout_s': 30})
        result = self.wait(job['id'])
        self.assertEqual(result['state'], 'completed', result)
        self.assertTrue(result['result']['technical_qc']['technical_pass'])


class PersistenceTests(unittest.TestCase):
    def test_second_instance_cannot_recover_an_active_service(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = Service(directory), Service(directory)
            first.start()
            try:
                with self.assertRaises(APIError) as caught:
                    second.start()
                self.assertEqual(caught.exception.code, 'service_already_running')
            finally:
                first.close()
    def test_restart_marks_interrupted_and_retains_history(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            project = store.create_project({'text': 'Persistent fixture'})
            job_id = store.enqueue(project['id'], {'kind': 'generate', 'timeout_s': 10})
            lease = store.claim(job_id)
            restarted = Store(directory)
            self.assertEqual(restarted.recover(), [job_id])
            self.assertEqual(restarted.job(job_id)['state'], 'interrupted')
            self.assertEqual(len(restarted.versions(project['id'])), 1)
            with self.assertRaises(APIError):
                restarted.finish(job_id, lease, result={'stale': True})

    def test_paid_recovery_requires_provider_reconciliation(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(directory)
            project = service.store.create_project({'text': 'Fixture'})
            job_id = service.store.enqueue(project['id'], {'kind': 'generate'})
            service.store.claim(job_id)
            service.store.stop(job_id, 'interrupted', 'service_restarted')
            with self.assertRaises(APIError) as caught:
                service.retry(job_id)
            self.assertEqual(caught.exception.code, 'reconciliation_required')


if __name__ == '__main__':
    unittest.main()
