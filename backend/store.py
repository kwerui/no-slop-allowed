"""Durable project versions, registered immutable assets and job events."""

from contextlib import contextmanager
import hashlib
import json
import mimetypes
import math
from pathlib import Path
import sqlite3
import time
import uuid


class APIError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def uid(prefix):
    return prefix + '_' + uuid.uuid4().hex


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


SCHEMA = '''
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,brief TEXT NOT NULL,current_version TEXT,
 created REAL NOT NULL,updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS versions(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,parent_id TEXT,
 revision INTEGER NOT NULL,manifest TEXT NOT NULL,reason TEXT NOT NULL,created REAL NOT NULL,
 UNIQUE(project_id,revision));
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,path TEXT NOT NULL,
 name TEXT NOT NULL,mime TEXT NOT NULL,sha256 TEXT NOT NULL,size INTEGER NOT NULL,
 metadata TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,kind TEXT NOT NULL,
 state TEXT NOT NULL,request TEXT NOT NULL,base_version TEXT,lease TEXT,result TEXT,error TEXT,
 created REAL NOT NULL,started REAL,finished REAL,timeout_s REAL NOT NULL,attempt INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_job_per_project ON jobs(project_id)
 WHERE state IN ('queued','running');
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL,
 at REAL NOT NULL,stage TEXT NOT NULL,state TEXT NOT NULL,data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency(project_id TEXT NOT NULL,key TEXT NOT NULL,
 fingerprint TEXT NOT NULL,job_id TEXT NOT NULL,PRIMARY KEY(project_id,key));
'''


class Store:
    def __init__(self, root, *, initialize=True):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if initialize:
            with self.db() as db:
                db.executescript(SCHEMA)

    @contextmanager
    def db(self, *, write=False):
        db = sqlite3.connect(self.root / 'state.sqlite3', timeout=15)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON')
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def project(self, project_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone()
        if row is None:
            raise APIError('project_not_found', 'Project does not exist', 404)
        return {**dict(row), 'brief': json.loads(row['brief'])}

    def projects(self):
        with self.db() as db:
            return [dict(row) | {'brief': json.loads(row['brief'])} for row in db.execute('SELECT * FROM projects ORDER BY created DESC')]

    def create_project(self, brief):
        if not isinstance(brief, dict) or not isinstance(brief.get('text'), str) or not brief['text'].strip():
            raise APIError('invalid_brief', 'brief.text must contain the commercial brief')
        if len(brief['text']) > 100000 or brief.get('aspect', '16:9') not in ('16:9', '9:16', '1:1'):
            raise APIError('invalid_brief', 'Unsupported brief size or aspect')
        if 'duration' in brief:
            try:
                seconds = float(brief['duration'])
                if isinstance(brief['duration'], bool) or not math.isfinite(seconds) or not 0 < seconds <= 120:
                    raise ValueError()
            except (TypeError, ValueError):
                raise APIError('invalid_brief', 'duration must be finite seconds in (0,120]') from None
        project_id, now = uid('p'), time.time()
        with self.db(write=True) as db:
            db.execute('INSERT INTO projects VALUES(?,?,NULL,?,?)', (project_id, encode(brief), now, now))
            self._version(db, project_id, None, {'schema': 'unflat.backend.project/0.1', 'storyboard': None,
                'assets': [], 'layers': [], 'editor': {}, 'semantic': {'status': 'not_started'},
                'provenance': {'generation': 'not_started'}}, 'created', activate=True)
        return self.project(project_id)

    def version(self, project_id, version_id=None):
        if version_id is None:
            version_id = self.project(project_id)['current_version']
        with self.db() as db:
            row = db.execute('SELECT * FROM versions WHERE id=? AND project_id=?', (version_id, project_id)).fetchone()
        if row is None:
            raise APIError('version_not_found', 'Project version does not exist', 404)
        return {**dict(row), 'manifest': json.loads(row['manifest'])}

    def versions(self, project_id):
        self.project(project_id)
        with self.db() as db:
            return [dict(row) for row in db.execute('SELECT id,parent_id,revision,reason,created FROM versions WHERE project_id=? ORDER BY revision', (project_id,))]

    def _version(self, db, project_id, parent, manifest, reason, *, activate):
        version_id = uid('v')
        revision = db.execute('SELECT COALESCE(MAX(revision),0)+1 FROM versions WHERE project_id=?', (project_id,)).fetchone()[0]
        db.execute('INSERT INTO versions VALUES(?,?,?,?,?,?,?)',
                   (version_id, project_id, parent, revision, encode(manifest), reason, time.time()))
        if activate:
            db.execute('UPDATE projects SET current_version=?,updated=? WHERE id=?', (version_id, time.time(), project_id))
        return version_id

    def save(self, project_id, base_version, manifest, reason='editor_save'):
        self.validate_manifest(project_id, manifest)
        with self.db(write=True) as db:
            row = db.execute('SELECT current_version FROM projects WHERE id=?', (project_id,)).fetchone()
            if row is None:
                raise APIError('project_not_found', 'Project does not exist', 404)
            if row['current_version'] != base_version:
                raise APIError('version_conflict', 'Reload the current version before saving', 409)
            version_id = self._version(db, project_id, base_version, manifest, reason, activate=True)
        return self.version(project_id, version_id)

    def validate_manifest(self, project_id, manifest):
        if not isinstance(manifest, dict) or manifest.get('schema') != 'unflat.backend.project/0.1':
            raise APIError('invalid_manifest', 'Use the backend project envelope; owner-specific schemas remain nested')
        if not isinstance(manifest.get('assets'), list) or not isinstance(manifest.get('layers'), list):
            raise APIError('invalid_manifest', 'assets and layers must be arrays')
        if not isinstance(manifest.get('editor'), dict) or (manifest.get('storyboard') is not None and not isinstance(manifest['storyboard'], dict)):
            raise APIError('invalid_manifest', 'editor must be an object; storyboard must be an object or null')
        for asset in manifest['assets']:
            if not isinstance(asset, dict) or not isinstance(asset.get('backend_asset_id'), str):
                raise APIError('invalid_manifest', 'Every media entry needs a registered backend_asset_id')
            self.asset(project_id, asset['backend_asset_id'])
        # Layer structures belong to the decomposition owner; editor state is losslessly persisted.
        # They are not interpreted as transforms or accepted as executable paths by the renderer.

    def register_file(self, project_id, source, *, name=None, mime=None, metadata=None):
        self.project(project_id)
        source = Path(source).resolve()
        if not source.is_file() or source.is_symlink():
            raise APIError('missing_asset', 'Asset source must be an existing regular file')
        asset_id = uid('a')
        filename = (name or source.name).replace('\\', '/').split('/')[-1][:180] or 'asset'
        suffix = Path(filename).suffix.lower()
        if len(suffix) > 10 or not suffix[1:].isalnum():
            suffix = '.bin'
        directory = self.root / 'projects' / project_id / 'assets'
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / (asset_id + suffix)
        hasher, size = hashlib.sha256(), 0
        with source.open('rb') as src, destination.open('xb') as dst:
            for block in iter(lambda: src.read(1024 * 1024), b''):
                dst.write(block)
                hasher.update(block)
                size += len(block)
        with self.db(write=True) as db:
            db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)', (asset_id, project_id,
                destination.relative_to(self.root).as_posix(), filename,
                mime or mimetypes.guess_type(filename)[0] or 'application/octet-stream',
                hasher.hexdigest(), size, encode(metadata or {}), time.time()))
        return self.asset(project_id, asset_id)

    def asset(self, project_id, asset_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM assets WHERE id=? AND project_id=?', (asset_id, project_id)).fetchone()
        if row is None:
            raise APIError('asset_not_found', 'Asset does not belong to this project', 404)
        return {**dict(row), 'metadata': json.loads(row['metadata']),
                'url': f'/api/projects/{project_id}/assets/{asset_id}/media'}

    def asset_path(self, project_id, asset_id):
        asset = self.asset(project_id, asset_id)
        path = (self.root / asset['path']).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise APIError('missing_asset', 'Registered media is missing', 410)
        return path

    def assets(self, project_id):
        self.project(project_id)
        with self.db() as db:
            ids = [row[0] for row in db.execute('SELECT id FROM assets WHERE project_id=? ORDER BY created', (project_id,))]
        return [self.asset(project_id, asset_id) for asset_id in ids]

    def job(self, job_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise APIError('job_not_found', 'Job does not exist', 404)
        result = dict(row)
        for field in ('request', 'result', 'error'):
            result[field] = json.loads(result[field]) if result[field] else None
        result.pop('lease', None)
        return result

    def jobs(self, project_id):
        self.project(project_id)
        with self.db() as db:
            ids = [row[0] for row in db.execute('SELECT id FROM jobs WHERE project_id=? ORDER BY created', (project_id,))]
        return [self.job(job_id) for job_id in ids]

    def enqueue(self, project_id, request, *, key=None, fingerprint=None):
        project = self.project(project_id)
        fingerprint = fingerprint or hashlib.sha256(encode(request).encode()).hexdigest()
        with self.db(write=True) as db:
            if key:
                prior = db.execute('SELECT * FROM idempotency WHERE project_id=? AND key=?', (project_id, key)).fetchone()
                if prior:
                    if prior['fingerprint'] != fingerprint:
                        raise APIError('idempotency_conflict', 'Idempotency key was used for a different request', 409)
                    return prior['job_id']
            job_id = uid('j')
            try:
                db.execute('INSERT INTO jobs(id,project_id,kind,state,request,base_version,created,timeout_s) VALUES(?,?,?,?,?,?,?,?)',
                    (job_id, project_id, request['kind'], 'queued', encode(request),
                     request.get('base_version', project['current_version']), time.time(), request.get('timeout_s', 360)))
            except sqlite3.IntegrityError:
                raise APIError('project_busy', 'A project already has an active job', 409) from None
            if key:
                db.execute('INSERT INTO idempotency VALUES(?,?,?,?)', (project_id, key, fingerprint, job_id))
            self._event(db, job_id, 'queue', 'queued', {})
        return job_id

    def _event(self, db, job_id, stage, state, data):
        db.execute('INSERT INTO events(job_id,at,stage,state,data) VALUES(?,?,?,?,?)',
                   (job_id, time.time(), stage, state, encode(data)))

    def event(self, job_id, stage, state, data=None, *, lease=None):
        with self.db(write=True) as db:
            if lease:
                self._assert_lease(db, job_id, lease)
            self._event(db, job_id, stage, state, data or {})

    def events(self, job_id, after=0):
        self.job(job_id)
        with self.db() as db:
            return [dict(row) | {'data': json.loads(row['data'])} for row in db.execute(
                'SELECT * FROM events WHERE job_id=? AND seq>? ORDER BY seq LIMIT 500', (job_id, after))]

    def claim(self, job_id):
        lease = uid('lease')
        with self.db(write=True) as db:
            changed = db.execute("UPDATE jobs SET state='running',lease=?,started=?,attempt=attempt+1 WHERE id=? AND state='queued'",
                                 (lease, time.time(), job_id)).rowcount
            if not changed:
                raise APIError('job_not_queued', 'Job cannot be started', 409)
            self._event(db, job_id, 'worker', 'running', {})
        return lease

    def _assert_lease(self, db, job_id, lease):
        row = db.execute('SELECT state,lease FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None or row['state'] != 'running' or row['lease'] != lease:
            raise APIError('job_inactive', 'Job was cancelled, timed out or recovered', 409)

    def finish(self, job_id, lease, *, state='completed', result=None, error=None, manifest=None):
        with self.db(write=True) as db:
            self._assert_lease(db, job_id, lease)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if manifest is not None:
                current = db.execute('SELECT current_version FROM projects WHERE id=?', (job['project_id'],)).fetchone()[0]
                activate = current == job['base_version']
                version_id = self._version(db, job['project_id'], job['base_version'], manifest, job['kind'], activate=activate)
                result = {**(result or {}), 'version_id': version_id, 'activated': activate}
            db.execute('UPDATE jobs SET state=?,result=?,error=?,finished=?,lease=NULL WHERE id=?',
                       (state, encode(result) if result is not None else None, encode(error) if error else None, time.time(), job_id))
            self._event(db, job_id, 'job', state, {'result': result, 'error': error})
            if job['kind'] in ('generate', 'ingest') and state == 'completed' and manifest is not None:
                child = uid('j')
                request = {'kind': 'decompose', 'base_version': version_id,
                           'source_asset_id': result['source_asset_id'], 'timeout_s': job['timeout_s']}
                db.execute('INSERT INTO jobs(id,project_id,kind,state,request,base_version,created,timeout_s) VALUES(?,?,?,?,?,?,?,?)',
                    (child, job['project_id'], 'decompose', 'queued', encode(request), version_id, time.time(), job['timeout_s']))
                result['decomposition_job_id'] = child
                db.execute('UPDATE jobs SET result=? WHERE id=?', (encode(result), job_id))
                self._event(db, child, 'queue', 'queued', {'trigger': job['kind'] + '_completed', 'parent_job_id': job_id})

    def stop(self, job_id, state, code):
        with self.db(write=True) as db:
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            changed = db.execute("UPDATE jobs SET state=?,error=?,finished=?,lease=NULL WHERE id=? AND state IN ('queued','running')",
                (state, encode({'code': code, 'message': code.replace('_', ' ')}), time.time(), job_id)).rowcount
            if changed:
                self._event(db, job_id, 'job', state, {'code': code})
                if job['kind'] == 'decompose':
                    parent = db.execute('SELECT manifest FROM versions WHERE id=?', (job['base_version'],)).fetchone()
                    current = db.execute('SELECT current_version FROM projects WHERE id=?', (job['project_id'],)).fetchone()[0]
                    if parent:
                        manifest = json.loads(parent['manifest'])
                        manifest['semantic'] = {'status': state, 'code': code}
                        self._version(db, job['project_id'], job['base_version'], manifest,
                                      'decomposition_' + state, activate=current == job['base_version'])
        return bool(changed)

    def queued(self):
        with self.db() as db:
            return [row[0] for row in db.execute("SELECT id FROM jobs WHERE state='queued' ORDER BY created")]

    def recover(self):
        with self.db() as db:
            ids = [row[0] for row in db.execute("SELECT id FROM jobs WHERE state IN ('queued','running')")]
        for job_id in ids:
            self.stop(job_id, 'interrupted', 'service_restarted')
        return ids
