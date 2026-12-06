"""Local job supervision. Worker process groups bound cancellation and timeout."""

import json
import hashlib
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from .store import APIError, Store, encode, uid


DEFAULTS = {'generation_callable': 'backend.adapters:core_generation', 'generation_requires_paid': True,
            # Editable semantic layers are local and unpaid by default (owner LocalDiscoverer; no FAL path).
            'decomposition_callable': 'backend.owner_adapters:decompose_local', 'decomposition_requires_paid': False,
            'compositor_callable': 'rendering.editor_adapter:compose', 'allow_paid': False, 'budget_usd': None,
            'approval_id': None, 'generation_resume_safe': False, 'decomposition_resume_safe': True,
            'max_workers': 1, 'max_timeout_s': 900, 'font_file': None,
            'allowed_origins': ['http://127.0.0.1:4173', 'http://localhost:4173', 'http://127.0.0.1:5173'],
            'max_upload_bytes': 50 * 1024 * 1024, 'project_quota_bytes': 512 * 1024 * 1024,
            'fixture': False, 'creative_config': None,
            # paid Core runs (BE-001/002/008): route, per-job cap and request bound; all optional when unpaid
            'planning_model': None, 'planning_endpoint': None, 'max_requests': None, 'max_call_usd': None,
            'max_job_usd': None, 'uploads_authorized': False}
# Only these parent variables reach a worker; provider credentials only when paid work is enabled (BE-009).
WORKER_ENV = ('PATH', 'PATHEXT', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'TMPDIR', 'HOME',
              'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMDATA', 'LANG', 'LC_ALL', 'TZ', 'VIRTUAL_ENV',
              'PYTHONPATH', 'PYTHONIOENCODING', 'SLON_CREATIVE_CONFIG', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE')
PAID_ENV = ('FAL_KEY', 'ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'OPENROUTER_API_KEY', 'GX10_URL')
KILL_TIMEOUT_S = 10
TERMINAL = {'completed', 'failed', 'blocked', 'cancelled', 'timed_out', 'interrupted'}



# BE-030: native unflat.editor/1 export composes the job's immutable base version through B's renderer adapter
# (`rendering.editor_adapter:compose(*, context, manifest, workdir, progress, cancelled)`). It stays unavailable
# until an adapter is integrated AND verified; add its exact reference here only with that verification.
# Registered by Agent A after reviewing B checkpoint 065cfb3 (rendering/NATIVE_EDITOR.md): real local pixels,
# audio normalization, exact copy, source-hash recheck, parent immutability, cancellation, unsupported-layer
# rejection and the real Backend worker with file-bound QC (rendering/tests/test_editor_adapter.py), plus the
# public API path in backend/tests/test_native_export_registration.py. Export stays pending Core acceptance.
JOB_KINDS = ('generate', 'ingest', 'decompose', 'export', 'semantic_repair')
VERIFIED_NATIVE_COMPOSITORS: tuple[str, ...] = ('rendering.editor_adapter:compose',)
SERVER_FONT_SUFFIXES = ('.ttf', '.otf', '.ttc')

class Service:
    def __init__(self, root, settings=None):
        supplied = settings or {}
        if set(supplied) - set(DEFAULTS):
            raise APIError('invalid_settings', 'Unknown backend setting')
        self.settings = {**DEFAULTS, **supplied}
        for name in ('max_workers', 'max_timeout_s', 'max_upload_bytes', 'project_quota_bytes'):
            if isinstance(self.settings[name], bool) or not isinstance(self.settings[name], (int, float)) or not math.isfinite(self.settings[name]) or self.settings[name] <= 0:
                raise APIError('invalid_settings', f'{name} must be positive')
        if not isinstance(self.settings['max_workers'], int) or self.settings['max_workers'] > 8:
            raise APIError('invalid_settings', 'max_workers must be an integer in [1,8]')
        for name in ('allow_paid', 'fixture', 'generation_requires_paid', 'decomposition_requires_paid',
                     'generation_resume_safe', 'decomposition_resume_safe', 'uploads_authorized'):
            if not isinstance(self.settings[name], bool):
                raise APIError('invalid_settings', f'{name} must be a boolean')
        if self.settings['allow_paid']:
            budget = self.settings['budget_usd']
            if isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget <= 0 or not isinstance(self.settings['approval_id'], str) or not self.settings['approval_id'].strip():
                raise APIError('paid_not_authorized', 'Enabled live mode requires a positive approved budget and approval_id')
            requests = self.settings['max_requests']
            if isinstance(requests, bool) or not isinstance(requests, int) or requests <= 0:
                raise APIError('paid_not_authorized', 'Enabled live mode requires max_requests (a bounded number of billable requests)')
            for name in ('max_call_usd', 'max_job_usd'):
                value = self.settings[name]
                if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                          or not math.isfinite(value) or value <= 0):
                    raise APIError('invalid_settings', f'{name} must be a positive number')
        for name in ('planning_model', 'planning_endpoint'):
            if self.settings[name] is not None and (not isinstance(self.settings[name], str) or not self.settings[name].strip()):
                raise APIError('invalid_settings', f'{name} must be a non-empty string')
        for name in ('generation_callable', 'decomposition_callable', 'compositor_callable'):
            value = self.settings[name]
            if value is not None and (not isinstance(value, str) or ':' not in value):
                raise APIError('invalid_settings', 'Callables are server-configured module:function references')
        if self.settings['font_file'] is None and self.settings['compositor_callable'] in VERIFIED_NATIVE_COMPOSITORS:
            # The verified compositor needs a real server font; use the one Creative renders with when present.
            from creative import _font
            explicit = 'font_file' in supplied or 'compositor_callable' in supplied
            self.settings['font_file'] = None if explicit else _font()
        font = self.settings['font_file']
        if font is not None and (not isinstance(font, str) or Path(font).suffix.lower() not in SERVER_FONT_SUFFIXES
                                 or not Path(font).is_file()):
            raise APIError('invalid_settings', 'font_file must be an existing server .ttf/.otf/.ttc file')
        # AG-006/CR-006/CR-031: admit the approved creative configuration once; workers refuse other bytes.
        self.creative_admission = None
        if self.settings['creative_config'] is not None:
            from core.admission import AdmissionError, admit_creative_config
            try:
                self.creative_admission = admit_creative_config(self.settings['creative_config'])
            except AdmissionError as error:
                raise APIError('invalid_settings', f'creative_config: {error}') from error
        self.store = Store(root)
        self.store.quota_bytes = self.settings['project_quota_bytes']
        self.root = self.store.root
        self.owner = uid('service')
        self.running = {}
        self.supervision_errors = []
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.thread = None
        self.guard = None

    def start(self):
        self.guard = (self.root / 'service.lock').open('a+b')
        if self.guard.tell() == 0:
            self.guard.write(b'0')
            self.guard.flush()
        self.guard.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.guard.close()
            raise APIError('service_already_running', 'One backend instance may own a state directory', 409) from None
        self.store.recover(ambiguous=self._needs_paid)  # no automatic replay of potentially paid work (BE-028)
        self.store.reconcile_storage()                   # stale reservations, orphan files (BE-021)
        (self.root / (self.owner + '.heartbeat')).touch()
        self.thread = threading.Thread(target=self._loop, name='backend-supervisor', daemon=True)
        self.thread.start()

    def close(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=10)
        with self.lock:
            for job_id, (process, _, log) in list(self.running.items()):
                self.store.stop(job_id, 'interrupted', 'service_stopped')
                self._kill(process)
                log.close()
            self.running.clear()
        if self.guard:
            self.guard.close()
        (self.root / (self.owner + '.heartbeat')).unlink(missing_ok=True)

    def submit(self, project_id, request, *, key=None):
        if not isinstance(request, dict) or set(request) - {'kind', 'base_version', 'source_asset_id', 'timeout_s', 'options'}:
            raise APIError('invalid_job', 'Unknown request fields; adapters and paths are server-owned')
        if request.get('kind') not in JOB_KINDS:
            raise APIError('invalid_job', 'kind must be generate, ingest, decompose, export or semantic_repair')
        timeout = request.get('timeout_s', 360)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= self.settings['max_timeout_s']:
            raise APIError('invalid_timeout', 'timeout_s exceeds the configured limit')
        project = self.store.project(project_id)
        base = request.get('base_version', project['current_version'])
        self.store.version(project_id, base)
        if request.get('source_asset_id'):
            self.store.asset(project_id, request['source_asset_id'])
        if request['kind'] == 'semantic_repair':
            self._check_semantic_repair(project_id, base, request)
        elif not isinstance(request.get('options', {}), dict) or set(request.get('options', {})) - {'output', 'loudness'}:
            raise APIError('invalid_options', 'Only renderer output/loudness overrides are accepted; no client callables or fonts')
        if request['kind'] == 'export':
            editor = self.store.version(project_id, base)['manifest'].get('editor') or {}
            native = self.capabilities()['native_export']
            if editor.get('project') is not None and native['state'] != 'ready':
                raise APIError('native_export_unavailable',
                               'Native editor export needs the verified server compositor: ' + native['reason'], 409)
        fingerprint = hashlib.sha256(encode(request).encode()).hexdigest()
        request = {**request, 'base_version': base, 'timeout_s': timeout}
        return self.store.job(self.store.enqueue(project_id, request, key=key, fingerprint=fingerprint))

    def _check_semantic_repair(self, project_id, base, request):
        """FE-033: the scoped repair is typed. It replaces only the background around locked layers of the base
        version's own decomposition, with a registered background video; no paths, callables or free text."""
        options = request.get('options')
        if request.get('source_asset_id') is not None:
            raise APIError('invalid_options', 'semantic_repair always repairs the base version source video')
        if not isinstance(options, dict) or set(options) != {'background_asset_id', 'protected_layer_ids'}:
            raise APIError('invalid_options', 'semantic_repair needs exactly background_asset_id and protected_layer_ids')
        layer_ids = options['protected_layer_ids']
        if (not isinstance(layer_ids, list) or not 1 <= len(layer_ids) <= 32 or len(set(map(str, layer_ids))) != len(layer_ids)
                or not all(isinstance(item, str) and 0 < len(item) <= 128 for item in layer_ids)):
            raise APIError('invalid_options', 'protected_layer_ids must be 1-32 unique layer ids')
        background = self.store.asset(project_id, options['background_asset_id']) \
            if isinstance(options['background_asset_id'], str) else None
        if background is None or not str(background.get('mime') or '').startswith('video/'):
            raise APIError('invalid_options', 'background_asset_id must be a registered video')
        manifest = self.store.version(project_id, base)['manifest']
        semantic = manifest.get('semantic') or {}
        if semantic.get('status') != 'ready' or semantic.get('source_asset_id') != manifest.get('source_asset_id'):
            raise APIError('semantic_layers_missing', 'Scoped repair needs a ready decomposition of the base source', 409)
        if background['id'] == manifest.get('source_asset_id'):
            raise APIError('invalid_options', 'The background must differ from the source video')
        known = {layer.get('layer_id') for layer in (semantic.get('owner_manifest') or {}).get('layers', [])
                 if isinstance(layer, dict)}
        if set(layer_ids) - known:
            raise APIError('unknown_layer', 'protected_layer_ids must name layers of the base decomposition', 409)

    def save(self, project_id, base_version, manifest):
        original = self.store.version(project_id, base_version)['manifest']
        if not isinstance(manifest, dict):
            raise APIError('invalid_manifest', 'Manifest must be an object')
        # External layer data remains immutable; desired layer changes live in editor.layer_edits.
        protected = ('schema', 'assets', 'layers', 'semantic', 'provenance', 'source_asset_id', 'preview_asset_id', 'trace_asset_id')
        if any(original.get(key) != manifest.get(key) for key in protected):
            raise APIError('immutable_source', 'Edit storyboard or editor state; source/layer/provenance assets are immutable', 409)
        return self.store.save(project_id, base_version, manifest)

    def cancel(self, job_id):
        with self.lock:
            self.store.job(job_id)
            self.store.stop(job_id, 'cancelled', 'user_cancelled')
            if job_id in self.running:
                self._kill(self.running[job_id][0])
        return self.store.job(job_id)

    def retry(self, job_id):
        job = self.store.job(job_id)
        if job['state'] not in TERMINAL - {'completed'}:
            raise APIError('retry_not_allowed', 'Only an unsuccessful terminal job may be retried', 409)
        resume_key = 'generation_resume_safe' if job['kind'] == 'generate' else 'decomposition_resume_safe'
        core_paid_generation = (job['kind'] == 'generate' and self._needs_paid(job) and
                                self.settings['generation_callable'] == 'backend.adapters:core_generation')
        if (job['kind'] in ('generate', 'decompose') and job['started'] and
                (core_paid_generation or not self.settings[resume_key])):
            raise APIError('reconciliation_required', 'Reconcile provider request IDs before retrying potentially paid work', 409)
        with self.store.db(write=True) as db:
            try:
                changed = db.execute("UPDATE jobs SET state='queued',error=NULL,result=NULL,lease=NULL,finished=NULL "
                                     "WHERE id=? AND state=? AND attempt=?", (job_id, job['state'], job['attempt'])).rowcount
            except Exception:
                raise APIError('project_busy', 'Project already has an active job', 409) from None
            if not changed:                                   # raced with another retry/recovery: nothing re-queued
                raise APIError('retry_conflict', 'Job changed while retrying; reload and try again', 409)
            self.store._event(db, job_id, 'recovery', 'queued', {'attempt': job['attempt'] + 1})
        return self.store.job(job_id)

    def _needs_paid(self, job):
        return bool((job['kind'] == 'generate' and self.settings['generation_requires_paid']) or (
            job['kind'] == 'decompose' and self.settings['decomposition_callable'] and self.settings['decomposition_requires_paid']))

    def _paid_blocker(self, job):
        if self._needs_paid(job):
            budget = self.settings['budget_usd']
            if not self.settings['allow_paid'] or isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget <= 0 or not self.settings['approval_id']:
                return 'paid_not_authorized'
        return None

    def _loop(self):
        while not self.stopping.wait(.1):
            try:
                (self.root / (self.owner + '.heartbeat')).touch()
                self.supervise_once()
            except Exception as error:                        # supervision itself never dies
                self._supervision_error(None, 'loop', error)

    def supervise_once(self):
        """One supervision pass. Each job is handled in isolation: a failure while reaping, timing out or
        launching one job is recorded for that job (code only, no exception text) and never skips the
        others (BE-006)."""
        with self.lock:
            for job_id, (process, deadline, log) in list(self.running.items()):
                try:
                    if process.poll() is not None:
                        job = self.store.job(job_id)
                        if job['state'] == 'running':
                            self.store.stop(job_id, 'failed', 'worker_exited')
                        log.close()
                        del self.running[job_id]
                    elif time.monotonic() > deadline:
                        self.store.stop(job_id, 'timed_out', 'deadline_exceeded')
                        self._kill(process)
                except Exception as error:
                    self._supervision_error(job_id, 'reap', error)
            try:
                queued = self.store.queued()
            except Exception as error:
                self._supervision_error(None, 'queue', error)
                return
            for job_id in queued:
                if len(self.running) >= self.settings['max_workers']:
                    break
                try:
                    self._launch(job_id)
                except Exception as error:
                    self._supervision_error(job_id, 'launch', error)
                    try:
                        self.store.stop(job_id, 'failed', 'supervisor_error')
                    except Exception:
                        pass

    def _supervision_error(self, job_id, phase, error):
        """Record a supervision failure: the type and phase only; messages may carry paths or secrets."""
        self.supervision_errors.append({'job_id': job_id, 'phase': phase, 'error_type': type(error).__name__,
                                        'at': time.time()})
        del self.supervision_errors[:-100]
        if job_id is not None:
            try:
                self.store.event(job_id, 'supervisor', 'error', {'phase': phase, 'error_type': type(error).__name__})
            except Exception:
                pass

    @staticmethod
    def _importable(reference):
        """Whether `module:function` resolves without calling it (no provider contact)."""
        import importlib
        try:
            module, name = reference.split(':', 1)
            return callable(getattr(importlib.import_module(module), name))
        except Exception:
            return False

    def capabilities(self):
        """Actual readiness, not configured strings (BE-015/BE-031): each capability is `ready`, `blocked`
        (present but not authorized/configured to run), `unavailable` (configured but its code or owner
        package cannot be imported) or `unconfigured`. Nothing here calls a provider."""
        import importlib.util
        s = self.settings

        def state(reference, requires_paid, extra=None):
            if not reference:
                return {'state': 'unconfigured'}
            if not self._importable(reference):
                return {'state': 'unavailable', 'reason': 'adapter_import_failed'}
            if extra:
                missing = extra()
                if missing:
                    return {'state': 'unavailable', 'reason': missing}
            if requires_paid and (self._paid_blocker({'kind': 'generate'}) if requires_paid == 'generate' else
                                  self._paid_blocker({'kind': 'decompose'})):
                return {'state': 'blocked', 'reason': 'paid_not_authorized'}
            if requires_paid == 'generate' and s['allow_paid'] and not s['planning_model']:
                return {'state': 'blocked', 'reason': 'planner_unconfigured'}
            return {'state': 'ready'}

        def owner_package():
            uses_owner = (s['decomposition_callable'] or '').startswith('backend.owner_adapters:')
            return 'decompose_package_missing' if uses_owner and importlib.util.find_spec('decompose') is None else None

        def compositor_owner():
            uses_owner = (s['compositor_callable'] or '').startswith('backend.owner_adapters:')
            return 'decompose_package_missing' if uses_owner and importlib.util.find_spec('decompose') is None else None
        def native_export():
            reference = s['compositor_callable']
            if not reference:
                return {'state': 'unavailable', 'reason': 'compositor_unconfigured'}
            if reference not in VERIFIED_NATIVE_COMPOSITORS:
                return {'state': 'unavailable', 'reason': 'compositor_not_verified'}
            if not s['font_file']:
                # the verified compositor renders exact text only with a configured server font, never a fallback
                return {'state': 'unavailable', 'reason': 'server_font_unconfigured'}
            return state(reference, None)
        return {
            'generation': state(s['generation_callable'], 'generate' if s['generation_requires_paid'] else None),
            'decomposition': state(s['decomposition_callable'], 'decompose' if s['decomposition_requires_paid'] else None,
                                   owner_package),
            'layer_compositing': state(s['compositor_callable'], None, compositor_owner),
            'native_export': native_export(),
            # local and unpaid: semantic.repair on the base version's own source-bound masks (FE-033)
            'semantic_repair': {'state': 'ready'} if s['decomposition_callable'] else
                               {'state': 'unavailable', 'reason': 'decomposition_unconfigured'},
        }

    def worker_env(self, source=None):
        """Allowlisted environment for a worker; credentials only when paid work is enabled (BE-009)."""
        source = os.environ if source is None else source
        names = WORKER_ENV + (PAID_ENV if self.settings['allow_paid'] else ())
        env = {key: source[key] for key in names if key in source}
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        return env

    def _launch(self, job_id):
        job = self.store.job(job_id)
        blocker = self._paid_blocker(job)
        if blocker:
            self.store.stop(job_id, 'blocked', blocker)
            return
        spend = None
        if self._needs_paid(job):
            spend = (self.settings['approval_id'], self.settings['budget_usd'], self.settings['max_job_usd'])
        try:
            lease = self.store.claim(job_id, spend=spend)
        except APIError as error:
            if error.code == 'budget_exhausted':
                self.store.stop(job_id, 'blocked', 'budget_exhausted')
            return
        log = None
        try:                                                  # every post-claim step is protected (BE-005)
            job = self.store.job(job_id)
            reservation = self.store.reservation(job_id)
            directory = self.root / 'jobs' / job_id
            directory.mkdir(parents=True, exist_ok=True)
            settings_path = directory / f"settings-{job['attempt']}.json"
            per_job = {**self.settings, 'job_budget_usd': reservation['reserved'] if reservation else None,
                       'creative_config_sha256': (self.creative_admission or {}).get('sha256')}
            settings_path.write_text(encode(per_job), encoding='utf-8')
            log = (directory / f"worker-{job['attempt']}.log").open('wb')
            args = [sys.executable, '-m', 'backend.worker', '--root', str(self.root), '--job', job_id,
                    '--lease', lease, '--owner', self.owner, '--settings', str(settings_path)]
            process = subprocess.Popen(args, cwd=Path(__file__).resolve().parents[1], env=self.worker_env(),
                stdout=log, stderr=log, start_new_session=os.name != 'nt',
                creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == 'nt' else 0)
        except Exception:
            if log is not None:
                log.close()
            self.store.stop(job_id, 'failed', 'worker_start_failed')
            return
        self.running[job_id] = (process, time.monotonic() + job['timeout_s'], log)

    @staticmethod
    def _kill(process):
        if process.poll() is not None:
            return
        if os.name == 'nt':
            try:                                              # bounded: a hung taskkill cannot stall supervision (BE-010)
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=KILL_TIMEOUT_S)
            except (subprocess.TimeoutExpired, OSError):
                pass
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            try:                                              # reap: never leave a zombie/handle behind
                process.wait(timeout=KILL_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                return False
        return True
