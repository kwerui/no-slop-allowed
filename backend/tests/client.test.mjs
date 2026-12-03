import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const code=await readFile(new URL('../client.js',import.meta.url),'utf8');
const {BackendClient,createCreator,validateReferences}=await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);
const json=value=>new Response(JSON.stringify(value),{headers:{'Content-Type':'application/json'}});

test('creator bridges actual protocol data and File uploads without fabricating Core results',async()=>{
  const previous=globalThis.fetch,events=[],requests=[];
  const trace={output_video:'output/final.mp4',final:{candidate_id:'fixture-candidate'},
    lineage:[{candidate:{candidate_id:'fixture-candidate',asset_uri:'work/cut.mp4'}}]};
  globalThis.fetch=async(url,options={})=>{
    const path=new URL(url).pathname;requests.push({path,options});
    if(path==='/api/projects')return json({id:'p_fixture'});
    if(path==='/api/projects/p_fixture/assets'&&options.method==='POST')return json({id:'a_reference'});
    if(path==='/api/projects/p_fixture/jobs')return json({id:'j_fixture'});
    if(path==='/api/jobs/j_fixture/events')return json({events:[{seq:1,stage:'generation',state:'completed'}],next_cursor:1});
    if(path==='/api/jobs/j_fixture')return json({state:'completed',result:{version_id:'v_fixture',decomposition_job_id:'j_semantic'}});
    if(path==='/api/jobs/j_semantic/events')return json({events:[],next_cursor:0});
    if(path==='/api/jobs/j_semantic')return json({state:'blocked',result:{version_id:'v_semantic'},error:{code:'decomposition_unavailable'}});
    if(path==='/api/projects/p_fixture/manifest'){assert.equal(new URL(url).searchParams.get('version'),'v_semantic');return json({id:'v_semantic',manifest:{trace_asset_id:'a_trace',preview_asset_id:'a_video'}});}
    if(path==='/api/projects/p_fixture/assets/a_trace/media')return json(trace);
    if(path==='/api/projects/p_fixture/assets')return json({assets:[{id:'a_video',sha256:'a'.repeat(64),name:'fixture.mp4',mime:'video/mp4',url:'/api/projects/p_fixture/assets/a_video/media'}]});
    if(path==='/api/projects/p_fixture/assets/a_video/media-token')return json({url:'/api/projects/p_fixture/assets/a_video/media?media_token=fixture',
      expires_at:Date.now()/1000+900,sha256:'a'.repeat(64),scope:'asset_media_read'});
    if(path==='/api/projects/p_fixture/assets/a_video/media')throw new Error('Client must stream media instead of downloading it into a Blob.');
    throw new Error('Unexpected fixture request '+path);
  };
  try {
    const creator=createCreator({onProgress:event=>events.push(event),token:'fixture-auth'});
    const reference=new File(['reference-fixture'],'reference.png',{type:'image/png'});
    const result=await creator({brief:{text:'Fixture commercial'},references:[reference]});
    assert.deepEqual(result.traces,trace);
    assert.equal(result.files.get('work/cut.mp4'),result.files.get('output/final.mp4'));
    assert.equal(result.files.get('work/cut.mp4').mime,'video/mp4');
    assert.match(result.files.get('work/cut.mp4').url,/media_token=fixture/);
    assert.equal(result.editorSession.manifest.preview_asset_id,'a_video');
    assert.equal(result.decomposition_job_id,'j_semantic');
    assert.deepEqual(events,[{seq:1,stage:'generation',state:'completed'}]);
    assert.equal(requests.find(item=>item.options.body===reference).options.headers['Content-Type'],'image/png');
    assert.ok(requests.every(item=>item.options.headers.Authorization==='Bearer fixture-auth'));
    assert.equal(requests.filter(item=>item.path==='/api/projects').length,1);
    assert.ok(requests.find(item=>item.path==='/api/projects').options.headers['Idempotency-Key']);
    result.dispose();
  } finally {globalThis.fetch=previous;}
});

test('blocked job remains an error rather than simulated video success',async()=>{
  const previous=globalThis.fetch;
  globalThis.fetch=async url=>new URL(url).pathname.endsWith('/events')?
    json({events:[],next_cursor:0}):json({state:'blocked',error:{code:'paid_not_authorized',message:'Explicit approval required'}});
  try {
    await assert.rejects(new BackendClient().wait('j_blocked'),error=>error.code==='paid_not_authorized');
  } finally {globalThis.fetch=previous;}
});

test('BE-040 polling has an absolute local deadline and carries a resume cursor',async()=>{
  const previous=globalThis.fetch,controller=new AbortController();
  const safety=setTimeout(()=>controller.abort(),150);
  globalThis.fetch=async url=>new URL(url).pathname.endsWith('/events')?
    json({events:[],next_cursor:9}):json({state:'running'});
  try {
    await assert.rejects(new BackendClient().wait('j_wait',{signal:controller.signal,timeoutMs:25,pollIntervalMs:2,after:7}),
      error=>error.code==='client_wait_timeout'&&error.jobId==='j_wait'&&error.cursor===9&&error.remoteState==='not_cancelled');
  } finally {clearTimeout(safety);globalThis.fetch=previous;}
});

test('BE-040 wait resumes from the supplied event cursor',async()=>{
  const previous=globalThis.fetch,queries=[];
  globalThis.fetch=async url=>{
    const parsed=new URL(url);queries.push(parsed.search);
    return parsed.pathname.endsWith('/events')?json({events:[],next_cursor:7}):json({state:'completed'});
  };
  try {
    await new BackendClient().wait('j_resume',{after:7});
    assert.equal(queries[0],'?after=7');
  } finally {globalThis.fetch=previous;}
});

test('BE-041 cancellation failures remain observable on the aborted wait',async()=>{
  const previous=globalThis.fetch,controller=new AbortController();
  globalThis.fetch=async(url,options={})=>{
    const path=new URL(url).pathname;
    if(path.endsWith('/cancel'))return new Response(JSON.stringify({error:{code:'cancel_unavailable',message:'Fixture cancel refused'}}),{status:503});
    if(path.endsWith('/events'))return json({events:[],next_cursor:3});
    queueMicrotask(()=>controller.abort());
    return json({state:'running'});
  };
  try {
    await assert.rejects(new BackendClient().wait('j_cancel',{signal:controller.signal,pollIntervalMs:1}),
      error=>error.name==='AbortError'&&error.cancelOutcome?.state==='failed'&&error.cancelOutcome.error.code==='cancel_unavailable');
  } finally {globalThis.fetch=previous;}
});

test('BE-040 individual HTTP requests also have a bounded allowance',async()=>{
  const previous=globalThis.fetch,controller=new AbortController();
  const safety=setTimeout(()=>controller.abort(),150);
  globalThis.fetch=async(url,{signal})=>new Promise((_,reject)=>{
    if(signal.aborted)return reject(signal.reason);
    signal.addEventListener('abort',()=>reject(signal.reason),{once:true});
  });
  try {
    await assert.rejects(new BackendClient().request('/fixture',{signal:controller.signal,timeoutMs:20}),
      error=>error.code==='client_request_timeout');
  } finally {clearTimeout(safety);globalThis.fetch=previous;}
});

test('BE-041 a cancel acknowledgement never claims remote termination',async()=>{
  const previous=globalThis.fetch,controller=new AbortController(),client=new BackendClient();
  globalThis.fetch=async url=>{
    const path=new URL(url).pathname;
    if(path.endsWith('/cancel'))return json({state:'cancelling'});
    if(path.endsWith('/events'))return json({events:[],next_cursor:1});
    queueMicrotask(()=>controller.abort());return json({state:'running'});
  };
  try {
    await assert.rejects(client.wait('j_cancel',{signal:controller.signal}),error=>
      error.cancelOutcome?.state==='acknowledged'&&error.cancelOutcome.remoteState==='NOT_VERIFIED');
    assert.equal(client.lastCancellationOutcome.state,'acknowledged');
  } finally {globalThis.fetch=previous;}
});

test('BE-041 cancellation request failure has its own bounded allowance',async()=>{
  const previous=globalThis.fetch,controller=new AbortController();
  globalThis.fetch=async(url,{signal}={})=>{
    const path=new URL(url).pathname;
    if(path.endsWith('/cancel'))return new Promise((_,reject)=>{
      signal.addEventListener('abort',()=>reject(signal.reason),{once:true});
    });
    if(path.endsWith('/events'))return json({events:[],next_cursor:2});
    queueMicrotask(()=>controller.abort());return json({state:'running'});
  };
  try {
    await assert.rejects(new BackendClient().wait('j_cancel',{signal:controller.signal,cancelTimeoutMs:20}),
      error=>error.cancelOutcome?.state==='failed'&&error.cancelOutcome.error.code==='client_request_timeout');
  } finally {globalThis.fetch=previous;}
});

test('BE-040 a malformed or backward event cursor fails with recoverable context',async()=>{
  const previous=globalThis.fetch;
  globalThis.fetch=async()=>json({events:[],next_cursor:3});
  try {
    await assert.rejects(new BackendClient().wait('j_cursor',{after:7}),error=>
      error.code==='client_event_protocol'&&error.cursor===7&&error.jobId==='j_cursor');
    for(const timeoutMs of [0,-1,Infinity,NaN])await assert.rejects(new BackendClient().wait('j_bad',{timeoutMs}),TypeError);
  } finally {globalThis.fetch=previous;}
});

test('BE-042 lost project response reconciles without another create',async()=>{
 const previous=globalThis.fetch,calls=[];
 globalThis.fetch=async(url,options={})=>{calls.push({url,options});if(options.method==='POST')throw new TypeError('MOCK lost response');return json({project_id:'p_saved'});};
 try{
  const result=await new BackendClient().createProject({text:'fixture'},{operationId:'stable-create-01'});
  assert.equal(result.id,'p_saved');assert.equal(calls.length,2);
  assert.equal(calls[0].options.headers['Idempotency-Key'],'stable-create-01');
  assert.match(calls[1].url,/project-creations\/stable-create-01$/);
 }finally{globalThis.fetch=previous;}
});

test('BE-042 definite absence retries the same creation key once',async()=>{
 const previous=globalThis.fetch,keys=[];let count=0;
 globalThis.fetch=async(url,options={})=>{
  if(options.method==='POST'){keys.push(options.headers['Idempotency-Key']);if(count++===0)throw new TypeError('lost before commit');return json({id:'p_retry'});}
  return new Response(JSON.stringify({error:{code:'creation_not_found',message:'not committed'}}),{status:404});
 };
 try{assert.equal((await new BackendClient().createProject({text:'fixture'},{operationId:'stable-create-02'})).id,'p_retry');assert.deepEqual(keys,['stable-create-02','stable-create-02']);}
 finally{globalThis.fetch=previous;}
});

test('BE-042 unresolved reconciliation never creates again',async()=>{
 const previous=globalThis.fetch;let posts=0;
 globalThis.fetch=async(url,options={})=>{if(options.method==='POST')posts++;throw new TypeError('network unavailable');};
 try{await assert.rejects(new BackendClient().createProject({text:'fixture'},{operationId:'stable-create-03'}),e=>e.operationId==='stable-create-03');assert.equal(posts,1);}
 finally{globalThis.fetch=previous;}
});

test('BE-043 media token cannot escape its origin or exact registered scope',async()=>{
 const previous=globalThis.fetch;
 try{
  for(const url of ['https://other.invalid/api/projects/p/assets/a/media?media_token=x','/api/projects/p/assets/other/media?media_token=x']){
   globalThis.fetch=async()=>json({url,scope:'asset_media_read',expires_at:Date.now()/1000+900,sha256:'a'.repeat(64)});
   await assert.rejects(new BackendClient().mediaSource('p','a'),e=>e.code==='client_media_scope');
  }
 }finally{globalThis.fetch=previous;}
});

test('FE-008 invalid aggregate references fail before any HTTP',async()=>{
 const previous=globalThis.fetch;let calls=0;globalThis.fetch=async()=>{calls++;throw new Error('not reached');};
 try{
  await assert.rejects(createCreator()({brief:{text:'fixture'},references:Array(9).fill(new File(['x'],'x.png',{type:'image/png'}))}),e=>e.code==='reference_limits');
  assert.throws(()=>validateReferences([{type:'image/png',size:51*1024*1024}]),e=>e.code==='reference_limits');
  assert.throws(()=>validateReferences(Array(3).fill({type:'image/png',size:40*1024*1024})),e=>e.code==='reference_limits');
  assert.equal(calls,0);
 }finally{globalThis.fetch=previous;}
});

test('BE-042 generation retry retains project and job operation identity across client reconstruction',async()=>{
 const previous=globalThis.fetch,records=new Map(),store={getItem:key=>records.get(key)||null,setItem:(key,value)=>records.set(key,value)};
 let projects=0;const keys=[];
 globalThis.fetch=async(url,options={})=>{
  const path=new URL(url).pathname;
  if(path==='/api/projects'){projects++;return json({id:'p_resume'});}
  if(path==='/api/projects/p_resume/jobs'){keys.push(options.headers['Idempotency-Key']);if(keys.length===1)throw new TypeError('MOCK lost admitted job response');return json({id:'j_same'});}
  if(path.endsWith('/events'))return json({events:[],next_cursor:0});
  if(path==='/api/jobs/j_same')return json({state:'blocked',error:{code:'fixture_stop',message:'No generation'}});
  throw new Error('Unexpected '+path);
 };
 try{
  const input={brief:{text:'fixture'},operationId:'stable-reload-01'};
  await assert.rejects(createCreator({operationStore:store})(input),e=>e.operationId===input.operationId);
  await assert.rejects(createCreator({operationStore:store})(input),e=>e.code==='fixture_stop'&&e.jobId==='j_same');
  assert.equal(projects,1);assert.deepEqual(keys,['stable-reload-01.generate','stable-reload-01.generate']);
 }finally{globalThis.fetch=previous;}
});

test('BE-042 same operation cannot replace a same-name reference with different bytes',async()=>{
 const previous=globalThis.fetch,creator=createCreator();let calls=0;
 globalThis.fetch=async()=>{calls++;throw new TypeError('MOCK unavailable');};
 try{
  await assert.rejects(creator({brief:{text:'fixture'},references:[new File(['x'],'same.png',{type:'image/png'})],operationId:'content-bound-01'}));
  const before=calls;
  await assert.rejects(creator({brief:{text:'fixture'},references:[new File(['y'],'same.png',{type:'image/png'})],operationId:'content-bound-01'}),e=>e.code==='client_operation_conflict');
  assert.equal(calls,before);
 }finally{globalThis.fetch=previous;}
});

test('BE-042/043 actual loopback API reconciles IDs and streams authorized Range bytes',{skip:!process.env.PYTHON,timeout:30000},async()=>{
 const {spawn}=await import('node:child_process');const {mkdtemp}=await import('node:fs/promises');
 const {tmpdir}=await import('node:os');const {join}=await import('node:path');const {once}=await import('node:events');
 const root=await mkdtemp(join(tmpdir(),'unflat-client-api-'));
 const script=`import sys,threading,json
print('fixture interpreter ready',file=sys.stderr,flush=True)
from backend.service import Service
from backend.http import Server
print('fixture imports ready',file=sys.stderr,flush=True)
s=Service(sys.argv[1],{'fixture':True})
print('fixture store ready',file=sys.stderr,flush=True)
h=Server(('127.0.0.1',0),s,token='a'*32)
print('fixture socket ready',file=sys.stderr,flush=True)
t=threading.Thread(target=h.serve_forever,daemon=True);t.start()
print(json.dumps({'port':h.server_port}),flush=True)
sys.stdin.readline()
h.shutdown();h.server_close();s.close()
`;
 const child=spawn(process.env.PYTHON,['-B','-c',script,root],{windowsHide:true,stdio:['pipe','pipe','pipe']});
 let timer;const port=await new Promise((resolve,reject)=>{
  let output='',diagnostic='';child.stderr.on('data',chunk=>diagnostic=(diagnostic+chunk).slice(-1000));
  timer=setTimeout(()=>reject(new Error('Loopback server startup exceeded allowance: '+diagnostic)),10000);
  child.once('error',reject);child.once('exit',code=>reject(new Error('Loopback server exited '+code)));
  child.stdout.on('data',chunk=>{output+=chunk;if(output.includes(String.fromCharCode(10))){clearTimeout(timer);resolve(JSON.parse(output.split(String.fromCharCode(10))[0]).port);}});
 }).catch(error=>{child.kill();throw error;});
 try{
  const client=new BackendClient({baseUrl:`http://127.0.0.1:${port}`,token:'a'.repeat(32)});
  const first=await client.createProject({text:'Loopback authored fixture'},{operationId:'loopback-create-01'});
  const replay=await client.createProject({text:'Loopback authored fixture'},{operationId:'loopback-create-01'});assert.equal(first.id,replay.id);
  const bytes=new Uint8Array([1,2,3,4,5,6,7,8,9,10]);
  const asset=await client.request(`/api/projects/${first.id}/assets?filename=fixture.bin`,{method:'POST',body:new Blob([bytes]),headers:{'Content-Type':'application/octet-stream'}});
  const source=await client.mediaSource(first.id,asset.id);assert.equal(source.sha256,asset.sha256);
  const response=await fetch(source.url,{headers:{Range:'bytes=2-5'}});assert.equal(response.status,206);
  assert.deepEqual([...new Uint8Array(await response.arrayBuffer())],[3,4,5,6]);
  const denied=await fetch(source.url.replace(/media_token=[^&]+/,'media_token=invalid'));assert.equal(denied.status,401);await denied.arrayBuffer();
 }finally{
  clearTimeout(timer);child.stdin.end();
  let cleanupTimer;
  try{await Promise.race([once(child,'exit'),new Promise(resolve=>{cleanupTimer=setTimeout(()=>{child.kill();resolve();},5000);})]);}
  finally{clearTimeout(cleanupTimer);}
 }
});
