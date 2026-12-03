// A cancelled gesture rolls back its preview and owns no remaining listeners.
export function pointerGesture(event,{capture,move,commit,cancel,target=window}){
 const id=event.pointerId;let ended=false,captured=false;
 function cleanup(){for(const [name,handler] of handlers)target.removeEventListener(name,handler);capture?.removeEventListener('lostpointercapture',abort);if(captured&&capture.hasPointerCapture?.(id))capture.releasePointerCapture(id);}
 function finish(callback){if(ended)return;ended=true;cleanup();callback();}
 const matching=ev=>ev.pointerId===id;
 const moving=ev=>{if(matching(ev))move(ev);};
 const up=ev=>{if(matching(ev))finish(commit);};
 const cancelled=ev=>{if(matching(ev))finish(cancel);};
 const abort=()=>finish(cancel);
 const handlers=[['pointermove',moving],['pointerup',up],['pointercancel',cancelled],['blur',abort]];
 for(const [name,handler] of handlers)target.addEventListener(name,handler);
 capture?.addEventListener('lostpointercapture',abort);
 try{capture?.setPointerCapture(id);captured=true;}catch{/* Detached handles use the bounded window listeners. */}
 return abort;
}
