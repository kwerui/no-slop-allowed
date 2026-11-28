import {newProject,mediaLayer,uid,validateProject} from './editor-state.js';
import {fpsValue,normalPath} from './contracts.js';

// Convert the real renderer's frame-based graph. No semantic layer inference.
export function projectFromTimeline(timeline,assets){
  const project=newProject(timeline.canvas.width,timeline.canvas.height,fpsValue(timeline.fps));
  project.background=timeline.canvas.background||'black';
  const source=reference=>{
    const candidates=Object.values(assets).filter(asset=>asset.sha256===reference.sha256);
    if(candidates.length===1)return candidates[0];
    throw new Error('A source file is missing or does not match its original hash.');
  };
  for(const clip of timeline.video_track){
    let layer;
    if(clip.kind==='card')layer={id:uid(),name:'Background',type:'shape',color:clip.card.background,visible:true,locked:false,volume:1,transform:{x:project.width/2,y:project.height/2,width:project.width,height:project.height,rotation:0}};
    else{
      const asset=source(clip.asset);layer=mediaLayer(asset,project);
      const ratio=(clip.fit==='cover'?Math.max:Math.min)(project.width/asset.width,project.height/asset.height);
      layer.transform.width=asset.width*ratio;layer.transform.height=asset.height*ratio;
      layer.name=clip.shot_id||asset.name;
    }
    Object.assign(layer,{start:clip.timeline_in,in:clip.source_in_ticks||0,duration:clip.duration_ticks,freezeTail:clip.freeze_tail_ticks||0});
    project.layers.push(layer);
  }
  for(const track of timeline.audio?.tracks||[]){
    const asset=source(track.asset),gain=Math.pow(10,(track.gain_db||0)/20);
    if(gain>1)throw new Error('This soundtrack needs gain above 100%. Open the finished video until gain support is added.');
    const layer=mediaLayer(asset,project,track.timeline_in,'audio');
    Object.assign(layer,{name:track.role==='music'?'Music':'Voiceover',role:track.role==='music'?'Music':'Voiceover',start:track.timeline_in,in:track.source_in_ticks||0,duration:track.duration_ticks,volume:gain,loop:!!track.loop,fadeIn:track.fade_in_ticks||0,fadeOut:track.fade_out_ticks||0});project.layers.unshift(layer);
  }
  if(timeline.audio?.ducking)project.ducking={duckDb:timeline.audio.ducking.duck_db,ramp:timeline.audio.ducking.ramp_ticks};
  for(const item of timeline.text?.items||[]){
    const size=Math.round(project.height*.065),height=size*1.5;
    project.layers.push({id:uid(),name:item.role==='end_card'?'End title':'Caption',type:'text',text:item.text,fontSize:size,textBaseHeight:height,color:timeline.text?.style?.color||'#ffffff',start:item.start_tick,in:0,duration:item.end_tick-item.start_tick,visible:true,locked:false,volume:1,transform:{x:project.width/2,y:item.position==='top'?height:item.position==='center'||item.role==='end_card'?project.height/2:project.height-height,width:project.width*.9,height,rotation:0}});
  }
  validateProject(project,assets);return project;
}
export function audioEnvelope(project,layer,frame){
  const elapsed=frame-layer.start,remaining=layer.duration-elapsed;
  let gain=layer.volume*Math.min(1,layer.fadeIn?Math.max(0,elapsed/layer.fadeIn):1,layer.fadeOut?Math.max(0,remaining/layer.fadeOut):1);
  if(layer.role==='Music'&&project.ducking){
    const {duckDb,ramp}=project.ducking;let envelope=0;
    for(const voice of project.layers.filter(item=>item.type==='audio'&&item.role==='Voiceover'&&item.visible))envelope=Math.max(envelope,Math.max(0,Math.min(1,(frame-voice.start+ramp)/Math.max(1,ramp),(voice.start+voice.duration+ramp-frame)/Math.max(1,ramp))));
    gain*=1-(1-Math.pow(10,duckDb/20))*envelope;
  }
  return Math.max(0,Math.min(1,gain));
}
