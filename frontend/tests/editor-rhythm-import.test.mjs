import test from 'node:test';
import assert from 'node:assert/strict';
import {validateProject,edit} from '../src/editor-state.js';
import {projectFromTimeline} from '../src/editor-import.js';
import {transitionIn,drawMotion} from '../src/editor-scene.js';

// A rhythm-edited renderer timeline: a dip-to-black accent and a parameter-bound motion graphic.
function timeline(type='dip_black'){
 const ref=(id,c)=>({asset_id:id,sha256:c.repeat(64)});
 return {canvas:{width:160,height:90},fps:'24/1',
  video_track:[{kind:'image',asset:ref('a','a'),fit:'contain',shot_id:'a',timeline_in:0,duration_ticks:36,source_in_ticks:0},
   {kind:'image',asset:ref('b','b'),fit:'contain',shot_id:'b',timeline_in:24,duration_ticks:24,source_in_ticks:0,
    transition_in:{type,duration_ticks:12}}],
  motion_graphics:[{id:'title',template:'kinetic_title',params:{style:'luxury',accent:'#d8b46a',text:'Exact Copy',color:'#ffffff',size:.1,y_fraction:.5,beats:[]},
   params_sha256:'c'.repeat(64),start_tick:6,duration_ticks:30,asset:ref('mg','c')}]};
}
const assets={a:{id:'a',kind:'image',width:160,height:90,sha256:'a'.repeat(64)},b:{id:'b',kind:'image',width:160,height:90,sha256:'b'.repeat(64)},
 mg:{id:'mg',kind:'video',width:160,height:90,duration:1.25,sha256:'c'.repeat(64)}};

test('transitions and motion graphics import as editable layers and survive save and reopen',()=>{
 const project=projectFromTimeline(timeline(),assets);
 const b=project.layers.find(l=>l.name==='b'),motion=project.layers.find(l=>l.type==='motion');
 assert.deepEqual(b.transitionIn,{type:'dip_black',duration:12});assert.equal(b.opacityFadeIn,undefined);
 assert.equal(motion.params.text,'Exact Copy');assert.equal(motion.start,6);assert.equal(motion.duration,30);
 const reopened=JSON.parse(JSON.stringify(project));validateProject(reopened,assets);
 assert.deepEqual(reopened,project);
 // Editing is a parameter change, not a pixel change; longer than the cached render is allowed (export re-renders).
 const edited=edit(reopened,motion.id,{params:{...motion.params,text:'Exact Copy — Été'},duration:60});
 validateProject(edited,assets);assert.equal(edited.layers.find(l=>l.type==='motion').params.text,'Exact Copy — Été');
});

test('transitions the native compositor cannot reproduce are refused instead of becoming cuts',()=>{
 assert.throws(()=>projectFromTimeline(timeline('slide_left'),assets),/no cut substituted/);
 assert.throws(()=>projectFromTimeline(timeline('zoom_in'),assets),/no cut substituted/);
 assert.equal(projectFromTimeline(timeline('wipe_right'),assets).layers.find(l=>l.name==='b').transitionIn.type,'wipe_right');
});

function recorder(){
 const calls=[];const context={globalAlpha:1,calls,save(){calls.push('save')},restore(){calls.push('restore')},
  fillRect(...a){calls.push(['fillRect',this.fillStyle,this.globalAlpha,...a])},beginPath(){},rect(...a){calls.push(['rect',...a])},
  clip(){calls.push('clip')},scale(){},translate(){},fillText(...a){calls.push(['fillText',...a])},measureText:t=>({width:t.length*6})};
 return context;
}

test('preview follows native transition timing',()=>{
 const project={width:160,height:90,fps:24},layer={start:24,transitionIn:{type:'dip_black',duration:12}};
 let c=recorder();assert.equal(transitionIn(c,project,layer,24),0);assert.ok(c.calls.some(x=>x[0]==='fillRect'&&x[1]==='#000000'));
 c=recorder();assert.equal(transitionIn(c,project,layer,34),7/9);
 c=recorder();assert.equal(transitionIn(c,project,layer,36),1);assert.equal(c.calls.length,0);
 c=recorder();transitionIn(c,project,{start:0,transitionIn:{type:'wipe_left',duration:12}},6);
 assert.deepEqual(c.calls.find(x=>x[0]==='rect'),['rect',80,0,80,90]);
});

test('motion preview draws the exact text from parameters',()=>{
 const c=recorder(),project={width:160,height:90,fps:24};
 drawMotion(c,project,{template:'kinetic_title',start:0,duration:48,params:{text:'Exact Copy',style:'luxury',size:.1},
  transform:{x:80,y:45,width:160,height:90,rotation:0}},24);
 assert.equal(c.calls.find(x=>x[0]==='fillText')[1],'Exact Copy');
});
