import {test} from 'node:test';
import assert from 'node:assert/strict';
import {History,newProject,mediaLayer,duplicate,trim,resolvedLayer,validateProject,commitValidated} from '../src/editor-state.js';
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
