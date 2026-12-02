"""Extract approved local frames into an explicitly based specification. Never submit/upload."""
import argparse
import asyncio
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from PIL import Image
from creative.media import digest, process, write_json
from creative.routes import motion_comparison_routes, reference_keyframe_route


async def prepare(directory):
    from rendering.tools import require_tool
    repo=Path(__file__).resolve().parents[2]
    directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True)
    source=repo/'frontend/tests/fixtures/flower.mp4'
    spec=json.loads(Path(__file__).with_name('round2-flower-pilot.json').read_text(encoding='utf-8'))
    references=[]
    for label,time_s in [('start',0),('middle',2.5)]:
        png=directory/(label+'.png');image=directory/('flower-reference-'+label+'.jpg')
        await process([require_tool('ffmpeg'),'-nostdin','-v','error','-y','-ss',str(time_s),'-i',source,'-frames:v','1',png],15)
        with Image.open(png) as frame:frame.convert('RGB').save(image,quality=92,optimize=True)
        references.append({'reference_id':'flower-'+label,'uri':image.name,'sha256':digest(image),
            'source_uri':'frontend/tests/fixtures/flower.mp4','source_sha256':digest(source),'source_time_s':time_s,
            'rights_evidence':'frontend/tests/fixtures/README.md (MDN CC0)',
            'scope':'local reference study; external transfer NOT AUTHORIZED',
            'brand_approval':'NOT_APPLICABLE: real CC0 subject, no commercial product identity claim'})
    brief=repo/'creative/fixtures/flower_promotion.md';text=brief.read_text(encoding='utf-8')
    spec.update(reference_path_base='spec_directory',source_path_base='repository_root',references=references,
        brief=text,brief_sha256=hashlib.sha256(text.encode('utf-8')).hexdigest(),brief_artifact_sha256=digest(brief),
        keyframe_route=asdict(reference_keyframe_route()),
        motion_routes={key:asdict(route) for key,route in motion_comparison_routes().items()})
    write_json(directory/'round2-flower-pilot.json',spec)
    return directory/'round2-flower-pilot.json'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',required=True)
    print(asyncio.run(prepare(parser.parse_args().out)))
