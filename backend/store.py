"""Durable project versions, registered immutable assets and job events."""

from contextlib import contextmanager
import hashlib
import re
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


MIN_CHILD_TIMEOUT_S = 5.0      # below this a decomposition cannot even start its worker (BE-027)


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
CREATE TABLE IF NOT EXISTS project_creations(key TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,
 project_id TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency(project_id TEXT NOT NULL,key TEXT NOT NULL,
 fingerprint TEXT NOT NULL,job_id TEXT NOT NULL,PRIMARY KEY(project_id,key));
CREATE INDEX IF NOT EXISTS assets_by_project ON assets(project_id, created);
CREATE INDEX IF NOT EXISTS jobs_by_project ON jobs(project_id, created);
CREATE INDEX IF NOT EXISTS jobs_by_state ON jobs(state, created);
CREATE INDEX IF NOT EXISTS events_by_job ON events(job_id, seq);
CREATE INDEX IF NOT EXISTS projects_by_created ON projects(created);
CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,bytes INTEGER NOT NULL,
 created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS spend(job_id TEXT NOT NULL,attempt INTEGER NOT NULL,approval_id TEXT NOT NULL,
 reserved REAL NOT NULL,actual REAL,created REAL NOT NULL,settled REAL,PRIMARY KEY(job_id,attempt));
-- referential integrity for existing and new databases (BE-025): SQLite cannot add FOREIGN KEY
-- constraints to existing tables, so equivalent triggers reject orphans and restrict deletion.
CREATE TRIGGER IF NOT EXISTS fk_versions_project_id BEFORE INSERT ON versions
 WHEN NOT EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: versions.project_id -> projects'); END;
CREATE TRIGGER IF NOT EXISTS fk_versions_parent_id BEFORE INSERT ON versions
 WHEN NEW.parent_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM versions WHERE id=NEW.parent_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: versions.parent_id -> versions'); END;
CREATE TRIGGER IF NOT EXISTS fk_assets_project_id BEFORE INSERT ON assets
 WHEN NOT EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: assets.project_id -> projects'); END;
CREATE TRIGGER IF NOT EXISTS fk_jobs_project_id BEFORE INSERT ON jobs
 WHEN NOT EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: jobs.project_id -> projects'); END;
CREATE TRIGGER IF NOT EXISTS fk_jobs_base_version BEFORE INSERT ON jobs
 WHEN NEW.base_version IS NOT NULL AND NOT EXISTS (SELECT 1 FROM versions WHERE id=NEW.base_version)
 BEGIN SELECT RAISE(ABORT, 'foreign key: jobs.base_version -> versions'); END;
CREATE TRIGGER IF NOT EXISTS fk_events_job_id BEFORE INSERT ON events
 WHEN NOT EXISTS (SELECT 1 FROM jobs WHERE id=NEW.job_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: events.job_id -> jobs'); END;
CREATE TRIGGER IF NOT EXISTS fk_idempotency_job_id BEFORE INSERT ON idempotency
 WHEN NOT EXISTS (SELECT 1 FROM jobs WHERE id=NEW.job_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: idempotency.job_id -> jobs'); END;
CREATE TRIGGER IF NOT EXISTS fk_spend_job_id BEFORE INSERT ON spend
 WHEN NOT EXISTS (SELECT 1 FROM jobs WHERE id=NEW.job_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: spend.job_id -> jobs'); END;
CREATE TRIGGER IF NOT EXISTS fk_reservations_project_id BEFORE INSERT ON reservations
 WHEN NOT EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id)
 BEGIN SELECT RAISE(ABORT, 'foreign key: reservations.project_id -> projects'); END;
CREATE TRIGGER IF NOT EXISTS keep_projects_versions BEFORE DELETE ON projects
 WHEN EXISTS (SELECT 1 FROM versions WHERE project_id=OLD.id)
 BEGIN SELECT RAISE(ABORT, 'restricted: projects has versions'); END;
CREATE TRIGGER IF NOT EXISTS keep_projects_assets BEFORE DELETE ON projects
 WHEN EXISTS (SELECT 1 FROM assets WHERE project_id=OLD.id)
 BEGIN SELECT RAISE(ABORT, 'restricted: projects has assets'); END;
CREATE TRIGGER IF NOT EXISTS keep_projects_jobs BEFORE DELETE ON projects
 WHEN EXISTS (SELECT 1 FROM jobs WHERE project_id=OLD.id)
 BEGIN SELECT RAISE(ABORT, 'restricted: projects has jobs'); END;
CREATE TRIGGER IF NOT EXISTS keep_jobs_events BEFORE DELETE ON jobs
 WHEN EXISTS (SELECT 1 FROM events WHERE job_id=OLD.id)
 BEGIN SELECT RAISE(ABORT, 'restricted: jobs has events'); END;
CREATE TRIGGER IF NOT EXISTS keep_jobs_spend BEFORE DELETE ON jobs
 WHEN EXISTS (SELECT 1 FROM spend WHERE job_id=OLD.id)
 BEGIN SELECT RAISE(ABORT, 'restricted: jobs has spend'); END;
'''



def check_creation_key(key):
    if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{8,128}', key):
        raise APIError('invalid_idempotency_key', 'Idempotency-Key must be 8..128 characters of [A-Za-z0-9_.-]')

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

    def projects(self, *, limit=100, offset=0):
        """One page of projects, newest first, in one query (BE-026)."""
        limit = max(1, min(int(limit), 500))
        offset = max(0, int(offset))
        with self.db() as db:
            return [dict(row) | {'brief': json.loads(row['brief'])} for row in db.execute(
                'SELECT * FROM projects ORDER BY created DESC, id LIMIT ? OFFSET ?', (limit, offset))]

    def create_project(self, brief, *, key=None):
        """BE-042: with an Idempotency-Key the same request always yields the same project; a different request
        under that key is a 409 conflict. `creation(key)` reconciles a lost response without resubmitting."""
        if key is not None:
            check_creation_key(key)
            fingerprint = hashlib.sha256(encode({'brief': brief}).encode()).hexdigest()
            with self.db() as db:
                prior = db.execute('SELECT * FROM project_creations WHERE key=?', (key,)).fetchone()
            if prior is not None:
                if prior['fingerprint'] != fingerprint:
                    raise APIError('idempotency_conflict', 'Idempotency key was used for a different project', 409)
                return {**self.project(prior['project_id']), 'replayed': True}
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
        project_id, now, replay = uid('p'), time.time(), None
        with self.db(write=True) as db:
            if key is not None:
                prior = db.execute('SELECT * FROM project_creations WHERE key=?', (key,)).fetchone()
                if prior is not None:          # a concurrent request with the same key committed first
                    if prior['fingerprint'] != fingerprint:
                        raise APIError('idempotency_conflict', 'Idempotency key was used for a different project', 409)
                    replay = prior['project_id']
                else:
                    db.execute('INSERT INTO project_creations VALUES(?,?,?,?)', (key, fingerprint, project_id, now))
            if replay is None:             # creation row, project and first version commit in one transaction
                db.execute('INSERT INTO projects VALUES(?,?,NULL,?,?)', (project_id, encode(brief), now, now))
                self._version(db, project_id, None, {'schema': 'unflat.backend.project/0.1', 'storyboard': None,
                    'assets': [], 'layers': [], 'editor': {}, 'semantic': {'status': 'not_started'},
                    'provenance': {'generation': 'not_started'}}, 'created', activate=True)
        if replay is not None:
            return {**self.project(replay), 'replayed': True}
        return self.project(project_id)

    def creation(self, key):
        """BE-042 reconciliation: the project created under this key, or 404 when no creation committed."""
        check_creation_key(key)
        with self.db() as db:
            row = db.execute('SELECT * FROM project_creations WHERE key=?', (key,)).fetchone()
        if row is None:
            raise APIError('creation_not_found', 'No project was created with this Idempotency-Key', 404)
        return {'key': key, 'project_id': row['project_id'], 'created': row['created']}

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

    def validate_manifest(self, project_id, manifest, *, db=None):
        """The one validator for every stored version: editor saves and worker results (BE-019, inside
        finish()'s transaction when `db` is given). Beyond the envelope it enforces finite JSON, unique
        manifest asset ids and layer ids, entries bound to registered assets of THIS project with their exact
        SHA-256, and registered source/preview/trace references (BE-020)."""
        if not isinstance(manifest, dict) or manifest.get('schema') != 'unflat.backend.project/0.1':
            raise APIError('invalid_manifest', 'Use the backend project envelope; owner-specific schemas remain nested')
        try:
            encode(manifest)
        except (TypeError, ValueError):
            raise APIError('invalid_manifest', 'Manifest must be finite JSON') from None
        if not isinstance(manifest.get('assets'), list) or not isinstance(manifest.get('layers'), list):
            raise APIError('invalid_manifest', 'assets and layers must be arrays')
        if not isinstance(manifest.get('editor'), dict) or (manifest.get('storyboard') is not None and not isinstance(manifest['storyboard'], dict)):
            raise APIError('invalid_manifest', 'editor must be an object; storyboard must be an object or null')

        def registered(asset_id):
            if db is None:
                return self.asset(project_id, asset_id)
            row = db.execute('SELECT id,sha256 FROM assets WHERE id=? AND project_id=?', (asset_id, project_id)).fetchone()
            if row is None:
                raise APIError('invalid_manifest', 'Manifest references an asset that is not registered in this project')
            return dict(row)
        seen = set()
        for asset in manifest['assets']:
            if not isinstance(asset, dict) or not isinstance(asset.get('backend_asset_id'), str):
                raise APIError('invalid_manifest', 'Every media entry needs a registered backend_asset_id')
            key = asset.get('asset_id', asset['backend_asset_id'])
            if not isinstance(key, str) or key in seen:
                raise APIError('invalid_manifest', 'Manifest asset ids must be unique strings')
            seen.add(key)
            row = registered(asset['backend_asset_id'])
            if asset.get('sha256') is not None and asset['sha256'] != row['sha256']:
                raise APIError('invalid_manifest', 'Manifest asset hash differs from the registered asset')
        for name in ('source_asset_id', 'preview_asset_id', 'trace_asset_id'):
            value = manifest.get(name)
            if value is not None:
                if not isinstance(value, str):
                    raise APIError('invalid_manifest', f'{name} must be a registered asset id')
                registered(value)
        layer_ids = [layer.get('layer_id') for layer in manifest['layers'] if isinstance(layer, dict) and 'layer_id' in layer]
        if len(layer_ids) != len(set(map(str, layer_ids))):
            raise APIError('invalid_manifest', 'Layer ids must be unique')
        # Layer structures belong to the decomposition owner; editor state is losslessly persisted.
        # They are not interpreted as transforms or accepted as executable paths by the renderer.

    quota_bytes = None                     # per-project media quota; set by Service / worker Context (BE-022)

    def _used(self, db, project_id, exclude_reservation=None):
        stored = db.execute('SELECT COALESCE(SUM(size),0) FROM assets WHERE project_id=?', (project_id,)).fetchone()[0]
        reserved = db.execute('SELECT COALESCE(SUM(bytes),0) FROM reservations WHERE project_id=? AND id IS NOT ?',
                              (project_id, exclude_reservation)).fetchone()[0]
        return stored + reserved

    def reserve_bytes(self, project_id, size, quota=None):
        """Atomically reserve `size` bytes of the project quota before receiving them (BE-011)."""
        quota = self.quota_bytes if quota is None else quota
        reservation = uid('r')
        with self.db(write=True) as db:
            if quota is not None and self._used(db, project_id) + size > quota:
                raise APIError('project_quota', 'Project media quota exceeded', 413)
            db.execute('INSERT INTO reservations VALUES(?,?,?,?)', (reservation, project_id, int(size), time.time()))
        return reservation

    def release(self, reservation):
        with self.db(write=True) as db:
            db.execute('DELETE FROM reservations WHERE id=?', (reservation,))

    def reconcile_storage(self):
        """Crash recovery (BE-021): drop stale reservations and delete asset files no row refers to."""
        with self.db(write=True) as db:
            db.execute('DELETE FROM reservations')
            known = {row[0] for row in db.execute('SELECT path FROM assets')}
        removed = []
        for path in (self.root / 'projects').glob('*/assets/*'):
            if path.is_file() and not path.is_symlink() and path.relative_to(self.root).as_posix() not in known:
                path.unlink(missing_ok=True)
                removed.append(path.name)
        return removed

    def register_file(self, project_id, source, *, name=None, mime=None, metadata=None, reservation=None):
        """Copy a regular file into the project's immutable store. Every registration (upload, generated,
        mask, export) counts against the same project quota (BE-022); a failure after the copy removes the
        copy (BE-021); symbolic links are refused before resolution (BE-023)."""
        self.project(project_id)
        original = Path(source)
        if original.is_symlink():
            raise APIError('unsafe_asset', 'Asset source may not be a symbolic link')
        source = original.resolve()
        if not source.is_file():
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
        try:
            with source.open('rb') as src, destination.open('xb') as dst:
                for block in iter(lambda: src.read(1024 * 1024), b''):
                    dst.write(block)
                    hasher.update(block)
                    size += len(block)
            with self.db(write=True) as db:
                if self.quota_bytes is not None and self._used(db, project_id, reservation) + size > self.quota_bytes:
                    raise APIError('project_quota', 'Project media quota exceeded', 413)
                db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)', (asset_id, project_id,
                    destination.relative_to(self.root).as_posix(), filename,
                    mime or mimetypes.guess_type(filename)[0] or 'application/octet-stream',
                    hasher.hexdigest(), size, encode(metadata or {}), time.time()))
                if reservation is not None:
                    db.execute('DELETE FROM reservations WHERE id=?', (reservation,))
        except BaseException:
            destination.unlink(missing_ok=True)              # compensating cleanup: no orphan file (BE-021)
            raise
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
        stored = self.root / asset['path']
        if stored.is_symlink():                              # checked before resolve() (BE-023)
            raise APIError('unsafe_asset', 'Registered media was replaced by a symbolic link', 410)
        path = stored.resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise APIError('missing_asset', 'Registered media is missing', 410)
        return path

    def assets(self, project_id):
        self.project(project_id)
        with self.db() as db:                                # one query, not one per asset (BE-026)
            rows = db.execute('SELECT * FROM assets WHERE project_id=? ORDER BY created, id', (project_id,)).fetchall()
        return [{**dict(row), 'metadata': json.loads(row['metadata']),
                 'url': f'/api/projects/{project_id}/assets/{row["id"]}/media'} for row in rows]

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
            if request.get('kind') == 'generate' and 'references' not in request:
                # admission snapshot (BE-032): the job uses exactly the references registered now, by id+hash;
                # a reference added or replaced after enqueue cannot change what this job sends
                request = {**request, 'references': [
                    {'asset_id': row['id'], 'sha256': row['sha256']}
                    for row in db.execute('SELECT id,sha256,metadata FROM assets WHERE project_id=? ORDER BY created,id', (project_id,))
                    if json.loads(row['metadata']).get('role') == 'reference']}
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

    def claim(self, job_id, *, spend=None):
        """Claim a queued job. `spend=(approval_id, approved_usd, cap_usd)` reserves this attempt's share of
        the approval in the same transaction (BE-008): reserved = min(cap, approved - already charged), where
        a job's charge is its settled actual spend or, while unknown, its whole reservation. Nothing left ->
        APIError budget_exhausted and the job is not claimed."""
        lease = uid('lease')
        with self.db(write=True) as db:
            reserved = None
            if spend is not None:
                approval_id, approved, cap = spend
                charged = db.execute('SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) FROM spend WHERE approval_id=?',
                                     (approval_id,)).fetchone()[0]
                reserved = min(float(cap) if cap is not None else float('inf'), float(approved) - float(charged))
                if not reserved > 0:
                    raise APIError('budget_exhausted', 'The approved budget is fully reserved or spent', 409)
            changed = db.execute("UPDATE jobs SET state='running',lease=?,started=?,attempt=attempt+1 WHERE id=? AND state='queued'",
                                 (lease, time.time(), job_id)).rowcount
            if not changed:
                raise APIError('job_not_queued', 'Job cannot be started', 409)
            if reserved is not None:
                attempt = db.execute('SELECT attempt FROM jobs WHERE id=?', (job_id,)).fetchone()[0]
                db.execute('INSERT INTO spend(job_id,attempt,approval_id,reserved,created) VALUES(?,?,?,?,?)',
                           (job_id, attempt, approval_id, reserved, time.time()))
            self._event(db, job_id, 'worker', 'running', {'reserved_usd': reserved} if reserved is not None else {})
        return lease

    def lease(self, job_id):
        """(state, lease) of a job, read directly (the public job view hides the lease)."""
        with self.db() as db:
            row = db.execute('SELECT state,lease FROM jobs WHERE id=?', (job_id,)).fetchone()
        return (row['state'], row['lease']) if row else (None, None)

    def reservation(self, job_id):
        """This job's current-attempt reservation (None when the attempt is not paid)."""
        with self.db() as db:
            row = db.execute('SELECT s.* FROM spend s JOIN jobs j ON j.id=s.job_id AND j.attempt=s.attempt WHERE s.job_id=?',
                             (job_id,)).fetchone()
            return dict(row) if row else None

    def spend_summary(self, approval_id):
        with self.db() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM spend WHERE approval_id=? ORDER BY created', (approval_id,))]
        return {'approval_id': approval_id, 'charged_usd': sum(r['actual'] if r['actual'] is not None else r['reserved'] for r in rows),
                'unsettled_jobs': [r['job_id'] for r in rows if r['actual'] is None], 'entries': rows}

    def _assert_lease(self, db, job_id, lease):
        row = db.execute('SELECT state,lease FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None or row['state'] != 'running' or row['lease'] != lease:
            raise APIError('job_inactive', 'Job was cancelled, timed out or recovered', 409)

    def finish(self, job_id, lease, *, state='completed', result=None, error=None, manifest=None, spend_usd=None):
        with self.db(write=True) as db:
            self._assert_lease(db, job_id, lease)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if manifest is not None:
                self.validate_manifest(job['project_id'], manifest, db=db)     # inside the transaction (BE-019)
            if spend_usd is not None:
                # settle only a known, finite spend; an unknown one stays charged at the reservation (BE-008)
                if isinstance(spend_usd, bool) or not isinstance(spend_usd, (int, float)) or not math.isfinite(spend_usd) or spend_usd < 0:
                    raise APIError('invalid_spend', 'Reported spend must be a finite non-negative number')
                db.execute('UPDATE spend SET actual=?,settled=? WHERE job_id=? AND attempt=? AND actual IS NULL',
                           (float(spend_usd), time.time(), job_id, job['attempt']))
            if manifest is not None:
                current = db.execute('SELECT current_version FROM projects WHERE id=?', (job['project_id'],)).fetchone()[0]
                activate = current == job['base_version']
                version_id = self._version(db, job['project_id'], job['base_version'], manifest, job['kind'], activate=activate)
                result = {**(result or {}), 'version_id': version_id, 'activated': activate}
            db.execute('UPDATE jobs SET state=?,result=?,error=?,finished=?,lease=NULL WHERE id=?',
                       (state, encode(result) if result is not None else None, encode(error) if error else None, time.time(), job_id))
            self._event(db, job_id, 'job', state, {'result': result, 'error': error})
            if job['kind'] in ('generate', 'ingest') and state == 'completed' and manifest is not None:
                # the follow-up decomposition gets what is left of the workflow's own time, never a fresh
                # full timeout; too little left -> no child job, recorded (BE-027)
                remaining = float(job['timeout_s']) - (time.time() - (job['started'] or job['created']))
                if remaining < MIN_CHILD_TIMEOUT_S:
                    result['decomposition_skipped'] = {'code': 'insufficient_time', 'remaining_s': round(max(remaining, 0), 1)}
                    db.execute('UPDATE jobs SET result=? WHERE id=?', (encode(result), job_id))
                    self._event(db, job_id, 'queue', 'skipped', {'child': 'decompose', 'code': 'insufficient_time'})
                    return
                child = uid('j')
                request = {'kind': 'decompose', 'base_version': version_id,
                           'source_asset_id': result['source_asset_id'], 'timeout_s': remaining}
                db.execute('INSERT INTO jobs(id,project_id,kind,state,request,base_version,created,timeout_s) VALUES(?,?,?,?,?,?,?,?)',
                    (child, job['project_id'], 'decompose', 'queued', encode(request), version_id, time.time(), remaining))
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

    def recover(self, ambiguous=None):
        """Restart recovery (BE-028). Queued jobs never started, so they stay queued (their launch still
        passes the paid gate and the ledger). Running jobs are interrupted: a local job with
        `service_restarted` (safe to retry), a job that may have reached a paid provider with
        `reconciliation_required` (its provider requests must be reconciled before any retry).
        `ambiguous(job) -> bool` decides which; by default generate/decompose are treated as possibly paid.
        Returns the interrupted job ids."""
        ambiguous = ambiguous or (lambda job: job['kind'] in ('generate', 'decompose'))
        with self.db() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM jobs WHERE state='running'")]
        interrupted = []
        for job in rows:
            code = 'reconciliation_required' if ambiguous(job) else 'service_restarted'
            if self.stop(job['id'], 'interrupted', code):
                interrupted.append(job['id'])
        return interrupted
