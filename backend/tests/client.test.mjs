import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const code=await readFile(new URL('../client.js',import.meta.url),'utf8');
const {BackendClient,createCreator}=await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);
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
    if(path==='/api/projects/p_fixture/manifest')return json({id:'v_fixture',manifest:{trace_asset_id:'a_trace',preview_asset_id:'a_video'}});
    if(path==='/api/projects/p_fixture/assets/a_trace/media')return json(trace);
    if(path==='/api/projects/p_fixture/assets')return json({assets:[{id:'a_video',name:'fixture.mp4',mime:'video/mp4',url:'/api/projects/p_fixture/assets/a_video/media'}]});
    if(path==='/api/projects/p_fixture/assets/a_video/media')return new Response(new Blob(['clearly-labelled-unit-fixture'],{type:'video/mp4'}));
    throw new Error('Unexpected fixture request '+path);
  };
  try {
    const creator=createCreator({onProgress:event=>events.push(event),token:'fixture-auth'});
    const reference=new File(['reference-fixture'],'reference.png',{type:'image/png'});
    const result=await creator({brief:{text:'Fixture commercial'},references:[reference]});
    assert.deepEqual(result.traces,trace);
    assert.equal(result.files.get('work/cut.mp4'),result.files.get('output/final.mp4'));
    assert.equal(result.files.get('work/cut.mp4').file.type,'video/mp4');
    assert.equal(result.decomposition_job_id,'j_semantic');
    assert.deepEqual(events,[{seq:1,stage:'generation',state:'completed'}]);
    assert.equal(requests.find(item=>item.options.body===reference).options.headers['Content-Type'],'image/png');
    assert.ok(requests.every(item=>item.options.headers.Authorization==='Bearer fixture-auth'));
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
