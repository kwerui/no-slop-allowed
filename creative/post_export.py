"""Post-export diagnostics and local recovery for a single-pass project.

Vision runs locally on the delivered film (``vision.engine.analyze_media`` with remote escalation off: no upload,
no provider call). Each issue is mapped to the shots whose timeline span contains its timestamps, and to a recovery:

* stability            -> ``stabilise`` the shot (local reframe engine)
* exposure / lighting  -> per-shot ``grade`` correction from Vision's own exposure/white-balance plan (local)
* composition/geometry/physics with a regenerate or inpaint action -> approval-gated suggestion (paid; never run here)
* continuity           -> report only

Diagnostics never gate, reject or regenerate. ``recover`` (creative.project_edit) applies the local recoveries as one
new version and re-runs the diagnosis on it, so the before/after measurement is recorded rather than assumed.
"""
from __future__ import annotations

from pathlib import Path

SCHEMA = 'unflat.single-pass.diagnostics/1'
LOCAL = {'stability': 'stabilise', 'exposure': 'grade', 'lighting': 'grade'}
GATED = {'composition': 'expand', 'geometry': 'regenerate', 'physics': 'regenerate'}


def _spans(timeline):
    scale = float(timeline['duration_s']) / max(1, int(timeline['duration_ticks']))
    return [(clip['shot_id'], clip['timeline_in'] * scale, (clip['timeline_in'] + clip['duration_ticks']) * scale)
            for clip in timeline['video_track']]


def _shots_at(spans, stamps):
    if not stamps:
        return [sid for sid, _, _ in spans]
    return sorted({sid for t in stamps for sid, a, b in spans if a <= t < b}, key=[s for s, _, _ in spans].index)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _grade_for(plan, span):
    """Local correction from Vision's measured exposure EV and white-balance gains inside the shot span."""
    keys = [g for g in (plan or {}).get('grades', []) if span[1] <= g['timestamp_s'] < span[2]]
    if not keys:
        return None
    ev = sum(g['exposure_ev'] for g in keys) / len(keys)
    r = sum(g['gain_r'] for g in keys) / len(keys)
    b = sum(g['gain_b'] for g in keys) / len(keys)
    grade = {'look': 'neutral', 'exposure': round(_clamp(ev * .1, -.2, .2), 4),
             'warmth': round(_clamp((r - b) / 4, -.2, .2), 4)}
    return grade if grade['exposure'] or grade['warmth'] else None


def diagnose(video, timeline, *, max_frames=48):
    """Local Vision diagnosis of a delivered film, mapped to shots and recovery operations."""
    from vision.engine import analyze_media
    from vision.schemas import CandidateMedia, VisionOptions
    report, calls = analyze_media(CandidateMedia(asset_id='final', kind='video', path=str(video)),
                                  options=VisionOptions(max_frames=max_frames, enable_fal_escalation=False))
    if any(str(c.get('tool', '')).startswith('fal-') for c in calls):
        raise RuntimeError('post-export diagnosis must stay local')
    spans = _spans(timeline)
    by_shot = {sid: (sid, a, b) for sid, a, b in spans}
    plan = report.plan.model_dump(mode='json') if report.plan else None
    findings, recoveries, gated = [], {}, {}
    for issue in report.issues:
        shots = _shots_at(spans, issue.timestamps_s)
        findings.append({'code': issue.code, 'category': issue.category, 'severity': str(issue.severity),
                         'message': issue.message, 'metric': issue.metric_value, 'threshold': issue.threshold,
                         'timestamps_s': issue.timestamps_s, 'shots': shots,
                         'recommended_action': issue.recommended_action})
        op = LOCAL.get(issue.category)
        if op and issue.recommended_action in ('post_correct', 'none'):
            for sid in shots:
                entry = recoveries.setdefault((op, sid), {'op': op, 'shot': sid, 'issues': []})
                entry['issues'].append(issue.code)
                if op == 'grade':
                    entry['grade'] = _grade_for(plan, by_shot[sid])
        elif issue.recommended_action in ('regenerate', 'local_inpaint') or issue.category in GATED:
            op = GATED.get(issue.category, 'regenerate')
            for sid in shots:
                gated.setdefault((op, sid), {'op': op, 'shot': sid, 'issues': [], 'requires': 'paid approval'})
                gated[(op, sid)]['issues'].append(issue.code)
    local = [r for r in recoveries.values() if r['op'] != 'grade' or r.get('grade')]
    return {'schema': SCHEMA, 'engine': 'vision.analyze_media (local, remote escalation off)',
            'video': str(video), 'scores': report.scores.model_dump(mode='json'),
            'physical_status': str(report.physical_status), 'findings': findings,
            'recovery': {'local': local, 'approval_gated': list(gated.values())},
            'tool_calls': [c.get('tool') for c in calls], 'gates': False}


def diagnose_project(root, render_dir, *, out=None):
    import json
    root = Path(root)
    render_dir = root / render_dir
    timeline = json.loads((render_dir / 'timeline.json').read_text(encoding='utf-8'))
    result = diagnose(render_dir / 'final.mp4', timeline)
    if out:
        path = root / out
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return result


def editor_project(root, *, out='editor-project.json'):
    """Open the delivered project with the frontend's own importer and validator (node): unflat.editor/1 layers."""
    import json
    import shutil
    import subprocess
    from creative.experiments.editable_project import _probe
    root = Path(root)
    node = shutil.which('node')
    if not node:
        raise RuntimeError('node is not available to run the editor importer')
    board = json.loads((root / 'storyboard.json').read_bytes())
    assets = {}
    for row in json.loads((root / 'assets.json').read_bytes())['assets']:
        path = root / row['uri']
        kind = row['kind'] if row['kind'] in ('image', 'video', 'audio') else 'video'
        assets[row['asset_id']] = {'id': row['asset_id'], 'name': path.name, 'kind': kind, 'sha256': row['sha256'],
                                   **_probe(path)}
    spec = root / 'editor-import-input.json'
    spec.write_text(json.dumps({'timeline': board['production_timeline'], 'assets': assets,
                                'textLayout': board.get('text_layout')}), encoding='utf-8')
    repo = Path(__file__).resolve().parents[1]
    done = subprocess.run([node, str(repo / 'frontend/tools/timeline-to-project.mjs'), str(spec)],
                          capture_output=True, text=True, cwd=repo, timeout=120)
    if done.returncode:
        raise RuntimeError(f'editor importer refused the project: {done.stderr[-600:]}')
    project = json.loads(done.stdout)
    (root / out).write_text(json.dumps(project, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return project


def editor_layers(project):
    """Compact summary of the editable layers for project.json."""
    keep = ('id', 'name', 'type', 'assetId', 'start', 'duration', 'role', 'sourceRole', 'pan', 'linkedTo')
    return [{k: layer[k] for k in keep if k in layer} for layer in project.get('layers', [])]
