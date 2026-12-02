import {test,expect} from '@playwright/test';
import {spawn} from 'node:child_process';
import {mkdtemp,mkdir,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {once} from 'node:events';

let child,stopFile;
test.beforeAll(async()=>{
 const port=process.env.BACKEND_TEST_PORT;
 if(!port)throw new Error('BACKEND_TEST_PORT and matching UNFLAT_BACKEND_URL are required for isolated Backend browser tests.');
 const localTemp=process.platform==='win32'?join(process.env.LOCALAPPDATA,'Temp'):tmpdir();
 const parent=fileURLToPath(new URL('../../test-results/backend-api/',import.meta.url));
 await mkdir(parent,{recursive:true});const root=await mkdtemp(join(parent,'api-'));stopFile=join(root,'stop');
 const script=`import sys,json,threading,time
from pathlib import Path
from backend.service import Service
from backend.http import Server
s=Service(sys.argv[1],{'fixture':True,'generation_callable':'creative.experiments.editor_fixture:generate','generation_requires_paid':False})
s.start()
h=Server(('127.0.0.1',int(sys.argv[2])),s,token='b'*32)
threading.Thread(target=h.serve_forever,daemon=True).start()
print('READY',flush=True)
while not Path(sys.argv[1],'stop').exists(): time.sleep(.1)
h.shutdown();h.server_close();s.close()
`;
 child=spawn(process.env.PYTHON||'python',['-B','-c',script,root,port],{cwd:fileURLToPath(new URL('../../../',import.meta.url)),
  env:{...process.env,TEMP:localTemp,TMP:localTemp},windowsHide:true,stdio:['ignore','pipe','pipe']});
 await new Promise((resolve,reject)=>{let diagnostic='';const timer=setTimeout(()=>reject(new Error('Backend fixture startup timeout '+diagnostic)),10000);
  child.stderr.on('data',chunk=>diagnostic=(diagnostic+chunk).slice(-1000));child.once('error',reject);
  child.once('exit',code=>{clearTimeout(timer);reject(new Error('Backend fixture exited '+code+' '+diagnostic));});
  child.stdout.on('data',chunk=>{if(String(chunk).includes('READY')){clearTimeout(timer);resolve();}});
 });
});
test.afterAll(async()=>{
 if(!child)return;await writeFile(stopFile,'stop');let timer;
 try{await Promise.race([once(child,'exit'),new Promise(resolve=>{timer=setTimeout(()=>{child.kill();resolve();},5000);})]);}
 finally{clearTimeout(timer);}
});

test('standard page uses actual Backend, editable source tracks, immutable saves and secure restoration',async({page})=>{
 test.setTimeout(60000);const requests=[];page.on('request',request=>requests.push(request.url()));
 await page.goto('/');await expect(page.getByRole('button',{name:'Create video',exact:true})).toBeVisible();
 await page.locator('#idea').fill('Offline authored flower fixture. This test does not generate AI content.');
 await page.getByRole('button',{name:'Create video',exact:true}).click();
 await expect(page.locator('.editor')).toBeVisible({timeout:30000});
 await expect(page.locator('#editor-status')).toContainText('Offline fixture');
 await expect(page.locator('#export-video')).toBeDisabled();
 let state=await page.evaluate(async()=> (await import('/src/editor.js')).editorSnapshot());
 expect(state.project.layers.filter(layer=>layer.type==='video')).toHaveLength(2);
 const first=state.project.layers.find(layer=>layer.type==='video');
 await page.locator(`[data-select="${first.id}"]`).click();
 await page.locator('[data-property="transform.x"]').fill('75');await page.locator('[data-property="transform.x"]').press('Tab');
 await expect(page.locator('#editor-status')).toContainText('Edits saved to a server version');
 const saved=await page.evaluate(()=>sessionStorage.getItem('unflat.backend.project'));expect(saved).not.toContain('media_token');
 expect(requests.some(url=>url.includes('/api/exports'))).toBe(false);
 await page.reload();await page.getByRole('button',{name:'Continue editing',exact:true}).click();
 await expect(page.locator('.editor')).toHaveAttribute('aria-busy','false');
 state=await page.evaluate(async()=> (await import('/src/editor.js')).editorSnapshot());
 expect(state.project.layers.find(layer=>layer.id===first.id).transform.x).toBe(75);
 expect(state.project.layers.filter(layer=>layer.type==='video')).toHaveLength(2);
 expect(requests.some(url=>url.includes('/media-token'))).toBe(true);
});

test('reference draft survives reload as actual Files and retains bounded upload policy',async({page})=>{
 await page.goto('/');await page.locator('#idea').fill('Reference persistence fixture');
 await page.locator('#reference-files').setInputFiles({name:'authored.png',mimeType:'image/png',buffer:Buffer.from('OFFLINE_FILE_STORAGE_FIXTURE')});
 await expect(page.locator('.attachment')).toContainText('authored.png');
 await page.waitForFunction(async()=>{const {restoreReferences}=await import('/src/reference-draft.js');return (await restoreReferences(()=>{})).length===1;});
 await page.reload();await expect(page.locator('.attachment')).toContainText('authored.png');
 const tooMany=Array.from({length:8},(_,i)=>({name:`extra-${i}.png`,mimeType:'image/png',buffer:Buffer.from('fixture')}));
 await page.locator('#reference-files').setInputFiles(tooMany);await expect(page.locator('.feedback')).toContainText('eight');
 await expect(page.locator('.attachment')).toHaveCount(1);
});
