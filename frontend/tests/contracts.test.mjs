import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {emptyRun,ingest,viewRun,summary,resolveFile,validate,fpsValue} from '../src/contracts.js';
const fixture=async name=>JSON.parse(await readFile(new URL('../public/sample/'+name+'.json',import.meta.url)));
const candidate=await fixture('candidate'),plan=await fixture('plan'),visual=await fixture('visual_report'),semantic=await fixture('semantic_report'),decision=await fixture('decision');
const base=[plan,candidate,visual,semantic,decision].reduce(ingest,emptyRun());
test('actual compiler output imports without reshaping renderer contracts',async()=>{const timeline=JSON.parse(await readFile(new URL('./fixtures/renderer-timeline.json',import.meta.url)));const run=ingest(emptyRun(),timeline);assert.equal(run.timeline.video_track.length,3);assert.equal(run.timeline.duration_ticks,153);assert.equal(run.timeline.fps,'30/1');});
test('repository fixtures keep actual values and verdict',()=>{const v=viewRun(base);assert.equal(v.decision.verdict,'revise');assert.equal(v.semantic.preservation[1].score,.55);assert.equal(v.visual.checks[1].score,.48);assert.equal(summary(base,v).elapsedSeconds,null);assert.equal(v.original,null);});
test('reports for a different candidate never affect selected candidate',()=>{const other={...candidate,candidate_id:'other',round:1,parent_id:candidate.candidate_id};const v=viewRun(ingest(base,other),'other');assert.equal(v.visual,null);assert.equal(v.semantic,null);assert.equal(v.decision,null);assert.equal(v.original.candidate_id,candidate.candidate_id);});
test('trace expands plan and lineage and keeps explicit rollback evidence',()=>{const newer={...candidate,candidate_id:'newer',round:1,parent_id:candidate.candidate_id};const trace={steps:[{name:'plan',outputs:{plan}}],lineage:[{candidate,visual,semantic,decision},{candidate:newer}],final:{candidate_id:candidate.candidate_id,why:'rollback to best candidate'},started_at:'2026-11-28T14:00:00Z',finished_at:'2026-11-28T14:02:00Z',modules:{vision:'stub'}};const run=ingest(emptyRun(),trace);assert.equal(viewRun(run).candidate.candidate_id,candidate.candidate_id);assert.deepEqual(viewRun(run).stubbed,['vision']);assert.equal(summary(run,viewRun(run)).revisions,1);assert.equal(summary(run,viewRun(run)).elapsedSeconds,120);});
test('malformed trace fails atomically and keeps prior data',()=>{const trace={steps:[],lineage:[{candidate,visual:{...visual,candidate_id:'wrong'}}]};assert.throws(()=>ingest(base,trace),/does not match/);assert.equal(base.candidates.length,1);assert.equal(base.traces,null);});
test('missing measurements stay absent, including optional engagement',()=>{const v=viewRun(ingest(emptyRun(),candidate));assert.equal(v.decision,null);assert.equal(summary(emptyRun(),viewRun(emptyRun())).candidateCost,null);assert.doesNotThrow(()=>validate({...semantic,engagement:null,preservation:[]}));});
test('invalid numeric data and malformed traces are rejected',()=>{assert.throws(()=>validate({...visual,checks:[{name:'physics',score:9,severity:'info'}]}));assert.throws(()=>validate({...candidate,cost_usd:-1}));assert.throws(()=>validate({...candidate,duration_s:'12'}));assert.throws(()=>validate({steps:[null],brief:'x'}));assert.throws(()=>validate({...decision,verdict:'passed'}));});
test('technical QC stays distinct from core acceptance',()=>{const run=ingest(base,{technical_pass:true,decision:'pending_core',checks:[{name:'decode',passed:true}]});assert.equal(viewRun(run).decision.verdict,'revise');assert.equal(run.qc.technical_pass,true);});
test('unknown final candidate cannot silently become the latest candidate',()=>{const run=ingest(base,{brief:'x',steps:[],final:{candidate_id:'missing',why:'accepted'}});assert.equal(viewRun(run).candidate,null);assert.equal(viewRun(run).decision,null);});
test('media lookup requires a unique exact path or basename',()=>{const a={},b={},files=new Map([['a/final.mp4',a],['b/final.mp4',b]]);assert.equal(resolveFile(files,'final.mp4'),null);assert.equal(resolveFile(files,'a\\final.mp4'),a);assert.equal(resolveFile(new Map([['final.mp4',a]]),'outputs/run/final.mp4'),a);assert.equal(resolveFile(files,'https://example.com/unknown.mp4'),null);});
test('timeline uses actual renderer video_track, rational fps and integer ticks',()=>{assert.equal(fpsValue('30000/1001'),30000/1001);assert.ok(Number.isNaN(fpsValue('invalid')));assert.doesNotThrow(()=>validate({fps:'30000/1001',duration_ticks:300,video_track:[{timeline_in:0,duration_ticks:300}]}));assert.throws(()=>validate({fps:'30/1',duration_ticks:1,video_track:[{timeline_in:0,duration_ticks:.5}]}));});

test('FE-011 invalid or unbounded frame rates cannot enter a timeline',()=>{
 for(const fps of ['30/0','0/1','121/1',Infinity,NaN,-1,0,121]){
  assert.ok(Number.isNaN(fpsValue(fps)),String(fps));
  assert.throws(()=>validate({fps,duration_ticks:30,video_track:[]}));
 }
 assert.equal(fpsValue('30000/1001'),30000/1001);
});

test('FE-013 conflicting immutable candidate IDs reject atomically',()=>{
 const first=ingest(emptyRun(),candidate);
 assert.throws(()=>ingest(first,{...candidate,asset_uri:'other-content.mp4'}),/immutable|conflict/i);
 assert.equal(first.candidates[0].asset_uri,candidate.asset_uri);
 const reordered=Object.fromEntries(Object.entries(candidate).reverse());
 assert.equal(ingest(first,reordered).candidates.length,1);
});

test('FE-013 import owns an independent artifact snapshot',()=>{
 const incoming=structuredClone(candidate),run=ingest(emptyRun(),incoming);
 incoming.cost_usd=999;
 assert.notEqual(run.candidates[0].cost_usd,999);
});

test('FE-013 explicit new report identity preserves earlier immutable evidence',()=>{
 const first=ingest(emptyRun(),visual);
 assert.throws(()=>ingest(first,{...visual,checks:[]}),/immutable/i);
 const next=ingest(first,{...visual,report_id:'explicit-next-report',checks:[]});
 assert.equal(next.visuals.length,2);assert.equal(first.visuals.length,1);
 assert.throws(()=>{first.visuals[0].checks.length=0;},TypeError);
});

test('FE-013 same identified timeline cannot silently change content',()=>{
 const timeline={timeline_id:'fixed-timeline',fps:'24/1',duration_ticks:24,video_track:[]};
 const first=ingest(emptyRun(),timeline);
 assert.throws(()=>ingest(first,{...timeline,duration_ticks:48}),/immutable timeline/i);
});
