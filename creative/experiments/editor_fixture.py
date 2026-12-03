"""Offline browser/Backend test adapter. Copies authorized local footage; no AI calls.

Fixture-only guard prevents this test transport from masquerading as production.
"""
import json
from pathlib import Path
import shutil
import time


def generate(*,context):
    if not context.settings.get('fixture') or context.settings.get('allow_paid'):
        raise ValueError('Offline editor fixture requires explicit unpaid fixture configuration')
    from rendering import render_storyboard
    from rendering.assets import sha256_file
    from rendering.probe import probe
    if context.store.project(context.project_id)['brief'].get('text','').startswith('slow fixture'):time.sleep(3)
    source=Path(__file__).resolve().parents[2]/'frontend/tests/fixtures/flower.mp4'
    target=context.workdir/'authorized-flower.mp4';shutil.copyfile(source,target)
    info=probe(target).to_json();sha=sha256_file(target)
    assets={'schema':'0.1','assets':[{'asset_id':'fixture-flower','kind':'video','uri':str(target),'sha256':sha,
        **{key:info[key] for key in ('width','height','duration_s','fps','has_audio')}}]}
    board={'output':{'width':160,'height':90,'fps':'12/1'},'audio':{'on_missing':'silence'},'shots':[
        {'shot_id':'flower-a','asset_id':'fixture-flower','duration_s':.5,'source_in_s':0,'strict_source_duration':True},
        {'shot_id':'flower-b','asset_id':'fixture-flower','duration_s':.5,'source_in_s':.5,'strict_source_duration':True}]}
    artifact=render_storyboard(storyboard=board,assets=assets,assets_base_dir=context.workdir,
        out_dir=context.workdir/'fixture-render',timeout_s=20)
    if not artifact.qc['technical_pass']:raise ValueError('Offline fixture render failed QC')
    timeline=json.loads(Path(artifact.reports['timeline']).read_text(encoding='utf-8'))
    def portable(value):
        if isinstance(value,dict):return {k:portable(v) for k,v in value.items() if k not in {'path','uri'}}
        if isinstance(value,list):return [portable(v) for v in value]
        return value
    board.update(production_timeline=portable(timeline),render_sha256=artifact.sha256,text_layout=[])
    for name,value in [('storyboard',board),('assets',assets),('trace',{'fixture':True,
        'output_video':artifact.video_path,'steps':[{'name':'actual_local_fixture_render',
        'outputs':{'generation_performed':False,'frames':artifact.frames,'sha256':artifact.sha256}}]})]:
        (context.workdir/(name+'.json')).write_text(json.dumps(value),encoding='utf-8')
    return {'video_path':artifact.video_path,'storyboard_path':str(context.workdir/'storyboard.json'),
        'assets_path':str(context.workdir/'assets.json'),'trace_path':str(context.workdir/'trace.json'),
        'provenance':{'fixture':True,'generation_performed':False,'source':'Existing authorized MDN flower fixture'}}
