"""Autonomous single-pass launch: a no-call preflight that binds the approval, then the official CLI path.

    python -m creative.single_pass_launch preflight --brief B --references R.json --config C.json \
        --planning-model M --max-usd X --max-requests N --max-call-usd Y --commit SHA --out DIR
    python -m creative.single_pass_launch execute  (same arguments)

The planner is the autonomous single-pass Planner (agent.cli `run --single-pass`); no storyboard is supplied.
Preflight makes no provider call: it checks that the checkout is exactly the reviewed commit with no tracked
changes, that the creative configuration admits, and that the caps cover the worst-case envelope (the HAPE
master direction plus one shot direction per shot, 13 for 12 shots; one keyframe and one native-audio motion per shot, the admitted surface localizations, and one upload).
Execute recomputes the preflight, refuses unless it equals the saved one, and then runs the CLI.

Debug inspection: ``--stop-before-generation`` runs stages 01-06 only (the 13 HAPE planning requests, zero media
submissions) and writes ``stage-06-debug.html``. The caps stay those of the full run, because the later
``--resume`` of the same output and journal binds the same authorization. Each variant saves its own preflight
(preflight-debug.json, preflight-resume.json, preflight.json).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _sha(path):
    from core.fileops import sha256_file
    return sha256_file(path)


def checkout(commit: str) -> dict:
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, capture_output=True,
                           text=True, check=True).stdout.strip()
    if head != commit:
        raise ValueError(f'checkout is {head[:12]}, not the reviewed commit {commit[:12]}')
    if dirty:
        raise ValueError('checkout has tracked changes')
    return {'commit': head, 'clean': True}


def envelope(config: dict, *, shots: int, references: bool, surfaces: int) -> list[dict]:
    """Worst-case single-pass request items from the configuration's own price table."""
    prices = config['pricing']

    def usd(key):
        if key not in prices or not isinstance(prices[key].get('usd'), (int, float)):
            raise ValueError(f'creative configuration has no verified price for {key}')
        return prices[key]['usd']
    # HAPE creative workflow: one master direction plus one individual direction per shot.
    items = [{'kind': 'other', 'route': prices['planning']['endpoint'], 'usd_each': usd('planning'),
              'count': 1 + shots}]
    keyframe = 'kf-flux31-edit' if references else 'kf-flux31-t2i'
    for _ in range(shots):
        items.append({'kind': 'generation', 'route': prices[keyframe]['endpoint'], 'usd_each': usd(keyframe)})
        items.append({'kind': 'generation', 'route': prices['mo-veo31-4s-audio']['endpoint'],
                      'usd_each': usd('mo-veo31-4s-audio')})
    if surfaces:
        items.append({'kind': 'other', 'route': 'fal-ai/sam-3/video-rle', 'usd_each': usd('fal-ai/sam-3/video-rle'),
                      'count': surfaces})
    items.append({'kind': 'upload', 'route': 'upload', 'usd_each': 0})
    return items


def preflight(a) -> dict:
    from core.admission import admit_live, exposure_bound
    from core.config import ExecutionConfig
    from creative import _font
    from creative.single_pass import EditorialProfile
    os.environ['SLON_CREATIVE_CONFIG'] = str(Path(a.config).resolve())
    report = {'mode': 'no-call', 'planner': 'autonomous single-pass (agent.cli run --single-pass)',
              'variant': variant(a),
              'planning_model': a.planning_model, 'checkout': checkout(a.commit),
              'brief_sha256': _sha(a.brief), 'config_sha256': _sha(a.config),
              'references_sha256': _sha(a.references) if a.references else None}
    profile = EditorialProfile.configured()
    config = json.loads(Path(a.config).read_text(encoding='utf-8'))
    items = envelope(config, shots=profile.shots, references=bool(a.references), surfaces=a.surfaces)
    bound = exposure_bound(items)
    planning = items[0]
    cfg = ExecutionConfig(budget_s=a.budget_min * 60, paid_authorized=True, uploads_authorized=True,
                          max_requests=a.max_requests, max_spend_usd=a.max_usd, max_call_usd=a.max_call_usd,
                          planning_model=a.planning_model)
    admission = admit_live(bound, cfg)
    font = _font()
    report.update(profile={'shots': profile.shots, 'shot_s': profile.shot_s, 'source_s': profile.source_s},
                  approval_caps={'usd': a.max_usd, 'requests': a.max_requests, 'per_call_usd': a.max_call_usd},
                  exposure=bound, admission=admission,
                  planning_exposure={'requests': planning['count'],
                                     'usd_bound': round(planning['count'] * planning['usd_each'], 6),
                                     'usd_each': planning['usd_each'], 'route': planning['route']},
                  local_font={'path': font, 'sha256': _sha(font)} if font else None)
    if not admission['admitted']:
        raise ValueError(f'caps do not cover the worst-case envelope: {admission["reasons"]}')
    if not font:
        raise ValueError('no local deterministic render font')
    return report


def cli_arguments(a) -> list[str]:
    args = ['run', str(a.brief), '--single-pass', '--out', str(a.out / 'live-output'),
            '--authorize-paid', '--authorize-uploads', '--max-spend-usd', str(a.max_usd),
            '--max-requests', str(a.max_requests), '--max-call-usd', str(a.max_call_usd),
            '--planning-model', a.planning_model, '--budget-min', str(a.budget_min)]
    if a.references:
        args += ['--references', str(a.references)]
    if a.stop_before_generation:
        args.append('--stop-before-generation')
    if a.resume:
        args.append('--resume')
    return args


def variant(a) -> str:
    return 'debug' if a.stop_before_generation else 'resume' if a.resume else 'full'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='single_pass_launch')
    ap.add_argument('mode', choices=('preflight', 'execute'))
    ap.add_argument('--brief', type=Path, required=True)
    ap.add_argument('--references', type=Path)
    ap.add_argument('--config', type=Path, required=True)
    ap.add_argument('--planning-model', required=True)
    ap.add_argument('--max-usd', type=float, required=True)
    ap.add_argument('--max-requests', type=int, required=True)
    ap.add_argument('--max-call-usd', type=float, required=True)
    ap.add_argument('--surfaces', type=int, default=1, help='admitted environmental-text localizations')
    ap.add_argument('--budget-min', type=float, default=90.0)
    ap.add_argument('--commit', required=True, help='the reviewed commit this launch is pinned to')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--stop-before-generation', action='store_true',
                    help='stages 01-06 only: 13 planning requests, no media submission, stage-06-debug.html')
    ap.add_argument('--resume', action='store_true', help='continue the same output and journal from its checkpoint')
    a = ap.parse_args(argv)
    if a.stop_before_generation and a.resume:
        ap.error('--stop-before-generation starts a fresh run; resume it later with --resume')
    a.out.mkdir(parents=True, exist_ok=True)
    try:
        report = preflight(a)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(json.dumps({'state': 'PREFLIGHT_REFUSED', 'reason': str(error)}))
        return 2
    saved = a.out / {'debug': 'preflight-debug.json', 'resume': 'preflight-resume.json',
                     'full': 'preflight.json'}[variant(a)]
    if a.mode == 'preflight':
        saved.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        print(json.dumps({'state': 'NO_CALL_ADMITTED', 'variant': report['variant'],
                          'usd_bound': report['exposure']['usd_bound'],
                          'requests_bound': report['exposure']['requests_bound'],
                          'planning_usd_bound': report['planning_exposure']['usd_bound'],
                          'planning_requests': report['planning_exposure']['requests'], 'commit': a.commit}))
        return 0
    if not saved.is_file() or json.loads(saved.read_text(encoding='utf-8')) != report:
        print(json.dumps({'state': 'REFUSED', 'reason': 'launch differs from the saved no-call preflight'}))
        return 2
    if not os.environ.get('FAL_KEY'):
        print(json.dumps({'state': 'REFUSED', 'reason': 'FAL_KEY is required in this terminal'}))
        return 2
    from agent.cli import main as cli
    return cli(cli_arguments(a))


if __name__ == '__main__':
    sys.exit(main())
