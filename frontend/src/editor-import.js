import {newProject,mediaLayer,uid,validateProject,linkOriginalAudio,EDITOR_TRANSITIONS} from './editor-state.js';
import {fpsValue,normalPath} from './contracts.js';

// Convert the real renderer's frame-based graph. No semantic layer inference.
export function projectFromTimeline(timeline,assets,options={}){
  const project=newProject(timeline.canvas.width,timeline.canvas.height,fpsValue(timeline.fps));
  project.background=timeline.canvas.background||'black';
  const source=reference=>{
    const identified=Object.values(assets).filter(asset=>asset.id===reference.asset_id||asset.ownerAssetIds?.includes(reference.asset_id));
    if(identified.length===1){if(identified[0].sha256!==reference.sha256)throw new Error('Registered source identity has different bytes.');return identified[0];}
    if(identified.length>1||Object.values(assets).some(asset=>asset.ownerAssetIds))throw new Error('Registered source identity is missing or ambiguous.');
    const candidates=Object.values(assets).filter(asset=>asset.sha256===reference.sha256);
    if(candidates.length===1){project.importWarnings=['Legacy source bound by unique content hash; original asset ID unavailable.'];return candidates[0];}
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
    if(clip.environmental_text)layer.environmental_text=structuredClone(clip.environmental_text);
    if(clip.transition_in&&clip.transition_in!=='cut'){
      const transition=clip.transition_in;
      if(transition.type==='dissolve')layer.opacityFadeIn=transition.duration_ticks;
      else if(EDITOR_TRANSITIONS.includes(transition.type))layer.transitionIn={type:transition.type,duration:transition.duration_ticks};
      else throw new Error('Unsupported transition; no cut substituted.');
    }
    project.layers.push(layer);
  }
  for(const track of timeline.audio?.tracks||[]){
    const asset=source(track.asset),gain=Math.pow(10,(track.gain_db||0)/20);
    if(gain>1)throw new Error('This soundtrack needs gain above 100%. Open the finished video until gain support is added.');
    const layer=mediaLayer(asset,project,track.timeline_in,'audio');
    Object.assign(layer,{name:{music:'Music',voiceover:'Voiceover',foreground:'Foreground sound',sfx:'Sound effect',ambience:'Ambience'}[track.role]||'Original audio',role:track.role==='music'?'Music':track.role==='voiceover'?'Voiceover':'Original audio',sourceRole:track.role,start:track.timeline_in,in:track.source_in_ticks||0,duration:track.duration_ticks,volume:gain,loop:!!track.loop,fadeIn:track.fade_in_ticks||0,fadeOut:track.fade_out_ticks||0});if(track.pan!=null)layer.pan=track.pan;project.layers.unshift(layer);
    if(track.role==='foreground'&&track.source_video)layer.sourceVideoAssetId=source(track.source_video).id;
  }
  if(timeline.audio?.ducking)project.ducking={duckDb:timeline.audio.ducking.duck_db,ramp:timeline.audio.ducking.ramp_ticks};
  // Motion graphics stay parameters (template + exact params); the transparent render is only their current pixels.
  for(const item of timeline.motion_graphics||[]){
    const asset=source(item.asset);
    project.layers.push({id:uid(),name:item.id,type:'motion',assetId:asset.id,template:item.template,params:structuredClone(item.params),
      start:item.start_tick,in:0,duration:item.duration_ticks,visible:true,locked:false,volume:0,
      transform:{x:project.width/2,y:project.height/2,width:project.width,height:project.height,rotation:0}});
  }
  for(const item of timeline.text?.items||[]){
    const layout=options.textLayout?.find(value=>value.id===item.id);
    if(options.textLayout&&!layout)throw new Error('Measured production typography is unavailable; no guessed layout substituted.');
    const size=layout?.font_size||Math.round(project.height*.065),height=layout?.height||size*1.5;
    project.layers.push({id:uid(),name:item.role==='end_card'?'End title':'Caption',type:'text',text:layout?.lines?.join('\n')||item.text,fontSize:size,textBaseHeight:height,color:timeline.text?.style?.color||'#ffffff',start:item.start_tick,in:0,duration:item.end_tick-item.start_tick,visible:true,locked:false,volume:1,
      opacityFadeIn:item.animation?.duration_ticks||0,sourceFontSha256:timeline.text?.font?.sha256,
      transform:{x:layout?layout.x+layout.width/2:project.width/2,y:layout?layout.y+height/2:item.y_fraction!=null?project.height*item.y_fraction:item.position==='top'?height:item.position==='center'||item.role==='end_card'?project.height/2:project.height-height,width:layout?.width||project.width*.9,height,rotation:0}});
  }
  for(const graphic of timeline.graphics||[]){
    const [x,y,width,height]=graphic.box_xywh;
    project.layers.push({id:uid(),type:'shape',name:'Graphic',color:graphic.color,start:graphic.start_tick,in:0,
      duration:graphic.end_tick-graphic.start_tick,opacityFadeIn:graphic.fade_ticks,visible:true,locked:false,volume:1,
      transform:{x:x+width/2,y:y+height/2,width,height,rotation:0}});
  }
  linkOriginalAudio(project);validateProject(project,assets);return project;
}
export function audioEnvelope(project,layer,frame){
  const elapsed=frame-layer.start,remaining=layer.duration-elapsed;
  let gain=layer.volume*Math.min(1,layer.fadeIn?Math.max(0,elapsed/layer.fadeIn):1,layer.fadeOut?Math.max(0,remaining/layer.fadeOut):1);
  if(layer.role==='Music'&&project.ducking){
    const {duckDb,ramp}=project.ducking;let envelope=0;
    for(const voice of project.layers.filter(item=>item.type==='audio'&&(item.role==='Voiceover'||item.sourceRole==='foreground')&&item.visible&&item.volume!==0))envelope=Math.max(envelope,Math.max(0,Math.min(1,(frame-voice.start+ramp)/Math.max(1,ramp),(voice.start+voice.duration+ramp-frame)/Math.max(1,ramp))));
    gain*=1-(1-Math.pow(10,duckDb/20))*envelope;
  }
  return Math.max(0,Math.min(1,gain));
}
