"""Bounded offline baseline reproductions; no providers, network, downloads or paid generation.
Run from repo root: python docs/recovery/critical/evidence/05_reproduce.py --save
Mock pipeline assets are marker bytes, not generated/validated videos. Motion behavior
is replayed from saved reports. Vision apply is AST-isolated with mocked I/O because
the local environment lacks SciPy; no numerical vision pipeline is claimed to run.
"""
import asyncio
import ast
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import time
import types
import urllib.request
from unittest.mock import patch

os.environ['FAL_KEY'] = ''
os.environ['GX10_URL'] = ''
os.environ['SLON_LIVE_FAL'] = '0'
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

def blocked(*a, **kw):
    raise AssertionError('Network/provider access forbidden')

urllib.request.urlopen = blocked
urllib.request.urlretrieve = blocked
sys.modules['fal_client'] = types.SimpleNamespace(subscribe=blocked, subscribe_async=blocked, upload_file=blocked)
logging.disable(logging.CRITICAL)

import cv2
import numpy as np
import core.pipeline as pipeline
from core import policy as pol
from core.modules import Modules
from core.schemas import Brief, Candidate, Plan, Shot, VisualCheck, VisualReport, SemanticReport, Preservation, SuggestedEdit, NextAction
import textcheck
import creative
from semantic.compositor import replace_background_frames
from semantic.models import SemanticLayer, MaskSequence
from semantic.protection import preservation_metrics
from semantic.core_adapter import measure as semantic_measure
engine_source=(ROOT/'vision/engine.py').read_text(encoding='utf-8')
apply_node=next(n for n in ast.parse(engine_source).body if isinstance(n,ast.FunctionDef) and n.name=='apply')

cv2.setNumThreads(1)
PLAN = Plan(plan_id='p', brief_id='b', concept='A shoe rotates', format='ad', duration_s=1,
            must_keep=['shoe','logo'], shots=[Shot(shot_id='s1',duration_s=1,description='shoe rotates',camera='locked camera',on_screen_text='$4,000')])
BRIEF = Brief(brief_id='b',path='offline-brief',title='Product',text='Show shoe and logo; prize $4,000')

def visual(cid='c', score=1):
    return VisualReport(candidate_id=cid,checks=[VisualCheck(name='composition',score=score)])

def semantic(cid='c', coverage=1, pres=None):
    return SemanticReport(candidate_id=cid,reference_id='b',brief_coverage=coverage,engagement=1,
                          preservation=pres if pres is not None else [Preservation(element='shoe',score=1,status='kept'),Preservation(element='logo',score=1,status='kept')])

def decide(v=None,s=None,plan=PLAN):
    return pol.decide(pol.Policy(),plan,'c',v,s,can_revise=True).model_dump(include={'verdict','score','gates','dimensions','next_action'})

results = {'baseline_sha':'8af2b9faed9efc7d3626ee6f505db953b5022a79','paid_calls':0,'network':'blocked',
           'python':sys.version.split()[0],'pydantic':__import__('pydantic').__version__,'cases':{}}
r=results['cases']
r['missing_both']=decide()
r['missing_semantics']=decide(visual())
r['missing_vision']=decide(s=semantic())
assert all(r['missing_both']['gates'].values()) and r['missing_both']['verdict']=='revise'
assert r['missing_semantics']['score']<.72
assert r['missing_vision']['verdict']=='accept'
r['empty_vision']=decide(VisualReport(candidate_id='c',checks=[]),semantic())
assert r['empty_vision']['verdict']=='accept'
r['preservation_missing']=decide(visual(),semantic(pres=[]))
r['required_logo_unreported']=decide(visual(),semantic(pres=[Preservation(element='shoe',score=1,status='kept')]))
r['brief_coverage_0_3']=decide(visual(),semantic(coverage=.3))
assert all(r[k]['verdict']=='accept' for k in ('preservation_missing','required_logo_unreported','brief_coverage_0_3'))
creative_failure={'shot_id':'s1','timestamp_seconds':.5,'category':'product_identity','severity':'fail','confidence':.99,
                  'evidence':'wrong hero shoe','suggested_correction':'replace only hero','must_remain_unchanged':['background']}
r['semantic_critical_finding_ignored']=decide(visual(),semantic().model_copy(update={'creative_findings':[creative_failure]}))
assert r['semantic_critical_finding_ignored']['verdict']=='accept'
warns=VisualReport(candidate_id='c',checks=[VisualCheck(name='motion',score=.5,severity='warn')]+[VisualCheck(name=str(i),score=1) for i in range(6)])
r['required_motion_warning']=decide(warns,semantic())
assert r['required_motion_warning']['verdict']=='accept'
r['currency_ocr_similarity']=textcheck.similarity('$4,000','\u00a34,000')
assert r['currency_ocr_similarity']==1
with patch.object(textcheck,'available',return_value=True),patch.object(textcheck,'_frame',side_effect=lambda v,t,p:p),patch.object(textcheck,'_ocr',side_effect=RuntimeError('mock OCR down')):
    checks=textcheck.measure(candidate=Candidate(candidate_id='c',brief_id='b',plan_id='p',asset_uri='unused'),plan=PLAN,workdir=ROOT.parent)
r['ocr_error_check']=[x.model_dump(include={'name','score','severity','confidence'}) for x in checks]
r['ocr_error_policy']=decide(visual().model_copy(update={'checks':[ *visual().checks,*checks]}),semantic())
assert checks[0].severity=='info' and checks[0].confidence==0 and r['ocr_error_policy']['verdict']=='accept'
parent=Candidate(candidate_id='old',brief_id='b',plan_id='p',asset_uri='unused',params={'creative_dir':'unused'})
ambiguous=NextAction(route_to='creative',targets=['geometry'],instructions='repair geometry')
plan2=PLAN.model_copy(update={'shots':[PLAN.shots[0],PLAN.shots[0].model_copy(update={'shot_id':'s2'})]})
r['ambiguous_repair_targets']=sorted(creative._regen_set(plan2,ambiguous,parent))
assert r['ambiguous_repair_targets']==['s1','s2']
drift=semantic(coverage=.8,pres=[Preservation(element='shoe',score=.2,status='drifted')])
d=pol.decide(pol.Policy(),PLAN,'c',visual(),drift,can_revise=True)
assert d.next_action.route_to=='semantic'
original=np.full((8,8,3),(200,20,20),dtype=np.uint8)
bad=original.copy(); bad[2:6,2:6]=(20,200,20)
mask=np.zeros((8,8),dtype=bool); mask[2:6,2:6]=True
layer=SemanticLayer('shoe','shoe',MaskSequence('shoe',[mask]),locked=True)
repaired=replace_background_frames([bad],[np.zeros_like(bad)],[layer])
r['drifted_object_locked_repair']={'route':d.next_action.route_to,'target_pixels_unchanged_from_bad_candidate':bool(np.array_equal(repaired[0][mask],bad[mask])),
                                  'still_wrong_vs_reference':bool(not np.array_equal(repaired[0][mask],original[mask])),
                                  'local_preservation':preservation_metrics([bad],repaired,[layer]).as_dict()}
assert r['drifted_object_locked_repair']['still_wrong_vs_reference']

async def pipeline_cases(root):
    pipeline.textcheck=None  # prevents warmup/external OCR; OCR behavior tested separately above
    async def planner(**kw): return PLAN
    async def render(*,parent=None,workdir,**kw):
        rnd=0 if parent is None else parent.round+1
        p=Path(workdir)/f'r{rnd}.marker'; p.write_bytes(b'offline marker, not video')
        return Candidate(candidate_id=f'c{rnd}',brief_id='b',plan_id='p',round=rnd,parent_id=parent.candidate_id if parent else None,asset_uri=str(p),params={'render':{'qc':{'technical_pass':False}}})
    async def vm(*,candidate,**kw): return visual(candidate.candidate_id)
    async def sm(*,candidate,**kw): return semantic(candidate.candidate_id)
    mods=Modules(render,vm,None,sm,{'audit':'mock'},None)
    result=await pipeline.run_brief(BRIEF,planner,mods,root/'qc',policy=pol.Policy(max_rounds=0))
    doc=json.loads(result.trace_path.read_text())
    r['technical_qc_false_accepted']={'verdict':doc['final']['verdict'],'technical_pass':doc['lineage'][0]['candidate']['params']['render']['qc']['technical_pass']}
    assert doc['final']['verdict']=='accept'
    missing_result=await pipeline.run_brief(BRIEF,planner,Modules(render,None,None,sm,{'audit':'mock'},None),root/'missing-vision',policy=pol.Policy(max_rounds=0))
    missing_doc=json.loads(missing_result.trace_path.read_text())
    r['missing_vision_pipeline_accepted']={'verdict':missing_doc['final']['verdict'],'visual_report':missing_doc['lineage'][0]['visual']}
    assert missing_doc['final']['verdict']=='accept' and missing_doc['lineage'][0]['visual'] is None
    async def initial_bad(*,candidate,**kw): return visual(candidate.candidate_id,.2 if candidate.round==0 else 1)
    async def invalid_child(*,parent=None,**kw):
        c=await render(parent=parent,**kw)
        return c if parent is None else c.model_copy(update={'candidate_id':parent.candidate_id,'parent_id':'wrong-parent','brief_id':'wrong-brief','plan_id':'wrong-plan'})
    mods2=Modules(invalid_child,initial_bad,None,sm,{'audit':'mock'},None)
    result=await pipeline.run_brief(BRIEF,planner,mods2,root/'lineage',policy=pol.Policy(max_rounds=1))
    doc=json.loads(result.trace_path.read_text()); ids=[e['candidate']['candidate_id'] for e in doc['lineage']]
    r['invalid_child_accepted']={'verdict':doc['final']['verdict'],'candidate_ids':ids,'child_parent_id':doc['lineage'][-1]['candidate']['parent_id'],'child_plan_id':doc['lineage'][-1]['candidate']['plan_id']}
    assert doc['final']['verdict']=='accept' and len(set(ids))==1
    events=[]
    async def guarded_render(**kw):
        events.append('render'); return await render(**kw)
    async def badrepair(**kw): events.append('semantic'); raise ValueError('no aligned masks/background')
    async def driftm(*,candidate,**kw): return drift.model_copy(update={'candidate_id':candidate.candidate_id})
    mods3=Modules(guarded_render,vm,None,driftm,{'audit':'mock'},badrepair)
    result=await pipeline.run_brief(BRIEF,planner,mods3,root/'fallback',policy=pol.Policy(max_rounds=1))
    doc=json.loads(result.trace_path.read_text())
    r['semantic_failure_fresh_render_fallback']={'events':events,'repair_failed_recorded':any('repair_failed' in s['outputs'] for s in doc['steps'])}
    assert events==['render','semantic','render']
    lost_report=semantic('bad',pres=[Preservation(element='shoe',score=0,status='lost')])
    low=pol.decide(pol.Policy(),PLAN,'bad',visual('bad'),lost_report,can_revise=False)
    badentry=pipeline.Entry(Candidate(candidate_id='bad',brief_id='b',plan_id='p',asset_uri='unused'),visual('bad'),lost_report,low)
    partial_decision=pol.decide(pol.Policy(),PLAN,'partial',None,semantic('partial'),can_revise=False)
    partial=pipeline.Entry(Candidate(candidate_id='partial',brief_id='b',plan_id='p',asset_uri='unused'),None,semantic('partial'),partial_decision)
    chosen=max([badentry,partial],key=pipeline.Entry.rank)
    r['rollback_prefers_complete_failed_candidate']={'chosen':chosen.candidate.candidate_id,'failed_rank':badentry.rank(),'partial_rank':partial.rank()}
    assert chosen is badentry  # neither should be certified; current ranking is not an eligibility test
    same=lambda candidate,**kw:visual(candidate.candidate_id,.3)
    result=await pipeline.run_brief(BRIEF,planner,Modules(render,same,None,sm,{'audit':'mock'},None),root/'patience',policy=pol.Policy(max_rounds=5,patience=1,accept_at=.99))
    r['patience_one_rounds']=result.rounds
    assert result.rounds==3


with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='qua05-') as tmp:
    root=Path(tmp)
    asyncio.run(pipeline_cases(root))
    saved=json.loads((ROOT/'outputs/louis-vuitton-1/traces.json').read_text())
    report=VisualReport.model_validate(next(s['outputs']['report'] for s in saved['steps'] if s['name']=='measure_visual'))
    motion=next(c for c in report.checks if c.name=='motion')
    r['saved_static_vision']={'motion_score':motion.score,'motion_severity':motion.severity,'evidence':motion.evidence}
    assert motion.severity=='warn'
    cloned=report.model_copy(update={'candidate_id':'c'})
    r['saved_static_policy_with_mock_semantics']=decide(cloned,semantic())
    source=ROOT/'frontend/tests/fixtures/original.mp4'
    cand=Candidate(candidate_id='static',brief_id='b',plan_id='p',asset_uri=str(source),params={'creative_dir':'cached-shots','semantic_layers_uri':'immutable-masks','source_hash':'original'})
    analysis={'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'coverage':1,'engagement':1,
              'evidence':'mock frame observation','frame_observations':[{'frame_index':0,'labels':['shoe']}],
              'creative_sampled_frames':[{'shot_id':'s1','timestamp_seconds':.5}],'creative_findings':[creative_failure]}
    measured=semantic_measure(candidate=cand,plan=PLAN,brief=BRIEF,workdir=root,multimodal_analysis=analysis)
    r['semantic_unavailable_preservation']={'preservation':measured.preservation,'unavailable':measured.unavailable_preservation,'findings_retained':len(measured.creative_findings)}
    assert not measured.preservation and len(measured.creative_findings)==1
    info=types.SimpleNamespace(kind='video',duration_s=1)
    def fake_render(info,plan,out):
        Path(out).write_bytes(b'mocked render output'); return {'tool':'audit.render','arguments':{},'result':{},'duration_ms':0}
    class SchemaMock:
        @staticmethod
        def model_validate(value): return types.SimpleNamespace(**value)
    namespace={'Path':Path,'time':time,'CoreCandidate':Candidate,'ToolCall':__import__('core.schemas',fromlist=['ToolCall']).ToolCall,
               'CinematographyIntent':SchemaMock,'ShotPlan':SchemaMock,'render_plan':fake_render,'probe_media':lambda *a,**kw:info,
               '_localize_candidate_asset':lambda candidate,work:(Path(candidate.asset_uri),[])}
    exec(compile('from __future__ import annotations\n'+ast.unparse(apply_node),'vision/engine.py:apply','exec'),namespace)
    child=namespace['apply'](candidate=cand,report=report,action=NextAction(route_to='vision',instructions='regrade'),plan=PLAN,workdir=root)
    r['vision_apply_drops_provenance']={'parent_param_keys':sorted(cand.params),'child_param_keys':sorted(child.params)}
    assert 'creative_dir' not in child.params and 'semantic_layers_uri' not in child.params

results['competition']=[]
for p in sorted((ROOT/'outputs').glob('*/traces.json')):
    d=json.loads(p.read_text())
    decisions=[{'inputs':s.get('inputs'),'decision':{k:s.get('outputs',{}).get('decision',{}).get(k) for k in ('verdict','score','gates','next_action')}} for s in d['steps'] if s['name']=='decide']
    results['competition'].append({'id':p.parent.name,'source_kind':d.get('source_kind'),'lineage_count':len(d.get('lineage',[])),
             'repair_steps':[s['name'] for s in d['steps'] if s['name'] in ('repair_semantic','apply_visual')],
             'decisions':decisions,'evaluation_errors':[{'step':s['name'],'error':s.get('outputs',{}).get('error')} for s in d['steps'] if s.get('outputs',{}).get('error')]})
assert len(results['competition'])==6
payload=json.dumps(results,indent=2,ensure_ascii=True)+'\n'
if '--save' in sys.argv:
    Path(__file__).with_suffix('.json').write_text(payload,encoding='utf-8')
print(payload)
