import {History,newProject,mediaLayer,uid,clone,duration,duplicate,trim,validateProject,active,resolvedLayer,commitValidated,removeLayer,moveLayer,unlinkLayers,linkOriginalAudio} from './editor-state.js';
import {pointerGesture} from './pointer-gesture.js';
import {Scene} from './editor-scene.js';
import {projectFromTimeline} from './editor-import.js';
import {loadBackendSession,failureMessage} from './backend-session.js';

const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $=s=>document.querySelector(s);
const icons={undo:'↶',redo:'↷',play:'▶',pause:'Ⅱ',eye:'◉',hidden:'○',lock:'●',unlock:'○',up:'↑',down:'↓',duplicate:'⧉',delete:'×'};
const toolIcon=name=>`<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${{eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0',hidden:'m3 3 18 18M10 5c7-1 12 7 12 7s-1 3-4 5M6 6c-3 2-4 6-4 6s4 7 10 7c2 0 3 0 4-1',lock:'M5 10h14v11H5zm3 0V6a4 4 0 0 1 8 0v4',unlock:'M5 10h14v11H5zm3 0V6a4 4 0 0 1 8-2'}[name]}"/></svg>`;
const button=(label,action,disabled=false,title='')=>`<button type="button" data-editor-action="${action}" ${disabled?'disabled':''} ${title?`title="${esc(title)}"`:''}>${label}</button>`;
const number=(label,key,value,disabled=false,attrs='')=>`<label>${label}<input type="number" data-property="${key}" value="${esc(value)}" ${disabled?'disabled':''} ${attrs}></label>`;
let history,assets={},masks={},selected=null,frame=0,playing=false,scene,exporting=false,capabilities={},message='',drawing=false,drawAgain=false,startClock=0,startFrame=0;
const current=()=>history.present;
const chosen=()=>resolvedLayer(current(),current().layers.find(layer=>layer.id===selected));
const time=f=>`${(f/current().fps).toFixed(2)}s`;
const blocked=layer=>!layer||layer.locked||layer.type==='mask';
let saveTimer,serverSession=null,exportController=null;
function save(){
  clearTimeout(saveTimer);const target=serverSession,snapshot=clone(current());
  saveTimer=setTimeout(()=>{
    if(target){target.save(snapshot).then(()=>{if(serverSession===target){sessionStorage.setItem('unflat.backend.project',JSON.stringify(target.snapshot()));status('Edits saved to a server version. Quality acceptance is pending.');}}).catch(error=>{if(serverSession===target)status(failureMessage(error));});return;}
    try{localStorage.setItem('unflat.project',JSON.stringify({project:snapshot,assets,masks}));}catch{status('Your project is too large to save in this browser. Save a project file instead.');}
  },100);
}
function commit(next){try{if(commitValidated(history,next,assets)){frame=Math.min(frame,duration(next)-1);save();renderPanels();draw();return true;}}catch(error){status(error.message);}return false;}
function update(fn){const next=clone(current());fn(next);commit(next);}
function status(text){message=text;const target=$('#editor-status');if(target)target.textContent=text;$('#announcement').textContent=text;}
async function request(path,data,raw=false){const response=await fetch(path,{method:'POST',headers:raw?{'X-File-Name':encodeURIComponent(data.name),'Content-Type':'application/octet-stream'}:{'Content-Type':'application/json'},body:raw?data:JSON.stringify(data)});const result=await response.json();if(!response.ok)throw new Error(result.error||'The operation could not be completed.');return result;}

export async function openEditor(files=[],options={}){
  clearTimeout(saveTimer);serverSession=null;
  scene?.pause();
  history=new History(newProject());assets={};masks={};selected=null;frame=0;playing=false;message='';
  document.body.classList.add('editing');
  $('#app').innerHTML=`<div class="editor" aria-busy="true" inert><header class="editor-top"><a class="wordmark" href="/">UNFLAT</a><input id="project-name" aria-label="Project name" value="Untitled film"><div class="history-controls">${button('↶','undo',true,'Undo (Ctrl+Z)')}${button('↷','redo',true,'Redo (Ctrl+Shift+Z)')}</div><div class="top-right">${button('Open project','open-project')}${button('Save project','save-project')}<button type="button" id="cancel-export" hidden>Cancel job</button><button type="button" class="primary" id="export-video">Export MP4</button></div></header>
  <div class="editor-body"><aside class="library"><div class="panel-heading"><h2>Layers</h2>${button('+ Text','text')}</div><div id="layers"></div><div class="panel-heading media-heading"><h2>Media</h2>${button('+ Add','media')}</div><div id="media-library"></div><button type="button" class="mask-import" data-editor-action="masks">Add object masks</button></aside>
  <section class="preview-panel" aria-label="Video preview"><div class="canvas-wrap"><div class="canvas-stage"><canvas id="preview" aria-label="Editable video preview"></canvas><div id="selection-overlay"></div></div></div><div class="transport"><button type="button" id="play" aria-label="Play">▶</button><span id="timecode">0.00s</span><input id="seek" type="range" min="0" max="1" value="0" step="1" aria-label="Playhead"><span id="total-time">0.00s</span></div></section>
  <aside class="inspector" id="properties" aria-label="Selected layer properties"></aside></div>
  <section class="timeline" aria-label="Multitrack timeline"><div class="timeline-heading"><h2>Timeline</h2><span>Drag a clip to move it. Drag its edges to trim.</span></div><div class="timeline-scroll" id="timeline-scroll"><div id="timeline-tracks"></div></div></section><div class="editor-status" id="editor-status" role="status"></div></div>
  <input id="editor-media" type="file" multiple accept="video/*,image/png,image/jpeg,image/webp,audio/*" hidden><input id="editor-mask-files" type="file" multiple accept=".json,.npy" hidden><input id="editor-project-file" type="file" accept=".unflat,.json" hidden>`;
  if(options.editorSession){
    serverSession=await loadBackendSession(options.editorSession);assets=serverSession.assets;history=new History(serverSession.project);
    const health=await serverSession.client.request('/api/health');capabilities={export:health.capabilities?.native_export===true,semantic:false,regeneration:false};
    sessionStorage.setItem('unflat.backend.project',JSON.stringify(serverSession.snapshot()));
  }else capabilities=await fetch('/api/capabilities').then(response=>response.json()).catch(()=>({}));
  scene=new Scene($('#preview'),assets,masks,{resolveAsset:serverSession?serverSession.url:undefined,onMediaError:error=>status(error.message)});
  bindShell();renderPanels();
  if(serverSession){selected=current().layers.find(layer=>layer.type==='video')?.id||null;renderPanels();status(serverSession.quality+(capabilities.export?'':'. Native export is unavailable; edits can be saved.'));}
  else if(files.length){await importMedia(files,!options.timeline);if(options.timeline){try{history=new History(projectFromTimeline(options.timeline,assets));selected=current().layers.find(layer=>layer.type==='video')?.id||null;save();renderPanels();}catch(error){status('The complete timeline could not be imported: '+error.message);}}}
  else {try{const saved=JSON.parse(localStorage.getItem('unflat.project')||'null');if(saved){validateProject(saved.project,saved.assets);assets=saved.assets;masks=saved.masks||{};scene.assets=assets;scene.masks=masks;history=new History(saved.project);status('Project restored.');renderPanels();}}catch{status('Your saved project could not be restored. Open its source files to begin.');}}
  await draw();
  $('.editor').removeAttribute('inert');$('.editor').setAttribute('aria-busy','false');
}

function renderPanels(){
  if(!history)return;
  const project=current(),layer=chosen(),rows=[...project.layers].reverse().map(item=>resolvedLayer(project,item));
  $('.canvas-stage').style.setProperty('--canvas-aspect',`${project.width}/${project.height}`);
  $('#project-name').value=project.name;
  $('#layers').innerHTML=rows.length?rows.map(item=>`<div class="layer-row ${selected===item.id?'selected':''}"><button type="button" class="layer-select" data-select="${esc(item.id)}"><span class="layer-kind">${esc({video:'V',image:'I',audio:'♪',text:'T',shape:'■',semantic:'◈',mask:'◈'}[item.type])}</span><span>${esc(item.name)}${item.type==='mask'?'<small>Attached mask</small>':''}</span></button><button type="button" data-toggle="visible" data-id="${esc(item.id)}" aria-label="${item.visible?'Hide':'Show'} ${esc(item.name)}" ${item.locked||item.type==='mask'?'disabled':''}>${toolIcon(item.visible?'eye':'hidden')}</button><button type="button" data-toggle="locked" data-id="${esc(item.id)}" aria-label="${item.locked?'Unlock':'Lock'} ${esc(item.name)}">${toolIcon(item.locked?'lock':'unlock')}</button></div>`).join(''):'<p class="panel-empty">Add a video, image or audio file to begin.</p>';
  $('#media-library').innerHTML=Object.values(assets).filter(asset=>asset.kind!=='mask').map(asset=>`<button type="button" class="media-card" data-add-asset="${esc(asset.id)}">${asset.thumbnail||asset.kind==='image'?`<img src="${esc(asset.thumbnail||asset.url)}" alt="">`:'<span class="audio-symbol">♪</span>'}<span>${esc(asset.name)}</span></button>`).join('');
  $('#properties').innerHTML=properties(layer);
  const total=duration(project),pixelsPerFrame=100/project.fps,trackWidth=Math.max(600,total*pixelsPerFrame+80);
  $('#timeline-tracks').style.width=`${trackWidth+150}px`;
  $('#timeline-tracks').innerHTML=`<div class="ruler"><span class="ruler-label">${project.fps.toFixed(2).replace(/\.00$/,'')} fps</span><div class="ruler-scale" style="width:${trackWidth}px">${Array.from({length:Math.ceil(total/project.fps)+1},(_,index)=>`<button data-seek-frame="${Math.min(total-1,Math.round(index*project.fps))}" style="left:${index*100}px" aria-label="Seek to ${index} seconds">${index}s</button>`).join('')}</div></div>${rows.map(item=>{const asset=assets[item.assetId];return `<div class="track-row" data-track-row="${esc(item.id)}"><div class="track-label">${esc(item.name)}</div><div class="track-lane"><div class="timeline-clip ${item.type} ${item.visible?'':'muted'} ${selected===item.id?'selected':''}" data-clip="${esc(item.id)}" tabindex="0" role="button" aria-label="${esc(item.name)} timeline clip" style="left:${item.start*pixelsPerFrame}px;width:${Math.max(6,item.duration*pixelsPerFrame)}px">${!blocked(item)?'<span class="trim-handle start" data-trim="start" aria-label="Trim start"></span>':''}${asset?.thumbnail&&item.type!=='audio'?`<img src="${esc(asset.thumbnail)}" alt="Source video thumbnail">`:''}${item.type==='audio'&&asset?.waveform?.length?waveform(asset.waveform):''}<span>${esc(item.type==='text'?item.text:item.name)}</span>${!blocked(item)?'<span class="trim-handle end" data-trim="end" aria-label="Trim end"></span>':''}</div></div></div>`}).join('')}<div id="timeline-playhead" style="left:${150+frame*pixelsPerFrame}px"></div>`;
  $('#seek').max=String(Math.max(0,total-1));$('#seek').value=String(frame);$('#total-time').textContent=time(total);
  $('[data-editor-action="undo"]').disabled=!history.past.length||exporting;
  $('[data-editor-action="redo"]').disabled=!history.future.length||exporting;
  $('#export-video').disabled=!capabilities.export||!project.layers.some(item=>item.type!=='mask')||exporting;
  $('#cancel-export').hidden=!exporting||!serverSession;
  $('.mask-import').disabled=!capabilities.semantic||!project.layers.some(item=>item.type==='video');
  bindPanels();selection();
  fitPreview();
}
function fitPreview(){const wrapper=$('.canvas-wrap'),stage=$('.canvas-stage');if(!wrapper||!stage)return;const ratio=current().width/current().height,width=Math.min(wrapper.clientWidth,wrapper.clientHeight*ratio);stage.style.width=`${width}px`;stage.style.height=`${width/ratio}px`;}

function waveform(peaks){const max=Math.max(.001,...peaks);return `<svg class="waveform" viewBox="0 0 ${peaks.length} 40" preserveAspectRatio="none" aria-label="Measured audio waveform">${peaks.map((peak,index)=>`<path d="M${index} ${20-peak/max*18}V${20+peak/max*18}"/>`).join('')}</svg>`;}
function properties(layer){
  if(!layer)return '<h2>Properties</h2><p class="panel-empty">Select a layer in the preview or timeline.</p>';
  const disabled=blocked(layer),t=layer.transform;
  const semantic=layer.type==='mask';
  const surfaces=Array.isArray(layer.environmental_text)?layer.environmental_text:[layer.environmental_text].filter(Boolean);
  return `<h2>${esc(layer.name)}</h2><label class="name-field">Name<input data-property="name" value="${esc(layer.name)}" ${layer.locked?'disabled':''}></label>${semantic?'<p class="blocker">This object is still part of the original video. Add an aligned replacement background to move or remove it.</p>':''}${layer.type!=='audio'?`<h3>Transform</h3><div class="property-grid">${number('X','transform.x',Math.round(t.x),disabled)}${number('Y','transform.y',Math.round(t.y),disabled)}${number('Width','transform.width',Math.round(t.width),disabled,'min="1"')}${number('Height','transform.height',Math.round(t.height),disabled,'min="1"')}${number('Rotation','transform.rotation',t.rotation,disabled,'min="-360" max="360"')}</div>`:''}
  <h3>Timing</h3><div class="property-grid">${number('Start (s)','start',+(layer.start/current().fps).toFixed(3),disabled,'min="0" step="0.1"')}${number('Length (s)','duration',+(layer.duration/current().fps).toFixed(3),disabled,'min="0.05" step="0.1"')}${number('Source in (s)','in',+(layer.in/current().fps).toFixed(3),disabled||['text','image','shape'].includes(layer.type),'min="0" step="0.1"')}</div>
  ${layer.type==='text'?`<h3>Text</h3><label>Caption<textarea data-property="text" ${disabled?'disabled':''}>${esc(layer.text)}</textarea></label><div class="property-grid">${number('Size','fontSize',layer.fontSize,disabled,'min="8" max="300"')}<label>Colour<input type="color" data-property="color" value="${esc(layer.color)}" ${disabled?'disabled':''}></label></div>`:''}
  ${layer.environmental_text?`<h3>Surface text</h3> ${surfaces.map((surface,index)=>"<label>"+esc(surface.surface_id||"Lettering")+"<textarea data-property=\"environmental_text."+index+"\" maxlength=\"240\" "+(disabled?"disabled":"")+">"+esc(surface.text)+"</textarea></label>").join("")}<p>Native export applies the lettering to its tracked surface.</p>`:''}
  ${layer.type==='shape'?`<label>Colour<input type="color" data-property="color" value="${esc(layer.color)}" ${disabled?'disabled':''}></label>`:''}
  ${layer.type==='audio'?`<h3>Audio</h3><label>Volume<input type="range" data-property="volume" min="0" max="1" step="0.01" value="${layer.volume}" ${disabled?'disabled':''}></label><label>Track<select data-property="role" ${disabled?'disabled':''}>${['Original audio','Music','Voiceover'].map(role=>`<option ${layer.role===role?'selected':''}>${role}</option>`).join('')}</select></label>`:''}
  <div class="layer-actions">${layer.linkedGroupId?button("Unlink original sound","unlink",disabled):""}${button('Duplicate','duplicate',disabled)}${button('Delete','delete',disabled)}${button('Move up','up',disabled||current().layers.at(-1)?.id===layer.id)}${button('Move down','down',disabled||current().layers[0]?.id===layer.id)}</div>
  ${semantic?`<h3>Background</h3><label>Replacement video<select id="background-choice"><option value="">Choose a video</option>${Object.values(assets).filter(asset=>asset.kind==='video'&&asset.id!==layer.assetId).map(asset=>`<option value="${esc(asset.id)}">${esc(asset.name)}</option>`).join('')}</select></label>${button('Separate with background','separate',layer.locked||!capabilities.semantic)}`:''}
  ${['mask','semantic','video','image'].includes(layer.type)?`<h3>AI edit</h3><button disabled title="A targeted-generation service and protected-pixel validation are not connected.">Regenerate selection</button><p class="blocker">Targeted generation is not connected yet.</p>`:''}`;
}

function bindShell(){
  new ResizeObserver(fitPreview).observe($('.canvas-wrap'));
  $('#project-name').onchange=event=>update(project=>project.name=event.target.value||'Untitled film');
  document.querySelectorAll('.editor-top [data-editor-action]').forEach(element=>element.onclick=()=>action(element.dataset.editorAction));
  $('#editor-media').onchange=event=>importMedia([...event.target.files]);
  $('#editor-mask-files').onchange=event=>importMasks([...event.target.files]);
  $('#editor-project-file').onchange=async event=>{
    const file=event.target.files[0];if(!file)return;
    try{
      if(file.size>4*1024*1024)throw new Error('Project files are limited to 4 MB.');
      const data=JSON.parse(await file.text());
      if(data.video_track)history=new History(projectFromTimeline(data,assets));
      else if(serverSession){
        validateProject(data.project,serverSession.assets);
        if(data.project.layers.some(layer=>['mask','semantic'].includes(layer.type)))throw new Error('Server project files require registered semantic evidence.');
        history=new History(data.project);
      }else{
        validateProject(data.project,data.assets);history=new History(data.project);assets=data.assets;masks=data.masks||{};scene.assets=assets;scene.masks=masks;
      }
      selected=null;frame=0;save();renderPanels();await draw();
      status(data.video_track?'Source tracks opened. Captions use Arial in the editor.':'Project opened.');
    }catch(error){status(error.message||'This project could not be opened.');}
  };
  $('#export-video').onclick=exportVideo;
  $('#cancel-export').onclick=()=>exportController?.abort();
  $('#play').onclick=togglePlay;
  $('#seek').oninput=event=>seek(Number(event.target.value));
  $('#preview').onpointerdown=canvasDown;
  $('#timeline-scroll').addEventListener('pointerdown',event=>{const clip=event.target.closest('[data-clip]');if(clip)timelineDown(event,clip);});
  document.onkeydown=event=>{
    if(!history||!document.body.classList.contains('editing')||event.target.closest('input,textarea,select')||exporting)return;
    if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();action(event.shiftKey?'redo':'undo');}
    else if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='y'){event.preventDefault();action('redo');}
    else if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='d'){event.preventDefault();action('duplicate');}
    else if(['Delete','Backspace'].includes(event.key)){event.preventDefault();action('delete');}
    else if(event.code==='Space'){event.preventDefault();togglePlay();}
    else if(event.key==='ArrowRight'){event.preventDefault();seek(Math.min(duration(current())-1,frame+1));}
    else if(event.key==='ArrowLeft'){event.preventDefault();seek(Math.max(0,frame-1));}
  };
}
function bindPanels(){
  document.querySelectorAll('.editor-body [data-editor-action]').forEach(element=>element.onclick=()=>action(element.dataset.editorAction));
  document.querySelectorAll('[data-select]').forEach(element=>element.onclick=()=>select(element.dataset.select));
  document.querySelectorAll('[data-toggle]').forEach(element=>element.onclick=()=>update(project=>{const layer=project.layers.find(item=>item.id===element.dataset.id);layer[element.dataset.toggle]=!layer[element.dataset.toggle];}));
  document.querySelectorAll('[data-add-asset]').forEach(element=>element.onclick=()=>addAsset(assets[element.dataset.addAsset]));
  document.querySelectorAll('[data-property]').forEach(input=>input.onchange=()=>property(input));
  document.querySelectorAll('[data-seek-frame]').forEach(element=>element.onclick=()=>seek(Number(element.dataset.seekFrame)));
  document.querySelectorAll('[data-clip]').forEach(element=>element.onkeydown=event=>{if(event.key==='Enter'){select(element.dataset.clip);event.preventDefault();}});
}
function select(id){selected=id;renderPanels();$('#properties').scrollTop=0;}
function action(name){
  if(exporting)return;
  if(['undo','redo'].includes(name)){stop();if(history[name]()){frame=Math.min(frame,duration(current())-1);save();renderPanels();draw();}return;}
  if(name==='media'){if(serverSession){status('Additional source registration is unavailable in this connected editor. Existing sources remain editable.');return;}$('#editor-media').value='';$('#editor-media').click();return;}
  if(name==='masks'){if(serverSession){status('Source-bound server mask import is unavailable.');return;}$('#editor-mask-files').value='';$('#editor-mask-files').click();return;}
  if(name==='open-project'){$('#editor-project-file').value='';$('#editor-project-file').click();return;}
  if(name==='save-project'){if(serverSession){save();status('Saving server version…');return;}downloadJSON({project:current(),assets,masks},`${current().name}.unflat`);return;}
  if(name==='text'){const project=clone(current()),layer={id:uid(),type:'text',name:'Text',text:'Your text',fontSize:48,color:'#ffffff',start:frame,in:0,duration:Math.max(1,Math.round(project.fps*3)),visible:true,locked:false,volume:1,transform:{x:project.width/2,y:project.height*.8,width:project.width*.7,height:80,rotation:0}};project.layers.push(layer);selected=layer.id;commit(project);return;}
  const layer=chosen();
  if(name==='separate'&&layer?.type==='mask'&&!layer.locked){separate(layer);return;}
  if(blocked(layer))return;
  if(name==='duplicate'){try{commit(duplicate(current(),layer.id));}catch(error){status(error.message);}return;}
  if(name==='unlink'){try{commit(unlinkLayers(current(),layer.id));}catch(error){status(error.message);}return;}
  if(name==='delete'){try{if(commit(removeLayer(current(),layer.id))){selected=null;renderPanels();}}catch(error){status(error.message);}return;}
  if(['up','down'].includes(name)){update(project=>{const index=project.layers.findIndex(item=>item.id===layer.id),target=index+(name==='up'?1:-1);if(target>=0&&target<project.layers.length)[project.layers[index],project.layers[target]]=[project.layers[target],project.layers[index]];});return;}
  if(name==='separate')separate(layer);
}
function property(input){
  const layer=chosen(),key=input.dataset.property;if(!layer||layer.locked||(layer.type==='mask'&&key!=='name'))return;
  let value=input.value;if(input.type==='number'||input.type==='range')value=Number(value);
  if(typeof value==='number'&&!Number.isFinite(value))return;
  const next=clone(current()),target=next.layers.find(item=>item.id===layer.id);
  if(key.startsWith('transform.')){target.transform[key.slice(10)]=value;for(const annotation of next.layers.filter(item=>item.parentClipId===target.id))annotation.transform=clone(target.transform);}
  else if(['start','duration','in'].includes(key)){
    const group=target.linkedGroupId?next.layers.filter(l=>l.linkedGroupId===target.linkedGroupId):[target];
    if(group.some(l=>l.locked)){status('Unlock the linked layer before changing its timing.');renderPanels();return;}
    for(const item of group)item[key]=Math.round(value*next.fps);
  }
  else if(key.startsWith('environmental_text.')&&target.environmental_text){
    const surfaces=Array.isArray(target.environmental_text)?target.environmental_text:[target.environmental_text];
    const surface=surfaces[Number(key.slice('environmental_text.'.length))];
    if(!surface||!value.trim()){status('Surface text cannot be empty.');renderPanels();return;}
    surface.text=value;
  }
  else target[key]=value;
  try{
    const asset=assets[target.assetId];if(asset&&['video','audio','semantic'].includes(target.type)&&!target.loop&&!target.freezeTail&&(target.in+target.duration)/next.fps>asset.duration+.001)throw new Error('The trim extends past the source file.');
    validateProject(next,assets);commit(next);
  }catch(error){status(error.message);renderPanels();}
}

async function importMedia(files,addToTimeline=true){
  stop();status('Opening media…');
  try{for(const file of files){const asset=await request('/api/media',file,true);assets[asset.id]=asset;if(addToTimeline)addAsset(asset);}save();status('');}catch(error){status(error.message);}renderPanels();await draw();
}
function addAsset(asset){
  if(!asset||asset.kind==='mask')return;
  const project=clone(current());
  if(!project.layers.length&&['video','image'].includes(asset.kind)){
    const ratio=Math.min(1,1280/Math.max(asset.width,asset.height));project.width=Math.max(16,Math.round(asset.width*ratio/2)*2);project.height=Math.max(16,Math.round(asset.height*ratio/2)*2);project.fps=asset.kind==='video'?Math.min(60,Math.max(1,asset.fps)):30;
  }
  const layer=mediaLayer(asset,project,frame);project.layers.push(layer);selected=layer.id;
  if(asset.kind==='audio')layer.role='Music';
  if(asset.kind==='video'&&asset.hasAudio){const audio=mediaLayer(asset,project,frame,'audio');audio.name='Original audio';audio.role='Original audio';project.layers.unshift(audio);linkOriginalAudio(project);}
  commit(project);
}
async function importMasks(files){
  const layer=chosen()?.type==='video'?chosen():current().layers.find(item=>item.type==='video');if(!layer){status('Select the source video first.');return;}
  try{
    const manifestFile=files.find(file=>file.name.endsWith('.json')),npy=files.find(file=>file.name.endsWith('.npy'));
    if(!manifestFile||!npy)throw new Error('Choose the mask manifest and its NumPy mask file together.');
    if(manifestFile.size>8192)throw new Error('Mask manifests are limited to 8 KB.');
    const manifest=JSON.parse(await manifestFile.text());if(manifest.mask_file&&manifest.mask_file!==npy.name)throw new Error('Choose the mask file named in this manifest.');
    const base=current(),encoded=encodeURIComponent(JSON.stringify({...manifest,sourceId:layer.assetId}));
    if(encoded.length>8192)throw new Error('Encoded mask manifest exceeds the allowance.');
    status('Reading object masks…');
    const response=await fetch('/api/masks',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Mask-Manifest':encoded},body:npy});
    const mask=await response.json();if(!response.ok)throw new Error(mask.error||'The object mask could not be imported.');
    if(current()!==base)throw new Error('The project changed while importing masks. Review the current project before retrying.');
    masks[mask.id]=mask;
    const annotation={...clone(layer),id:uid(),name:mask.name,type:'mask',maskId:mask.id,parentClipId:layer.id,locked:false,volume:0};
    delete annotation.linkedGroupId;
    const next=clone(current());next.layers.push(annotation);
    if(commit(next))status('Object masks added. A replacement background is needed to move this object.');
  }catch(error){status(error.message);}
}
async function separate(layer){
  const backgroundId=$('#background-choice')?.value;if(!backgroundId){status('Choose a replacement video first.');return;}
  if(current().layers.find(item=>item.id===layer.parentClipId)?.locked){status('Unlock the source video before replacing its background.');return;}
  try{
    status('Checking the protected object…');
    const baseProject=current();
    const attached=baseProject.layers.filter(item=>item.type==='mask'&&item.parentClipId===layer.parentClipId);
    if(attached.some(item=>item.locked))throw new Error('Unlock the attached object layers before changing their background.');
    const evidence=await request('/api/compose',{sourceId:layer.assetId,backgroundId,maskId:layer.maskId,maskIds:attached.map(item=>item.maskId)});
    if(current()!==baseProject)throw new Error('The project changed during validation. Review the current project and retry.');
    if(evidence.source_sha256!==assets[layer.assetId]?.sha256||evidence.background_sha256!==assets[backgroundId]?.sha256)throw new Error('Preservation evidence does not match the selected sources.');
    const project=unlinkLayers(clone(baseProject),layer.parentClipId);
    {
      const base=project.layers.find(item=>item.id===layer.parentClipId);if(!base)throw new Error('The source clip is missing.');
      // A real supplied background fills the entire frame. No clean plate is invented.
      base.assetId=backgroundId;base.name='Background';
      for(const item of attached){const target=project.layers.find(candidate=>candidate.id===item.id);target.type='semantic';target.start=base.start;target.in=base.in;target.duration=base.duration;target.transform=clone(base.transform);delete target.parentClipId;target.locked=true;}
    }
    project.preservation={operation:'replace_background',protectedLayerIds:attached.map(item=>item.id),...evidence};
    if(commit(project))status('Object separated over your replacement background. Unlock it to transform it.');
  }catch(error){status(error.message);}
}

async function draw(){
  if(!scene||!history||exporting)return;if(drawing){drawAgain=true;return;}drawing=true;
  try{await scene.draw(current(),frame,{exact:!playing});$('#timecode').textContent=time(frame);$('#seek').value=String(frame);const head=$('#timeline-playhead');if(head)head.style.left=`${150+frame*100/current().fps}px`;selection();}catch(error){status(error.message);}finally{drawing=false;if(drawAgain){drawAgain=false;draw();}}
}
function selection(){
  const overlay=$('#selection-overlay'),layer=chosen();if(!layer||layer.type==='audio'||!active(layer,frame)){overlay.innerHTML='';delete overlay.dataset.signature;return;}
  const project=current(),t=layer.transform;
  let box={x:0,y:0,width:1,height:1};
  if(['mask','semantic'].includes(layer.type)){
    const mask=masks[layer.maskId],entry=scene.maskFrame(project,layer,frame);if(!entry?.bbox||entry.state!=='tracked')return;
    const [x,y,width,height]=entry.bbox;box={x:x/mask.width,y:y/mask.height,width:width/mask.width,height:height/mask.height};
  }
  const x=t.x+(box.x-.5)*t.width,y=t.y+(box.y-.5)*t.height;
  const markup=`<div class="transform-box ${blocked(layer)?'locked':''}" style="left:${x/project.width*100}%;top:${y/project.height*100}%;width:${box.width*t.width/project.width*100}%;height:${box.height*t.height/project.height*100}%;transform:rotate(${t.rotation}deg);transform-origin:${(t.x-x)/(box.width*t.width)*100}% ${(t.y-y)/(box.height*t.height)*100}%">${blocked(layer)?'':`<button type="button" class="resize-handle" aria-label="Resize selected layer" data-handle="resize"></button><button type="button" class="rotate-handle" aria-label="Rotate selected layer" data-handle="rotate"></button>`}</div>`;
  if(overlay.dataset.signature!==markup){overlay.innerHTML=markup;overlay.dataset.signature=markup;}
  overlay.querySelectorAll('[data-handle]').forEach(handle=>{
    handle.onpointerdown=event=>transformDown(event,handle.dataset.handle);
    handle.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key))return;event.preventDefault();const delta=['ArrowRight','ArrowUp'].includes(event.key)?1:-1;update(project=>{const target=project.layers.find(item=>item.id===selected);if(handle.dataset.handle==='rotate')target.transform.rotation+=delta*5;else{target.transform.width=Math.max(1,target.transform.width+delta*10);target.transform.height=Math.max(1,target.transform.height+delta*10);}});};
  });
}
function point(event){const rect=$('#preview').getBoundingClientRect();return {x:(event.clientX-rect.left)/rect.width*current().width,y:(event.clientY-rect.top)/rect.height*current().height};}
async function canvasDown(event){if(exporting)return;stop();try{const p=point(event),hit=await scene.hit(current(),frame,p.x,p.y);select(hit?.id||null);if(hit&&!blocked(hit))transformDown(event,'move');}catch{status('This object could not be selected. Check that its source files are available.');}}
function transformDown(event,kind){
  if(exporting)return;const layer=chosen();if(blocked(layer))return;event.preventDefault();stop();const original=clone(current()),origin=point(event),t=clone(layer.transform);
  const move=event=>{
    const p=point(event),next=clone(original),target=next.layers.find(item=>item.id===layer.id);
    if(kind==='move'){target.transform.x=t.x+p.x-origin.x;target.transform.y=t.y+p.y-origin.y;}
    if(kind==='resize'){const scale=Math.max(.05,Math.hypot(p.x-t.x,p.y-t.y)/Math.max(1,Math.hypot(origin.x-t.x,origin.y-t.y)));target.transform.width=t.width*scale;target.transform.height=t.height*scale;}
    if(kind==='rotate')target.transform.rotation=Math.round(t.rotation+(Math.atan2(p.y-t.y,p.x-t.x)-Math.atan2(origin.y-t.y,origin.x-t.x))*180/Math.PI);
    for(const annotation of next.layers.filter(item=>item.parentClipId===target.id))annotation.transform=clone(target.transform);
    history.present=next;draw();
  };
  pointerGesture(event,{capture:$('#preview'),move,commit:()=>{const next=history.present;history.present=original;commit(next);renderPanels();draw();},cancel:()=>{history.present=original;renderPanels();draw();}});
}
function timelineDown(event,element){
  if(exporting)return;const layer=current().layers.find(item=>item.id===element.dataset.clip);select(layer.id);if(blocked(layer))return;
  event.preventDefault();stop();const original=clone(current()),origin=event.clientX,mode=event.target.dataset.trim;
  const move=event=>{try{const delta=Math.round((event.clientX-origin)*current().fps/100);const next=mode?trim(original,layer.id,mode==='start'?delta:0,mode==='end'?delta:0,assets[layer.assetId]):moveLayer(original,layer.id,layer.start+delta);validateProject(next,assets);history.present=next;renderPanels();draw();}catch(error){status(error.message);}};
  pointerGesture(event,{capture:$('#timeline-scroll'),move,commit:()=>{const next=history.present;history.present=original;commit(next);renderPanels();draw();},cancel:()=>{history.present=original;renderPanels();draw();}});
}
function seek(value){stop();frame=Math.max(0,Math.min(duration(current())-1,Math.round(value)));draw();}
function stop(){playing=false;scene?.pause();if($('#play')){$('#play').textContent='▶';$('#play').setAttribute('aria-label','Play');}}
function togglePlay(){if(exporting)return;if(playing){stop();return;}if(frame>=duration(current())-1)frame=0;playing=true;startClock=performance.now();startFrame=frame;$('#play').textContent='Ⅱ';$('#play').setAttribute('aria-label','Pause');scene.syncAudio(current(),frame,true);tick();}
function tick(){if(!playing)return;frame=startFrame+Math.floor((performance.now()-startClock)/1000*current().fps);if(frame>=duration(current())){frame=duration(current())-1;stop();draw();return;}scene.syncAudio(current(),frame,true);draw();requestAnimationFrame(tick);}
async function exportVideo(){
  if(exporting)return;stop();const project=clone(current()),before=frame;exporting=true;renderPanels();document.querySelectorAll('.editor button:not(#cancel-export),.editor input,.editor select,.editor textarea').forEach(element=>element.disabled=true);
  try{
    if(serverSession){
      clearTimeout(saveTimer);exportController=new AbortController();
      const key='unflat.export.'+serverSession.projectId;
      const operation=JSON.parse(sessionStorage.getItem(key)||'null')||{operationId:crypto.randomUUID()};
      sessionStorage.setItem(key,JSON.stringify(operation));status('Exporting the saved server graph. Quality acceptance is pending.');
      const output=await serverSession.export(project,{signal:exportController.signal,operationId:operation.operationId,
        jobId:operation.jobId,onJob:jobId=>{operation.jobId=jobId;sessionStorage.setItem(key,JSON.stringify(operation));}});
      const link=document.createElement('a');link.href=output.url;link.download=`${project.name}.mp4`;link.click();
      sessionStorage.removeItem(key);status('Server export completed. Quality acceptance is pending.');return;
    }
    drawAgain=false;while(drawing)await new Promise(resolve=>requestAnimationFrame(resolve));
    validateProject(project,assets);const session=await request('/api/exports',project);
    for(let index=0;index<session.frames;index++){
      await scene.draw(project,index,{exact:true});const blob=await new Promise(resolve=>scene.canvas.toBlob(resolve,'image/png'));
      if(!blob)throw new Error('Frame encoding failed; no empty frame was uploaded.');
      const response=await fetch(`/api/exports/${session.id}/frames/${index}`,{method:'POST',headers:{'Content-Type':'image/png'},body:blob});if(!response.ok)throw new Error('A frame could not be exported.');
      status(`Exporting ${index+1} of ${session.frames} frames…`);
    }
    status('Finishing your MP4…');const output=await request(`/api/exports/${session.id}/finish`,{});const link=document.createElement('a');link.href=output.url;link.download=`${project.name}.mp4`;link.click();status('MP4 exported. Your source files are unchanged.');
  }catch(error){status(failureMessage(error));}finally{exportController=null;exporting=false;frame=before;document.querySelectorAll('.editor button,.editor input,.editor select,.editor textarea').forEach(element=>element.disabled=false);renderPanels();draw();}
}
function downloadJSON(data,name){const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}

// Test/host inspection: project snapshots are copies; mutations still go through history.
export const editorSnapshot=()=>({project:clone(current()),assets:clone(assets),masks:clone(masks),frame,selected,undo:history.past.length,redo:history.future.length});
