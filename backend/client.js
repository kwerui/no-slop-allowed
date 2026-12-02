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
  constructor({baseUrl='http://127.0.0.1:8080',token=null,onProgress=()=>{},requestTimeoutMs=30000}={}) {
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
    if(!response.ok){const error=new Error(result.error?.message||'Backend request failed');error.code=result.error?.code;throw error;}
    return result;
    } catch(error){throw scope.signal.aborted?scope.signal.reason:error;}
    finally {scope.close();}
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
  return async ({brief,references=[],signal})=>{
    const project=await client.request('/api/projects',{method:'POST',body:{brief},signal});
    for(const file of references)await client.request(`/api/projects/${project.id}/assets?filename=${encodeURIComponent(file.name)}`,
      {method:'POST',body:file,headers:{'Content-Type':file.type||'application/octet-stream'},signal});
    const job=await client.request(`/api/projects/${project.id}/jobs`,{method:'POST',body:{kind:'generate'},
      headers:{'Idempotency-Key':crypto.randomUUID()},signal});
    const completed=await client.wait(job.id,{signal});
    const version=await client.request(`/api/projects/${project.id}/manifest?version=${completed.result.version_id}`,{signal});
    const manifest=version.manifest;
    if(!manifest.trace_asset_id)throw new Error('Actual Core traces are unavailable; no result is simulated');
    const traces=await client.request(`/api/projects/${project.id}/assets/${manifest.trace_asset_id}/media`,{signal});
    const source=await client.request(`/api/projects/${project.id}/assets`,{signal});
    const asset=source.assets.find(item=>item.id===manifest.preview_asset_id);
    if(!asset)throw new Error('Registered preview media is unavailable');
    // Fetch protected bytes once, then let the host revoke the returned URL on disposal.
    const media=await fetch(client.baseUrl+asset.url,{headers:client.token?{Authorization:`Bearer ${client.token}`}:{},signal});
    if(!media.ok)throw new Error('Preview download failed');
    const file=new File([await media.blob()],asset.name,{type:asset.mime});
    const entry={kind:'video',file,url:URL.createObjectURL(file)};
    const files=new Map([[traces.output_video,entry]]);
    const chosen=traces.lineage?.find(item=>item.candidate?.candidate_id===traces.final?.candidate_id)?.candidate;
    if(chosen?.asset_uri)files.set(chosen.asset_uri,entry);
    return {traces,files,project_id:project.id,version_id:version.id,
            decomposition_job_id:completed.result.decomposition_job_id,dispose:()=>URL.revokeObjectURL(entry.url)};
  };
}
