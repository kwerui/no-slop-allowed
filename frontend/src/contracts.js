// Read-only adapters for core/schemas.py (0.1) and rendering artifacts (0.1).
export const emptyRun = () => ({ plans: [], candidates: [], visuals: [], semantics: [], decisions: [], timeline: null, qc: null, traces: null, source: 'empty', files: new Map() });
const obj = x => x && typeof x === 'object' && !Array.isArray(x);
const str = x => typeof x === 'string' && x.length > 0;
const num = x => typeof x === 'number' && Number.isFinite(x);
const score = x => num(x) && x >= 0 && x <= 1;
const list = (x, fn) => Array.isArray(x) && x.every(fn);
const optional = (x, fn) => x == null || fn(x);
const check = (ok, message) => { if (!ok) throw new Error(message); };
const ordered = value => Array.isArray(value) ? value.map(ordered) : obj(value) ?
  Object.fromEntries(Object.keys(value).sort().map(key=>[key,ordered(value[key])])) : value;
const artifactIdentity = value => JSON.stringify(ordered(value));
function immutableSnapshot(value) {
  const copy=structuredClone(value);
  const freeze=item=>{if(item&&typeof item==='object'&&!Object.isFrozen(item)){Object.values(item).forEach(freeze);Object.freeze(item);}return item;};
  return freeze(copy);
}
export function classify(x) {
  check(obj(x), 'Expected a JSON object.');
  if ('lineage' in x || ('steps' in x && ('brief' in x || 'stage' in x))) return 'traces';
  if ('plan_id' in x && 'shots' in x) return 'plan';
  if ('asset_uri' in x && 'candidate_id' in x) return 'candidate';
  if ('verdict' in x && 'candidate_id' in x) return 'decision';
  if ('preservation' in x || 'brief_coverage' in x) return 'semantic';
  if ('checks' in x && 'candidate_id' in x) return 'visual';
  if ('technical_pass' in x && 'checks' in x) return 'qc';
  if ('video_track' in x && 'duration_ticks' in x) return 'timeline';
  throw new Error('Unrecognised artifact. Use Plan, Candidate, reports, timeline, QC or traces JSON.');
}
export function validate(x, kind = classify(x)) {
  if ('report_id' in x) check(str(x.report_id),'Invalid report_id.');
  if (['candidate','visual','semantic','decision'].includes(kind)) check(str(x.candidate_id), 'Missing candidate_id.');
  if (kind === 'plan') {
    check(str(x.plan_id) && str(x.brief_id) && str(x.concept), 'Plan needs plan_id, brief_id and concept.');
    check(num(x.duration_s) && x.duration_s > 0 && ['16:9','9:16','1:1'].includes(x.aspect_ratio), 'Invalid plan duration or aspect ratio.');
    check(list(x.shots, s => obj(s) && str(s.shot_id) && num(s.duration_s) && s.duration_s > 0 && typeof s.description === 'string'), 'Invalid storyboard shots.');
    check(optional(x.alternatives, a => list(a, s => typeof s === 'string')), 'Invalid alternatives.');
  }
  if (kind === 'candidate') {
    check(str(x.plan_id) && str(x.asset_uri) && str(x.brief_id), 'Candidate needs plan_id, brief_id and asset_uri.');
    check(Number.isInteger(x.round) && x.round >= 0 && optional(x.parent_id, str), 'Invalid candidate lineage.');
    check(optional(x.cost_usd, v => num(v) && v >= 0) && optional(x.latency_ms, v => num(v) && v >= 0), 'Invalid candidate cost or latency.');
    check(optional(x.duration_s, v => num(v) && v > 0), 'Invalid candidate duration.');
  }
  if (kind === 'visual') {
    check(list(x.checks, c => obj(c) && str(c.name) && score(c.score) && ['info','warn','fail'].includes(c.severity)), 'Invalid visual checks or scores.');
    check(optional(x.suggested_edits, a => list(a, e => obj(e) && str(e.op))), 'Invalid suggested edits.');
  }
  if (kind === 'semantic') {
    check(score(x.brief_coverage) && optional(x.engagement, score), 'Semantic scores must be between 0 and 1.');
    check(optional(x.preservation, a => list(a, p => obj(p) && str(p.element) && score(p.score) && ['kept','drifted','lost'].includes(p.status))), 'Invalid preservation evidence.');
  }
  if (kind === 'decision') {
    check(str(x.decision_id) && ['accept','revise','reject'].includes(x.verdict) && score(x.score), 'Invalid core decision.');
    check(optional(x.gates, g => obj(g) && Object.values(g).every(v => typeof v === 'boolean')), 'Invalid acceptance gates.');
    check(optional(x.dimensions, d => obj(d) && Object.values(d).every(score)), 'Invalid decision dimensions.');
    check(optional(x.reasons, a => list(a, v => typeof v === 'string')), 'Invalid decision reasons.');
  }
  if (kind === 'traces') {
    check(optional(x.steps, a => list(a, s => obj(s) && str(s.name) && optional(s.outputs,obj) && optional(s.duration_ms,v=>num(v)&&v>=0))) && optional(x.lineage, Array.isArray), 'Invalid trace steps or lineage.');
    check(optional(x.final, f => obj(f) && str(f.candidate_id)) && optional(x.modules,obj), 'Invalid final selection or module provenance.');
  }
  if (kind === 'qc') check(typeof x.technical_pass === 'boolean' && list(x.checks, c => obj(c) && str(c.name) && typeof c.passed === 'boolean'), 'Invalid technical QC checks.');
  if (kind === 'timeline') {
    check(num(x.duration_ticks) && x.duration_ticks >= 0 && fpsValue(x.fps) > 0, 'Invalid timeline duration or frame rate.');
    check(list(x.video_track, c => obj(c) && Number.isInteger(c.timeline_in) && c.timeline_in >= 0 && Number.isInteger(c.duration_ticks) && c.duration_ticks > 0), 'Invalid timeline video_track.');
  }
  return kind;
}
export function ingest(run, doc) {
  const kind = validate(doc);
  const next = {...run, plans:[...run.plans], candidates:[...run.candidates], visuals:[...run.visuals], semantics:[...run.semantics], decisions:[...run.decisions]};
  const buckets = {plan:'plans',candidate:'candidates',visual:'visuals',semantic:'semantics',decision:'decisions'};
  if (buckets[kind]) {
    const bucket = buckets[kind], key = kind === 'plan' ? 'plan_id' : kind === 'decision' ? 'decision_id' : 'candidate_id';
    const identity=item=>['visual','semantic'].includes(kind)?item.report_id||item[key]:item[key];
    const existing=next[bucket].find(item=>identity(item)===identity(doc));
    if(existing)check(artifactIdentity(existing)===artifactIdentity(doc),'Conflicting immutable artifact ID. Import an explicitly identified new version.');
    else next[bucket].push(immutableSnapshot(doc));
  } else if (kind === 'traces') {
    // Build a transaction: any invalid child rejects the entire trace.
    let expanded = next;
    for (const step of doc.steps || []) if (step?.outputs?.plan) expanded = ingest(expanded, step.outputs.plan);
    for (const entry of doc.lineage || []) {
      check(obj(entry) && obj(entry.candidate), 'Invalid lineage entry.');
      for (const field of ['visual','semantic','decision']) if (entry[field]) check(entry[field].candidate_id === entry.candidate.candidate_id, 'Lineage report does not match its candidate.');
      for (const field of ['candidate','visual','semantic','decision']) if (entry[field]) expanded = ingest(expanded, entry[field]);
    }
    return {...expanded, traces:immutableSnapshot(doc)};
  } else {
    if(kind==='timeline'&&doc.timeline_id&&next.timeline?.timeline_id===doc.timeline_id)
      check(artifactIdentity(next.timeline)===artifactIdentity(doc),'Conflicting immutable timeline ID.');
    next[kind] = immutableSnapshot(doc);
  }
  return next;
}
export function fpsValue(value) {
  if (num(value)) return value>=1&&value<=120?value:NaN;
  if (typeof value !== 'string' || !/^\d+(?:\/\d+|\.\d+)?$/.test(value)) return NaN;
  const [a,b=1] = value.split('/').map(Number),rate=a/b;
  return Number.isFinite(rate)&&rate>=1&&rate<=120?rate:NaN;
}
export function viewRun(run, selectedId) {
  const candidates = [...run.candidates].sort((a,b) => a.round-b.round);
  const chosenId = run.traces?.final?.candidate_id;
  const requestedId=selectedId||chosenId;
  const candidate = requestedId ? candidates.find(c => c.candidate_id === requestedId) || null : candidates.at(-1) || null;
  const id = candidate?.candidate_id;
  const match = items => id ? items.findLast(x => x.candidate_id === id) || null : null;
  const plan = run.plans.find(p => p.plan_id === candidate?.plan_id) || (!candidate ? run.plans.at(-1) : null);
  const original = candidate ? candidates.find(c => c.candidate_id === candidate.parent_id) || null : null;
  const stubbed = Object.entries(run.traces?.modules || {}).filter(([,v]) => /stub|mock|template/i.test(String(v))).map(([k]) => k);
  return {candidate, original, candidates, plan, visual:match(run.visuals), semantic:match(run.semantics), decision:match(run.decisions), stubbed};
}
export function summary(run, view) {
  const start=Date.parse(run.traces?.started_at), end=Date.parse(run.traces?.finished_at);
  return { elapsedSeconds:Number.isFinite(start)&&Number.isFinite(end)&&end>=start?(end-start)/1000:null, candidateCost:view.candidate?.cost_usd??null, revisions:view.candidates.length?view.candidates.filter(c=>c.round>0).length:null, finalId:run.traces?.final?.candidate_id||null };
}
export function normalPath(s) {return String(s||'').replaceAll('\\','/').replace(/^\.\//,'');}
export function resolveFile(files, uri) {
  if (!uri) return null;
  const path=normalPath(uri);
  if(files.has(path)) return files.get(path);
  const matches=[...files.entries()].filter(([name])=>normalPath(name).split('/').at(-1)===path.split('/').at(-1));
  return matches.length===1?matches[0][1]:null;
}
