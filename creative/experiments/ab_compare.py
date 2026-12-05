"""Controlled A/B comparison of finished rehearsal cuts, measured on the decoded deliverables.

Every number here is measured from the delivered MP4 (and its music file), not copied from the
renderer's own metadata; the canonical timeline is read only to label shots and to cross-check that
the measured cuts are the planned ones.

  python -m creative.experiments.ab_compare --variant A=<run dir> --variant B=<run dir> --out <dir>

A run dir is the rehearsal's per-brief directory (``final.mp4`` + ``traces.json``). Output:
``ab.json`` (all measurements), ``ab.md`` (summary table) and ``contact-<label>.png`` sheets.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

import numpy as np

FRAME_W, FRAME_H = 320, 180


def _probe(path: Path) -> dict:
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                          'stream=codec_type,width,height,r_frame_rate,nb_frames:format=duration',
                          '-of', 'json', str(path)], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    video = next(s for s in data['streams'] if s['codec_type'] == 'video')
    num, den = video['r_frame_rate'].split('/')
    return {'width': video['width'], 'height': video['height'], 'fps': float(num) / float(den),
            'duration_s': float(data['format']['duration']),
            'has_audio': any(s['codec_type'] == 'audio' for s in data['streams'])}


def _frames(path: Path, fps: float) -> np.ndarray:
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', f'scale={FRAME_W}:{FRAME_H}',
                          '-r', str(fps), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, FRAME_H, FRAME_W, 3)


def _loudness(path: Path) -> dict:
    err = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(path), '-af', 'ebur128=peak=true',
                          '-f', 'null', '-'], capture_output=True, text=True).stderr
    tail = err[err.rfind('Summary:'):]
    grab = lambda label: float(re.search(label + r':\s+(-?[\d.]+)', tail).group(1))  # noqa: E731
    return {'integrated_lufs': grab('I'), 'true_peak_dbtp': grab('Peak'), 'lra_lu': grab('LRA')}


def _audio_onsets(path: Path, *, sr: int = 22050, hop: int = 512) -> list[float]:
    """Spectral-flux onset times of the delivered mix (where the soundtrack actually hits)."""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(sr),
                          '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    n = 2048
    if len(x) < n:
        return []
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    mag = np.abs(np.fft.rfft(frames, axis=1))
    flux = np.maximum(np.diff(np.log1p(mag), axis=0), 0).sum(axis=1)
    thr = flux.mean() + 1.5 * flux.std()
    peaks = [i for i in range(1, len(flux) - 1) if flux[i] > thr and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]]
    return [round((i + 1) * hop / sr, 4) for i in peaks]


def _offsets(times, grid) -> list[float]:
    return [min((g - t for g in grid), key=abs) for t in times] if grid else []


def _stats(offsets: list[float], frame_s: float) -> dict:
    if not offsets:
        return {'n': 0}
    a = np.abs(np.array(offsets))
    return {'n': len(a), 'median_abs_ms': round(float(np.median(a)) * 1000, 1),
            'within_1_frame': round(float((a <= frame_s + 1e-6).mean()), 3),
            'within_80ms': round(float((a <= 0.08).mean()), 3)}


def _run_files(run: Path) -> dict:
    traces = json.loads((run / 'traces.json').read_text(encoding='utf-8'))
    final = traces.get('final') or {}
    entry = next((e for e in traces.get('lineage', []) if (e.get('candidate') or {}).get('candidate_id')
                  == final.get('candidate_id')), (traces.get('lineage') or [None])[-1])
    creative = Path(((entry or {}).get('candidate') or {}).get('params', {}).get('creative_dir', ''))
    timeline = creative / 'render' / 'timeline.json'
    return {'traces': traces, 'final': final, 'entry': entry,
            'timeline': json.loads(timeline.read_text(encoding='utf-8')) if timeline.is_file() else None,
            'video': run / 'final.mp4'}


def _evaluation(files: dict) -> dict:
    final, entry = files['final'], files['entry'] or {}
    evaluation = entry.get('evaluation') or {}
    checks = evaluation.get('checks') or []
    by_state: dict[str, int] = {}
    for c in checks:
        by_state[c.get('state')] = by_state.get(c.get('state'), 0) + 1
    not_pass = sorted(f"{c.get('check_id')}={c.get('state')}" for c in checks
                      if c.get('mandatory') and c.get('state') != 'PASS')
    identity = sorted(f"{c.get('check_id')}={c.get('state')}" for c in checks
                      if str(c.get('family')) in ('identity', 'product', 'brand'))
    dims = (entry.get('decision') or {}).get('dimensions') or {}
    return {'state': final.get('state'), 'score': final.get('score'), 'rounds': final.get('rounds'),
            'checks_by_state': by_state, 'mandatory_not_pass': not_pass, 'identity_checks': identity,
            'decision_dimensions': {k: (v.get('score') if isinstance(v, dict) else v) for k, v in dims.items()},
            'degraded': final.get('degraded')}


def measure(label: str, run: Path, music: Path | None, rhythm_cache: Path) -> dict:
    from rendering.rhythm.music import analyze_music
    from rendering.rhythm.visual import measure_cuts
    files = _run_files(run)
    video = files['video']
    fmt = _probe(video)
    frame_s = 1.0 / fmt['fps']
    timeline = files['timeline'] or {}
    tl_fps = timeline.get('fps', '30/1')
    num, _, den = str(tl_fps).partition('/')
    tfps = float(num) / float(den or 1)
    planned = [round(c['timeline_in'] / tfps, 4) for c in timeline.get('video_track', [])[1:]]
    transitions = [c.get('transition_in') if isinstance(c.get('transition_in'), str) else
                   (c.get('transition_in') or {}).get('type') for c in timeline.get('video_track', [])[1:]]
    shots = [{'shot_id': c['shot_id'], 'kind': c['kind'], 'in_s': round(c['timeline_in'] / tfps, 3),
              'duration_s': round(c['duration_ticks'] / tfps, 3), 'source_in_s': round(c['source_in_ticks'] / tfps, 3)}
             for c in timeline.get('video_track', [])]
    cuts = [round(t, 4) for t in measure_cuts(video, fmt['duration_s'])]
    out = {'label': label, 'run': str(run), 'video': str(video), 'format': fmt, 'shots': shots,
           'timeline_cuts_s': planned, 'transitions': transitions, 'measured_cuts_s': cuts,
           'measured_vs_timeline_cuts': _stats(_offsets(planned, cuts), frame_s) if cuts and planned else None,
           'evaluation': _evaluation(files)}
    # rhythm: where do the cuts (planned edit points; dissolves are not hard cuts) land against the music?
    tracks = (timeline.get('audio') or {}).get('tracks') or []
    music_track = next((t for t in tracks if t.get('role') == 'music'), None)
    music_path = music or (Path(music_track['asset']['path']) if music_track else None)
    if music_path and music_path.is_file():
        start = music_track['source_in_ticks'] / tfps if music_track else 0.0
        analysis = analyze_music(music_path, cache_dir=rhythm_cache)
        shift = lambda grid: [g - start for g in grid]  # noqa: E731
        out['music'] = {'sha256': analysis['source_sha256'], 'tempo_bpm': analysis['tempo_bpm'],
                        'beat_confidence': analysis['beat_confidence'], 'steady_beat': analysis['steady_beat']}
        out['cut_alignment'] = {
            'beats': _stats(_offsets(planned, shift(analysis['beats'])), frame_s),
            'downbeats': _stats(_offsets(planned, shift(analysis['downbeats'])), frame_s),
            'strong_onsets': _stats(_offsets(planned, shift(analysis['strong_onsets'])), frame_s)}
        sections = [(s['t0'] - start, s['t1'] - start, s.get('label')) for s in analysis['sections']]
        out['cuts_per_section'] = [{'label': lab, 't0': round(a, 2), 't1': round(b, 2),
                                    'cuts': sum(a <= c < b for c in planned)}
                                   for a, b, lab in sections if b > 0 and a < fmt['duration_s']]
    # picture: motion energy over the film and right after each cut (cut-to-action)
    frames = _frames(video, fmt['fps'])
    luma = frames.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    motion = np.abs(np.diff(luma, axis=0)).mean(axis=(1, 2))
    near_cut = np.zeros_like(motion, bool)
    for c in planned + cuts:
        k = int(round(c * fmt['fps']))
        near_cut[max(0, k - 2):k + 2] = True
    inner = motion[~near_cut]
    after = [float(inner_mean(motion, near_cut, int(round(c * fmt['fps'])) + 2, int(round((c + 0.5) * fmt['fps']))))
             for c in planned]
    out['motion'] = {'mean_frame_diff': round(float(inner.mean()), 3) if inner.size else None,
                     'p90_frame_diff': round(float(np.percentile(inner, 90)), 3) if inner.size else None,
                     'first_0_5s_after_each_cut': [round(a, 3) for a in after]}
    # typography + motion graphics: what the end card is made of, and how legible it is
    out['motion_graphics'] = [{'template': m['template'], 'style': m['params'].get('style'),
                               'text': m['params'].get('text'), 'start_s': round(m['start_tick'] / tfps, 3),
                               'duration_s': round(m['duration_ticks'] / tfps, 3)}
                              for m in timeline.get('motion_graphics') or []]
    out['text_layers'] = [{'text': t.get('text'), 'start_s': t.get('start_s'), 'end_s': t.get('end_s')}
                          for t in ((timeline.get('text') or {}).get('layers') or [])]
    last = shots[-1] if shots else None
    if last and last['kind'] == 'card':
        k = int(round((last['in_s'] + last['duration_s'] * 0.6) * fmt['fps']))
        card = luma[min(k, len(luma) - 1)]
        bg = float(np.median(card))
        ink = np.abs(card - bg) > 40
        out['end_card'] = {'sample_s': round(k / fmt['fps'], 3), 'ink_fraction': round(float(ink.mean()), 4),
                           'ink_contrast': round(float(np.abs(card[ink] - bg).mean()), 1) if ink.any() else 0.0}
    # audio: delivered loudness, SFX events and whether the mix hits on the cuts
    out['audio'] = {**_loudness(video),
                    'sfx_events': [{'start_s': round(t['timeline_in'] / tfps, 3), 'gain_db': t.get('gain_db'),
                                    'file': Path(t['asset']['path']).name} for t in tracks if t.get('role') == 'sfx'],
                    'mix_onsets_at_cuts': _stats(_offsets(planned, _audio_onsets(video)), frame_s)}
    out['_frames'] = frames
    return out


def inner_mean(motion, mask, a, b):
    seg = motion[max(0, a):max(a + 1, b)]
    keep = ~mask[max(0, a):max(a + 1, b)]
    seg = seg[keep[:len(seg)]] if keep.any() else seg
    return seg.mean() if seg.size else 0.0


def contact_sheet(result: dict, path: Path):
    from PIL import Image, ImageDraw
    frames, fps = result['_frames'], result['format']['fps']
    times = []
    for s in result['shots']:
        times += [s['in_s'] + 0.15, s['in_s'] + s['duration_s'] / 2, s['in_s'] + s['duration_s'] - 0.15]
    cols = 6
    rows = -(-len(times) // cols)
    sheet = Image.new('RGB', (cols * FRAME_W, rows * (FRAME_H + 16)), '#111111')
    draw = ImageDraw.Draw(sheet)
    for i, t in enumerate(times):
        k = min(len(frames) - 1, max(0, int(round(t * fps))))
        x, y = (i % cols) * FRAME_W, (i // cols) * (FRAME_H + 16)
        sheet.paste(Image.fromarray(frames[k]), (x, y + 16))
        draw.text((x + 4, y + 2), f"{result['label']} t={t:.2f}s", fill='#dddddd')
    sheet.save(path)


def markdown(results: list[dict]) -> str:
    def row(name, fn):
        vals = []
        for r in results:
            try:
                vals.append(str(fn(r)))
            except Exception:  # noqa: BLE001 - a missing measurement prints as n/a, never as a number
                vals.append('n/a')
        return f'| {name} | ' + ' | '.join(vals) + ' |'
    head = '| Measure | ' + ' | '.join(r['label'] for r in results) + ' |\n|---|' + '---|' * len(results)
    rows = [
        row('Evaluator state / score / rounds', lambda r: f"{r['evaluation']['state']} / {r['evaluation']['score']:.3f} / {r['evaluation']['rounds']}"),
        row('Duration s / fps / size', lambda r: f"{r['format']['duration_s']:.2f} / {r['format']['fps']:.0f} / {r['format']['width']}x{r['format']['height']}"),
        row('Shot lengths s', lambda r: ', '.join(f"{s['duration_s']:.2f}" for s in r['shots'])),
        row('Shot source in-points s', lambda r: ', '.join(f"{s['source_in_s']:.2f}" for s in r['shots'])),
        row('Transitions', lambda r: ', '.join(map(str, r['transitions']))),
        row('Hard cuts measured on picture', lambda r: ', '.join(f'{c:.2f}' for c in r['measured_cuts_s']) or 'none'),
        row('Measured vs timeline cuts (median ms)', lambda r: r['measured_vs_timeline_cuts']['median_abs_ms']),
        row('Cuts on a beat (<=1 frame / <=80 ms)', lambda r: f"{r['cut_alignment']['beats']['within_1_frame']} / {r['cut_alignment']['beats']['within_80ms']}"),
        row('Cut-to-beat median offset ms', lambda r: r['cut_alignment']['beats']['median_abs_ms']),
        row('Cuts on a downbeat (<=80 ms)', lambda r: r['cut_alignment']['downbeats']['within_80ms']),
        row('Music tempo / confidence / steady', lambda r: f"{r['music']['tempo_bpm']} / {r['music']['beat_confidence']} / {r['music']['steady_beat']}"),
        row('Mean motion (frame diff)', lambda r: r['motion']['mean_frame_diff']),
        row('Motion 0.5 s after each cut', lambda r: ', '.join(map(str, r['motion']['first_0_5s_after_each_cut']))),
        row('Motion graphics', lambda r: '; '.join(f"{m['template']}/{m['style']} '{m['text']}'" for m in r['motion_graphics']) or 'none'),
        row('Burned-in text layers', lambda r: len(r['text_layers'])),
        row('End card ink fraction / contrast', lambda r: f"{r['end_card']['ink_fraction']} / {r['end_card']['ink_contrast']}"),
        row('Loudness LUFS / true peak dBTP', lambda r: f"{r['audio']['integrated_lufs']} / {r['audio']['true_peak_dbtp']}"),
        row('SFX events', lambda r: ', '.join(f"{e['file']}@{e['start_s']}s" for e in r['audio']['sfx_events']) or 'none'),
        row('Mix onsets within 80 ms of cuts', lambda r: r['audio']['mix_onsets_at_cuts']['within_80ms']),
        row('Mandatory checks not PASS', lambda r: ', '.join(r['evaluation']['mandatory_not_pass']) or 'none'),
    ]
    return head + '\n' + '\n'.join(rows) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--variant', action='append', required=True, metavar='LABEL=RUN_DIR')
    ap.add_argument('--music', type=Path, help='music file (default: the timeline music track)')
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    results = []
    for spec in a.variant:
        label, _, run = spec.partition('=')
        r = measure(label, Path(run), a.music, a.out / 'rhythm-cache')
        contact_sheet(r, a.out / f'contact-{label}.png')
        r.pop('_frames')
        results.append(r)
    (a.out / 'ab.json').write_text(json.dumps(results, indent=2, default=str), encoding='utf-8')
    (a.out / 'ab.md').write_text(markdown(results), encoding='utf-8')
    print(markdown(results))


if __name__ == '__main__':
    main()
