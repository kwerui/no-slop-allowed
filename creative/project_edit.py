"""Post-export editing of a single-pass project, with version history and rollback.

    python -m creative.project_edit <project.json> history
    python -m creative.project_edit <project.json> grade --shot s3 --look warm [--contrast 1.1 ...]
    python -m creative.project_edit <project.json> transition --shot s3 --type wipe_left --duration 0.4
    python -m creative.project_edit <project.json> pan --shot s3 --value -0.5
    python -m creative.project_edit <project.json> title --shot s9 --text "Atelier Field" [--template lower_third]
    python -m creative.project_edit <project.json> stabilise --shot s3 [--strength 1.0] [--fill crop]
    python -m creative.project_edit <project.json> expand --shot s3 --aspect 9:16 --provider ltx --approve-paid ENDPOINT
    python -m creative.project_edit <project.json> reframe --aspect 9:16
    python -m creative.project_edit <project.json> decompose              (editable semantic layers)
    python -m creative.project_edit <project.json> evaluate               (diagnostic report, on request only)
    python -m creative.project_edit <project.json> recover                (apply Vision's local recoveries)
    python -m creative.project_edit <project.json> rollback --to v000

Every edit reads the head version, writes a new version directory (``versions/vNNN``: storyboard, assets, render)
and moves the head. Nothing is overwritten or deleted, so a rollback is only a head move to an earlier version.
Every operation here is local and unpaid except ``expand``, whose provider guard demands its own explicit approval.
The legacy evaluation/repair production path stays separate: ``evaluate`` reports, it never regenerates.
"""
from __future__ import annotations

import argparse

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'unflat.single-pass.history/1'


def _now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _sha(path):
    from core.fileops import sha256_file
    return sha256_file(Path(path))


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    tmp.replace(path)


def record_initial_version(project, typography=None):
    """v000 is the export itself; called once by single-pass render. Idempotent."""
    project = Path(project)
    root = project.parent
    path = root / 'history.json'
    if path.exists():
        return _read(path)
    doc = _read(project)
    video = root / doc['video']
    history = {'schema': SCHEMA, 'project': project.name, 'head': 'v000', 'typography': typography,
               'versions': [{'id': 'v000', 'parent': None, 'op': 'export', 'params': {},
                             'storyboard': doc['storyboard'], 'assets': doc['assets'], 'render_dir': 'render',
                             'video': doc['video'], 'sha256': _sha(video), 'created': _now()}]}
    _write(path, history)
    return history


class Project:
    def __init__(self, project):
        self.path = Path(project).resolve()
        self.root = self.path.parent
        self.doc = _read(self.path)
        hist = self.root / 'history.json'
        self.history = _read(hist) if hist.exists() else record_initial_version(self.path)

    # ----------------------------------------------------------------------------------------------- versions
    def version(self, vid=None):
        vid = vid or self.history['head']
        for v in self.history['versions']:
            if v['id'] == vid:
                return v
        raise ValueError(f'Unknown version {vid!r}; have {[v["id"] for v in self.history["versions"]]}')

    def head_state(self):
        v = self.version()
        return _read(self.root / v['storyboard']), _read(self.root / v['assets'])

    def _save_history(self):
        _write(self.root / 'history.json', self.history)

    def commit(self, op, params, board, assets, *, typography=None):
        """Render the edited board into a new version directory and move the head there."""
        from rendering import render_storyboard
        vid = f"v{len(self.history['versions']):03d}"
        vdir = self.root / 'versions' / vid
        vdir.mkdir(parents=True, exist_ok=False)
        _write(vdir / 'storyboard.json', board)
        _write(vdir / 'assets.json', assets)
        artifact = render_storyboard(storyboard=board, assets=assets, assets_base_dir=self.root,
                                     out_dir=vdir / 'render', typography=typography or self.history.get('typography'),
                                     single_pass=True).to_dict()
        if not artifact['qc']['technical_pass']:
            raise ValueError(f'{op}: edited export failed technical integrity checks; head unchanged ({vdir})')
        rel = vdir.relative_to(self.root).as_posix()
        entry = {'id': vid, 'parent': self.history['head'], 'op': op, 'params': params,
                 'storyboard': f'{rel}/storyboard.json', 'assets': f'{rel}/assets.json', 'render_dir': f'{rel}/render',
                 'video': f'{rel}/render/final.mp4', 'sha256': artifact['sha256'], 'created': _now()}
        self.history['versions'].append(entry)
        self.history['head'] = vid
        self._save_history()
        return entry

    def rollback(self, vid):
        target = self.version(vid)
        self.history['versions'].append({**target, 'id': f"v{len(self.history['versions']):03d}",
                                         'parent': self.history['head'], 'op': 'rollback',
                                         'params': {'to': vid}, 'created': _now()})
        self.history['head'] = self.history['versions'][-1]['id']
        self._save_history()
        return self.history['versions'][-1]


def _shot(board, sid):
    for spec in board['shots']:
        if spec['shot_id'] == sid:
            return spec
    raise ValueError(f'Unknown shot {sid!r}; have {[s["shot_id"] for s in board["shots"]]}')


def _asset(assets, aid):
    for a in assets['assets']:
        if a['asset_id'] == aid:
            return a
    raise ValueError(f'Unknown asset {aid!r}')


def _replace_clip(project, board, assets, sid, new_path, model, op):
    """Point a shot at a derived clip, keeping sync sound bound to the new bytes (the derivations mux it)."""
    from core.schemas import new_id
    spec = _shot(board, sid)
    if spec.get('environmental_text'):
        raise ValueError(f'{sid}: tracked surface text is bound to the original pixels; remove it before {op}')
    new_path = Path(new_path).resolve()
    sha = _sha(new_path)
    aid = new_id('asset')
    assets['assets'].append({'asset_id': aid, 'shot_id': sid, 'kind': 'video', 'uri': str(new_path), 'sha256': sha,
                             'model': model})
    spec['asset_id'] = aid
    if spec.get('foreground_audio'):
        spec['foreground_audio'] = {**spec['foreground_audio'], 'source_sha256': sha}
    return aid


# --------------------------------------------------------------------------------------------------- operations
def op_grade(project, a):
    from rendering.color import normalise_grade
    board, assets = project.head_state()
    grade = {'look': a.look, **{k: getattr(a, k) for k in ('contrast', 'saturation', 'warmth', 'exposure')
                                 if getattr(a, k) is not None}}
    grade = normalise_grade(grade)
    for spec in ([_shot(board, a.shot)] if a.shot else board['shots']):
        spec['grade'] = grade
    return project.commit('grade', {'shot': a.shot, **grade}, board, assets)


def op_transition(project, a):
    from rendering.production_intent import TRANSITIONS
    board, assets = project.head_state()
    spec = _shot(board, a.shot)
    if a.type == 'cut':
        spec.pop('transition_in', None)
    elif a.type not in TRANSITIONS:
        raise ValueError(f'transition must be cut or one of {list(TRANSITIONS)}')
    else:
        spec['transition_in'] = {'type': a.type, 'duration_s': a.duration}
    return project.commit('transition', {'shot': a.shot, 'type': a.type, 'duration_s': a.duration}, board, assets)


def op_pan(project, a):
    if not -1 <= a.value <= 1:
        raise ValueError('pan must be within -1..1')
    board, assets = project.head_state()
    spec = _shot(board, a.shot)
    changed = 0
    if spec.get('foreground_audio'):
        spec['foreground_audio']['pan'] = a.value
        changed += 1
    shot_assets = {x['asset_id'] for x in assets['assets'] if x.get('shot_id') == a.shot and x['kind'] == 'audio'}
    for track in board.get('audio', {}).get('editor_tracks', []):
        if track.get('asset_id') in shot_assets:
            track['pan'] = a.value
            changed += 1
    if not changed:
        raise ValueError(f'{a.shot}: no synchronized sound to place')
    return project.commit('pan', {'shot': a.shot, 'pan': a.value}, board, assets)


def op_title(project, a):
    """Add or replace an animated title over one shot (local HyperFrames render)."""
    from core.schemas import new_id
    from rendering import motion_graphics as mg
    board, assets = project.head_state()
    spec = _shot(board, a.shot)
    index = [s['shot_id'] for s in board['shots']].index(a.shot)
    from fractions import Fraction
    start = sum(Fraction(str(s['duration_s'])) for s in board['shots'][:index])
    length = Fraction(str(spec['duration_s']))
    out = board['output']
    font = (project.history.get('typography') or {}).get('font_file')
    params = {'text': a.text, 'style': a.style, **({'accent': a.accent} if a.accent else {})}
    meta = mg.render(a.template, params, width=out['width'], height=out['height'], fps=str(out['fps']),
                     duration_s=float(length), cache_dir=project.root / 'motion-cache', font_file=font)
    aid = new_id('asset')
    from rendering.motion_layers import manifest_entry
    assets['assets'].append({**manifest_entry(meta, aid), 'shot_id': a.shot, 'model': 'deterministic:hyperframes'})
    layers = [m for m in board.get('motion_graphics', []) if m['id'] != f'title-{a.shot}']
    layers.append({'id': f'title-{a.shot}', 'template': a.template, 'params': meta['params'],
                   'start_s': float(start), 'duration_s': float(length), 'asset_id': aid})
    board['motion_graphics'] = layers
    return project.commit('title', {'shot': a.shot, 'template': a.template, 'text': a.text}, board, assets)


def op_stabilise(project, a):
    from reframe.api import EditStack
    board, assets = project.head_state()
    source = _asset(assets, _shot(board, a.shot)['asset_id'])
    stack = EditStack(project.root / 'reframe' / a.shot)
    if not stack.path.exists():
        stack.init(source['uri'])
    step = stack.apply('stabilise', {'strength': a.strength, 'fill': a.fill})
    _replace_clip(project, board, assets, a.shot, step['output'], 'local:reframe-stabilise', 'stabilise')
    return project.commit('stabilise', {'shot': a.shot, 'strength': a.strength, 'fill': a.fill,
                                        'report': step['report']}, board, assets)


def op_expand(project, a):
    """AI Expand through the reframe provider guard (paid; explicit approval for the exact endpoint)."""
    from reframe.api import EditStack
    from reframe.providers import PaidApproval
    board, assets = project.head_state()
    source = _asset(assets, _shot(board, a.shot)['asset_id'])
    stack = EditStack(project.root / 'reframe' / a.shot)
    if not stack.path.exists():
        stack.init(source['uri'])
    approval = PaidApproval(endpoints=frozenset(a.approve_paid), max_requests=len(a.approve_paid)) if a.approve_paid else None
    step = stack.apply('expand', {'aspect': a.aspect}, provider=a.provider, approval=approval)
    _replace_clip(project, board, assets, a.shot, step['output'], f'reframe-expand:{a.provider}', 'expand')
    for spec in board['shots']:
        if spec['shot_id'] == a.shot:
            spec['fit'] = 'cover'
    return project.commit('expand', {'shot': a.shot, 'aspect': a.aspect, 'provider': a.provider}, board, assets)


def op_reframe(project, a):
    """Deterministic whole-film reframe to another delivery aspect (crop to fill; motion titles re-rendered)."""
    from fractions import Fraction
    from rendering import motion_graphics as mg
    from rendering.motion_layers import manifest_entry
    from core.schemas import new_id
    board, assets = project.head_state()
    w, h = (int(x) for x in a.aspect.split(':'))
    out = board['output']
    long_side = max(out['width'], out['height'])
    if w >= h:
        width, height = long_side, int(round(long_side * h / w / 2)) * 2
    else:
        width, height = int(round(long_side * w / h / 2)) * 2, long_side
    board['output'] = {**out, 'width': width, 'height': height}
    for spec in board['shots']:
        if spec.get('environmental_text'):
            raise ValueError(f"{spec['shot_id']}: tracked surface text cannot follow a canvas change; remove it first")
        spec['fit'] = 'cover'
    font = (project.history.get('typography') or {}).get('font_file')
    for layer in board.get('motion_graphics', []):
        meta = mg.render(layer['template'], layer['params'], width=width, height=height, fps=str(out['fps']),
                         duration_s=float(Fraction(str(layer['duration_s']))), cache_dir=project.root / 'motion-cache',
                         font_file=font)
        aid = new_id('asset')
        assets['assets'].append({**manifest_entry(meta, aid), 'model': 'deterministic:hyperframes'})
        layer.update(asset_id=aid, params=meta['params'])
    return project.commit('reframe', {'aspect': a.aspect, 'width': width, 'height': height}, board, assets)


def op_decompose(project, a):
    """Semantic decomposition of the head render into editable layers (local segmentation + tracking)."""
    from decompose.pipeline import decompose_render
    v = project.version()
    out = project.root / 'layers' / v['id']
    result = decompose_render(project.root / v['render_dir'], out)
    project.history.setdefault('layers', {})[v['id']] = out.relative_to(project.root).as_posix()
    project._save_history()
    return {'version': v['id'], 'layers': str(out), 'objects': len(result.get('objects', result.get('layers', []))),
            'editor': f'python -m decompose serve --project "{out}"'}


def _grade_add(current, delta):
    """Compose a recovery correction with the shot's existing grade (look kept, corrections added, clamped)."""
    from rendering.color import GRADE_RANGES, normalise_grade
    base = normalise_grade(current or 'neutral')
    out = dict(base)
    for key in ('exposure', 'warmth'):
        lo, hi = GRADE_RANGES[key]
        out[key] = round(max(lo, min(hi, base[key] + delta.get(key, 0.0))), 4)
    return normalise_grade({k: v for k, v in out.items() if k != 'split' or v})


def op_recover(project, a):
    """Apply the local recoveries of a Vision diagnosis of the head as one new version, then re-diagnose it."""
    from creative.post_export import diagnose_project
    from reframe.api import EditStack
    v = project.version()
    before = diagnose_project(project.root, v['render_dir'], out=f"diagnostics/{v['id']}.json")
    board, assets = project.head_state()
    applied, skipped = [], []
    for rec in before['recovery']['local']:
        spec = _shot(board, rec['shot'])
        if rec['op'] == 'grade':
            spec['grade'] = _grade_add(spec.get('grade'), rec['grade'])
            applied.append({'op': 'grade', 'shot': rec['shot'], 'grade': spec['grade'], 'issues': rec['issues']})
        elif rec['op'] == 'stabilise':
            if spec.get('environmental_text'):
                skipped.append({**rec, 'reason': 'tracked surface text is bound to the original pixels'})
                continue
            source = _asset(assets, spec['asset_id'])
            stack = EditStack(project.root / 'reframe' / rec['shot'])
            if not stack.path.exists():
                stack.init(source['uri'])
            step = stack.apply('stabilise', {'strength': 1.0, 'fill': 'crop'})
            _replace_clip(project, board, assets, rec['shot'], step['output'], 'local:reframe-stabilise', 'recover')
            applied.append({'op': 'stabilise', 'shot': rec['shot'], 'issues': rec['issues']})
    if not applied:
        return {'version': v['id'], 'state': 'NOTHING_TO_RECOVER', 'diagnosis': f"diagnostics/{v['id']}.json",
                'approval_gated': before['recovery']['approval_gated'], 'skipped': skipped}
    entry = project.commit('recover', {'from': v['id'], 'applied': applied, 'skipped': skipped}, board, assets)
    after = diagnose_project(project.root, entry['render_dir'], out=f"diagnostics/{entry['id']}.json")
    measured = {'before': before['scores'], 'after': after['scores'],
                'issues_before': sorted({f['code'] for f in before['findings']}),
                'issues_after': sorted({f['code'] for f in after['findings']})}
    entry['params']['measured'] = measured
    project._save_history()
    return {**entry, 'approval_gated': before['recovery']['approval_gated']}


def op_evaluate(project, a):
    """Explicit diagnostic report on the head (no regeneration, no repair)."""
    from creative.post_export import diagnose_project
    from creative.progression_report import for_production
    v = project.version()
    render_dir = project.root / v['render_dir']
    report = for_production(result={'video_path': str(project.root / v['video'])}, root=render_dir.parent,
                            original_plan=_read(project.root / project.doc['plan']), clip_reports=())
    vision = diagnose_project(project.root, v['render_dir'], out=f"diagnostics/{v['id']}.json")
    layers = (project.history.get('layers') or {}).get(v['id'])
    return {'version': v['id'], 'progression': report, 'vision': vision,
            'semantic': {'layers': layers, 'state': 'decomposed' if layers else 'run `decompose` for semantic layers',
                         'vlm_measurement': 'not run: semantic.core_adapter.measure needs a paid, authorised gateway'},
            'legacy_evaluation': 'The commercial evaluate/repair production path runs only when explicitly selected '
                                 '(core.entry without an editorial profile); it is never part of single-pass.'}


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m creative.project_edit', description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('project')
    sub = p.add_subparsers(dest='op', required=True)
    sub.add_parser('history')
    g = sub.add_parser('grade')
    g.add_argument('--shot')
    g.add_argument('--look', default='neutral')
    for k in ('contrast', 'saturation', 'warmth', 'exposure'):
        g.add_argument(f'--{k}', type=float)
    t = sub.add_parser('transition')
    t.add_argument('--shot', required=True)
    t.add_argument('--type', required=True)
    t.add_argument('--duration', type=float, default=.4)
    n = sub.add_parser('pan')
    n.add_argument('--shot', required=True)
    n.add_argument('--value', type=float, required=True)
    ti = sub.add_parser('title')
    ti.add_argument('--shot', required=True)
    ti.add_argument('--text', required=True)
    ti.add_argument('--template', default='kinetic_title', choices=['kinetic_title', 'lower_third'])
    ti.add_argument('--style', default='luxury')
    ti.add_argument('--accent')
    s = sub.add_parser('stabilise')
    s.add_argument('--shot', required=True)
    s.add_argument('--strength', type=float, default=1.0)
    s.add_argument('--fill', default='crop', choices=['crop', 'none'])
    e = sub.add_parser('expand')
    e.add_argument('--shot', required=True)
    e.add_argument('--aspect', required=True)
    e.add_argument('--provider', default='ltx')
    e.add_argument('--approve-paid', action='append', default=[])
    r = sub.add_parser('reframe')
    r.add_argument('--aspect', required=True)
    sub.add_parser('decompose')
    sub.add_parser('evaluate')
    sub.add_parser('recover')
    b = sub.add_parser('rollback')
    b.add_argument('--to', required=True)
    a = p.parse_args(argv)
    project = Project(a.project)
    if a.op == 'history':
        result = {'head': project.history['head'],
                  'versions': [{k: v[k] for k in ('id', 'parent', 'op', 'params', 'video', 'sha256')}
                               for v in project.history['versions']]}
    elif a.op == 'rollback':
        result = project.rollback(a.to)
    else:
        result = globals()[f'op_{a.op}'](project, a)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == '__main__':
    sys.exit(main())
