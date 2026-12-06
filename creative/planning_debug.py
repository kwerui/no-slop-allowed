"""Read-only, locally rendered stage-06 inspection for the Single-Pass run."""
import html
import json
import os
import re

from core.fileops import publish, temp_beside
from core.providers import redact

from .media import read_json, write_json


_PRIVATE = frozenset(('reasoning','reasoning_content','reasoning_details','thinking',
                      'api_key','authorization','password','access_token','secret','signature'))
_THINKING = re.compile(r'<(think|thinking|analysis)\b[^>]*>.*?(?:</\1>|$)',re.I|re.S)


def _public(value):
    if isinstance(value,dict):
        return {key:_public(item) for key,item in value.items()
                if key.casefold() not in _PRIVATE or (key=='reasoning' and isinstance(item,bool))}
    if isinstance(value,(list,tuple)):
        return [_public(item) for item in value]
    if isinstance(value,str):
        clean = _THINKING.sub('[private reasoning removed]',value)
        # Raw provider output usually contains JSON in a string. Remove private structured keys
        # while keeping the exact raw text when the output has no such keys.
        if re.search(r'"(?:reasoning(?:_content|_details)?|thinking|api_key|authorization|password|access_token|secret)"\s*:',clean,re.I):
            try:
                decoded = json.loads(clean)
            except ValueError:
                return '[output withheld because it contains an unparseable private field]'
            clean = json.dumps(_public(decoded),ensure_ascii=False,indent=2)
        for key in ('OPENROUTER_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY'):
            secret = os.environ.get(key)
            if secret and len(secret)>=8:
                clean = clean.replace(secret,'[REDACTED]')
        return redact(clean,limit=len(clean)*16+4096)
    return value


def capture_exchange(planning_dir, operation, endpoint, arguments, output, request_id):
    directory = planning_dir/'exchanges'
    directory.mkdir(parents=True,exist_ok=True)
    # This allowlist selects the public response body and deliberately excludes provider reasoning envelopes.
    response = output.get('output',output.get('text',output)) if isinstance(output,dict) else output
    write_json(directory/(operation.replace(':','-')+'.json'),{
        'operation':operation,'endpoint':endpoint,'request_id':request_id,
        'request':_public(arguments),'response':_public(response)})


def report(path, *, plan, profile, compiled, prepared, output, audio, rhythm, exposure, attempts, paid):
    planning = plan.creative_planning
    direction = path.parent/'direction'
    names = ['plan.master',*(f'plan.shot:{shot.shot_id}' for shot in plan.shots)]
    exchanges = [read_json(direction/'exchanges'/(op.replace(':','-')+'.json'),max_bytes=4_000_000) for op in names]
    bills = {item.operation:item for item in attempts if item.operation in names and item.state=='succeeded'}
    if len(exchanges)!=13 or len(bills)!=13 or any(
            not entry['request_id'] or entry['request_id']!=bills[entry['operation']].provider_request_id
            for entry in exchanges):
        raise ValueError('Debug report requires thirteen complete, journal-bound creative exchanges')
    if any(item.provider_request_id for item in attempts if item.operation not in names):
        raise ValueError('Debug report refuses a checkpoint with non-planning submissions')
    confirmed = [item.cost_confirmed_usd for item in bills.values() if item.cost_confirmed_usd is not None]
    cost = {'paid_transport':paid,'submitted_creative_requests':len(bills),'media_submissions':0,
            'confirmed_planning_usd':round(sum(confirmed),6) if confirmed else None,
            'confirmed_charge_count':len(confirmed),'missing_charge_count':len(bills)-len(confirmed),
            'remaining_production_estimate':exposure,
            'planning_receipts':[{'operation':op,'request_id':bills[op].provider_request_id,
                'confirmed_usd':bills[op].cost_confirmed_usd,'admitted_estimate_usd':bills[op].cost_estimate_usd,
                'actual_model':bills[op].actual_model} for op in names]}
    timeline = []
    from fractions import Fraction
    from rendering.rational import parse_fps, seconds_to_ticks
    fps = parse_fps(output['fps'])
    shot_ticks = seconds_to_ticks(profile.shot_s,fps)
    source_tick = seconds_to_ticks(profile.source_in,fps)
    for index,(shot,direction_row) in enumerate(zip(plan.shots,planning['shots'])):
        timeline.append({'shot_id':shot.shot_id,'start_frame':index*shot_ticks,'end_frame_exclusive':(index+1)*shot_ticks,
                         'source_start_frame':source_tick,'source_cut_end_frame_exclusive':source_tick+shot_ticks,
                         'source_start_s':str(Fraction(source_tick,1)/fps),
                         'storyboard':direction_row,'production_shot':shot.model_dump(mode='json')})
    def block(label, value, *, raw=False):
        value = _public(value)
        body = value if raw and isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2)
        return f'<details><summary>{html.escape(label)}</summary><pre>{html.escape(body)}</pre></details>'
    def exchange(entry):
        request = entry['request']
        return (block('Exact system prompt',request['system_prompt'],raw=True)
                + block('Exact input context',request['prompt'],raw=True)
                + block('Request parameters',{k:v for k,v in request.items() if k not in {'prompt','system_prompt'}})
                + block('Complete public LLM response',entry['response'],raw=True))
    sections = [
        ('master','Master Prompt',exchange(exchanges[0])+block('Validated Master Direction',planning['master_direction'])),
        ('shots','12 Shot Prompts',''.join(f'<details><summary>{html.escape(entry["operation"])}</summary>'+
            exchange(entry)+block('Validated 34 components',planning['individual_directions'][entry['operation'][10:]])+
            '</details>' for entry in exchanges[1:])),
        ('compiled','24 Compiled Prompts',''.join(block(slot,{'prompt':row['prompt'],'endpoint':row['endpoint'],
            'prepared_provider_arguments':prepared[slot],'reference_provenance':row.get('reference_provenance',[])})
            for slot,row in compiled.items())),
        ('research','Reference Intelligence',block('Sources and measurements',planning.get('cinematic_research',{}))+
            block('Master reference applications',planning['master_direction']['reference_influences'])+
            block('Prompt-level provenance',{slot:row.get('reference_provenance',[]) for slot,row in compiled.items()})),
        ('timeline','Production Timeline',block('Output format and planned audio',{'output':output,
            'production_audio':getattr(plan,'production_audio',None),'audio':audio,'rhythm':rhythm})+
            ''.join(block(row['shot_id'],row) for row in timeline)),
        ('tools','Tool Execution Plan',''.join(block(shot.shot_id,{
            'planning':planning['individual_directions'][shot.shot_id],
            'downstream_stages':{name:stage for name,stage in TOOL_STAGES.items()
                                 if name in planning['individual_directions'][shot.shot_id]['capabilities']}})
            for shot in plan.shots)),
        ('cost','Cost',block('Recorded planning charges and remaining exposure',cost)),
    ]
    nav = ''.join(f'<a href="#{key}">{title}</a>' for key,title,_ in sections)
    content = ''.join(f'<section id="{key}"><h2>{title}</h2>{body}</section>' for key,title,body in sections)
    origin = 'Live planner responses' if paid else 'Offline test transport'
    doc = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>UNFLAT Stage 06</title><style>body{{margin:0;background:#101318;color:#e9eef6;font:16px system-ui}}
main{{max-width:1200px;margin:auto;padding:2rem}} nav{{display:flex;gap:.8rem;flex-wrap:wrap}}
a{{color:#9bcaff}} section{{border-top:1px solid #324053;padding:1rem 0}}
details{{padding:.55rem .7rem;background:#181e26;margin:.4rem 0;border-radius:.3rem}}
details details{{background:#202a35}} summary{{cursor:pointer}} pre{{white-space:pre-wrap;overflow-wrap:anywhere;color:#dbe7f6}}
button{{margin:1rem .5rem 1rem 0;padding:.5rem}}</style><main>
<h1>UNFLAT Stage 06</h1><p>{origin}. Paused before generation.</p><nav>{nav}</nav>
<button type="button" id="expand">Expand all</button><button type="button" id="collapse">Collapse all</button>{content}
<script>for (const id of ['expand','collapse']) document.getElementById(id).onclick=()=>document.querySelectorAll('details').forEach(d=>d.open=id==='expand');</script></main></html>"""
    temporary = temp_beside(path)
    try:
        temporary.write_text(doc,encoding='utf-8')
        return publish(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)


TOOL_STAGES = {'reference_conditioning':'07 Keyframe generation','temporal_choreography':'08 Motion generation',
               'creative_transition':'09 Timeline','visual_rhythm':'09 Timeline',
               'environmental_typography':'10 Visual post-production','deterministic_text':'10 Visual post-production',
               'motion_graphics':'10 Visual post-production','native_audio':'08 Motion generation → 11 Sound design',
               'foley':'11 Sound design','hyperframes_title':'10 Visual post-production (HyperFrames)',
               'color_grade':'10 Visual post-production','stabilisation':'10 Visual post-production',
               'reframe':'10 Visual post-production','spatial_pan':'11 Sound design',
               'sound_accent':'11 Sound design'}
