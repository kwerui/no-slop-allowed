"""Offline integration demo using installed core contracts and the separate renderer."""

import argparse
import asyncio
import json
from pathlib import Path

from .integration import render
from .provider import write_json


def main():
    from core.schemas import Brief, Candidate, NextAction, Plan
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workdir', type=Path, required=True)
    parser.add_argument('--plan', type=Path, default=Path(__file__).parent / 'fixtures/core_plan.json')
    parser.add_argument('--revise-shot')
    parser.add_argument('--font-file', type=Path, help='Explicit typography font, passed to the renderer')
    parser.add_argument('--instructions', default='Improve this shot while preserving the supplied product identity')
    args = parser.parse_args()
    plan = Plan.model_validate_json(args.plan.read_text(encoding='utf-8'))
    brief = Brief(brief_id=plan.brief_id, path=str(args.plan.resolve()), title='Example portable sampler',
                  text='A fictional portable sampler with pads and a speaker. Test fixture only.')
    pointer = args.workdir / 'last-candidate.json'
    parent = Candidate.model_validate_json(pointer.read_text(encoding='utf-8')) if args.revise_shot else None
    feedback = NextAction(route_to='creative', targets=[args.revise_shot], instructions=args.instructions) if args.revise_shot else None
    renderer_options = {'typography': {'font_file': str(args.font_file.resolve())}} if args.font_file else {}
    candidate = asyncio.run(render(plan=plan, brief=brief, parent=parent, feedback=feedback, workdir=args.workdir,
                                  renderer_options=renderer_options))
    args.workdir.mkdir(parents=True, exist_ok=True)
    write_json(pointer, candidate.model_dump(mode='json'))
    print(json.dumps({'candidate': str(pointer.resolve()), 'video': candidate.asset_uri, 'round': candidate.round,
                      'cost_usd': candidate.cost_usd, 'warnings': candidate.params['warnings']}))


if __name__ == '__main__':
    main()
