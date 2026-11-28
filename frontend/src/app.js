import {emptyRun, ingest, viewRun, summary, resolveFile, normalPath, fpsValue} from './contracts.js';

const $ = s => document.querySelector(s);
const esc = v => String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={plus:'M12 5v14M5 12h14',sliders:'M4 7h9m4 0h3M4 17h3m4 0h9M13 4v6M7 14v6',chevron:'m9 5 7 7-7 7',attach:'m8 13 6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l9-9',film:'M4 4h16v16H4zM4 8h16M4 16h16M8 4v4m8-4v4M8 16v4m8-4v4',check:'m5 12 4 4L19 6',download:'M12 3v12m-5-5 5 5 5-5M5 16v5h14v-5',leaf:'M19 4C7 3 3 9 6 16c7 4 15-1 13-12ZM6 18l9-9',close:'m6 6 12 12M6 18 18 6',file:'M14 3H5v18h14V8Zm0 0v5h5M8 13h8m-8 4h6',clock:'M12 8v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0',shield:'m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Zm-4 9 3 3 5-6',import:'M12 15V3m-5 7 5 5 5-5M4 15v6h16v-6',sun:'M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',compare:'M12 3v18M4 6h5v12H4zm11 0h5v12h-5z'};
const icon=(name,cls='')=>`<svg class="icon ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]||paths.file}"/></svg>`;
const pct=v=>typeof v==='number'?`${Math.round(v*100)}%`:'Not measured';
const seconds=v=>typeof v==='number'?`${Number(v.toFixed(1))}s`:'Unavailable';
const title=v=>String(v||'').replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
const button=(label,action,cls='',ico='')=>`<button type="button" class="button ${cls}" data-action="${action}">${ico?icon(ico):''}${label}</button>`;
const disclosure=(label,body,id)=>`<details class="disclosure" data-disclosure="${id}"><summary>${label}${icon('chevron')}</summary><div class="disclosure-content">${body}</div></details>`;
const empty=(heading,text,action='')=>`<div class="empty"><span class="empty-symbol">${icon('film')}</span><h3>${heading}</h3><p>${text}</p>${action}</div>`;
let run=emptyRun(), stage='describe', selectedId=null, busy=false, notice=null, refs=[], draft, previousStep=0;
try{draft=JSON.parse(localStorage.getItem('unflat.brief'))||{}}catch{draft={}}
draft={text:'',url:'',aspect:'16:9',duration:'12',...draft};
const stages=['describe','create','refine','deliver'];
function announce(text){$('#announcement').textContent=text;}
function saveDraft(){try{localStorage.setItem('unflat.brief',JSON.stringify(draft))}catch{}}
function persistForm(){const form=$('#brief-form');if(!form)return;for(const name of ['text','url','aspect','duration'])draft[name]=form.elements[name].value;saveDraft();}
function move(next){persistForm();stage=next;render();$('#main').focus();announce(`${title(next)} stage`);}
function sourceLabel(){return run.source==='sample'?'Sample artifacts':run.source==='imported'?'Imported artifacts':'Local workspace';}
function sourceNote(){return run.source==='sample'?'Repository fixtures · illustrative measurements, no generated video':run.source==='imported'?'Files from your device · measurements as reported, not independently verified':'Your idea stays on this device until you export it';}
function render(){
  const open=[...document.querySelectorAll('details[open]')].map(x=>x.dataset.disclosure);
  const v=viewRun(run,selectedId);
  $('#app').innerHTML=`<header class="site-header"><button class="wordmark" data-action="home" aria-label="UNFLAT home"><span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>UNFLAT<span class="brand-sub">Creative studio</span></button><div class="header-actions">${button('Import run','import','quiet','import')}<button class="icon-button" data-action="settings" aria-label="Open appearance settings">${icon('sliders')}</button></div></header>
  <nav class="journey" aria-label="Creation stages"><span class="journey-indicator" aria-hidden="true" style="--step:${stages.indexOf(stage)}"></span>${stages.map(s=>`<button data-stage="${s}" ${stage===s?'aria-current="step"':''}>${title(s)}</button>`).join('')}</nav>
  <main id="main" tabindex="-1" class="workspace ${stage==='describe'?'workspace-describe':''}">${notice?`<div class="notice ${notice.error?'error':''}" role="${notice.error?'alert':'status'}"><div>${icon(notice.error?'file':'check')}<span>${esc(notice.text)}</span></div><button class="icon-button" data-action="dismiss" aria-label="Dismiss message">${icon('close')}</button></div>`:''}${busy?`<div class="working" role="status">Reading artifacts<span class="dots" aria-hidden="true">•••</span></div>`:''}${v.stubbed.length?`<p class="source-warning">Stubbed modules in this trace: ${v.stubbed.map(esc).join(', ')}. These measurements are illustrative.</p>`:''}<div class="stage-content" data-stage-content="${stage}">${stage==='describe'?describe():stage==='create'?create(v):stage==='refine'?refine(v):deliver(v)}</div></main>
  <footer class="site-footer"><div><span class="source-mark" aria-hidden="true"></span>${sourceLabel()}<span class="footer-detail">${esc(sourceNote())}</span></div><span>Thoughtfully made. Continuously improved.</span></footer>`;
  for(const id of open){const el=[...document.querySelectorAll('details')].find(x=>x.dataset.disclosure===id);if(el)el.open=true;}
  bind();
  const nextStep=stages.indexOf(stage);
  if(nextStep!==previousStep&&!matchMedia('(prefers-reduced-motion:reduce)').matches){
    const omega=Math.sqrt(520/.9),frames=Array.from({length:25},(_,i)=>{const t=i/24*.32,p=1-(1+omega*t)*Math.exp(-omega*t);return {transform:`translateX(${(previousStep+(nextStep-previousStep)*p)*100}%)`,offset:i/24};});
    frames[24].transform=`translateX(${nextStep*100}%)`;
    $('.journey-indicator').animate(frames,{duration:320,easing:'linear'});
  }
  previousStep=nextStep;
}
function describe(){
 return `<section class="describe-intro"><span class="eyebrow">A little direction. A world of possibility.</span><h1>What would you like<br class="desktop-break"> to create?</h1><p>Start with an idea. Give it a little depth.</p></section>
 <form id="brief-form" class="brief-form"><div class="composer"><label for="brief" class="sr-only">Advertising brief</label><textarea id="brief" name="text" required maxlength="16000" placeholder="Tell us about your product, who it’s for, and what you want them to feel…">${esc(draft.text)}</textarea><div class="composer-url">${icon('attach')}<label for="product-url" class="sr-only">Product URL (optional)</label><input id="product-url" name="url" type="url" placeholder="Product URL (optional)" value="${esc(draft.url)}"></div><div class="reference-list">${refs.map((f,i)=>`<span class="reference">${icon('file')}${esc(f.name)}<button type="button" data-remove-ref="${i}" aria-label="Remove ${esc(f.name)}">${icon('close')}</button></span>`).join('')}</div><div class="composer-toolbar"><button type="button" class="button quiet" data-action="references">${icon('plus')}<span>Add references</span></button><div class="format-controls"><label><span class="sr-only">Aspect ratio</span><select name="aspect">${['16:9','9:16','1:1'].map(x=>`<option ${draft.aspect===x?'selected':''}>${x}</option>`).join('')}</select></label><label><span class="sr-only">Requested duration</span><select name="duration">${['12','15','30'].map(x=>`<option value="${x}" ${draft.duration===x?'selected':''}>${x} sec</option>`).join('')}</select></label></div><button type="submit" class="button primary">Prepare brief${icon('leaf')}</button></div></div>
 ${disclosure('A little more direction',`<p>Tell us about must-keep details, tone, or a preferred audience in your brief. Format and duration are creative requests; the generated Plan remains the source of truth.</p><p class="small muted">References remain local. A generation service will need to support attachments before they can be sent.</p>`,'advanced')}
 </form><div class="inspiration"><span class="small muted">A place to start</span><div class="suggestions">${button('A product worth a closer look','suggest-product','suggestion')}${button('A story that moves people','suggest-story','suggestion')}${button('Something unexpected','suggest-unexpected','suggestion')}</div></div><p class="availability">Prepare and export a brief, or ${button('explore a sample run','sample','text-button')}. Generation connection pending.</p>`;
}
function heading(eyebrow,h,text,side=''){return `<div class="section-heading"><div><span class="eyebrow">${eyebrow}</span><h1>${h}</h1><p>${text}</p></div>${side}</div>`;}
function storyboard(v){
 if(!v.plan?.shots?.length)return empty('The storyboard will appear here','Import a Plan to see the sequence your system chose.');
 let start=0;
 return `<div class="storyboard">${v.plan.shots.map((s,i)=>{const t=start;start+=s.duration_s;return `<article class="shot"><div class="shot-top"><span>${esc(s.shot_id)}</span><span>${seconds(t)} – ${seconds(start)}</span></div><div class="shot-art" aria-hidden="true">${icon(i===v.plan.shots.length-1?'file':'film')}</div><h3>${esc(s.description)}</h3>${s.on_screen_text?`<p class="shot-caption">“${esc(s.on_screen_text)}”</p>`:''}${s.camera?`<p class="small muted">${esc(s.camera)}</p>`:''}</article>`;}).join('')}</div><p class="small muted">Storyboard from Plan · visual previews are not supplied in this artifact.</p>`;
}
function create(v){
 return `${heading('From intention to a direction',v.plan?'An idea, taking shape.':'Your next great film starts here.',v.plan?'The creative choices behind the cut.':'Prepare your brief, then bring the system’s output into your workspace.',button('Import artifacts','import','secondary','import'))}
 ${v.plan?`<section class="direction"><span class="eyebrow">Selected creative direction</span><h2>${esc(v.plan.concept)}</h2><p>${esc(v.plan.style||v.plan.format)}</p><div class="inline-meta"><span>${esc(v.plan.aspect_ratio)}</span><span>${seconds(v.plan.duration_s)}</span><span>${esc(v.plan.format)}</span></div></section>${v.plan.alternatives?.length?disclosure('Other directions considered',`<ul class="plain-list">${v.plan.alternatives.map(a=>`<li>${esc(a)}</li>`).join('')}</ul>`,'alternatives'):`<p class="small muted">No alternative concepts were recorded in this Plan.</p>`}<section class="storyboard-section"><div class="section-label"><h2>The story, scene by scene</h2><span class="small muted">${v.plan.shots.length} shots</span></div>${storyboard(v)}</section>`:`<section class="brief-ready"><span class="empty-symbol">${icon('leaf')}</span><h2>${draft.text?'A clear brief. A good beginning.':'Give your idea a little direction.'}</h2><p>${draft.text?esc(draft.text):'Describe your product, your audience and your goal.'}</p><div class="button-row">${draft.text?button('Download brief','export-brief','primary','download'):button('Describe your idea','describe','primary')}${button('Explore sample','sample','secondary')}</div><p class="small muted">No generation has started. Export your brief for the existing CLI, then import its output.</p></section>`}
 <section class="activity-section"><h2>What’s happened so far</h2>${activity(v)}</section><div class="stage-bottom"><span class="small muted">${v.candidate?'A candidate is available to inspect.':'New artifacts appear when you import a run.'}</span>${button('Review the video','refine',v.candidate?'primary':'secondary','eye')}</div>`;
}
function activity(v){
 const steps=run.traces?.steps||[];
 if(steps.length)return `<ol class="activity">${steps.map(s=>`<li><span class="activity-icon ${s.error?'warn':''}">${icon(s.error?'file':'check')}</span><div><strong>${esc(title(s.name))}</strong><span>${s.error?esc(typeof s.error==='string'?s.error:JSON.stringify(s.error)):'Recorded in trace'}</span></div><span class="small muted">${s.duration_ms!=null?seconds(s.duration_ms/1000):'Time unavailable'}</span></li>`).join('')}</ol>`;
 return `<ol class="activity"><li><span class="activity-icon">${icon(v.plan?'check':'file')}</span><div><strong>${v.plan?'Creative plan available':'Waiting for a creative plan'}</strong><span>${v.plan?'Imported Plan artifact':'No live generation service is connected'}</span></div></li>${v.candidate?`<li><span class="activity-icon">${icon('check')}</span><div><strong>Candidate artifact available</strong><span>${esc(v.candidate.candidate_id)} · media ${media(v.candidate.asset_uri)?'linked':'not linked'}</span></div></li>`:''}</ol>`;
}
function media(uri){const f=resolveFile(run.files,uri);return f?.kind==='video'?f:null;}
function videoPlayer(uri,label){const f=media(uri);return f?`<video controls playsinline preload="metadata" src="${esc(f.url)}" aria-label="${esc(label)}"></video>`:`<div class="media-missing"><span class="empty-symbol">${icon('film')}</span><h3>${esc(label)}</h3><p>${uri?'The video file isn’t linked to this artifact yet.':'Your video will have the spotlight here.'}</p>${button('Link video files','import','secondary','plus')}${uri?`<span class="small muted">${esc(normalPath(uri).split('/').at(-1))}</span>`:''}</div>`;}
function preview(v,uriOverride=null){
 const c=v.candidate;
 return `<div class="video-stage" style="--aspect:${v.plan?.aspect_ratio==='9:16'?'9 / 16':v.plan?.aspect_ratio==='1:1'?'1':'16 / 9'}">${videoPlayer(uriOverride||c?.asset_uri,c?'Candidate video':'Room for your next great film')}</div><div class="video-caption"><span>${c?`Version ${c.round+1} · ${esc(c.candidate_id)}`:'No candidate imported'}</span><span>${c?seconds(c.duration_s):''}</span></div>`;
}
function metric(label,value,note=''){return `<div class="metric"><span>${label}</span><strong>${value}</strong>${note?`<small>${note}</small>`:''}</div>`;}
function evaluation(v){
 const d=v.decision, s=v.semantic;
 return `<div class="quality-overview">${metric('Visual',pct(d?.dimensions?.visual),d?.dimensions?.visual!=null?'Core decision dimension':'No aggregate reported')}${metric('Brief coverage',pct(s?.brief_coverage),s?'Semantic report':'No semantic report')}${metric('Preservation',pct(d?.dimensions?.preservation),'Core decision dimension')}${metric('Physical',v.visual?.checks?.some(c=>c.name==='physics')?pct(v.visual.checks.find(c=>c.name==='physics').score):'Not measured','Physics check only')}</div>`;
}
function evidence(v){
 const visual=v.visual?.checks||[], preserved=v.semantic?.preservation||[];
 return `${visual.length?`<h3>Visual & physical observations</h3><div class="evidence-list">${visual.map(c=>`<article class="evidence-row"><span class="severity ${c.severity}">${esc(c.severity)}</span><div><h4>${esc(title(c.name))}<span>${pct(c.score)}</span></h4><p>${esc(c.evidence||'No evidence supplied.')}</p>${c.region?`<span class="small muted">${c.region.t_start_s!=null?seconds(c.region.t_start_s):''}${c.region.t_end_s!=null?` – ${seconds(c.region.t_end_s)}`:''}${c.region.bbox?` · Region: ${esc(JSON.stringify(c.region.bbox))}`:''}</span>`:''}${c.confidence!=null?`<span class="small muted"> · Confidence ${pct(c.confidence)}</span>`:''}</div></article>`).join('')}</div>`:'<p class="muted">Visual and physical checks have not been supplied.</p>'}
 ${preserved.length?`<h3>What stays true to your brief</h3><div class="evidence-list">${preserved.map(p=>`<article class="evidence-row"><span class="severity ${p.status==='kept'?'info':'warn'}">${esc(p.status)}</span><div><h4>${esc(p.element)}<span>${pct(p.score)}</span></h4><p>${esc(p.evidence||'No evidence supplied.')}</p>${mask(p)}</div></article>`).join('')}</div>`:'<p class="muted">Protected regions and preservation measurements are unavailable.</p>'}${v.semantic?.notes?`<p>${esc(v.semantic.notes)}</p>`:''}${metric('Engagement',pct(v.semantic?.engagement),'Reported measurement; not a prediction made by this interface')}`;
}
function mask(p){
 if(!p.mask_uri)return '<p class="small muted">No mask artifact provided.</p>';
 const f=resolveFile(run.files,p.mask_uri);
 return f?.kind==='image'?`<figure class="mask-figure"><img src="${esc(f.url)}" alt="Semantic mask for ${esc(p.element)}"><figcaption>Static mask artifact · frame alignment is not supplied.</figcaption></figure>`:`<p class="small muted">Mask: ${esc(normalPath(p.mask_uri).split('/').at(-1))}. ${/\.npy$/i.test(p.mask_uri)?'NumPy masks need a frame-image export before they can be visualised.':'Import the matching PNG, JPEG or WebP to view it.'}</p>`;
}
function revisions(v){
 if(!v.candidates.length)return '<p class="muted">No revision history has been supplied.</p>';
 return `<p class="small muted">Inspecting an earlier candidate is local to this viewer. It does not change the system’s final choice.</p><ol class="revision-list">${v.candidates.map(c=>{const d=run.decisions.findLast(d=>d.candidate_id===c.candidate_id);return `<li><button data-candidate="${esc(c.candidate_id)}" aria-pressed="${v.candidate?.candidate_id===c.candidate_id}"><span>Version ${c.round+1}<small>${esc(c.candidate_id)}</small></span><span>${d?esc(title(d.verdict)):'Not evaluated'}${run.traces?.final?.candidate_id===c.candidate_id?' · System’s final choice':''}<small>${c.parent_id?`Parent: ${esc(c.parent_id)}`:'Original candidate'}</small></span></button></li>`}).join('')}</ol>${run.traces?.final?`<p class="callout">Final selection evidence: ${esc(run.traces.final.why||'No reason supplied')} · ${esc(run.traces.final.candidate_id)}</p>`:'<p class="small muted">No final selection or rollback evidence has been recorded.</p>'}`;
}
function corrections(v){
 const edits=v.visual?.suggested_edits||[], action=v.decision?.next_action;
 return edits.length||action?`<div class="corrections">${edits.map(e=>`<div><span class="eyebrow">Proposed · ${esc(title(e.op))}</span><p>${esc(e.expected_effect||'No expected effect supplied.')}</p><p class="small muted">${esc(JSON.stringify(e.params||{}))}</p></div>`).join('')}${action?`<div><span class="eyebrow">Next action · ${esc(action.route_to)}</span><p class="pre-wrap">${esc(action.instructions)}</p></div>`:''}</div><p class="small muted">Proposals from the reports. A correction is only complete when a new Candidate and measurements are supplied.</p>`:'<p class="muted">No corrections have been proposed in the available reports.</p>';
}
function timeline(){
 const t=run.timeline;
 if(!t)return '<p class="muted">No timeline.json supplied. Storyboard timing above is from Plan.</p>';
 const fps=fpsValue(t.fps);
 return `<div class="timeline-strip">${t.video_track.map(c=>`<div style="flex-grow:${Math.min(c.duration_ticks,1000000)}"><span>${esc(c.shot_id||'Clip')}</span><small>${seconds(c.duration_ticks/fps)}</small></div>`).join('')}</div><p class="small muted">${esc(t.fps)} fps · ${t.duration_ticks} frames · ${seconds(t.duration_ticks/fps)} · ${esc(t.timeline_id||'No timeline ID')}</p>`;
}
function raw(label,data,key){return data?`${button(`Download ${label}`,'download-'+key,'secondary small-button','download')}<pre tabindex="0" aria-label="${esc(label)} JSON">${esc(JSON.stringify(data,null,2))}</pre>`:`<p class="muted">${esc(label)} has not been supplied.</p>`;}
function technical(v){
 return `<div class="technical-grid">${disclosure('Decision trace',raw('traces.json',run.traces,'traces'),'raw-traces')}${disclosure('Technical QC',qcBody(),'raw-qc')}${disclosure('Evaluation reports',raw('visual_report.json',v.visual,'visual')+raw('semantic_report.json',v.semantic,'semantic'),'raw-reports')}${disclosure('Candidate & core decision',raw('candidate.json',v.candidate,'candidate')+raw('decision.json',v.decision,'decision'),'raw-candidate')}${disclosure('Timeline artifact',raw('timeline.json',run.timeline,'timeline'),'raw-timeline')}</div>`;
}
function qcBody(){const qc=run.qc;return qc?`<p class="callout">Technical file QC: ${qc.technical_pass?'passed':'failed'}. This does not imply creative acceptance. ${esc(qc.note||'Acceptance belongs to core.')}</p><ul class="plain-list">${qc.checks.map(c=>`<li>${icon(c.passed?'check':'file')}${esc(title(c.name))}<span class="muted">${c.passed?'Passed':'Failed'}</span></li>`).join('')}</ul>${raw('qc_report.json',qc,'qc')}`:'<p class="muted">No qc_report.json supplied. Technical quality has not been verified.</p>';}
function refine(v){
 return `${heading('A better film, with the evidence to show it','Good ideas get better.',v.candidate?'See what changed, what stayed true, and why.':'Import a candidate and its reports to review your film.',v.candidate?`<span class="status-badge ${v.decision?.verdict==='accept'?'success':''}">${v.decision?esc({accept:'Accepted by core',revise:'Refinement requested',reject:'Not accepted'}[v.decision.verdict]):'Awaiting evaluation'}</span>`:'')}
 <div class="refine-layout"><section class="video-column" aria-label="Video preview">${preview(v)}</section><aside class="insight"><span class="eyebrow">The next considered step</span><h2>${v.decision?.verdict==='accept'?'Ready for its audience.':v.decision?.verdict==='revise'?'Keep what works. Refine the rest.':'Room to see more clearly.'}</h2><p>${v.semantic?.notes?esc(v.semantic.notes):'The system’s observations and proposed improvements appear here when reports are available.'}</p>${v.decision?`<div class="decision-score"><strong>${pct(v.decision.score)}</strong><span>Core quality score<br><small>Policy ${esc(v.decision.policy_version||'unavailable')}</small></span></div>`:''}${button('View delivery','deliver','primary','film')}<p class="small muted">${run.source==='sample'?'Sample measurements. No autonomous correction has been run here.':'Acceptance is taken only from the core Decision.'}</p></aside></div>
 ${evaluation(v)}
 ${disclosure('What the system noticed',evidence(v),'evidence')}
 ${disclosure('Proposed corrections',corrections(v),'corrections')}
 ${disclosure('Compare versions',v.original?`<div class="comparison"><figure>${videoPlayer(v.original.asset_uri,'Parent version')}<figcaption>Parent · Version ${v.original.round+1}</figcaption></figure><figure>${videoPlayer(v.candidate.asset_uri,'Selected version')}<figcaption>Selected · Version ${v.candidate.round+1}</figcaption></figure></div><p class="small muted">When both files are linked, playback follows the left video. Candidates are compared as supplied.</p>`:'<p class="muted">A parent Candidate is needed for comparison. No corrected version is available in this run.</p>','compare')}
 ${disclosure('Revision history & rollback evidence',revisions(v),'revisions')}
 ${disclosure('Storyboard & timeline',storyboard(v)+timeline(),'storyboard')}
 ${disclosure('Technical inspection',technical(v),'technical')}`;
}
function deliver(v){
 const info=summary(run,v), final=info.finalId?viewRun(run,info.finalId):v;
 const d=final.decision,c=final.candidate;
 // Deliver always follows the system's final selection when present, not a locally inspected ancestor.
 const accepted=d?.verdict==='accept';
 return `${heading('Made to be seen',accepted?'Ready for the world.':c?'Your film, with the full picture.':'Your finished film belongs here.',accepted?'The core accepted this candidate. Take a moment, then make it yours.':c?'Review the recorded outcome before you share.':'Bring in a completed run to see its delivery package.')}
 <div class="deliver-layout"><section>${preview(final,run.traces?.output_video)}</section><aside class="delivery-summary"><span class="status-badge ${accepted?'success':'warning'}">${d?esc({accept:'Accepted by core',revise:'Refinement requested',reject:'Not accepted'}[d.verdict]):'Acceptance unavailable'}</span><h2>${final.plan?esc(final.plan.concept):'A little more to come.'}</h2><p>${run.traces?.final?.why?esc(run.traces.final.why):'A final selection has not been recorded. This is the latest available candidate.'}</p><dl class="delivery-facts"><div><dt>Generation time</dt><dd>${seconds(info.elapsedSeconds)}</dd></div><div><dt>Candidate cost</dt><dd>${c?.cost_usd!=null?`$${c.cost_usd.toFixed(2)}`:'Unavailable'}</dd></div><div><dt>Recorded revisions</dt><dd>${info.revisions??'Unavailable'}</dd></div><div><dt>Core quality</dt><dd>${pct(d?.score)}</dd></div><div><dt>Technical QC</dt><dd>${run.qc?(run.qc.technical_pass?'Report passed':'Report failed'):'Not supplied'}</dd></div></dl>${c&&media(run.traces?.output_video||c.asset_uri)?button('Download video','export-video','primary','download'):`<button class="button primary" disabled>${icon('download')}Download MP4</button>`}<p class="small muted">${c&&media(run.traces?.output_video||c.asset_uri)?'Downloads the linked media file. No conversion is performed.':'Link the matching video file to enable export.'} Cost is for the selected candidate, not the full run. QC refers to the imported file report; candidate linkage is unverified.</p></aside></div>
 ${evaluation(final)}${d?.reasons?.length?`<p class="callout">${d.reasons.map(esc).join(' · ')}</p>`:''}${disclosure('Acceptance details',d?`<ul class="plain-list">${Object.entries(d.gates||{}).map(([k,value])=>`<li>${icon(value?'check':'file')}${esc(title(k))}<span class="muted">${value?'Gate passed':'Gate failed'}</span></li>`).join('')}</ul>${raw('decision.json',d,'final-decision')}`:'<p class="muted">No core Decision has been supplied. Technical QC cannot stand in for creative acceptance.</p>','acceptance')}${disclosure('Decision traces, QC & evaluation reports',technical(final),'delivery-reports')}<div class="stage-bottom"><span class="small muted">Keep the story. Keep the evidence.</span>${button('Start a new brief','new','secondary','plus')}</div>`;
}
function download(name,data,type='application/json'){const blob=data instanceof Blob?data:new Blob([typeof data==='string'?data:JSON.stringify(data,null,2)],{type});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function sample(){
 if(busy)return;busy=true;notice=null;persistForm();render();
 try {let next=emptyRun();for(const name of ['plan','candidate','visual_report','semantic_report','decision']){const r=await fetch(`./sample/${name}.json`);if(!r.ok)throw new Error('Sample artifacts could not be loaded.');next=ingest(next,await r.json());}releaseFiles();run={...next,source:'sample'};selectedId=null;stage='create';notice={text:'Repository sample loaded. These are fixture measurements; no video or completed correction is included.'};}
 catch(e){notice={error:true,text:e.message};}finally{busy=false;render();announce(notice.text);}
}
function releaseFiles(){for(const f of run.files.values())URL.revokeObjectURL(f.url);}
async function importFiles(files){
 if(!files.length||busy)return;
 persistForm();busy=true;notice=null;render();await new Promise(r=>requestAnimationFrame(r));
 let next=run.source==='sample'?emptyRun():{...run,files:new Map(run.files)}, count=0;const errors=[], newUrls=[];
 for(const file of files){
  try {
   if(/\.json$/i.test(file.name)){if(file.size>20*1024*1024)throw new Error('JSON exceeds the 20 MB import limit.');next=ingest(next,JSON.parse(await file.text()));}
   else {const kind=/\.(mp4|webm)$/i.test(file.name)?'video':/\.(png|jpe?g|webp)$/i.test(file.name)?'image':null;if(!kind)throw new Error('Unsupported file type.');const path=normalPath(file.webkitRelativePath||file.name);if(next.files.has(path))throw new Error('A media file with this name is already linked. Use unique names to avoid ambiguous matches.');const url=URL.createObjectURL(file);newUrls.push(url);next.files.set(path,{file,url,kind});}
   count++;
  }catch(e){errors.push(`${file.name}: ${e.message}`);}
 }
 if(count){if(run.source==='sample')releaseFiles();run={...next,source:'imported'};selectedId=null;if(stage==='describe')stage=run.candidates.length?'refine':'create';}
 else newUrls.forEach(URL.revokeObjectURL);
 busy=false;notice={error:errors.length>0,text:`${count?`${count} file${count===1?'':'s'} imported. `:''}${errors.length?`${errors.length} could not be imported. ${errors.join(' ')}`:'Only supplied measurements are shown.'}`};render();announce(notice.text);
}
function bind(){
 document.querySelectorAll('[data-stage]').forEach(b=>b.onclick=()=>move(b.dataset.stage));
 document.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>action(b.dataset.action));
 document.querySelectorAll('[data-candidate]').forEach(b=>b.onclick=()=>{selectedId=b.dataset.candidate;render();const target=[...document.querySelectorAll('[data-candidate]')].find(x=>x.dataset.candidate===selectedId);target?.focus();announce('Inspecting candidate '+selectedId);});
 document.querySelectorAll('[data-remove-ref]').forEach(b=>b.onclick=()=>{persistForm();refs.splice(Number(b.dataset.removeRef),1);render();});
 const form=$('#brief-form');if(form){form.oninput=persistForm;form.onsubmit=e=>{e.preventDefault();persistForm();move('create');};}
 document.querySelectorAll('video').forEach(video=>video.addEventListener('error',()=>{notice={error:true,text:'This media file could not be decoded. Link a browser-compatible MP4 or WebM file.'};announce(notice.text);let el=video.nextElementSibling;if(!el?.classList.contains('media-error')){el=document.createElement('p');el.className='media-error';el.setAttribute('role','alert');el.textContent=notice.text;video.after(el);}}));
 const pair=document.querySelectorAll('.comparison video');if(pair.length===2){const [a,b]=pair;b.muted=true;for(const event of ['play','pause','seeked','ratechange'])a.addEventListener(event,()=>{b.playbackRate=a.playbackRate;if(Math.abs(b.currentTime-a.currentTime)>.12)b.currentTime=a.currentTime;if(event==='play')b.play().catch(()=>{});if(event==='pause')b.pause();});}
}
function action(a){
 if(stages.includes(a))return move(a);
 if(a==='home')return move('describe');
 if(a==='settings'){updateThemeOptions();$('#settings').showModal();return;}
 if(a==='import'){$('#run-files').value='';$('#run-files').click();return;}
 if(a==='references'){$('#reference-files').value='';$('#reference-files').click();return;}
 if(a==='dismiss'){notice=null;persistForm();render();return;}
 if(a==='sample')return sample();
 if(a.startsWith('suggest-')){persistForm();draft.text={'suggest-product':'Create a promotional film for our product. Show what makes it useful, who it is for, and why it deserves a closer look.','suggest-story':'Create a promotional film that tells a human story. Introduce the audience, the problem they face, and the change our product makes possible.','suggest-unexpected':'Create an unexpected promotional film. Find a fresh visual idea that makes the product memorable while keeping its identity clear.'}[a];saveDraft();render();$('#brief').focus();return;}
 if(a==='export-brief'){download('unflat-brief.md',`# Promotional video brief\n\n${draft.text}\n\n${draft.url?`Product URL: ${draft.url}\n`:''}Requested format: ${draft.duration}s, ${draft.aspect}\n${refs.length?`\nReference file names (not embedded): ${refs.map(f=>f.name).join(', ')}\n`:''}`,'text/markdown');return;}
 if(a==='new'){releaseFiles();run=emptyRun();refs=[];selectedId=null;draft={text:'',url:'',aspect:'16:9',duration:'12'};saveDraft();notice=null;move('describe');return;}
 const v=stage==='deliver'?viewRun(run,run.traces?.final?.candidate_id):viewRun(run,selectedId);
 if(a==='export-video'){const final=run.traces?.final?.candidate_id?viewRun(run,run.traces.final.candidate_id):v;const f=media(run.traces?.output_video||final.candidate?.asset_uri);if(f)download(f.file.name,f.file);return;}
 if(a.startsWith('download-')){const key=a.slice(9), data={traces:run.traces,qc:run.qc,timeline:run.timeline,visual:v.visual,semantic:v.semantic,candidate:v.candidate,decision:v.decision,'final-decision':viewRun(run,run.traces?.final?.candidate_id).decision}[key];if(data)download(`${key}.json`,data);}
}
function updateThemeOptions(){let pref='system';try{pref=localStorage.getItem('unflat.theme')||'system'}catch{}const buttons=[...document.querySelectorAll('[data-theme]')].filter(x=>x.tagName==='BUTTON');buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.theme===pref)));$('#theme-options').style.setProperty('--selection',String(['light','dark','system'].indexOf(pref)));}
function applyTheme(pref){try{localStorage.setItem('unflat.theme',pref)}catch{}document.documentElement.dataset.theme=pref==='system'?(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light'):pref;updateThemeOptions();}
document.querySelectorAll('#theme-options button').forEach(b=>b.onclick=()=>applyTheme(b.dataset.theme));
$('#settings [data-close]').onclick=()=>$('#settings').close();
$('#settings').addEventListener('click',e=>{if(e.target===$('#settings')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
matchMedia('(prefers-color-scheme:dark)').addEventListener('change',()=>{let p='system';try{p=localStorage.getItem('unflat.theme')||'system'}catch{}if(p==='system')applyTheme(p);});
$('#run-files').onchange=e=>importFiles([...e.target.files]);
$('#reference-files').onchange=e=>{persistForm();const selected=[...e.target.files];const valid=selected.filter(f=>/\.(png|jpe?g|webp|mp4|pdf)$/i.test(f.name)&&f.size<=50*1024*1024);refs.push(...valid);if(valid.length!==selected.length)notice={error:true,text:'Some references were skipped. Use PNG, JPEG, WebP, MP4 or PDF, up to 50 MB per file.'};render();announce(`${refs.length} local references attached. They are not uploaded.`);};
window.addEventListener('beforeunload',releaseFiles);
render();
