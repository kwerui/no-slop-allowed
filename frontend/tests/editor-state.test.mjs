import {test} from 'node:test';
import assert from 'node:assert/strict';
import {History,newProject,mediaLayer,duplicate,trim,resolvedLayer,validateProject,commitValidated,removeLayer,moveLayer,unlinkLayers,linkOriginalAudio} from '../src/editor-state.js';
import {projectFromTimeline,audioEnvelope} from '../src/editor-import.js';
import {readFile} from 'node:fs/promises';
const asset={id:'a',name:'source.mp4',kind:'video',width:640,height:360,duration:4,fps:30};
const make=()=>{const p=newProject(640,360,30);p.layers.push(mediaLayer(asset,p));return p;};

const validationCases=JSON.parse(await readFile(new URL('./fixtures/editor-validation-cases.json',import.meta.url)));
for(const fixture of validationCases.cases)test(`shared graph conformance: ${fixture.id}`,()=>{
  const data=structuredClone(validationCases.base);
  for(const change of fixture.changes){
    const parent=change.path.slice(0,-1).reduce((value,key)=>value[key],data),key=change.path.at(-1);
    if(change.remove)delete parent[key];else parent[key]=structuredClone(change.value);
  }
  if(fixture.valid)assert.equal(validateProject(data.project,data.assets),true);
  else assert.throws(()=>validateProject(data.project,data.assets));
});
test('history owns immutable project snapshots and invalidates redo on new edit',()=>{const p=make(),h=new History(p);p.layers[0].name='external mutation';assert.equal(h.present.layers[0].name,'source.mp4');const next=structuredClone(h.present);next.layers[0].transform.x=10;h.commit(next);next.layers[0].transform.x=20;assert.equal(h.present.layers[0].transform.x,10);h.undo();assert.equal(h.present.layers[0].transform.x,320);h.redo();assert.equal(h.present.layers[0].transform.x,10);h.undo();h.commit({...h.present,name:'new'});assert.equal(h.future.length,0);});
test('trimming updates source in and timeline start without touching immutable media',()=>{const p=make(),before=structuredClone(asset),next=trim(p,p.layers[0].id,15,-15,asset);assert.equal(next.layers[0].start,15);assert.equal(next.layers[0].in,15);assert.equal(next.layers[0].duration,90);assert.deepEqual(asset,before);assert.equal(p.layers[0].duration,120);});
test('locked layers and attached masks cannot be duplicated or trimmed',()=>{const p=make();p.layers[0].locked=true;assert.equal(duplicate(p,p.layers[0].id),p);assert.equal(trim(p,p.layers[0].id,1,1,asset),p);p.layers[0].locked=false;p.layers[0].type='mask';assert.equal(duplicate(p,p.layers[0].id),p);});
test('duplication references same immutable asset with independent transform',()=>{const p=make(),next=duplicate(p,p.layers[0].id);assert.equal(next.layers.length,2);assert.notEqual(next.layers[0].id,next.layers[1].id);assert.equal(next.layers[1].assetId,'a');assert.notEqual(next.layers[0].transform.x,next.layers[1].transform.x);});
test('attached masks inherit actual parent visibility and timing',()=>{const p=make(),parent=p.layers[0];const mask={...parent,type:'mask',id:'mask',parentClipId:parent.id,visible:true};parent.start=42;parent.visible=false;const resolved=resolvedLayer(p,mask);assert.equal(resolved.start,42);assert.equal(resolved.visible,false);});
test('project validation rejects missing sources and non-finite transforms',()=>{const p=make();assert.throws(()=>validateProject(p,{}));p.layers[0].transform.x=Infinity;assert.throws(()=>validateProject(p,{a:asset}));});
test('validated commits preserve history and redo when invalid edits are rejected',()=>{const p=make(),h=new History(p);const moved=structuredClone(p);moved.layers[0].transform.x=12;commitValidated(h,moved,{a:asset});h.undo();const before=structuredClone({present:h.present,past:h.past,future:h.future});const invalid=structuredClone(h.present);delete invalid.layers[0].transform.rotation;assert.throws(()=>commitValidated(h,invalid,{a:asset}));assert.deepEqual({present:h.present,past:h.past,future:h.future},before);h.redo();assert.equal(h.present.layers[0].transform.x,12);});
test('renderer artifact import preserves real track roles, trims, fades and held frames',async()=>{const timeline=JSON.parse(await readFile(new URL('./fixtures/renderer-timeline.json',import.meta.url)));const refs=[...timeline.video_track.map(c=>c.asset),...timeline.audio.tracks.map(t=>t.asset)];const assets=Object.fromEntries(refs.map((ref,index)=>[String(index),{id:String(index),name:ref.asset_id,sha256:ref.sha256,width:1920,height:1080,kind:index<3?(index===1?'video':'image'):'audio',duration:10}]));const p=projectFromTimeline(timeline,assets);assert.equal(p.layers.filter(l=>l.type==='audio').length,2);assert.equal(p.layers.find(l=>l.role==='Music').fadeIn,15);assert.equal(p.layers.find(l=>l.name==='s2').freezeTail,18);assert.equal(p.layers.find(l=>l.name==='s2').in,6);assert.equal(p.layers.find(l=>l.role==='Voiceover').start,30);assert.throws(()=>projectFromTimeline(timeline,{}),/source file/);});
test('preview audio envelope applies actual fades and voiceover ducking',()=>{const p=newProject();p.ducking={duckDb:-12,ramp:5};p.layers=[{type:'audio',role:'Voiceover',visible:true,start:30,duration:30}];const music={role:'Music',start:0,duration:90,volume:1,fadeIn:10,fadeOut:10};assert.equal(audioEnvelope(p,music,0),0);assert.equal(audioEnvelope(p,music,20),1);assert.ok(Math.abs(audioEnvelope(p,music,40)-Math.pow(10,-12/20))<.00001);assert.equal(audioEnvelope(p,music,85),.5);});

test('linked original sound follows moves trims duplicates and explicit unlink',()=>{
 const p=make(),v=p.layers[0],audio={...structuredClone(v),id:'sound',type:'audio',role:'Original audio'};p.layers.unshift(audio);linkOriginalAudio(p);
 assert.equal(v.linkedGroupId,audio.linkedGroupId);assert.ok(v.linkedGroupId);
 const moved=moveLayer(p,v.id,30);assert.deepEqual(moved.layers.map(l=>l.start),[30,30]);
 const cut=trim(moved,v.id,15,-15,{...asset,hasAudio:true});assert.deepEqual(cut.layers.map(l=>[l.start,l.in,l.duration]),[[45,15,90],[45,15,90]]);
 validateProject(cut,{a:{...asset,hasAudio:true}});
 const copied=duplicate(cut,v.id);assert.equal(copied.layers.length,4);assert.equal(new Set(copied.layers.map(l=>l.linkedGroupId)).size,2);
 const independent=unlinkLayers(cut,v.id);assert.ok(independent.layers.every(l=>!l.linkedGroupId));
 assert.equal(moveLayer(independent,v.id,10).layers.find(l=>l.id==='sound').start,45);
 assert.equal(removeLayer(cut,v.id).layers.length,0);assert.equal(p.layers.length,2);
});

test('locked linked sound and attached masks cannot be silently moved trimmed or deleted',()=>{
 const p=make(),v=p.layers[0];p.layers.unshift({...structuredClone(v),id:'sound',type:'audio',role:'Original audio'});linkOriginalAudio(p);p.layers[0].locked=true;
 for(const op of [()=>moveLayer(p,v.id,30),()=>trim(p,v.id,1,0,asset),()=>removeLayer(p,v.id),()=>unlinkLayers(p,v.id)])assert.throws(op,/locked/i);
 const mask={...structuredClone(v),id:'attached',type:'mask',parentClipId:v.id,maskId:'m',locked:true};delete mask.linkedGroupId;
 p.layers=[v,mask];assert.throws(()=>removeLayer(p,v.id),/locked/i);assert.equal(p.layers.length,2);
});

test('linked graph rejects source or clock drift instead of silently desynchronizing',()=>{
 const p=make(),v=p.layers[0];p.layers.unshift({...structuredClone(v),id:'sound',type:'audio',role:'Original audio'});linkOriginalAudio(p);
 p.layers[0].start=1;assert.throws(()=>validateProject(p,{a:{...asset,hasAudio:true}}),/link/i);
});

test('still and explicit loop trims use timeline bounds rather than ordinary source exhaustion',()=>{
 const p=make(),v=p.layers[0];v.loop=true;const loop=trim(p,v.id,0,90,asset);assert.equal(loop.layers[0].duration,210);validateProject(loop,{a:asset});
 v.type='image';delete v.loop;const still=trim(p,v.id,0,90,{...asset,kind:'image'});assert.equal(still.layers[0].duration,210);validateProject(still,{a:{...asset,kind:'image'}});
});

test('foreground mix imports as linked source audio and ducks the score',()=>{
  const video={...asset,hasAudio:true,sha256:'a'.repeat(64)};
  const wav={id:'music',name:'score.wav',kind:'audio',duration:4,sha256:'b'.repeat(64)};
  const clipRef={asset_id:'a',sha256:video.sha256};
  const timeline={fps:'30/1',canvas:{width:640,height:360},video_track:[
    {kind:'video',shot_id:'s1',asset:clipRef,fit:'contain',timeline_in:15,source_in_ticks:8,duration_ticks:60}
  ],audio:{ducking:{duck_db:-18,ramp_ticks:6},tracks:[
    {role:'foreground',asset:clipRef,timeline_in:15,source_in_ticks:8,duration_ticks:60,gain_db:-3,fade_in_ticks:6},
    {role:'music',asset:{asset_id:'music',sha256:wav.sha256},timeline_in:0,duration_ticks:90,gain_db:-6}
  ]}};
  const p=projectFromTimeline(timeline,{a:video,music:wav});
  const fg=p.layers.find(l=>l.sourceRole==='foreground'), v=p.layers.find(l=>l.type==='video');
  const background=p.layers.find(l=>l.role==='Music');
  assert.ok(fg.linkedGroupId);
  assert.equal(fg.linkedGroupId,v.linkedGroupId);
  assert.deepEqual([fg.in,fg.start,fg.duration,fg.fadeIn],[8,15,60,6]);
  assert.ok(Math.abs(audioEnvelope(p,background,40)/background.volume-10**(-18/20))<1e-6);
  fg.volume=0;
  assert.equal(audioEnvelope(p,background,40),background.volume);
  fg.linkedGroupId=undefined;
  assert.throws(()=>validateProject(p,{a:video,music:wav}),/must stay linked/);
});
