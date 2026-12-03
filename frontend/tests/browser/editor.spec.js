import {test,expect} from '@playwright/test';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {delimiter} from 'node:path';
const repo=fileURLToPath(new URL('../../../',import.meta.url));
const callPython=args=>execFileSync(process.env.PYTHON||'python',args,{encoding:'utf8',timeout:30000,env:{...process.env,PYTHONPATH:[repo,process.env.PYTHONPATH].filter(Boolean).join(delimiter)}});
const path=name=>fileURLToPath(new URL('../fixtures/'+name,import.meta.url));
const snapshot=page=>page.evaluate(async()=>{const editor=await import('/src/editor.js');return editor.editorSnapshot();});
async function open(page,name='flower.mp4'){await page.goto('/');await page.locator('#initial-video').setInputFiles(path(name));await expect(page.locator('.layer-row').first()).toBeVisible({timeout:30000});await expect(page.locator('#export-video')).toBeEnabled({timeout:30000});}
async function property(page,key,value){const input=page.locator(`[data-property="${key}"]`);await input.fill(String(value));await input.press('Tab');}
test('actual video supports selection, transforms, history, locks, stacking and saved project',async({page})=>{
 const errors=[];page.on('pageerror',e=>errors.push(e.message));await open(page);
 const initial=await snapshot(page);expect(initial.project.layers.filter(l=>l.type==='video')).toHaveLength(1);expect(initial.project.layers.filter(l=>['semantic','mask'].includes(l.type))).toHaveLength(0);
 const videoId=initial.project.layers.find(l=>l.type==='video').id; const x=initial.project.layers.find(l=>l.id===videoId).transform.x;await property(page,'transform.x',x+40);expect((await snapshot(page)).project.layers.find(l=>l.id===videoId).transform.x).toBe(x+40);
 await page.getByRole('button',{name:'↶',exact:true}).click();expect((await snapshot(page)).project.layers.find(l=>l.id===videoId).transform.x).toBe(x);
 await page.getByRole('button',{name:'↷',exact:true}).click();expect((await snapshot(page)).project.layers.find(l=>l.id===videoId).transform.x).toBe(x+40);
 await property(page,'transform.rotation',20);expect((await snapshot(page)).project.layers.find(l=>l.id===videoId).transform.rotation).toBe(20);
 await page.getByRole('button',{name:'Duplicate',exact:true}).click();expect((await snapshot(page)).project.layers).toHaveLength(initial.project.layers.length+2);
 await page.getByRole('button',{name:'Lock flower.mp4',exact:true}).first().click();await expect(page.getByRole('button',{name:'Delete',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'Unlock flower.mp4',exact:true}).first().click();await expect(page.getByRole('button',{name:'Delete',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'Delete',exact:true}).click();expect((await snapshot(page)).project.layers).toHaveLength(initial.project.layers.length);
 await page.getByRole('button',{name:'+ Text',exact:true}).click();await property(page,'text','A fresh perspective');await property(page,'transform.x',220);
 await expect(page.getByRole('button',{name:'Move down',exact:true})).toBeEnabled();await page.getByRole('button',{name:'Move down',exact:true}).click();
  await page.getByRole('button',{name:'Move up',exact:true}).click();
 const saved=page.waitForEvent('download');await page.getByRole('button',{name:'Save project',exact:true}).click();const file=await saved;expect(file.suggestedFilename()).toMatch(/\.unflat$/);
  const savedPath=await file.path();await page.locator('#editor-project-file').setInputFiles(savedPath);await expect(page.locator('#editor-status')).toContainText('Project opened.');
  await page.getByRole('button',{name:'Seek to 1 seconds',exact:true}).click();const textId=(await snapshot(page)).project.layers.find(l=>l.type==='text').id;await page.locator(`[data-select="${textId}"]`).click();
 await page.screenshot({path:'docs/screenshots/editor-desktop.png',fullPage:true,animations:'disabled'});
 await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);await page.screenshot({path:'docs/screenshots/editor-mobile.png',fullPage:true,animations:'disabled'});
 expect(errors).toEqual([]);
});
test('generated result opens the editor and saved projects can resume',async({page})=>{
 await page.goto('/');const bytes=Array.from(await readFile(path('original.mp4')));
 await page.evaluate(async bytes=>{const product=await import('/src/product.js');const file=new File([new Uint8Array(bytes)],'generated.mp4',{type:'video/mp4'});const candidate={candidate_id:'test-generated',plan_id:'test-plan',brief_id:'test',round:0,asset_uri:'generated.mp4'};await product.showResult({traces:{brief:'test-only generation callback',steps:[],lineage:[{candidate}],final:{candidate_id:candidate.candidate_id}},files:new Map([['generated.mp4',{kind:'video',file,url:URL.createObjectURL(file)}]])});},bytes);
 await expect(page.locator('#preview')).toBeVisible();await expect(page.locator('.timeline-clip.video')).toHaveCount(1);
 await expect.poll(()=>page.evaluate(()=>!!localStorage.getItem('unflat.project'))).toBe(true);await page.reload();await page.getByRole('button',{name:'Continue editing',exact:true}).click();await expect(page.locator('.timeline-clip.video')).toHaveCount(1);
});
test('preview handles, timeline drag/trim, playhead and waveform operate on real media',async({page})=>{
 await open(page);let state=await snapshot(page);const id=state.project.layers.find(l=>l.type==='video').id;
 const before=state.project.layers.find(l=>l.id===id).transform.width;
 const handle=page.getByRole('button',{name:'Resize selected layer'});await expect(handle).toBeVisible();const box=await handle.boundingBox();await page.mouse.move(box.x+2,box.y+2);await page.mouse.down();await page.mouse.move(box.x-30,box.y-15,{steps:5});await page.mouse.up();expect((await snapshot(page)).project.layers.find(l=>l.id===id).transform.width).not.toBe(before);
 const clip=page.locator(`[data-clip="${id}"]`);const rect=await clip.boundingBox();await page.mouse.move(rect.x+25,rect.y+20);await page.mouse.down();await page.mouse.move(rect.x+75,rect.y+20,{steps:5});await page.mouse.up();expect((await snapshot(page)).project.layers.find(l=>l.id===id).start).toBeGreaterThan(0);
 const trimHandle=page.locator(`[data-clip="${id}"] [data-trim="start"]`);const edge=await trimHandle.boundingBox();await page.mouse.move(edge.x+3,edge.y+15);await page.mouse.down();await page.mouse.move(edge.x+23,edge.y+15,{steps:4});await page.mouse.up();expect((await snapshot(page)).project.layers.find(l=>l.id===id).in).toBeGreaterThan(0);
 await page.locator('#editor-media').setInputFiles(path('tone.wav'));await expect(page.locator('.waveform')).toBeVisible({timeout:15000});
 await page.getByRole('button',{name:'Play',exact:true}).click();await expect.poll(async()=> (await snapshot(page)).frame).toBeGreaterThan(0);await page.getByRole('button',{name:'Pause',exact:true}).click();
 const position=(await snapshot(page)).frame;await page.waitForTimeout(150);expect((await snapshot(page)).frame).toBe(position);
 await expect(page.getByRole('button',{name:'Regenerate selection',exact:true})).toHaveCount(0); // audio has no irrelevant AI control
});
test('real masks stay attached until a real background exists, then actual cutout edits export',async({page})=>{
 test.setTimeout(120000);await open(page,'original.mp4');
 let state=await snapshot(page);const source=Object.values(state.assets).find(a=>a.kind==='video');
 const manifest={source_sha256:source.sha256,fps:source.fps,frames:source.frameCount,tracking_id:'demo-product-001',name:'Product',mask_file:'product_masks.npy'};
 await page.locator('#editor-mask-files').setInputFiles([{name:'masks.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(manifest))},{name:'product_masks.npy',mimeType:'application/octet-stream',buffer:await readFile(path('product_masks.npy'))}]);
 await expect(page.getByText('Attached mask',{exact:true})).toBeVisible({timeout:15000});state=await snapshot(page);const mask=state.project.layers.find(l=>l.type==='mask');
 expect(state.masks[mask.maskId].binding.source_sha256).toBe(source.sha256);
 expect(state.masks[mask.maskId].binding.frame_count).toBe(source.frameCount);
 expect(state.masks[mask.maskId].tracking_verification).toContain('NOT_VERIFIED');
 await page.locator(`[data-select="${mask.id}"]`).click();await expect(page.locator('[data-property="transform.x"]')).toBeDisabled();await expect(page.getByRole('button',{name:'Regenerate selection',exact:true})).toBeDisabled();
 await page.locator('#editor-media').setInputFiles(path('background.mp4'));await expect(page.locator('.media-card')).toHaveCount(2,{timeout:15000});await page.getByRole('button',{name:'Delete',exact:true}).click();
 await page.locator(`[data-select="${mask.id}"]`).click();state=await snapshot(page);const background=Object.values(state.assets).find(a=>a.name==='background.mp4');await page.locator('#background-choice').selectOption(background.id);await page.getByRole('button',{name:'Separate with background',exact:true}).click();
 await expect(page.getByRole('button',{name:'Unlock Product',exact:true})).toBeVisible({timeout:15000});const proof=(await snapshot(page)).project.preservation;expect(proof.source_sha256).toBe(source.sha256);expect(proof.background_sha256).toBe(background.sha256);expect(proof.protectedLayerIds).toContain(mask.id);await page.getByRole('button',{name:'Unlock Product',exact:true}).click();await property(page,'transform.x',70);
 await expect.poll(()=>page.locator('#preview').evaluate(canvas=>canvas.getContext('2d').getImageData(26,30,1,1).data[0])).toBeGreaterThan(180);
  await page.locator('#editor-media').setInputFiles(path('tone.wav'));await expect(page.locator('.waveform').last()).toBeVisible();
  await property(page,'start',.25);await property(page,'duration',.5);await property(page,'in',.25);await page.locator('[data-property="volume"]').fill('0.5');await page.locator('[data-property="volume"]').dispatchEvent('change');
  await page.locator(`[data-select="${mask.id}"]`).click();
 const beforeHash=createHash('sha256').update(await readFile(path('original.mp4'))).digest('hex');
 const download=page.waitForEvent('download',{timeout:90000});await page.getByRole('button',{name:'Export MP4',exact:true}).click();const exported=await download;const output=await exported.path();expect(exported.suggestedFilename()).toMatch(/\.mp4$/);
  const probe=callPython(['-B','-c',"import sys,json;from rendering.probe import ffprobe_json;print(json.dumps(ffprobe_json(__import__('pathlib').Path(sys.argv[1]),count_frames=True)))",output]);const data=JSON.parse(probe);expect(data.streams.find(s=>s.codec_type==='video').nb_read_frames).toBe('12');expect(data.streams.find(s=>s.codec_type==='audio').codec_name).toBe('aac');
  const audio=JSON.parse(callPython(['-B','-c',"import sys,json,numpy as n,subprocess;from rendering.tools import require_tool;raw=subprocess.check_output([require_tool('ffmpeg'),'-v','error','-i',sys.argv[1],'-map','0:a:0','-ac','1','-ar','8000','-f','f32le','-']);a=n.frombuffer(raw,dtype='<f4');print(json.dumps([float(n.sqrt(n.mean(a[:1200]**2))),float(n.sqrt(n.mean(a[2800:5200]**2))),float(n.sqrt(n.mean(a[6800:7600]**2)))]))",output]));expect(audio[0]).toBeLessThan(.005);expect(audio[1]).toBeGreaterThan(.015);expect(audio[2]).toBeLessThan(.005);
 const pixel=JSON.parse(callPython(['-B','-c',"import cv2,sys,json;c=cv2.VideoCapture(sys.argv[1]);ok,f=c.read();print(json.dumps(f[30,26].tolist()));c.release()",output]));expect(pixel[2]).toBeGreaterThan(180);expect(pixel[1]).toBeLessThan(80);
 expect(createHash('sha256').update(await readFile(path('original.mp4'))).digest('hex')).toBe(beforeHash);
 await page.screenshot({path:'docs/screenshots/editor-semantic.png',fullPage:true,animations:'disabled'});
});

test('current checkout serves capabilities and refuses cross-origin GET requests',async({request})=>{
 const response=await request.get('/api/capabilities');expect(response.status()).toBe(200);
 const capabilities=await response.json();
 const head=execFileSync('git',['-C',repo,'rev-parse','HEAD'],{encoding:'utf8',timeout:5000}).trim();
 expect(capabilities.renderingRevision).toBe(head);expect(capabilities.semanticRevision).toBe(head);
 expect((await request.get('/api/capabilities',{headers:{Origin:'https://unrelated.invalid'}})).status()).toBe(403);
});

test('invalid imported graph and transform edits retain the existing project',async({page})=>{
 const errors=[];page.on('pageerror',error=>errors.push(error.message));await open(page);
 const original=await snapshot(page),invalid=structuredClone(original);
 invalid.project.layers[0].id='bad" data-injected="yes';
 await page.locator('#editor-project-file').setInputFiles({name:'invalid.unflat',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(invalid))});
 await expect(page.locator('#editor-status')).toContainText('Invalid layer');
 expect((await snapshot(page)).project).toEqual(original.project);
 const video=original.project.layers.find(layer=>layer.type==='video');await page.locator(`[data-select="${video.id}"]`).click();
 await property(page,'transform.width',1000000000);
 await expect(page.locator('#editor-status')).toContainText('Invalid transform');
 expect((await snapshot(page)).project).toEqual(original.project);
 expect(await page.locator('[data-injected]').count()).toBe(0);expect(errors).toEqual([]);
});

test('unreferenced hostile asset identifiers render as inert attributes',async({page})=>{
 await open(page);const state=await snapshot(page),source=Object.values(state.assets)[0];
 const hostile='asset" data-injected="yes';state.assets[hostile]={...source,id:hostile,name:'Hostile metadata'};
 await page.locator('#editor-project-file').setInputFiles({name:'asset-metadata.unflat',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(state))});
 await expect(page.locator('#editor-status')).toContainText('Project opened.');
 const card=page.getByRole('button',{name:'Hostile metadata',exact:true});await expect(card).toBeVisible();
 expect(await card.getAttribute('data-add-asset')).toBe(hostile);
 expect(await page.locator('[data-injected]').count()).toBe(0);
});
test('mask import rejects another source hash without creating a fake object layer',async({page})=>{
 await open(page,'original.mp4');const state=await snapshot(page),source=Object.values(state.assets)[0];
 await page.locator('#editor-mask-files').setInputFiles([{name:'masks.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify({source_sha256:'wrong',fps:source.fps,frames:source.frameCount,tracking_id:'test'}))},{name:'product_masks.npy',mimeType:'application/octet-stream',buffer:await readFile(path('product_masks.npy'))}]);
 await expect(page.locator('#editor-status')).toContainText('do not match',{timeout:15000});expect((await snapshot(page)).project.layers.some(l=>l.type==='mask')).toBe(false);
});
test('filmed video with transforms and text exports the actual preview composition',async({page})=>{
 test.setTimeout(120000);await open(page);let state=await snapshot(page);
 const audio=state.project.layers.find(l=>l.type==='audio');if(audio){await page.locator(`[data-select="${audio.id}"]`).click();await page.getByRole('button',{name:'Unlink original sound',exact:true}).click();await page.getByRole('button',{name:'Delete',exact:true}).click();}
 state=await snapshot(page);const video=state.project.layers.find(l=>l.type==='video');await page.locator(`[data-select="${video.id}"]`).click();await property(page,'duration',.5);await property(page,'transform.rotation',12);await property(page,'transform.width',650);
 await page.getByRole('button',{name:'+ Text',exact:true}).click();await property(page,'text','UNFLAT');await property(page,'duration',.5);
  const whitePixels=()=>page.locator('#preview').evaluate(canvas=>{const pixels=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;let count=0;for(let i=0;i<pixels.length;i+=4)if(pixels[i]>220&&pixels[i+1]>220&&pixels[i+2]>220)count++;return count;});await expect.poll(whitePixels).toBeGreaterThan(100);const normalText=await whitePixels();await property(page,'transform.height',160);await expect.poll(whitePixels).toBeGreaterThan(normalText*1.2);
 const download=page.waitForEvent('download',{timeout:90000});await page.getByRole('button',{name:'Export MP4',exact:true}).click();const output=await (await download).path();
 const pixelCount=JSON.parse(callPython(['-B','-c',"import cv2,sys,json,numpy as n;c=cv2.VideoCapture(sys.argv[1]);ok,f=c.read();print(json.dumps({'ok':ok,'frames':int(c.get(cv2.CAP_PROP_FRAME_COUNT)),'bright':int(n.count_nonzero(n.min(f,axis=2)>220))}));c.release()",output]));expect(pixelCount.ok).toBe(true);expect(pixelCount.frames).toBeGreaterThan(10);expect(pixelCount.frames).toBeLessThan(20);expect(pixelCount.bright).toBeGreaterThan(100);
 await page.screenshot({path:'docs/screenshots/editor-film.png',fullPage:true,animations:'disabled'});
});
test('real source-track import preserves held frames, loops, fades and ducking in MP4',async({page})=>{
 test.setTimeout(120000);await open(page,'original.mp4');await page.locator('#editor-media').setInputFiles(path('tone.wav'));await expect(page.locator('.waveform')).toBeVisible();
 const state=await snapshot(page),video=Object.values(state.assets).find(a=>a.kind==='video'),audio=Object.values(state.assets).find(a=>a.kind==='audio');
 const ref=asset=>({asset_id:asset.id,sha256:asset.sha256,uri:asset.name});
 const timeline={fps:'12/1',canvas:{width:96,height:64,background:'black'},duration_ticks:24,video_track:[{shot_id:'Product',kind:'video',asset:ref(video),timeline_in:0,duration_ticks:24,source_in_ticks:0,freeze_tail_ticks:12,fit:'contain'}],audio:{tracks:[{role:'music',asset:ref(audio),timeline_in:0,duration_ticks:24,source_in_ticks:0,loop:true,gain_db:-6,fade_in_ticks:1,fade_out_ticks:1},{role:'voiceover',asset:ref(audio),timeline_in:3,duration_ticks:6,source_in_ticks:0,gain_db:-12}],ducking:{duck_db:-12,ramp_ticks:1}}};
 await page.locator('#editor-project-file').setInputFiles({name:'timeline.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(timeline))});await expect(page.locator('#editor-status')).toContainText('Source tracks opened.');expect((await snapshot(page)).project.layers.filter(l=>l.type==='audio')).toHaveLength(2);
 const download=page.waitForEvent('download',{timeout:90000});await page.getByRole('button',{name:'Export MP4',exact:true}).click();const output=await (await download).path();
 const measured=JSON.parse(callPython(['-B','-c',"import cv2,sys,json,numpy as n,subprocess;from rendering.tools import require_tool;c=cv2.VideoCapture(sys.argv[1]);frames=int(c.get(cv2.CAP_PROP_FRAME_COUNT));c.release();raw=subprocess.check_output([require_tool('ffmpeg'),'-v','error','-i',sys.argv[1],'-map','0:a:0','-ac','1','-ar','8000','-f','f32le','-']);a=n.frombuffer(raw,dtype='<f4');print(json.dumps({'frames':frames,'tail':float(n.sqrt(n.mean(a[10000:12000]**2)))}))",output]));expect(measured.frames).toBe(24);expect(measured.tail).toBeGreaterThan(.02);
});
