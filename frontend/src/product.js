import {emptyRun, ingest, viewRun, resolveFile} from './contracts.js';
import {openEditor} from './editor.js';
import {BackendClient,createCreator,validateReferences} from '/api/client.js';
import {saveReferences,restoreReferences} from './reference-draft.js';

const $ = selector => document.querySelector(selector);
const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const icons = {attach:'M12 5v14M5 12h14',close:'m6 6 12 12M6 18 18 6',download:'M12 3v12m-5-5 5 5 5-5M5 16v5h14v-5',chevron:'m9 5 7 7-7 7'};
const icon = name => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[name]}"/></svg>`;
let draft = {text:'',url:'',aspect:'16:9',duration:'12'};
try {draft = {...draft, ...JSON.parse(localStorage.getItem('unflat.brief') || '{}')};} catch {}
let attachments = [], creator = null, working = false, saved = false, message = '',controller=null,apiClient=null,operationId=null;
let referenceSave=Promise.resolve(),attachmentRevision=0;
function storeReferences(){attachmentRevision++;referenceSave=saveReferences([...attachments],validateReferences);referenceSave.catch(error=>{message=error.message;announce(message);});}

function persist() {
  const form = $('#idea-form');
  if (form) for (const field of ['text','url','aspect','duration']) draft[field] = form.elements[field].value;
  try {localStorage.setItem('unflat.brief', JSON.stringify(draft));return true;} catch {message='Your idea could not be saved in this browser.';return false;}
}
function announce(text) {$('#announcement').textContent = text;}
function render() {
  $('#app').innerHTML = `<header><a class="wordmark" href="/" aria-label="UNFLAT home"><span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>UNFLAT</a></header><main id="main" tabindex="-1" class="idea-space">${renderComposer()}</main>`;
  bind();
}
function renderComposer() {
  return `<section class="intro"><h1>What would you like<br> to create?</h1><p>A product, a story, a fresh perspective.</p></section>
  <form id="idea-form"><div class="composer"><label class="sr-only" for="idea">Your idea</label><textarea id="idea" name="text" required maxlength="16000" placeholder="Describe the video you have in mind…" ${working?'disabled':''}>${escape(draft.text)}</textarea><div class="attachments">${attachments.map((file,index)=>`<span class="attachment">${escape(file.name)}<button type="button" data-remove="${index}" aria-label="Remove ${escape(file.name)}" ${working?'disabled':''}>${icon('close')}</button></span>`).join('')}</div><div class="composer-actions"><button class="attach-button" type="button" id="attach" aria-label="Add reference files" title="Add reference files" ${working?'disabled':''}>${icon('attach')}</button><span class="attachment-hint">${attachments.length?`${attachments.length} reference${attachments.length===1?'':'s'}`:'Add a reference, if you like'}</span><button class="primary" type="submit" ${working||saved?'disabled':''}>${working?'Creating…':saved?'Saved':creator?'Create video':'Save idea'}</button></div></div>
  <details class="options"><summary>Video options ${icon('chevron')}</summary><div class="option-fields"><label>Format<select aria-label="Format" name="aspect" ${working?'disabled':''}>${['16:9','9:16','1:1'].map(value=>`<option ${draft.aspect===value?'selected':''}>${value}</option>`).join('')}</select></label><label>Length<select aria-label="Length" name="duration" ${working?'disabled':''}>${['12','15','30'].map(value=>`<option value="${value}" ${draft.duration===value?'selected':''}>${value} seconds</option>`).join('')}</select></label><label class="url-field">Product link <span>(optional)</span><input aria-label="Product link" name="url" type="url" placeholder="https://" value="${escape(draft.url)}" ${working?'disabled':''}></label></div></details>
  <p class="feedback ${message?'visible':''}" role="status">${escape(message || (creator?'':'Video creation is coming soon. Save your idea for later.'))}</p>${working?'<button type="button" id="cancel-generation">Cancel</button>':''}</form><button type="button" class="text-button open-video" id="open-video" ${working?'disabled':''}>${hasSavedProject()?'Continue editing':'Open a video to edit'}</button><input type="file" id="initial-video" accept="video/*" hidden>`;
}
function hasSavedProject(){try{return !!localStorage.getItem('unflat.project')||!!sessionStorage.getItem('unflat.backend.project');}catch{return false;}}
async function submit(event) {
  event.preventDefault();const savedText=persist();
  if (!creator) {
    try{await referenceSave;if(!savedText)throw new Error(message);saved=true;message='Idea saved. You can return to it anytime.';}
    catch(error){saved=false;message=error.message;}render();announce(message);return;
  }
  working = true; message = 'Creating your video. You can leave this page open.'; render(); announce(message);
  try {
    controller=new AbortController();operationId=operationId||sessionStorage.getItem('unflat.active.operation')||crypto.randomUUID();sessionStorage.setItem('unflat.active.operation',operationId);
    const output = await creator({brief:{...draft}, references:[...attachments],signal:controller.signal,operationId});
    try{await showResult(output);}finally{output.dispose?.();}
    sessionStorage.removeItem('unflat.active.operation');operationId=null;
  } catch(error){working = false;message=error.cancelOutcome?'Cancellation requested; remote completion is not verified.':`${error.code||'generation_failed'}: ${error.message}${error.jobId?' — job '+error.jobId+' can be resumed.':''}`;render();announce(message);}
  finally{controller=null;}
}
function bind() {
  if($('#cancel-generation'))$('#cancel-generation').onclick=()=>controller?.abort();
  if($('#open-video'))$('#open-video').onclick=async()=>{
    try{
      const saved=JSON.parse(sessionStorage.getItem('unflat.backend.project')||'null');
      if(saved&&apiClient){const version=await apiClient.request(`/api/projects/${saved.projectId}/manifest?version=${encodeURIComponent(saved.versionId)}`);
        await openEditor([],{editorSession:{client:apiClient,projectId:saved.projectId,versionId:version.id,manifest:version.manifest}});}
      else if(localStorage.getItem('unflat.project'))await openEditor();else $('#initial-video').click();
    }catch(error){announce(error.message);}
  };
  if($('#initial-video'))$('#initial-video').onchange=event=>openEditor([...event.target.files]);
  const form = $('#idea-form');
  if (form) {
    form.onsubmit = submit;
    form.oninput = () => {persist();operationId=null;sessionStorage.removeItem('unflat.active.operation'); saved = false; const button=form.querySelector('[type="submit"]');button.disabled=working;button.textContent=creator?'Create video':'Save idea';const feedback=form.querySelector('.feedback');feedback.textContent=creator?'':'Video creation is coming soon. Save your idea for later.';message='';};
    $('#attach').onclick = () => {persist();$('#reference-files').value='';$('#reference-files').click();};
    document.querySelectorAll('[data-remove]').forEach(button=>button.onclick=()=>{persist();attachments.splice(Number(button.dataset.remove),1);storeReferences();operationId=null;sessionStorage.removeItem('unflat.active.operation');saved=false;render();});
  }

}

// Frontend integration seam. The host supplies a real creator and existing core
// traces/media; no service endpoint, generation or progress is simulated here.
export function connectCreator(handler) {
  if(typeof handler!=='function')throw new TypeError('Creator must be a function.');
  creator=handler;saved=false;if(!working&&!document.body.classList.contains('editing'))render();
}
export function showResult({traces,files=new Map(),timeline=null,editorSession:session=null}) {
  if(session){working=false;return openEditor([],{editorSession:session});}
  const run=ingest(emptyRun(),traces);
  if(!(files instanceof Map))throw new TypeError('Media files must be a Map.');
  run.files=files;const view=viewRun(run);const file=resolveFile(files,traces.output_video||view.candidate?.asset_uri);working=false;
  if(!file?.file)throw new Error('The generated video file is not available.');
  return openEditor(timeline?[...new Set([...files.values()].map(entry=>entry.file).filter(Boolean))]:[file.file],{timeline,previewName:file.file.name});
}
$('#reference-files').onchange = event => {
  persist();const chosen=[...event.target.files];
  try{validateReferences([...attachments,...chosen]);attachments.push(...chosen);storeReferences();operationId=null;sessionStorage.removeItem('unflat.active.operation');message='';}catch(error){message=error.message;}
  saved=false;
  render();announce(`${attachments.length} references added.`);
};
function followSystem(){document.documentElement.dataset.theme=matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light';}
matchMedia('(prefers-color-scheme:dark)').addEventListener('change',followSystem);
followSystem();render();
restoreReferences(validateReferences).then(files=>{if(attachmentRevision===0&&!working&&!document.body.classList.contains('editing')){attachments=files;render();}}).catch(()=>{});
async function bootstrap(){
  try{
    const client=new BackendClient({baseUrl:location.origin,requestTimeoutMs:4000});
    const health=await client.request('/api/health');if(health.schema!=='unflat.backend/0.2')return;
    apiClient=client;
    if(health.capabilities?.generation)connectCreator(createCreator({baseUrl:location.origin,operationStore:sessionStorage,
      onProgress:event=>{if(working)announce(`${event.stage||'Generation'}: ${event.state||'running'}`);}}));
  }catch{/* Explicit offline/local editor remains usable; no simulated generation. */}
}
bootstrap();
