"""Turn a finished production run into an editable Backend project and prove it round-trips.

Through the public Backend HTTP API only (local, offline, no provider):
  1. create a project and upload every source the production timeline references (shot clips, music, SFX,
     motion-graphic renders), each bound to its production asset id and SHA-256;
  2. import the canonical timeline with the editor's own ``projectFromTimeline`` (Node) and save it;
  3. reopen it and check it is identical;
  4. natively export it and compare the export with the production deliverable frame by frame;
  5. optionally apply an edit (motion-graphic copy, a transition) as parameters, save, reopen and export again.

  python -m creative.experiments.editable_project --run <rehearsal brief dir> --out <dir> [--edit-text "..."]
"""
from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
NATIVE = 'rendering.editor_adapter:compose'
TOKEN = 'e' * 32


def _client(server):
    def request(method, path, body=None, headers=None, timeout=120):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=timeout)
        headers = {'Authorization': 'Bearer ' + TOKEN, **(headers or {})}
        if isinstance(body, dict):
            body, headers['Content-Type'] = json.dumps(body).encode(), 'application/json'
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data, status = response.read(), response.status
        connection.close()
        return status, json.loads(data) if data else None
    return request


def _probe(path: Path) -> dict:
    out = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                     'stream=codec_type,width,height,r_frame_rate:format=duration', '-of', 'json',
                                     str(path)], capture_output=True, text=True, check=True).stdout)
    video = next((s for s in out['streams'] if s['codec_type'] == 'video'), None)
    info = {'duration': float(out['format'].get('duration') or 0),
            'hasAudio': any(s['codec_type'] == 'audio' for s in out['streams'])}
    if video:
        num, den = video['r_frame_rate'].split('/')
        info.update(width=video['width'], height=video['height'], fps=float(num) / float(den))
    return info


def _mime(path: Path) -> str:
    return {'.mp4': 'video/mp4', '.mov': 'video/quicktime', '.mp3': 'audio/mpeg', '.wav': 'audio/wav',
            '.png': 'image/png', '.jpg': 'image/jpeg'}.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0]


def _references(timeline: dict) -> list[dict]:
    refs = [c['asset'] for c in timeline['video_track'] if c.get('asset')]
    refs += [t['asset'] for t in (timeline.get('audio') or {}).get('tracks') or []]
    refs += [m['asset'] for m in timeline.get('motion_graphics') or []]
    seen, out = set(), []
    for r in refs:
        if r['asset_id'] not in seen:
            seen.add(r['asset_id'])
            out.append(r)
    return out


def _decode(path: Path, size=(320, 180)) -> np.ndarray:
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', f'scale={size[0]}:{size[1]}',
                          '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0], 3)


def compare(a: Path, b: Path) -> dict:
    fa, fb = _decode(a), _decode(b)
    n = min(len(fa), len(fb))
    diff = np.array([np.abs(fa[i].astype(np.int16) - fb[i].astype(np.int16)).mean() for i in range(n)])
    return {'frames': [len(fa), len(fb)], 'mean_abs_diff': round(float(diff.mean()), 3),
            'p99_frame_mean_abs_diff': round(float(np.percentile(diff, 99)), 3),
            'worst_frame': int(diff.argmax()), 'worst_frame_mean_abs_diff': round(float(diff.max()), 3)}


def _export(api, path, timeout_s=600) -> dict:
    from backend.service import TERMINAL
    status, job = api('POST', path + '/jobs', {'kind': 'export', 'timeout_s': timeout_s})
    if status not in (200, 201, 202):
        raise RuntimeError(f'export refused: {job}')
    until = time.monotonic() + timeout_s + 60
    while time.monotonic() < until:
        _, job = api('GET', '/api/jobs/' + job['id'])
        if job['state'] in TERMINAL:
            break
        time.sleep(0.5)
    if job['state'] != 'completed':
        raise RuntimeError(f"export {job['state']}: {json.dumps(job.get('error'))[:2000]}")
    return job


def run(run_dir: Path, out: Path, *, edit_text: str | None = None, edit_transition: str | None = None) -> dict:
    from backend.http import Server
    from backend.service import Service
    from creative import _font
    traces = json.loads((run_dir / 'traces.json').read_text(encoding='utf-8'))
    final_id = (traces.get('final') or {}).get('candidate_id')
    entry = next(e for e in traces['lineage'] if e['candidate']['candidate_id'] == final_id)
    creative = Path(entry['candidate']['params']['creative_dir'])
    board = json.loads((creative / 'storyboard.json').read_text(encoding='utf-8'))
    timeline = board['production_timeline']
    full = json.loads((creative / 'render' / 'timeline.json').read_text(encoding='utf-8'))   # has local paths
    paths = {}
    for section in (full['video_track'], (full.get('audio') or {}).get('tracks') or [], full.get('motion_graphics') or []):
        for item in section:
            if item.get('asset'):
                paths[item['asset']['asset_id']] = Path(item['asset'].get('path') or item['asset']['uri'])
    out.mkdir(parents=True, exist_ok=True)
    font = _font()
    if font is None:
        raise RuntimeError('no server font on this host')
    service = Service(out / 'backend', {'compositor_callable': NATIVE, 'font_file': font,
                                        'max_upload_bytes': 512 * 1024 * 1024, 'project_quota_bytes': 4 * 1024 ** 3,
                                        'max_timeout_s': 1800})
    service.start()
    server = Server(('127.0.0.1', 0), service, token=TOKEN)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = _client(server)
    report = {'run': str(run_dir), 'creative_dir': str(creative), 'render_sha256': board.get('render_sha256')}
    try:
        status, project = api('POST', '/api/projects', {'brief': {'text': 'Editable production cut', 'aspect': '16:9'}})
        path = '/api/projects/' + project['id']
        assets = {}
        for ref in _references(timeline):
            src = paths[ref['asset_id']]
            status, asset = api('POST', path + f'/assets?filename={src.name}', src.read_bytes(),
                                {'Content-Type': _mime(src)})
            if status != 201 or asset['sha256'] != ref['sha256']:
                raise RuntimeError(f'upload of {src.name} failed or changed bytes: {status} {asset}')
            kind = next(k for k in ('video', 'image', 'audio') if _mime(src).startswith(k))
            assets[asset['id']] = {'id': asset['id'], 'name': src.name, 'kind': kind, 'sha256': asset['sha256'],
                                   'ownerAssetIds': [ref['asset_id']], **_probe(src)}
        spec = out / 'import-input.json'
        spec.write_text(json.dumps({'timeline': timeline, 'assets': assets, 'textLayout': board.get('text_layout')}),
                        encoding='utf-8')
        converted = subprocess.run(['node', str(ROOT / 'frontend/tools/timeline-to-project.mjs'), str(spec)],
                                   capture_output=True, text=True, cwd=ROOT)
        if converted.returncode:
            raise RuntimeError('editor import refused the timeline: ' + converted.stderr[-2000:])
        editable = json.loads(converted.stdout)
        report['layers'] = [{'type': v['type'], 'name': v.get('name'), 'start': v['start'], 'duration': v['duration'],
                             **({'transitionIn': v['transitionIn']} if v.get('transitionIn') else {}),
                             **({'template': v['template'], 'params': v['params']} if v['type'] == 'motion' else {})}
                            for v in editable['layers']]
        base = api('GET', path + '/editor')[1]['version_id']
        status, saved = api('PUT', path + '/editor', {'base_version': base, 'project': editable})
        if status != 201:
            raise RuntimeError(f'save refused: {saved}')
        reopened = api('GET', path + '/editor')[1]['project']
        report['reopened_identical'] = reopened == editable
        (out / 'project.unflat-editor.json').write_text(json.dumps(reopened, indent=1), encoding='utf-8')
        job = _export(api, path)
        exported = Path(service.store.asset_path(project['id'], job['result']['asset_id']))
        shutil.copyfile(exported, out / 'native-export.mp4')
        report['export'] = {'technical_pass': job['result']['technical_qc']['technical_pass'],
                            'acceptance': job['result'].get('acceptance'),
                            'vs_production_final': compare(run_dir / 'final.mp4', out / 'native-export.mp4')}
        if edit_text or edit_transition:
            edited = json.loads(json.dumps(reopened))
            changed = []
            for layer in edited['layers']:
                if edit_text and layer['type'] == 'motion' and 'text' in layer['params']:
                    layer['params']['text'] = edit_text
                    changed.append(f"{layer['name']}: text")
            if edit_transition:
                videos = [v for v in edited['layers'] if v['type'] in ('video', 'shape') and v['start'] > 0]
                target = videos[0]
                target['transitionIn'] = {'type': edit_transition, 'duration': max(2, round(edited['fps'] / 2))}
                target.pop('opacityFadeIn', None)
                changed.append(f"{target['name']}: transitionIn {edit_transition}")
            status, saved2 = api('PUT', path + '/editor', {'base_version': saved['id'], 'project': edited})
            if status != 201:
                raise RuntimeError(f'edited save refused: {saved2}')
            again = api('GET', path + '/editor')[1]['project']
            (out / 'project.edited.unflat-editor.json').write_text(json.dumps(again, indent=1), encoding='utf-8')
            job2 = _export(api, path)
            shutil.copyfile(Path(service.store.asset_path(project['id'], job2['result']['asset_id'])),
                            out / 'native-export-edited.mp4')
            report['edit'] = {'changed': changed, 'reopened_identical': again == edited,
                              'technical_pass': job2['result']['technical_qc']['technical_pass'],
                              'vs_unedited_export': compare(out / 'native-export.mp4', out / 'native-export-edited.mp4')}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        service.close()
    (out / 'editable-project-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--run', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--edit-text')
    ap.add_argument('--edit-transition', choices=('dip_black', 'dip_white', 'wipe_left', 'wipe_right'))
    a = ap.parse_args(argv)
    print(json.dumps(run(a.run, a.out, edit_text=a.edit_text, edit_transition=a.edit_transition), indent=2))


if __name__ == '__main__':
    main()
