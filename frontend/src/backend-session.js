import {newProject,mediaLayer,validateProject} from './editor-state.js';
import {projectFromTimeline} from './editor-import.js';
import {fpsValue} from './contracts.js';

const fail=(code,message)=>Object.assign(new Error(message),{code});
export function failureMessage(error){
  const messages={
    budget_exhausted:'The execution budget is unavailable. Review the recorded job before retrying.',
    paid_not_authorized:'Generation is blocked by the server authorization policy.',
    planner_unconfigured:'A creative planning route is unavailable.',
    reference_limits:'Use up to eight PNG/JPEG/WebP/MP4/PDF references, 50 MB each and 100 MB total.',
    version_conflict:'A newer server version exists. Local edits are retained; reload before saving.',
    native_export_unavailable:'Native export is unavailable. Your edits can still be saved.',
    timeline_hash_mismatch:'The editable timeline does not match the delivered video.',
    timeline_unavailable:'The complete editable timeline is unavailable; source tracks were not replaced.',
    client_wait_timeout:'The local wait expired. Reconnect to this job to check its actual status.',
    client_request_timeout:'The request timed out. Resume the same operation; do not start another run.',
    upload_reconciliation_required:'A reference upload has an unknown outcome and must be reconciled before resuming.',
    adapter_failed:'The media adapter failed. Review this job’s recorded diagnostics.',
    deadline_exceeded:'The job exceeded its execution deadline.',
    cancelled:'The Backend job was cancelled. Provider termination remains unverified.'};
  let text=messages[error?.code]||'The operation could not be completed. Your current project is retained.';
  if(error?.cancelOutcome)text='Cancellation requested; remote completion is not verified.';
  for(const [key,label] of [['jobId','Job'],['operationId','Operation'],['requestId','Request']]){
    const value=error?.[key];if(typeof value==='string'&&/^[A-Za-z0-9_.:-]{1,128}$/.test(value))text+=` ${label}: ${value}.`;
  }
  return text;
}
export function qualityState(manifest){
  const q=manifest.quality||{};
  if(manifest.provenance?.fixture)return 'Offline fixture — quality not verified';
  if(q.state==='degraded'||q.degraded?.length)return 'Degraded — quality not accepted';
  if(q.evaluation_verdict==='NOT_VERIFIED')return 'Quality acceptance not verified';
  if(q.accepted===true)return 'Core accepted the generated version';
  if(q.verdict==='reject'||q.state==='rejected')return 'Core rejected this version';
  if(q.accepted===false)return 'Not accepted — quality requires review';
  return 'Quality acceptance not verified';
}

async function browserMetadata(asset){
  if(asset.kind==='image')return await new Promise((resolve,reject)=>{
    const image=new Image(),timer=setTimeout(()=>reject(new Error('Source image metadata unavailable')),10000);
    image.onload=()=>{clearTimeout(timer);resolve({width:image.naturalWidth,height:image.naturalHeight,duration:5});};
    image.onerror=()=>{clearTimeout(timer);reject(new Error('Source image could not be decoded'));};image.src=asset.url;
  });
  return await new Promise((resolve,reject)=>{
    const media=document.createElement(asset.kind==='audio'?'audio':'video');const timer=setTimeout(()=>{media.removeAttribute('src');media.load();reject(new Error('Source metadata unavailable'));},10000);
    media.onloadedmetadata=()=>{clearTimeout(timer);const result={width:media.videoWidth,height:media.videoHeight,duration:media.duration};media.removeAttribute('src');media.load();resolve(result);};
    media.onerror=()=>{clearTimeout(timer);reject(new Error('Source media could not be decoded'));};media.preload='metadata';media.src=asset.url;
  });
}

export async function loadBackendSession(input,{measure=browserMetadata}={}){
  const {client,projectId}=input;let versionId=input.versionId,manifest=input.manifest;
  const assets={},tokens=new Map();let tail=Promise.resolve(),conflict=false;
  const entries=manifest.assets||[];
  const required=new Set(entries.map(item=>item.backend_asset_id));required.add(manifest.preview_asset_id);
  for(const layer of manifest.editor?.project?.layers||[])if(layer.assetId)required.add(layer.assetId);
  const registered=input.registeredAssets|| (await client.request(`/api/projects/${projectId}/assets`)).assets;
  async function url(aid){
    const current=tokens.get(aid);
    if(current&&current.expires_at>Date.now()/1000+30)return current.url;
    const issued=await client.mediaSource(projectId,aid);
    if(issued.sha256!==assets[aid]?.sha256)throw fail('source_hash_mismatch','Stream authorization differs from the registered source.');
    tokens.set(aid,issued);assets[aid].url=issued.url;return issued.url;
  }
  for(const source of registered){
    if(!required.has(source.id))continue;
    const kind=source.mime?.split('/')[0];if(!['image','video','audio'].includes(kind))continue;
    const owner=entries.filter(item=>item.backend_asset_id===source.id);
    const metadata={...source.metadata,...owner[0]};
    const asset={id:source.id,name:source.name,kind,sha256:source.sha256,ownerAssetIds:owner.map(item=>item.asset_id),
      width:metadata.width,height:metadata.height,duration:Number(metadata.duration_s||metadata.duration),
      fps:metadata.fps,hasAudio:metadata.has_audio===true};
    assets[source.id]=asset;asset.url=await url(source.id);
    if(!Number.isFinite(asset.duration)||asset.duration<=0||kind!=='audio'&&(!asset.width||!asset.height))Object.assign(asset,await measure(asset));
    if(!Number.isFinite(asset.duration)||asset.duration<=0||asset.duration>120||kind!=='audio'&&(!Number.isFinite(asset.width)||!Number.isFinite(asset.height)||asset.width*asset.height>16_000_000))
      throw fail('source_metadata_unverified','Source metadata exceeds editor bounds or is unavailable.');
  }
  let project=manifest.editor?.project;
  if(!project){
    const timeline=manifest.storyboard?.production_timeline;
    if(timeline){
      if(manifest.storyboard.render_sha256!==assets[manifest.preview_asset_id]?.sha256)
        throw fail('timeline_hash_mismatch','Editable timeline does not bind to this registered delivered video.');
      project=projectFromTimeline(timeline,assets,{textLayout:manifest.storyboard.text_layout});
    }
    else if(['flattened_generated_cut','ingested_media'].includes(manifest.provenance?.storyboard_source)){
      const source=assets[manifest.preview_asset_id];if(!source)throw fail('source_missing','Registered source preview unavailable.');
      const fps=fpsValue(manifest.storyboard?.output?.fps||source.fps);
      if(!Number.isFinite(fps)||fps>60)throw fail('frame_rate_unsupported','Source frame rate is unavailable or exceeds editor support.');
      const scale=Math.min(1,1920/source.width,1920/source.height);
      project=newProject(Math.max(16,Math.floor(source.width*scale/2)*2),Math.max(16,Math.floor(source.height*scale/2)*2),fps);
      project.layers.push(mediaLayer(source,project));
      if(source.hasAudio){const audio=mediaLayer(source,project,0,'audio');audio.role='Original audio';project.layers.unshift(audio);}
    }else throw fail('timeline_unavailable','The production manifest has no verified editable timeline; source tracks were not replaced with a flattened clip.');
  }
  project=structuredClone(project);validateProject(project,assets);
  let saved=manifest.editor?.project?JSON.stringify(project):null;
  const session={client,projectId,manifest,assets,project,quality:manifest.editor?.project?
    (manifest.provenance?.fixture?'Offline fixture — edited quality acceptance pending':'Edited version — quality acceptance pending'):qualityState(manifest),url,
    get versionId(){return versionId;},
    save(next){
      const snapshot=structuredClone(next);validateProject(snapshot,assets);
      tail=tail.catch(()=>{}).then(async()=>{
        if(conflict)throw fail('version_conflict','Reload the current server version before saving again; local edits are retained.');
        const serialized=JSON.stringify(snapshot);if(serialized===saved)return versionId;
        try{
          const version=await client.request(`/api/projects/${projectId}/editor`,{method:'PUT',body:{base_version:versionId,project:snapshot}});
          versionId=version.id;saved=serialized;return versionId;
        }catch(error){if(error.code==='version_conflict')conflict=true;throw error;}
      });
      return tail;
    },
    async export(next,{signal,operationId=crypto.randomUUID(),jobId,onJob=()=>{}}={}){
      if(!jobId){
        await session.save(next);
        const job=await client.request(`/api/projects/${projectId}/jobs`,{method:'POST',body:{kind:'export',base_version:versionId},
          headers:{'Idempotency-Key':operationId},signal});jobId=job.id;onJob(jobId);
      }
      const result=await client.wait(jobId,{signal});
      if(result.result.technical_qc?.technical_pass!==true)throw fail('export_qc_unverified','Export completion has no verified technical QC.');
      const list=await client.request(`/api/projects/${projectId}/assets`,{signal});
      const source=list.assets.find(asset=>asset.id===result.result.asset_id);if(!source)throw fail('export_asset_missing','The export source was not registered.');
      const media=await client.mediaSource(projectId,source.id,{signal});
      if(media.sha256!==source.sha256)throw fail('source_hash_mismatch','Export hash differs from its registered bytes.');
      return {url:media.url,jobId,acceptance:result.result.acceptance||'NOT_VERIFIED'};
    },
    flush(){return tail;},
    snapshot(){return {projectId,versionId};}
  };
  return session;
}
