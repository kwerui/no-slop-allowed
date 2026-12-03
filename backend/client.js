// Host adapter for frontend.connectCreator; no UI, generated progress or fake Core traces.
const boundedMs=(value,name)=>{
  if(!Number.isFinite(value)||value<=0||value>2147483647)throw new TypeError(`${name} must be a finite positive allowance.`);
  return value;
};
const clientError=(code,message)=>Object.assign(new Error(message),{code});
function allowance(signal,timeoutMs,code,message){
  boundedMs(timeoutMs,'timeoutMs');
  const controller=new AbortController();
  const abort=()=>controller.abort(signal.reason);
  if(signal?.aborted)abort();else signal?.addEventListener('abort',abort,{once:true});
  const timer=setTimeout(()=>controller.abort(clientError(code,message)),timeoutMs);
  return {signal:controller.signal,close(){clearTimeout(timer);signal?.removeEventListener('abort',abort);}};
}
function delay(ms,signal){
  return new Promise((resolve,reject)=>{
    let timer;
    const abort=()=>{clearTimeout(timer);signal.removeEventListener('abort',abort);reject(signal.reason);};
    if(signal.aborted)return abort();
    signal.addEventListener('abort',abort,{once:true});
    timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},ms);
  });
}
export class BackendClient {
  constructor({baseUrl=globalThis.location?.origin||'http://127.0.0.1:8080',token=null,onProgress=()=>{},requestTimeoutMs=30000}={}) {
    this.baseUrl=baseUrl.replace(/\/$/,'');this.token=token;this.onProgress=onProgress;
    this.requestTimeoutMs=boundedMs(requestTimeoutMs,'requestTimeoutMs');
    this.lastCancellationOutcome=null;
  }
  async request(path,{method='GET',body,headers={},signal,timeoutMs=this.requestTimeoutMs}={}) {
    const scope=allowance(signal,timeoutMs,'client_request_timeout','Backend request exceeded its local allowance.');
    try {
    scope.signal.throwIfAborted();
    if(this.token)headers={Authorization:`Bearer ${this.token}`,...headers};
    if(body && !(body instanceof Blob)){body=JSON.stringify(body);headers={'Content-Type':'application/json',...headers};}
    const response=await fetch(this.baseUrl+path,{method,body,headers,signal:scope.signal});
    const result=await response.json();
    scope.signal.throwIfAborted();
    if(!response.ok){const error=new Error(result.error?.message||'Backend request failed');error.code=result.error?.code;error.requestId=result.error?.request_id||result.request_id;error.status=response.status;throw error;}
    return result;
    } catch(error){throw scope.signal.aborted?scope.signal.reason:error;}
    finally {scope.close();}
  }
  async createProject(brief,{operationId,signal}={}){
    if(typeof operationId!=='string'||!/^[A-Za-z0-9_.-]{8,128}$/.test(operationId))throw new TypeError('Stable project operation ID required.');
    const submit=()=>this.request('/api/projects',{method:'POST',body:{brief},headers:{'Idempotency-Key':operationId},signal});
    try{return await submit();}
    catch(error){
      error.operationId=operationId;
      if(error.status||signal?.aborted)throw error;
      try{
        const saved=await this.request(`/api/project-creations/${encodeURIComponent(operationId)}`,{signal});
        return {id:saved.project_id,reconciled:true};
      }catch(reconciliation){
        if(reconciliation.code==='creation_not_found')return await submit();
        reconciliation.operationId=operationId;throw reconciliation;
      }
    }
  }
  async mediaSource(projectId,assetId,{signal,ttl_s=900}={}){
    const issued=await this.request(`/api/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}/media-token`,
      {method:'POST',body:{ttl_s},signal});
    const url=new URL(issued.url,this.baseUrl),base=new URL(this.baseUrl);
    const expected=`/api/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}/media`;
    if(url.origin!==base.origin||url.username||url.password||url.pathname!==expected||issued.scope!=='asset_media_read'||!Number.isFinite(issued.expires_at)||
      !/^[a-f0-9]{64}$/.test(issued.sha256||'')||!url.searchParams.has('media_token'))
      throw clientError('client_media_scope','Backend returned an invalid media scope.');
    return {...issued,url:url.href}; // ephemeral; never put this URL in a server project/version
  }
  async wait(jobId,{signal,after=0,timeoutMs=1200000,pollIntervalMs=500,cancelTimeoutMs=10000}={}) {
    if(typeof jobId!=='string'||!jobId||!Number.isSafeInteger(after)||after<0)throw new TypeError('Invalid job or event cursor.');
    boundedMs(pollIntervalMs,'pollIntervalMs');boundedMs(cancelTimeoutMs,'cancelTimeoutMs');
    const scope=allowance(signal,timeoutMs,'client_wait_timeout','Local wait expired; the remote job was not cancelled.');
    const path=`/api/jobs/${encodeURIComponent(jobId)}`;
    let cursor=after,cancellation=null;
    const cancel=()=>{
      if(cancellation)return cancellation;
      cancellation=this.request(`${path}/cancel`,{method:'POST',body:{},timeoutMs:cancelTimeoutMs}).then(
        response=>({state:'acknowledged',response,remoteState:'NOT_VERIFIED'}),
        error=>({state:'failed',error,remoteState:'NOT_VERIFIED'})).then(outcome=>{
          this.lastCancellationOutcome=outcome;return outcome;
        });
      return cancellation;
    };
    signal?.addEventListener('abort',cancel,{once:true});
    try {
      if(signal?.aborted)cancel();
      while(true) {
        scope.signal.throwIfAborted();
        const events=await this.request(`${path}/events?after=${cursor}`,{signal:scope.signal});
        if(!Array.isArray(events.events)||!Number.isSafeInteger(events.next_cursor)||events.next_cursor<cursor)
          throw clientError('client_event_protocol','Backend returned an invalid event cursor.');
        for(const event of events.events)this.onProgress(event);
        cursor=events.next_cursor;
        const job=await this.request(path,{signal:scope.signal});
        if(job.state==='completed')return job;
        if(['blocked','failed','cancelled','timed_out','interrupted'].includes(job.state)){const error=new Error(job.error?.message||job.state);error.code=job.error?.code;error.job=job;throw error;}
        await delay(pollIntervalMs,scope.signal);
      }
    } catch(reason){
      const error=new Error(reason?.message||'Backend wait failed',{cause:reason});
      error.name=reason?.name||'Error';error.code=reason?.code;error.job=reason?.job;
      error.jobId=jobId;error.cursor=cursor;
      error.remoteState=cancellation?'NOT_VERIFIED':'not_cancelled';
      if(cancellation){error.cancelOutcome=await cancellation;this.lastCancellationOutcome=error.cancelOutcome;}
      throw error;
    } finally {scope.close();signal?.removeEventListener('abort',cancel);}
  }
}

export function createCreator(options={}) {
  const client=new BackendClient(options);
  const memory=new Map(),store=options.operationStore;
  const creator=async ({brief,references=[],signal,operationId=crypto.randomUUID()})=>{
    validateReferences(references);
    const key='unflat.operation.'+operationId;
    let operation=memory.get(key);
    if(!operation&&store){const saved=store.getItem(key);if(saved)operation=JSON.parse(saved);}
    const referenceIntent=[];
    for(const file of references){
      const hash=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
      referenceIntent.push({name:file.name,size:file.size,type:file.type,
        sha256:[...new Uint8Array(hash)].map(value=>value.toString(16).padStart(2,'0')).join('')});
    }
    if(operation&&references.length===0&&!operation.uploadPending&&operation.projectId){
      const prior=JSON.parse(operation.intent);
      if(operation.uploaded===prior.references.length&&JSON.stringify(prior.brief)===JSON.stringify(brief))referenceIntent.push(...prior.references);
    }
    const intent=JSON.stringify({brief,references:referenceIntent});
    if(operation&&operation.intent!==intent)throw clientError('client_operation_conflict','This operation belongs to a different brief/reference set.');
    operation=operation||{operationId,intent,uploaded:0};
    const persist=()=>{memory.set(key,operation);store?.setItem(key,JSON.stringify(operation));options.onOperation?.({...operation});};
    persist();
    try{
    if(!operation.projectId){const project=await client.createProject(brief,{operationId,signal});operation.projectId=project.id;persist();}
    const pid=encodeURIComponent(operation.projectId);
    if(operation.uploadPending)throw clientError('upload_reconciliation_required','A prior reference upload has an unknown outcome; reconcile it before resuming.');
    for(let index=operation.uploaded;index<references.length;index++){
      const file=references[index];operation.uploadPending=true;persist();
      await client.request(`/api/projects/${pid}/assets?filename=${encodeURIComponent(file.name)}`,
        {method:'POST',body:file,headers:{'Content-Type':file.type},signal});
      operation.uploadPending=false;operation.uploaded=index+1;persist();
    }
    if(!operation.jobId){const job=await client.request(`/api/projects/${pid}/jobs`,{method:'POST',body:{kind:'generate'},
      headers:{'Idempotency-Key':operationId+'.generate'},signal});operation.jobId=job.id;persist();}
    const completed=await client.wait(operation.jobId,{signal,after:operation.cursor||0});
    operation.versionId=completed.result.version_id;
    // The Backend automatically schedules a source-bound decomposition child.
    // Opening the parent before that child settles races its immutable save.
    if(completed.result.decomposition_job_id){
      operation.decompositionJobId=completed.result.decomposition_job_id;persist();
      try{const child=await client.wait(operation.decompositionJobId,{signal});if(child.result?.version_id)operation.versionId=child.result.version_id;}
      catch(error){
        // Failed/blocked decomposition may publish a diagnostic child version.
        // Consume that exact result, never the project's arbitrary latest head.
        if(!signal?.aborted&&['blocked','failed'].includes(error.job?.state)){
          operation.decompositionState=error.job.state;
          if(error.job.result?.version_id)operation.versionId=error.job.result.version_id;
        }else throw error;
      }
    }
    persist();
    const version=await client.request(`/api/projects/${pid}/manifest?version=${encodeURIComponent(operation.versionId)}`,{signal});
    const manifest=version.manifest;
    if(!manifest.trace_asset_id)throw new Error('Actual Core traces are unavailable; no result is simulated');
    const traces=await client.request(`/api/projects/${pid}/assets/${encodeURIComponent(manifest.trace_asset_id)}/media`,{signal});
    const source=await client.request(`/api/projects/${pid}/assets`,{signal});
    const asset=source.assets.find(item=>item.id===manifest.preview_asset_id);
    if(!asset)throw new Error('Registered preview media is unavailable');
    const media=await client.mediaSource(operation.projectId,asset.id,{signal});
    if(media.sha256!==asset.sha256)throw clientError('client_media_integrity','Preview authorization does not match registered bytes.');
    const entry={kind:'video',name:asset.name,mime:asset.mime,url:media.url,assetId:asset.id};
    const files=new Map([[traces.output_video,entry]]);
    const chosen=traces.lineage?.find(item=>item.candidate?.candidate_id===traces.final?.candidate_id)?.candidate;
    if(chosen?.asset_uri)files.set(chosen.asset_uri,entry);
    return {traces,files,project_id:operation.projectId,version_id:version.id,manifest,
      editorSession:{client,projectId:operation.projectId,versionId:version.id,manifest,registeredAssets:source.assets},
      decomposition_job_id:completed.result.decomposition_job_id,dispose:()=>{}};
    }catch(error){if(error.cursor!=null){operation.cursor=error.cursor;persist();}error.operationId=operationId;error.projectId=operation.projectId;error.jobId=error.jobId||operation.jobId;throw error;}
  };
  creator.client=client;return creator;
}

export function validateReferences(files){
  const types=new Set(['image/png','image/jpeg','image/webp','video/mp4','application/pdf']);
  if(!Array.isArray(files)||files.length>8||files.reduce((sum,file)=>sum+file.size,0)>100*1024*1024||
    files.some(file=>!types.has(file.type)||!Number.isSafeInteger(file.size)||file.size<1||file.size>50*1024*1024))
    throw clientError('reference_limits','Use up to eight PNG/JPEG/WebP/MP4/PDF references, 50 MB each and 100 MB total.');
}
