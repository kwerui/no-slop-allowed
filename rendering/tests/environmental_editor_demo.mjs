import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const args = JSON.parse(process.argv[2]);
const {BackendClient} = await import(pathToFileURL(resolve(args.root, 'backend/client.js')));
const {loadBackendSession} = await import(pathToFileURL(resolve(args.root, 'frontend/src/backend-session.js')));
const client = new BackendClient({baseUrl: args.baseUrl, token: process.env.UNFLAT_EDITOR_EVIDENCE_TOKEN});
const prefix = '/api/projects/' + args.projectId;
async function open(versionId) {
  const {manifest} = await client.request(prefix + '/manifest?version=' + versionId);
  return loadBackendSession({client, versionId, manifest, projectId: args.projectId}, {
    measure: () => { throw new Error('Expected verified media metadata'); },
  });
}
const initial = await open(args.versionId);
const modified = structuredClone(initial.project);
const layer = modified.layers.find(item => item.environmental_text);
const first = Array.isArray(layer.environmental_text) ? layer.environmental_text[0] : layer.environmental_text;
assert.equal(first.text, 'NORTH PIER');
first.text = 'SOUTH PIER';
const edited = await initial.save(modified);
const stored = await client.request(prefix + '/editor');
assert.deepEqual(stored.project, modified);
const reopened = await open(edited);
assert.deepEqual(reopened.project, modified);
let job;
await reopened.export(reopened.project, {onJob(id) { job = id; }});
const done = await client.request('/api/jobs/' + job);
await writeFile(args.editor, JSON.stringify(reopened.project, null, 2));
console.log(JSON.stringify({project_id: args.projectId, imported_version: args.versionId, reopened_version: edited,
  layers: reopened.project.layers.map(layer => layer.type), job_id: job, native: done.result}));
