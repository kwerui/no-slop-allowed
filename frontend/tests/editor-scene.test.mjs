import test from 'node:test';
import assert from 'node:assert/strict';
import {Scene} from '../src/editor-scene.js';

function fixture(options){
  const draws=[];let depth=0;
  const context={fillRect(){},translate(){},rotate(){},save(){depth++;},restore(){depth--;},
    drawImage(source){draws.push(source.name);}};
  const canvas={width:100,height:100,getContext(){return context;}};
  const assets={source:{url:'source',width:100,height:100,duration:3,fps:30,kind:'video'}};
  const masks={mask:{fps:30,frames:[{state:'tracked',url:'mask-frame'}]}};
  const scene=new Scene(canvas,assets,masks,options);
  const layer={id:'layer',type:'semantic',assetId:'source',maskId:'mask',start:0,in:0,duration:90,visible:true,
    transform:{x:50,y:50,width:100,height:100,rotation:0}};
  const project={width:100,height:100,fps:30,layers:[layer]};
  scene.element=()=>({pause(){}});scene.ready=async()=>{};scene.seek=async()=>{};
  return {scene,project,layer,draws,context,depth:()=>depth};
}

test('FE-030 failed asynchronous mask loading cannot leak canvas transforms',async()=>{
  const f=fixture();f.scene.image=async()=>{throw new Error('OFFLINE mask unavailable');};
  await assert.rejects(f.scene.draw(f.project,0),/mask unavailable/);
  assert.equal(f.depth(),0);
});

test('FE-030 synchronous paint failure also restores the saved context',async()=>{
  const f=fixture();f.project.layers[0].type='image';f.scene.image=async()=>({name:'source'});
  f.context.drawImage=()=>{throw new Error('OFFLINE draw failure');};
  await assert.rejects(f.scene.draw(f.project,0),/draw failure/);
  assert.equal(f.depth(),0);
});

test('FE-024 missing mask time is unavailable, never held at the last frame',()=>{
  const f=fixture();
  assert.equal(f.scene.maskFrame(f.project,f.layer,40),null);
  assert.equal(f.scene.maskFrame(f.project,f.layer,-1),null);
  assert.equal(f.scene.maskFrame(f.project,f.layer,0).url,'mask-frame');
});

test('FE-024 a missing source-time mask blocks drawing instead of substituting a frame',async()=>{
  const f=fixture();let requested=false;f.scene.image=async()=>{requested=true;};
  await assert.rejects(f.scene.draw(f.project,40),/mask is unavailable/);
  assert.equal(requested,false);assert.equal(f.depth(),0);
});

test('FE-026 failed image promises are evicted so a later attempt can succeed',async()=>{
  const previous=globalThis.Image;
  globalThis.Image=class {set src(value){queueMicrotask(()=>this.onerror(new Error('OFFLINE failed image')));}};
  try {
    const f=fixture();await assert.rejects(f.scene.image('failed-fixture'));
    assert.equal(f.scene.images.has('failed-fixture'),false);
  } finally {globalThis.Image=previous;}
});

test('FE-026 image caches obey configured count and decoded-byte bounds',async()=>{
  const previous=globalThis.Image;
  globalThis.Image=class {naturalWidth=2;naturalHeight=2;set src(value){queueMicrotask(()=>this.onload());}};
  try {
    const f=fixture({maxImages:3,maxMaskImages:2,maxImageBytes:32,maxMaskBytes:16});
    for(const key of ['one','two','three','four'])await f.scene.image(key);
    assert.ok(f.scene.images.size<=2);
    assert.equal(f.scene.images.has('one'),false);
    await f.scene.image('m1',f.scene.maskImages);await f.scene.image('m2',f.scene.maskImages);
    assert.equal(f.scene.maskImages.size,1);
  } finally {globalThis.Image=previous;}
});

test('FE-039 a stale asynchronous draw cannot paint over a newer playhead',async()=>{
  const f=fixture();let release;
  const slow=new Promise(resolve=>{release=resolve;});
  f.scene.assets.fast={url:'fast'};f.scene.assets.slow={url:'slow'};
  f.scene.image=url=>url==='slow'?slow:Promise.resolve({name:'fast'});
  const old={...f.project,layers:[{...f.layer,type:'image',assetId:'slow'}]};
  const current={...f.project,layers:[{...f.layer,type:'image',assetId:'fast'}]};
  const pending=f.scene.draw(old,0);
  await f.scene.draw(current,1);
  release({name:'stale'});await pending;
  assert.deepEqual(f.draws,['fast']);
  assert.equal(f.depth(),0);
});

test('FE-025 prepared mask alpha is reused and evicted within the byte budget',()=>{
  const {scene}=fixture({maxMaskImages:2,maxMaskBytes:16});
  const previous=globalThis.document;let preparations=0;
  globalThis.document={createElement:()=>({getContext:()=>({
    drawImage(){},getImageData(){preparations++;return {data:new Uint8ClampedArray(16)};},putImageData(){}
  })})};
  try{
    const first={},second={};
    assert.equal(scene.preparedMask(first,2,2),scene.preparedMask(first,2,2));
    assert.equal(preparations,1);
    scene.preparedMask(second,2,2);
    assert.equal(scene.preparedMasks.has(first),false);
    assert.equal(scene.preparedMaskBytes,16);
    assert.throws(()=>scene.preparedMask({},4000,4000),/allowance/);
  }finally{globalThis.document=previous;}
});
