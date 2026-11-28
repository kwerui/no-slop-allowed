// Host adapter for frontend.connectCreator; no UI, generated progress or fake Core traces.
export class BackendClient {
  constructor({baseUrl='http://127.0.0.1:8080',token=null,onProgress=()=>{}}={}) {
    this.baseUrl=baseUrl.replace(/\/$/,'');this.token=token;this.onProgress=onProgress;
  }
  async request(path,{method='GET',body,headers={},signal}={}) {
    if(this.token)headers={Authorization:`Bearer ${this.token}`,...headers};
    if(body && !(body instanceof Blob)){body=JSON.stringify(body);headers={'Content-Type':'application/json',...headers};}
    const response=await fetch(this.baseUrl+path,{method,body,headers,signal});
    const result=await response.json();
    if(!response.ok){const error=new Error(result.error?.message||'Backend request failed');error.code=result.error?.code;throw error;}
    return result;
  }
  async wait(jobId,{signal}={}) {
    let cursor=0;
    const cancel=()=>{this.request(`/api/jobs/${jobId}/cancel`,{method:'POST',body:{}}).catch(()=>{});};
    signal?.addEventListener('abort',cancel,{once:true});
    try {
      while(true) {
        signal?.throwIfAborted();
        const events=await this.request(`/api/jobs/${jobId}/events?after=${cursor}`,{signal});
        cursor=events.next_cursor;for(const event of events.events)this.onProgress(event);
        const job=await this.request(`/api/jobs/${jobId}`,{signal});
        if(job.state==='completed')return job;
        if(['blocked','failed','cancelled','timed_out','interrupted'].includes(job.state)){const error=new Error(job.error?.message||job.state);error.code=job.error?.code;error.job=job;throw error;}
        await new Promise(resolve=>setTimeout(resolve,500));
      }
    } finally {signal?.removeEventListener('abort',cancel);}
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
