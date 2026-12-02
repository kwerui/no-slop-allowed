import test from 'node:test';
import assert from 'node:assert/strict';
import {loadBackendSession,qualityState,failureMessage} from '../src/backend-session.js';
import {newProject,mediaLayer,sourceTime,validateProject} from '../src/editor-state.js';
import {projectFromTimeline} from '../src/editor-import.js';

function fixture(){
 const asset={id:'a_image',mime:'image/png',name:'MOCK authored source',sha256:'a'.repeat(64),
  metadata:{width:32,height:32,duration_s:2,fps:'12/1'}};
 const project=newProject(160,90,12);project.layers=[mediaLayer({id:asset.id,name:asset.name,kind:'image',width:32,height:32,duration:2},project)];
 const manifest={preview_asset_id:asset.id,assets:[{asset_id:'owner-image',backend_asset_id:asset.id}],
  editor:{project},quality:{accepted:false}};
 const calls=[];let number=1;
 const client={
  async mediaSource(pid,aid){return {url:`http://localhost/api/projects/${pid}/assets/${aid}/media?media_token=MOCK`,expires_at:Date.now()/1000+900,sha256:aid===asset.id?asset.sha256:'b'.repeat(64)};},
  async request(path,options={}){calls.push({path,options});if(path.endsWith('/editor'))return {id:'v'+(++number)};
   if(path.endsWith('/jobs'))return {id:'j_export'};if(path.endsWith('/assets'))return {assets:[{id:'a_export',sha256:'b'.repeat(64)}]};throw new Error('Unexpected mock path');},
  async wait(id){calls.push({wait:id});return {result:{asset_id:'a_export',acceptance:'pending_core',technical_qc:{technical_pass:true}}};}
 };
 const input={client,projectId:'p_fixture',versionId:'v1',manifest,registeredAssets:[asset]};
 return {asset,project,manifest,client,input,calls};
}

test('server session saves canonical graph in serial immutable versions without media tokens',async()=>{
 const f=fixture(),session=await loadBackendSession(f.input);const a=structuredClone(f.project);a.name='First edit';const b=structuredClone(a);b.name='Second edit';
 await Promise.all([session.save(a),session.save(b)]);
 assert.deepEqual(f.calls.map(c=>c.options.body.base_version),['v1','v2']);assert.equal(session.versionId,'v3');
 assert.ok(!JSON.stringify(f.calls).includes('media_token'));assert.ok(!JSON.stringify(session.snapshot()).includes('media_token'));
 assert.equal(f.manifest.editor.project.name,'Untitled film');
});

test('conflicting server version retains local draft and never silently overwrites',async()=>{
 const f=fixture();let puts=0;f.client.request=async()=>{puts++;throw Object.assign(new Error('Server has a newer version'),{code:'version_conflict'});};
 const session=await loadBackendSession(f.input);const changed=structuredClone(f.project);changed.name='Unsaved draft';
 await assert.rejects(session.save(changed),e=>e.code==='version_conflict');
 await assert.rejects(session.save(changed),e=>e.code==='version_conflict');assert.equal(puts,1);assert.equal(session.versionId,'v1');
});

test('native export resumes known job instead of submitting another or accepting edited content',async()=>{
 const f=fixture(),session=await loadBackendSession(f.input);const output=await session.export(f.project,{jobId:'j_existing'});
 assert.equal(f.calls.filter(c=>c.options?.method==='POST').length,0);assert.equal(f.calls[0].wait,'j_existing');
 assert.equal(output.acceptance,'pending_core');assert.match(output.url,/media_token/);
});

test('stale compiled timeline cannot attach to another delivered hash',async()=>{
 const f=fixture();f.manifest.editor={};f.manifest.storyboard={production_timeline:{},render_sha256:'different'};
 await assert.rejects(loadBackendSession(f.input),e=>e.code==='timeline_hash_mismatch');
});

test('execution completion never implies quality acceptance',()=>{
 assert.match(qualityState({}),/not verified/);assert.match(qualityState({quality:{accepted:false,verdict:'reject'}}),/rejected/);
 assert.match(qualityState({quality:{accepted:false,evaluation_verdict:'NOT_VERIFIED'}}),/not verified/);
 assert.match(qualityState({quality:{accepted:false}}),/Not accepted/);
 assert.match(qualityState({quality:{accepted:true}}),/accepted the generated version/);
 assert.match(qualityState({quality:{accepted:false,state:'degraded'}}),/Degraded/);
 assert.match(qualityState({provenance:{fixture:true},quality:{accepted:true}}),/fixture.*not verified/);
});

test('source identity disambiguates identical registered bytes and rejects identity hash drift',()=>{
 const assets={one:{id:'one',ownerAssetIds:['original'],name:'one',kind:'image',sha256:'a',width:32,height:32,duration:2},
  two:{id:'two',ownerAssetIds:['duplicate'],name:'two',kind:'image',sha256:'a',width:32,height:32,duration:2}};
 const timeline={canvas:{width:160,height:90},fps:'12/1',video_track:[{kind:'image',shot_id:'s',asset:{asset_id:'original',sha256:'a'},fit:'contain',timeline_in:0,duration_ticks:24}]};
 assert.equal(projectFromTimeline(timeline,assets).layers[0].assetId,'one');timeline.video_track[0].asset.sha256='wrong';
 assert.throws(()=>projectFromTimeline(timeline,assets),/different bytes/);
});

test('shared source-time mapper supports trims loops and only explicit holds',()=>{
 const project=newProject(160,90,12),asset={duration:1},layer={type:'video',start:12,in:6,duration:24};
 assert.equal(sourceTime(project,layer,12,asset),.5);
 assert.equal(sourceTime(project,{...layer,loop:true},19,asset),1/12);
 assert.throws(()=>sourceTime(project,layer,24,asset),/no implicit frozen/);
 assert.equal(sourceTime(project,{...layer,freezeTail:18},24,asset),.999);
});

test('renderer graphic timing is imported as explicit bounded canonical layers',()=>{
 const timeline={canvas:{width:160,height:90},fps:'12/1',video_track:[{kind:'card',card:{background:'black'},timeline_in:0,duration_ticks:24}],
  graphics:[{box_xywh:[10,20,60,4],color:'#FFFFFF',start_tick:6,end_tick:18,fade_ticks:6}]};
 const project=projectFromTimeline(timeline,{}),graphic=project.layers.find(l=>l.name==='Graphic');
 assert.equal(graphic.start,6);assert.equal(graphic.duration,12);assert.equal(graphic.opacityFadeIn,6);assert.equal(graphic.transform.x,40);
 graphic.opacityFadeIn=100;assert.throws(()=>validateProject(project,{}));
});

test('failure UI uses safe actionable codes and opaque IDs without internal messages or signed URLs',()=>{
 const internal=Object.assign(new Error('Internal failure Bearer PRIVATE_TOKEN /media?media_token=PRIVATE'),{code:'unknown',jobId:'j_fixture'});
 assert.ok(!failureMessage(internal).includes('PRIVATE'));assert.ok(!failureMessage(internal).includes('Internal failure'));
 assert.match(failureMessage(internal),/j_fixture/);
 assert.match(failureMessage({code:'budget_exhausted',message:'PRIVATE'}),/budget/);
 assert.match(qualityState({quality:{accepted:true,evaluation_verdict:'NOT_VERIFIED'}}),/not verified/);
});
