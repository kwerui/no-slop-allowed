export const clone = value => structuredClone(value);
export const uid = () => crypto.randomUUID();
export const active = (layer, frame) => layer.visible && frame >= layer.start && frame < layer.start + layer.duration;
export function sourceTime(project,layer,frame,asset){
  if(layer.type==='image')return 0;
  const ticks=frame-layer.start+layer.in,raw=ticks/project.fps;
  if(!Number.isFinite(raw)||raw<0||!Number.isFinite(asset.duration)||asset.duration<=0)throw new Error('Source-time evidence is unavailable.');
  if(layer.loop)return (ticks%(asset.duration*project.fps))/project.fps;
  if(raw>=asset.duration){
    if(layer.freezeTail>0&&frame-layer.start>=layer.duration-layer.freezeTail)return Math.max(0,asset.duration-.001);
    throw new Error('Required source interval is unavailable; no implicit frozen frame.');
  }
  return raw;
}
export function newProject(width=1280,height=720,fps=30) {
  return {schema:'unflat.editor/1',id:uid(),name:'Untitled film',width,height,fps,background:'#111713',layers:[]};
}
export const duration = project => Math.max(1,...project.layers.filter(layer=>layer.type!=='mask').map(layer=>layer.start+layer.duration));
export function mediaLayer(asset,project,start=0,type=asset.kind) {
  const ratio=Math.min(project.width/(asset.width||project.width),project.height/(asset.height||project.height));
  return {id:uid(),name:asset.name,type,assetId:asset.id,start,in:0,duration:Math.max(1,Math.floor((asset.duration||5)*project.fps+1e-6)),visible:true,locked:false,volume:1,transform:{x:project.width/2,y:project.height/2,width:(asset.width||project.width)*ratio,height:(asset.height||project.height)*ratio,rotation:0}};
}
export function resolvedLayer(project,layer){if(layer?.type!=='mask')return layer;const parent=project.layers.find(item=>item.id===layer.parentClipId);return parent?{...layer,start:parent.start,in:parent.in,duration:parent.duration,transform:parent.transform,visible:layer.visible&&parent.visible}: {...layer,visible:false};}
export class History {
  constructor(project){this.present=clone(project);this.past=[];this.future=[];}
  commit(next){if(JSON.stringify(next)===JSON.stringify(this.present))return false;this.past.push(clone(this.present));if(this.past.length>100)this.past.shift();this.present=clone(next);this.future=[];return true;}
  undo(){if(!this.past.length)return false;this.future.push(clone(this.present));this.present=this.past.pop();return true;}
  redo(){if(!this.future.length)return false;this.past.push(clone(this.present));this.present=this.future.pop();return true;}
}
export function edit(project,id,changes){const next=clone(project),layer=next.layers.find(layer=>layer.id===id);if(!layer||layer.locked)return project;Object.assign(layer,changes);return next;}
function linked(project,layer){return layer.linkedGroupId?project.layers.filter(item=>item.linkedGroupId===layer.linkedGroupId):[layer];}
function unlocked(layers){if(layers.some(item=>item.locked))throw new Error('A linked or dependent layer is locked. Unlock it before changing this group.');}
// Only exact source/clock pairs are eligible. Never infer a link from a filename.
function audioVideoSource(audio,video){
  return (audio.sourceRole==='foreground'&&audio.sourceVideoAssetId?audio.sourceVideoAssetId:audio.assetId)===video.assetId;
}
export function linkOriginalAudio(project){
 for(const video of project.layers.filter(l=>l.type==='video'&&!l.linkedGroupId)){
  const audio=project.layers.filter(l=>l.type==='audio'&&l.role==='Original audio'&&!l.linkedGroupId&&audioVideoSource(l,video)&&['start','in','duration','loop','freezeTail'].every(k=>(l[k]||0)===(video[k]||0)));
  if(audio.length===1){const group=uid();video.linkedGroupId=group;audio[0].linkedGroupId=group;}
 }return project;
}
export function unlinkLayers(project,id){const layer=project.layers.find(l=>l.id===id);if(!layer?.linkedGroupId)return project;const group=linked(project,layer);unlocked(group);const next=clone(project);for(const item of next.layers)if(item.linkedGroupId===layer.linkedGroupId)delete item.linkedGroupId;return next;}
export function removeLayer(project,id){
 const layer=project.layers.find(l=>l.id===id);if(!layer)return project;
 const ids=new Set(linked(project,layer).map(l=>l.id));
 for(const item of project.layers)if(ids.has(item.parentClipId))ids.add(item.id);
 unlocked(project.layers.filter(l=>ids.has(l.id)));const next=clone(project);next.layers=next.layers.filter(l=>!ids.has(l.id));return next;
}
export function moveLayer(project,id,start){
 const layer=project.layers.find(l=>l.id===id);if(!layer||layer.locked||layer.type==='mask')return project;
 const group=linked(project,layer);unlocked(group);const next=clone(project),delta=Math.max(-Math.min(...group.map(l=>l.start)),Math.round(start)-layer.start);
 for(const target of next.layers)if(group.some(l=>l.id===target.id))target.start+=delta;return next;
}
export function duplicate(project,id){
 const layer=project.layers.find(layer=>layer.id===id);if(!layer||layer.locked||layer.type==='mask')return project;
 const group=linked(project,layer);unlocked(group);const next=clone(project),groupId=layer.linkedGroupId?uid():null;
 for(const item of group){const copy=clone(item);copy.id=uid();copy.name+=' copy';copy.start+=Math.max(1,Math.round(project.fps/2));if(groupId)copy.linkedGroupId=groupId;if(copy.type!=='audio'){copy.transform.x+=20;copy.transform.y+=20;}next.layers.push(copy);}return next;
}
export function trim(project,id,startDelta,endDelta,asset){
 const layer=project.layers.find(layer=>layer.id===id);if(!layer||layer.locked||layer.type==='mask')return project;
 const group=linked(project,layer);unlocked(group);const next=clone(project),target=next.layers.find(item=>item.id===id);
 const minimum=-Math.min(layer.start,layer.in),ds=Math.max(minimum,Math.min(layer.duration-1,Math.round(startDelta)));
 target.start+=ds;target.in+=ds;target.duration-=ds;
 const frames=asset?.duration?Math.floor(asset.duration*project.fps+1e-6):0;
 const max=layer.type==='image'||layer.loop?Math.floor(project.fps*120)-target.start:frames?frames-target.in+(layer.freezeTail||0):project.fps*120;
 target.duration=Math.max(1,Math.min(max,target.duration+Math.round(endDelta)));
 if(layer.freezeTail)target.freezeTail=Math.max(0,target.in+target.duration-frames);
 for(const other of next.layers)if(other.id!==id&&group.some(l=>l.id===other.id))for(const k of ['start','in','duration','freezeTail'])if(k in target)other[k]=target[k];
 return next;
}
// Keep in step with backend/editor_schema.py and rendering/editor_layers.py.
export const MOTION_TEMPLATES=['kinetic_title','lower_third','product_reveal','beat_pulse'];
export const EDITOR_TRANSITIONS=['dip_black','dip_white','wipe_left','wipe_right'];
export function validateProject(project,assets){
  const identifier=value=>typeof value==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(value);
  if(!project||typeof project!=='object'||!identifier(project.id)||!assets||typeof assets!=='object'||Array.isArray(assets))throw new Error('Invalid project identity or assets.');
  if(project.schema!=='unflat.editor/1'||!Number.isInteger(project.width)||!Number.isInteger(project.height)||project.width<16||project.height<16||project.width>1920||project.height>1920||!Number.isFinite(project.fps)||project.fps<1||project.fps>60||!Array.isArray(project.layers)||project.layers.length>100)throw new Error('Invalid project');
  if(duration(project)>Math.ceil(project.fps*120))throw new Error('This editor supports films up to two minutes.');
  const ids=new Set();
  for(const layer of project.layers){
    if(!layer||typeof layer!=='object'||!identifier(layer.id)||ids.has(layer.id)||!['video','image','audio','text','shape','semantic','mask','motion'].includes(layer.type)||!Number.isSafeInteger(layer.start)||layer.start<0||!Number.isSafeInteger(layer.in)||layer.in<0||!Number.isSafeInteger(layer.duration)||layer.duration<1)throw new Error('Invalid layer');ids.add(layer.id);
    if(typeof layer.visible!=='boolean'||typeof layer.locked!=='boolean'||layer.loop!=null&&typeof layer.loop!=='boolean')throw new Error('Invalid layer flags.');
    if(layer.opacityFadeIn!=null&&(!Number.isSafeInteger(layer.opacityFadeIn)||layer.opacityFadeIn<0||layer.opacityFadeIn>layer.duration||layer.opacityFadeIn===1))throw new Error('Invalid frame-based visual fade.');
    if(!['text','shape'].includes(layer.type)){
      if(!identifier(layer.assetId)||!Object.hasOwn(assets,layer.assetId))throw new Error('A source file is missing.');
      const source=assets[layer.assetId];
      if(!source||source.id!==layer.assetId)throw new Error('Source identity does not match the asset map.');
      const compatible=layer.type==='audio'?(source.kind==='audio'||source.kind==='video'&&source.hasAudio===true):layer.type==='image'?source.kind==='image':source.kind==='video';
      if(!compatible)throw new Error('Layer type does not match its source media.');
      if(layer.type==='motion'){
        // Parameters are the source of truth; native export re-renders when they or the duration change.
        if(layer.in!==0||layer.loop||layer.freezeTail||!MOTION_TEMPLATES.includes(layer.template)||!layer.params||typeof layer.params!=='object'||Array.isArray(layer.params)||JSON.stringify(layer.params).length>16384)throw new Error('Invalid motion graphic.');
      }else if(layer.type!=='image'&&layer.type!=='mask'){
        const frames=Math.floor(source.duration*project.fps+1e-6),hold=layer.freezeTail??0;
        if(!Number.isFinite(source.duration)||source.duration<=0||!Number.isSafeInteger(frames)||!Number.isSafeInteger(hold)||hold<0||hold>=layer.duration||layer.in>=frames||!layer.loop&&layer.in+layer.duration-hold>frames)throw new Error('The layer interval exceeds its verified source.');
      }
    }
    if(layer.transitionIn!=null){
      const t=layer.transitionIn;
      if(!t||typeof t!=='object'||Object.keys(t).sort().join()!=='duration,type'||!EDITOR_TRANSITIONS.includes(t.type)||!Number.isSafeInteger(t.duration)||t.duration<2||t.duration>layer.duration||layer.opacityFadeIn||['audio','text','mask'].includes(layer.type))throw new Error('Invalid transition.');
    }
    if(!Number.isFinite(layer.volume)||layer.volume<0||layer.volume>1)throw new Error('Invalid volume');
    if(layer.type!=='audio'){
      const transform=layer.transform,fields=['x','y','width','height','rotation'],limit=Math.max(project.width,project.height)*16;
      if(!transform||typeof transform!=='object'||!fields.every(key=>Number.isFinite(transform[key]))||Object.keys(transform).some(key=>!fields.includes(key))||transform.width<=0||transform.height<=0||transform.width>limit||transform.height>limit||Math.abs(transform.x)>limit||Math.abs(transform.y)>limit||Math.abs(transform.rotation)>360)throw new Error('Invalid transform');
    }
    if(['text','shape'].includes(layer.type)&&!/^#[0-9a-f]{6}$|^(black|white)$/i.test(layer.color||''))throw new Error('Invalid layer colour');
    if(layer.type==='text'&&(typeof layer.text!=='string'||layer.text.length>4000||!Number.isFinite(layer.fontSize)||layer.fontSize<8||layer.fontSize>300))throw new Error('Invalid caption');
    if(layer.textBaseHeight!=null&&(!Number.isFinite(layer.textBaseHeight)||layer.textBaseHeight<=0))throw new Error('Invalid caption size');
    if(layer.sourceRole==='foreground'&&(layer.type!=='audio'||layer.role!=='Original audio'||!layer.linkedGroupId||layer.loop||layer.freezeTail))throw new Error('Foreground sound must stay linked to its video.');
    if(layer.pan!=null&&(layer.type!=='audio'||!Number.isFinite(layer.pan)||layer.pan< -1||layer.pan>1))throw new Error('Invalid audio pan');
    if(layer.type==='audio'&&(!['Original audio','Music','Voiceover'].includes(layer.role)||['fadeIn','fadeOut'].some(key=>layer[key]!=null&&(!Number.isInteger(layer[key])||layer[key]<0))))throw new Error('Invalid audio timing');
  }
  for(const layer of project.layers.filter(item=>item.type==='mask')){
    const parent=project.layers.find(item=>item.id===layer.parentClipId);
    if(!identifier(layer.maskId)||!parent||parent.type!=='video'||parent.assetId!==layer.assetId)throw new Error('Attached mask has an invalid parent or source.');
  }
  const groups=new Map();for(const layer of project.layers)if(layer.linkedGroupId!=null){if(!identifier(layer.linkedGroupId))throw new Error('Invalid linked group.');if(!groups.has(layer.linkedGroupId))groups.set(layer.linkedGroupId,[]);groups.get(layer.linkedGroupId).push(layer);}
  for(const group of groups.values()){
    const video=group.find(l=>l.type==='video');
    const audio=group.find(l=>l.type==='audio'&&l.role==='Original audio');
    if(group.length!==2||!video||!audio||!audioVideoSource(audio,video)||['start','in','duration','loop','freezeTail'].some(k=>(audio[k]||0)!==(video[k]||0)))throw new Error('Linked original audio must retain its source and video clock.');
  }
  if(project.ducking&&(!Number.isFinite(project.ducking.duckDb)||project.ducking.duckDb>0||project.ducking.duckDb< -60||!Number.isInteger(project.ducking.ramp)||project.ducking.ramp<0))throw new Error('Invalid music ducking');
  return true;
}
export function commitValidated(history,next,assets){validateProject(next,assets);return history.commit(next);}
