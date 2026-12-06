import {active,resolvedLayer,sourceTime} from './editor-state.js';
import {audioEnvelope} from './editor-import.js';

export class Scene {
  constructor(canvas,assets,masks,options={}){
    this.canvas=canvas;this.context=canvas.getContext('2d');this.assets=assets;this.masks=masks;
    this.media=new Map();this.images=new Map();this.maskImages=new Map();this.imageSizes=new WeakMap();this.drawVersion=0;
    this.preparedMasks=new Map();this.preparedMaskBytes=0;this.cutout=null;
    const {resolveAsset,onMediaError,...limits}=options;this.resolveAsset=resolveAsset;this.onMediaError=onMediaError||(()=>{});
    this.cacheLimits={maxImages:32,maxMaskImages:8,maxImageBytes:64*1024*1024,maxMaskBytes:16*1024*1024,...limits};
    if(Object.values(this.cacheLimits).some(value=>!Number.isSafeInteger(value)||value<1))throw new TypeError('Invalid image cache allowance.');
  }
  preparedMask(image,width,height){
    if(!Number.isSafeInteger(width)||!Number.isSafeInteger(height)||width<1||height<1||width*height>4_000_000)
      throw new Error('Source-bound mask exceeds the preview surface allowance.');
    const previous=this.preparedMasks.get(image);
    if(previous?.width===width&&previous?.height===height){
      this.preparedMasks.delete(image);this.preparedMasks.set(image,previous);return previous;
    }
    const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
    const context=canvas.getContext('2d',{willReadFrequently:true});
    context.drawImage(image,0,0,width,height);
    const pixels=context.getImageData(0,0,width,height);
    for(let index=0;index<pixels.data.length;index+=4)pixels.data[index+3]=pixels.data[index];
    context.putImageData(pixels,0,0);
    if(previous){this.preparedMasks.delete(image);this.preparedMaskBytes-=previous.width*previous.height*4;}
    const bytes=width*height*4;
    if(bytes<=this.cacheLimits.maxMaskBytes){
      this.preparedMasks.set(image,canvas);this.preparedMaskBytes+=bytes;
      while(this.preparedMasks.size>this.cacheLimits.maxMaskImages||this.preparedMaskBytes>this.cacheLimits.maxMaskBytes){
        const [key,victim]=this.preparedMasks.entries().next().value;
        this.preparedMasks.delete(key);this.preparedMaskBytes-=victim.width*victim.height*4;
      }
    }
    return canvas;
  }
  trimCache(cache){
    const masks=cache===this.maskImages,limit=this.cacheLimits;
    const maxCount=masks?limit.maxMaskImages:limit.maxImages,maxBytes=masks?limit.maxMaskBytes:limit.maxImageBytes;
    const size=()=>[...cache.values()].reduce((sum,promise)=>sum+(this.imageSizes.get(promise)||0),0);
    while(cache.size&&(cache.size>maxCount||size()>maxBytes))cache.delete(cache.keys().next().value);
  }
  async image(url,cache=this.images){
    if(cache.has(url)){const hit=cache.get(url);cache.delete(url);cache.set(url,hit);return hit;}
    let pending;
    const loaded=new Promise((resolve,reject)=>{
      const image=new Image();
      const cleanup=()=>{clearTimeout(timer);image.onload=null;image.onerror=null;};
      const timer=setTimeout(()=>{cleanup();reject(new Error('Image loading exceeded its allowance.'));},15000);
      image.onload=()=>{cleanup();resolve(image);};
      image.onerror=()=>{cleanup();reject(new Error('Image could not be loaded.'));};
      image.src=url;
    });
    pending=loaded.then(image=>{
      const bytes=image.naturalWidth*image.naturalHeight*4;
      if(!Number.isFinite(bytes)||bytes<=0){if(cache.get(url)===pending)cache.delete(url);}
      else this.imageSizes.set(pending,bytes);
      this.trimCache(cache);return image;
    },error=>{if(cache.get(url)===pending)cache.delete(url);throw error;});
    cache.set(url,pending);this.trimCache(cache);return pending;
  }
  element(layer){
    const asset=this.assets[layer.assetId];
    if(!asset||!['video','semantic','audio'].includes(layer.type))return null;
    if(this.media.has(layer.id)&&this.media.get(layer.id).dataset.assetId!==layer.assetId){this.media.get(layer.id).pause();this.media.delete(layer.id);}
    if(!this.media.has(layer.id)){
      const element=document.createElement(layer.type==='audio'?'audio':'video');element.dataset.assetId=layer.assetId;element.dataset.sourceUrl=asset.url;element.src=asset.url;element.preload='auto';element.muted=layer.type!=='audio';element.playsInline=true;this.media.set(layer.id,element);
    }
    const element=this.media.get(layer.id);
    if(element.dataset.sourceUrl!==asset.url){element.src=asset.url;element.dataset.sourceUrl=asset.url;}
    return element;
  }
  async ready(element){if(element.readyState>=2)return;await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{cleanup();reject(new Error('Media could not be loaded.'));},15000);const cleanup=()=>{clearTimeout(timer);element.removeEventListener('loadeddata',loaded);element.removeEventListener('error',failed);};const loaded=()=>{cleanup();resolve();};const failed=()=>{cleanup();reject(new Error('Media could not be played.'));};element.addEventListener('loadeddata',loaded);element.addEventListener('error',failed);});}
  async seek(element,time){await this.ready(element);const target=Math.min(Math.max(0,time),Math.max(0,element.duration-.001));if(Math.abs(element.currentTime-target)<.0001)return;await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{cleanup();reject(new Error('A video frame could not be read.'));},15000);const cleanup=()=>{clearTimeout(timer);element.removeEventListener('seeked',done);element.removeEventListener('error',failed);};const done=()=>{cleanup();resolve();};const failed=()=>{cleanup();reject(new Error('A video frame could not be read.'));};element.addEventListener('seeked',done);element.addEventListener('error',failed);element.currentTime=target;});}
  pause(){this.audioRevision=(this.audioRevision||0)+1;for(const element of this.media.values())element.pause();}
  async syncAudio(project,frame,playing){
    const revision=this.audioRevision=(this.audioRevision||0)+1;
    const ids=new Set(project.layers.map(layer=>layer.id));
    for(const [id,element] of this.media)if(!ids.has(id)){element.pause();this.media.delete(id);}
    for(const layer of project.layers){
      if(!['audio','video','semantic'].includes(layer.type))continue;
      try{
      if(this.resolveAsset)this.assets[layer.assetId].url=await this.resolveAsset(layer.assetId);
      if(revision!==this.audioRevision)return;
      const element=this.element(layer);if(!element)continue;
      if(!active(layer,frame)||!playing){element.pause();continue;}
      const time=sourceTime(project,layer,frame,this.assets[layer.assetId]);
      if(Math.abs(element.currentTime-time)>.12)element.currentTime=Math.min(time,Math.max(0,(element.duration||Infinity)-.001));
      element.loop=!!layer.loop;element.volume=layer.type==='audio'?audioEnvelope(project,layer,frame):0;
      element.play().catch(()=>this.onMediaError(new Error('Media playback failed. Press play to retry.')));
      }catch(error){this.onMediaError(error);}
    }
  }
  async draw(project,frame,{exact=true}={}){
    const context=this.context,version=++this.drawVersion,current=()=>version===this.drawVersion;
    if(this.canvas.width!==project.width)this.canvas.width=project.width;
    if(this.canvas.height!==project.height)this.canvas.height=project.height;
    context.fillStyle=project.background||'#111713';context.fillRect(0,0,project.width,project.height);
    for(const layer of project.layers){
      if(!active(layer,frame)||['audio','mask'].includes(layer.type))continue;
      if(this.resolveAsset){this.assets[layer.assetId]&&(this.assets[layer.assetId].url=await this.resolveAsset(layer.assetId));if(!current())return false;}
      let source,maskImage;
      if(layer.type==='image')source=await this.image(this.assets[layer.assetId].url);
      if(['video','semantic'].includes(layer.type)){
        source=this.element(layer);await this.ready(source);
        if(!current())return false;
        if(exact){source.pause();await this.seek(source,sourceTime(project,layer,frame,this.assets[layer.assetId]));}
      }
      if(layer.type==='semantic'){
        const entry=this.maskFrame(project,layer,frame);
        if(!entry||entry.state!=='tracked')throw new Error('Source-bound mask is unavailable for this frame.');
        maskImage=await this.image(entry.url,this.maskImages);
      }
      if(!current())return false;
      const transform=layer.transform;context.save();
      try {
      context.globalAlpha=layer.opacityFadeIn?Math.min(1,Math.max(0,(frame-layer.start)/(layer.opacityFadeIn-1))):1;
      context.globalAlpha*=transitionIn(context,project,layer,frame);
      context.translate(transform.x,transform.y);context.rotate(transform.rotation*Math.PI/180);
      if(layer.type==='motion')drawMotion(context,project,layer,frame);
      else if(layer.type==='shape'){context.fillStyle=layer.color;context.fillRect(-transform.width/2,-transform.height/2,transform.width,transform.height);}
      else if(layer.type==='text'){
        const size=(layer.fontSize||48)*transform.height/(layer.textBaseHeight||80);
        context.fillStyle=layer.color||'#ffffff';context.font=`600 ${size}px Arial`;context.textAlign='center';context.textBaseline='middle';const lines=String(layer.text||'').split('\n');lines.forEach((line,index)=>context.fillText(line,0,(index-(lines.length-1)/2)*size*1.2,transform.width));
      }else if(layer.type==='semantic'){
        const {width,height}=this.assets[layer.assetId],mask=this.preparedMask(maskImage,width,height);
        const offscreen=this.cutout??=document.createElement('canvas');
        if(offscreen.width!==width)offscreen.width=width;
        if(offscreen.height!==height)offscreen.height=height;
        const cutout=offscreen.getContext('2d');
        cutout.globalCompositeOperation='source-over';cutout.clearRect(0,0,width,height);
        cutout.drawImage(source,0,0,width,height);cutout.globalCompositeOperation='destination-in';
        cutout.drawImage(mask,0,0);context.drawImage(offscreen,-transform.width/2,-transform.height/2,transform.width,transform.height);
      }else context.drawImage(source,-transform.width/2,-transform.height/2,transform.width,transform.height);
      } finally {context.restore();}
    }
    return true;
  }
  localPoint(layer,x,y){const t=layer.transform,r=-t.rotation*Math.PI/180,dx=x-t.x,dy=y-t.y;return {x:(dx*Math.cos(r)-dy*Math.sin(r))/t.width+.5,y:(dx*Math.sin(r)+dy*Math.cos(r))/t.height+.5};}
  maskFrame(project,layer,frame){
    const mask=this.masks[layer.maskId];
    if(!mask||!Array.isArray(mask.frames)||!Number.isFinite(mask.fps)||mask.fps<=0||!Number.isFinite(project.fps)||project.fps<=0)return null;
    const index=Math.floor((frame-layer.start+layer.in)/project.fps*mask.fps);
    return index>=0&&index<mask.frames.length?mask.frames[index]:null;
  }
  async hit(project,frame,x,y){
    for(const raw of [...project.layers].reverse()){
      const layer=resolvedLayer(project,raw);
      if(!active(layer,frame)||layer.type==='audio')continue;
      const point=this.localPoint(layer,x,y);if(point.x<0||point.x>1||point.y<0||point.y>1)continue;
      if(['mask','semantic'].includes(layer.type)){
        const mask=this.masks[layer.maskId],entry=this.maskFrame(project,layer,frame);if(!entry||entry.state!=='tracked')continue;
        const image=await this.image(entry.url,this.maskImages),canvas=this.preparedMask(image,mask.width,mask.height);
        const x=Math.min(mask.width-1,Math.floor(point.x*mask.width)),y=Math.min(mask.height-1,Math.floor(point.y*mask.height));
        if(canvas.getContext('2d').getImageData(x,y,1,1).data[3]<128)continue;
      }
      return layer;
    }
    return null;
  }
}

// Incoming transition preview, in canvas space, matching native export timing (rendering/editor_layers.py).
export function transitionIn(context,project,layer,frame){
  const t=layer.transitionIn,k=frame-layer.start;
  if(!t||k>=t.duration)return 1;
  if(t.type==='dip_black'||t.type==='dip_white'){
    const rise=Math.max(1,Math.round(t.duration/5)),lead=Math.max(1,Math.round(t.duration/4));
    context.save();context.globalAlpha=Math.min(1,k/rise);context.fillStyle=t.type==='dip_black'?'#000000':'#ffffff';
    context.fillRect(0,0,project.width,project.height);context.restore();
    return Math.max(0,Math.min(1,(k-lead)/(t.duration-lead)));
  }
  const edge=t.type==='wipe_left'?project.width*(1-k/t.duration):project.width*k/t.duration;
  context.beginPath();
  if(t.type==='wipe_left')context.rect(edge,0,project.width-edge,project.height);else context.rect(0,0,edge,project.height);
  context.clip();return 1;
}
// Live parameter preview of a motion graphic. Native export composites the exact HyperFrames render instead.
export function drawMotion(context,project,layer,frame){
  const p=layer.params||{},t=(frame-layer.start)/project.fps,d=layer.duration/project.fps,tr=layer.transform;
  const sx=tr.width/project.width,sy=tr.height/project.height,W=project.width,H=project.height;
  context.scale(sx,sy);context.translate(-W/2,-H/2);
  const out=p.style==='energetic'?.25:.6,fade=Math.max(0,Math.min(1,t/.6,(d-t)/out));
  const accent=p.accent||'#d8b46a';
  if(layer.template==='kinetic_title'||layer.template==='lower_third'){
    const size=(p.size||.075)*H,y=(p.y_fraction??(layer.template==='lower_third'?.82:.5))*H,left=layer.template==='lower_third';
    context.globalAlpha*=fade;context.fillStyle=p.color||'#ffffff';context.textBaseline='middle';context.textAlign=left?'left':'center';
    context.font=`${p.style==='energetic'?800:500} ${size}px ${p.style==='energetic'?'Arial':'Georgia'}`;
    const lines=String(p.text||'').split(String.fromCharCode(10)),x=left?W*.07:W/2,text=p.style==='luxury'||p.style==='energetic'?lines:lines.map(line=>line.toUpperCase());
    text.forEach((line,i)=>context.fillText(line,x,y+(i-(lines.length-1)/2)*size*1.15,W*(left?.7:.86)));
    const width=Math.min(W*(left?.7:.43),Math.max(...text.map(line=>context.measureText(line).width)))*Math.min(1,t/1.1);
    context.fillStyle=accent;context.fillRect(left?x:W/2-width/2,y+lines.length*size*.6+H*.035,width,Math.max(2,H*.004));
  }else if(layer.template==='product_reveal'&&Array.isArray(p.box_xywh)){
    const [x,y,w,h]=p.box_xywh,L=Math.min(w,h)*.18*Math.min(1,Math.max(0,(t-(p.beats?.[0]??.15))/.4)),th=Math.max(2,H*.004);
    context.globalAlpha*=fade;context.fillStyle=accent;
    for(const [cx,cy,dx,dy] of [[x,y,1,1],[x+w,y,-1,1],[x,y+h,1,-1],[x+w,y+h,-1,-1]]){context.fillRect(Math.min(cx,cx+dx*L),dy>0?cy:cy-th,L,th);context.fillRect(dx>0?cx:cx-th,Math.min(cy,cy+dy*L),th,L);}
  }else if(layer.template==='beat_pulse'){
    const n=24,gap=W*.006,bw=(W*.42-gap*(n-1))/n,base=(p.y_fraction??.9)*H,last=(p.beats||[]).filter(b=>b<=t).pop();
    const level=last==null?.08:Math.max(.08,1-(t-last)/.38);context.fillStyle=accent;context.globalAlpha*=.85;
    for(let i=0;i<n;i++){const h=H*.06*Math.max(.08,level*(.35+.65*Math.abs(Math.sin((i+1)*1.7+(last||0)*3.1))));context.fillRect(W*.29+i*(bw+gap),base-h,bw,h);}
  }
}
