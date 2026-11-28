import {active,resolvedLayer} from './editor-state.js';
import {audioEnvelope} from './editor-import.js';

export class Scene {
  constructor(canvas,assets,masks){this.canvas=canvas;this.context=canvas.getContext('2d');this.assets=assets;this.masks=masks;this.media=new Map();this.images=new Map();this.maskImages=new Map();}
  async image(url,cache=this.images){if(!cache.has(url))cache.set(url,new Promise((resolve,reject)=>{const image=new Image();image.onload=()=>resolve(image);image.onerror=reject;image.src=url;}));return cache.get(url);}
  element(layer){
    const asset=this.assets[layer.assetId];
    if(!asset||!['video','semantic','audio'].includes(layer.type))return null;
    if(this.media.has(layer.id)&&this.media.get(layer.id).dataset.assetId!==layer.assetId){this.media.get(layer.id).pause();this.media.delete(layer.id);}
    if(!this.media.has(layer.id)){
      const element=document.createElement(layer.type==='audio'?'audio':'video');element.dataset.assetId=layer.assetId;element.src=asset.url;element.preload='auto';element.muted=layer.type!=='audio';element.playsInline=true;this.media.set(layer.id,element);
    }
    return this.media.get(layer.id);
  }
  async ready(element){if(element.readyState>=2)return;await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{cleanup();reject(new Error('Media could not be loaded.'));},15000);const cleanup=()=>{clearTimeout(timer);element.removeEventListener('loadeddata',loaded);element.removeEventListener('error',failed);};const loaded=()=>{cleanup();resolve();};const failed=()=>{cleanup();reject(new Error('Media could not be played.'));};element.addEventListener('loadeddata',loaded);element.addEventListener('error',failed);});}
  async seek(element,time){await this.ready(element);const target=Math.min(Math.max(0,time),Math.max(0,element.duration-.001));if(Math.abs(element.currentTime-target)<.0001)return;await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{cleanup();reject(new Error('A video frame could not be read.'));},15000);const cleanup=()=>{clearTimeout(timer);element.removeEventListener('seeked',done);element.removeEventListener('error',failed);};const done=()=>{cleanup();resolve();};const failed=()=>{cleanup();reject(new Error('A video frame could not be read.'));};element.addEventListener('seeked',done);element.addEventListener('error',failed);element.currentTime=target;});}
  pause(){for(const element of this.media.values())element.pause();}
  syncAudio(project,frame,playing){
    const ids=new Set(project.layers.map(layer=>layer.id));
    for(const [id,element] of this.media)if(!ids.has(id)){element.pause();this.media.delete(id);}
    for(const layer of project.layers){
      if(!['audio','video','semantic'].includes(layer.type))continue;
      const element=this.element(layer);if(!element)continue;
      if(!active(layer,frame)||!playing){element.pause();continue;}
      const rawTime=(frame-layer.start+layer.in)/project.fps;
      if(!layer.loop&&rawTime>=this.assets[layer.assetId].duration){element.pause();if(layer.type!=='audio'&&Number.isFinite(element.duration))element.currentTime=Math.max(0,element.duration-.001);continue;}
      const time=layer.loop?rawTime/this.assets[layer.assetId].duration%1*this.assets[layer.assetId].duration:rawTime;
      if(Math.abs(element.currentTime-time)>.12)element.currentTime=Math.min(time,Math.max(0,(element.duration||Infinity)-.001));
      element.loop=!!layer.loop;element.volume=layer.type==='audio'?audioEnvelope(project,layer,frame):0;
      element.play().catch(()=>{});
    }
  }
  async draw(project,frame,{exact=true}={}){
    const context=this.context;
    if(this.canvas.width!==project.width)this.canvas.width=project.width;
    if(this.canvas.height!==project.height)this.canvas.height=project.height;
    context.fillStyle=project.background||'#111713';context.fillRect(0,0,project.width,project.height);
    for(const layer of project.layers){
      if(!active(layer,frame)||['audio','mask'].includes(layer.type))continue;
      let source;
      if(layer.type==='image')source=await this.image(this.assets[layer.assetId].url);
      if(['video','semantic'].includes(layer.type)){
        source=this.element(layer);await this.ready(source);
        if(exact){source.pause();await this.seek(source,(frame-layer.start+layer.in)/project.fps);}
      }
      const transform=layer.transform;context.save();context.translate(transform.x,transform.y);context.rotate(transform.rotation*Math.PI/180);
      if(layer.type==='shape'){context.fillStyle=layer.color;context.fillRect(-transform.width/2,-transform.height/2,transform.width,transform.height);}
      else if(layer.type==='text'){
        const size=(layer.fontSize||48)*transform.height/(layer.textBaseHeight||80);
        context.fillStyle=layer.color||'#ffffff';context.font=`600 ${size}px Arial`;context.textAlign='center';context.textBaseline='middle';const lines=String(layer.text||'').split('\n');lines.forEach((line,index)=>context.fillText(line,0,(index-(lines.length-1)/2)*size*1.2,transform.width));
      }else if(layer.type==='semantic'){
        const asset=this.assets[layer.assetId],mask=this.masks[layer.maskId];
        const maskFrame=Math.min(mask.frames.length-1,Math.floor((frame-layer.start+layer.in)/project.fps*mask.fps));
        const image=await this.image(mask.frames[maskFrame].url,this.maskImages);
        const offscreen=document.createElement('canvas');offscreen.width=asset.width;offscreen.height=asset.height;const cutout=offscreen.getContext('2d');cutout.drawImage(source,0,0,asset.width,asset.height);
        // The actual per-frame binary mask becomes alpha, never a pretend box.
        const maskCanvas=document.createElement('canvas');maskCanvas.width=asset.width;maskCanvas.height=asset.height;const maskContext=maskCanvas.getContext('2d');maskContext.drawImage(image,0,0);const pixels=maskContext.getImageData(0,0,asset.width,asset.height);for(let index=0;index<pixels.data.length;index+=4)pixels.data[index+3]=pixels.data[index];maskContext.putImageData(pixels,0,0);cutout.globalCompositeOperation='destination-in';cutout.drawImage(maskCanvas,0,0);context.drawImage(offscreen,-transform.width/2,-transform.height/2,transform.width,transform.height);
      }else context.drawImage(source,-transform.width/2,-transform.height/2,transform.width,transform.height);
      context.restore();
    }
  }
  localPoint(layer,x,y){const t=layer.transform,r=-t.rotation*Math.PI/180,dx=x-t.x,dy=y-t.y;return {x:(dx*Math.cos(r)-dy*Math.sin(r))/t.width+.5,y:(dx*Math.sin(r)+dy*Math.cos(r))/t.height+.5};}
  maskFrame(project,layer,frame){const mask=this.masks[layer.maskId];if(!mask)return null;return mask.frames[Math.min(mask.frames.length-1,Math.max(0,Math.floor((frame-layer.start+layer.in)/project.fps*mask.fps)))];}
  async hit(project,frame,x,y){
    for(const raw of [...project.layers].reverse()){
      const layer=resolvedLayer(project,raw);
      if(!active(layer,frame)||layer.type==='audio')continue;
      const point=this.localPoint(layer,x,y);if(point.x<0||point.x>1||point.y<0||point.y>1)continue;
      if(['mask','semantic'].includes(layer.type)){
        const mask=this.masks[layer.maskId],entry=this.maskFrame(project,layer,frame);if(!entry||entry.state!=='tracked')continue;
        const image=await this.image(entry.url,this.maskImages),canvas=document.createElement('canvas');canvas.width=mask.width;canvas.height=mask.height;const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);if(ctx.getImageData(Math.min(mask.width-1,Math.floor(point.x*mask.width)),Math.min(mask.height-1,Math.floor(point.y*mask.height)),1,1).data[0]<128)continue;
      }
      return layer;
    }
    return null;
  }
}
