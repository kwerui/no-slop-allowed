// Convert a production timeline into an editable unflat.editor/1 project with the editor's own importer.
//   node frontend/tools/timeline-to-project.mjs <input.json> > project.json
// input.json: {timeline, assets, textLayout}; assets are the registered Backend sources keyed by id, each with
// ownerAssetIds naming the production asset ids it carries (exactly what backend-session.js builds).
import {readFileSync} from 'node:fs';
import {projectFromTimeline} from '../src/editor-import.js';
import {validateProject} from '../src/editor-state.js';

const input = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const project = projectFromTimeline(input.timeline, input.assets, {textLayout: input.textLayout});
validateProject(project, input.assets);
process.stdout.write(JSON.stringify(project));
