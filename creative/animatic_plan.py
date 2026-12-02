"""CR-002: bounded diagnostic Plan-to-storyboard compilation, no generation.

Every shot gets an explicitly labelled placeholder, not simulated product footage.
The existing renderer owns timing, exact overlays, encoding and delivered-file QC.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from fractions import Fraction

from PIL import Image, ImageDraw, ImageFont

CANVAS = {'16:9': (640, 360), '9:16': (360, 640), '1:1': (480, 480)}
LABEL = 'OFFLINE ANIMATIC / NO AI GENERATION'


def _seconds(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be positive finite seconds')
    return float(value)


def _layers(shot, duration):
    overlays = shot.get('overlays') or []
    if not isinstance(overlays, list) or len(overlays) > 8:
        raise ValueError('At most eight explicit overlays per shot')
    result = []
    for overlay in overlays:
        if not isinstance(overlay, dict) or not isinstance(overlay.get('text'), str) or not overlay['text'].strip():
            raise ValueError('Exact overlay text is required')
        start, end = overlay.get('start_s'), overlay.get('end_s')
        start = 0 if start is None else start
        end = duration if end is None else end
        scale = overlay.get('size_scale', 1)
        y = overlay.get('y_fraction')
        if y is None:
            y = {'top': .18, 'bottom': .84}.get(overlay.get('position'), .5)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (start, end, scale, y)):
            raise ValueError('Overlay timing and placement must be finite numbers')
        if not 0 <= start < end <= duration or not .5 <= scale <= 2 or not .1 <= y <= .9:
            raise ValueError('Overlay timing and placement outside renderer bounds')
        result.append({'text': overlay['text'], 'start_s': start, 'end_s': end,
                       'size_scale': scale, 'y_fraction': y})
    return result


def _prepare(plan, fps):
    if hasattr(plan, 'model_dump'):
        plan = plan.model_dump(mode='json')
    if not isinstance(plan, dict) or not isinstance(plan.get('brief_id'), str) or not plan['brief_id']:
        raise ValueError('A Plan object with a brief_id is required')
    aspect = plan.get('aspect_ratio', '16:9')
    if aspect not in CANVAS:
        raise ValueError('Unsupported aspect ratio')
    try:
        rate = Fraction(str(fps))
    except (ValueError, ZeroDivisionError):
        raise ValueError('Invalid output frame rate') from None
    if not 1 <= rate <= 60:
        raise ValueError('Animatic frame rate must be 1..60')
    duration = _seconds(plan.get('duration_s'), 'Plan duration')
    shots = plan.get('shots')
    if not isinstance(shots, list) or not 1 <= len(shots) <= 64 or duration > 120:
        raise ValueError('Animatic bounds: 1..64 shots, at most 120 seconds')
    prepared, seen = [], set()
    for shot in shots:
        if not isinstance(shot, dict):
            raise ValueError('Shot must be an object')
        sid = shot.get('shot_id')
        if not isinstance(sid, str) or not sid.strip() or sid in seen:
            raise ValueError('Unique nonempty shot IDs required')
        seen.add(sid)
        seconds = _seconds(shot.get('duration_s'), 'Shot duration')
        if seconds * rate < 1:
            raise ValueError('A shot must span at least one output frame')
        layers = _layers(shot, seconds)
        legacy = shot.get('on_screen_text') or ''
        if not isinstance(legacy, str):
            raise ValueError('Legacy shot copy must be a string')
        prepared.append((shot, seconds, layers, legacy))
    if not math.isclose(sum(x[1] for x in prepared), duration, rel_tol=0, abs_tol=1e-6):
        raise ValueError('Shot durations do not sum to Plan duration')
    return plan, CANVAS[aspect], rate, prepared


def _wrapped(draw, value, font, max_width, max_lines):
    # Shorten only diagnostic annotations, never exact renderer overlay text.
    words = str(value or '').split()
    lines, line = [], ''
    for word in words[:160]:
        candidate = (line + ' ' + word).strip()
        if draw.textlength(candidate, font=font) <= max_width:
            line = candidate
        else:
            if line:
                lines.append(line)
                if len(lines) >= max_lines:
                    break
            line = word
            while line and draw.textlength(line, font=font) > max_width:
                line = line[:-1]
    if line and len(lines) < max_lines:
        lines.append(line)
    return lines[:max_lines]


def _panel(path, size, shot, index, count, seconds, font_file):
    w, h = size
    image = Image.new('RGB', size, '#18212b')
    draw = ImageDraw.Draw(image)
    small = ImageFont.truetype(str(font_file), max(11, min(w, h)//24))
    large = ImageFont.truetype(str(font_file), max(14, min(w, h)//17))
    margin = max(12, w//24)
    draw.rectangle((0, 0, w, h//9), fill='#233545')
    draw.text((margin, h//36), LABEL, font=small, fill='#f1ce68')
    y = h//7
    for line in _wrapped(draw, f'SHOT {index+1}/{count}  |  {seconds:g}s', large, w-2*margin, 1):
        draw.text((margin, y), line, font=large, fill='white')
    y += large.size + 5
    for line in _wrapped(draw, shot.get('description'), small, w-2*margin, 2):
        draw.text((margin, y), line, font=small, fill='#d5dce4')
        y += small.size + 4
    for line in _wrapped(draw, f"Camera: {shot.get('camera') or 'unspecified'} | Action: {shot.get('action') or 'unspecified'}", small, w-2*margin, 2):
        draw.text((margin, h*3//4), line, font=small, fill='#aebdca')
        break
    image.save(path)


def compile_animatic(plan, *, workdir, font_file, fps='24/1'):
    """Generate local diagnostic panels and the existing renderer's input contract."""
    data, size, rate, prepared = _prepare(plan, fps)
    font = Path(font_file).expanduser().resolve()
    if not font.is_file() or font.suffix.lower() not in ('.ttf', '.otf', '.ttc'):
        raise ValueError('An explicit existing font file is required')
    root = Path(workdir).resolve()
    root.mkdir(parents=True, exist_ok=False)
    assets, shots = [], []
    for index, (shot, seconds, layers, legacy) in enumerate(prepared):
        panel = root / f'panel-{index:03d}.png'
        _panel(panel, size, shot, index, len(prepared), seconds, font)
        asset_id = f'animatic-panel-{index:03d}'
        assets.append({'asset_id': asset_id, 'shot_id': shot['shot_id'], 'kind': 'image',
                       'uri': str(panel), 'sha256': hashlib.sha256(panel.read_bytes()).hexdigest(),
                       'model': 'deterministic:offline-animatic-placeholder'})
        entry = {'shot_id': shot['shot_id'], 'asset_id': asset_id,
                 'duration_s': seconds, 'fit': 'contain'}
        if layers:
            entry['text_layers'] = layers
        elif legacy:
            entry.update(on_screen_text=legacy, text_position='bottom')
        shots.append(entry)
    board = {'brief_id': data['brief_id'], 'storyboard_id': 'offline-plan-animatic',
             'output': {'width': size[0], 'height': size[1], 'fps': f'{rate.numerator}/{rate.denominator}'},
             'shots': shots, 'audio': {'on_missing': 'none'}}
    manifest = {'schema_version': '0.1', 'brief_id': data['brief_id'], 'assets': assets}
    for name, value in (('storyboard.json', board), ('assets.json', manifest)):
        (root / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return board, manifest


def render_plan_animatic(plan, *, workdir, out_dir, font_file, fps='24/1', timeout_s=120):
    from rendering import render_storyboard
    out = Path(out_dir).resolve()
    work = Path(workdir).resolve()
    if out == work or out.is_relative_to(work) or work.is_relative_to(out):
        raise ValueError('Animatic work and output directories must be separate')
    if out.exists():
        raise FileExistsError(out)
    board, _ = compile_animatic(plan, workdir=work, font_file=font_file, fps=fps)
    out.mkdir(parents=True, exist_ok=False)
    artifact = render_storyboard(storyboard=str(work/'storyboard.json'), assets=str(work/'assets.json'),
                                 out_dir=str(out), typography={'font_file': str(Path(font_file).resolve())},
                                 timeout_s=timeout_s, video_name='animatic.mp4').to_dict()
    record = {'label': LABEL, 'evidence_class': 'diagnostic_placeholder', 'accepted': False,
              'real_generation': False, 'visual_intent_realized': False, 'audio_intent_realized': False,
              'shot_count': len(board['shots']), 'artifact': artifact}
    (out/'animatic_report.json').write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding='utf-8')
    if not artifact.get('qc', {}).get('technical_pass'):
        raise RuntimeError('Animatic failed renderer technical QC; see animatic_report.json')
    return record
