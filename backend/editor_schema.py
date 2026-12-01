"""Server-side validation of the frontend-owned `unflat.editor/1` project (BE-016).

Mirrors Agent B's `validateProject` (frontend/src/editor-state.js) rule for rule, so the Backend never stores a
project the editor itself would reject, and adds the relations only the server can check: every media layer's
`assetId` is a registered asset of THIS project, and every mask's `parentClipId` names an existing non-mask layer.
Keep in step with editor-state.js (SHARED_CONTRACTS §14).
"""

from __future__ import annotations

import math
import re

from .store import APIError

LAYER_TYPES = ('video', 'image', 'audio', 'text', 'shape', 'semantic', 'mask')
AUDIO_ROLES = ('Original audio', 'Music', 'Voiceover')
COLOUR = re.compile(r'^#[0-9a-f]{6}$|^(black|white)$', re.I)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _fail(message):
    raise APIError('editor_schema', message)


def validate_editor_project(project, registered_asset_ids):
    if not isinstance(project, dict) or project.get('schema') != 'unflat.editor/1':
        _fail('Expected the frontend-owned unflat.editor/1 project')
    w, h, fps, layers = project.get('width'), project.get('height'), project.get('fps'), project.get('layers')
    if not (_int(w) and _int(h) and 16 <= w <= 1920 and 16 <= h <= 1920 and _num(fps) and 1 <= fps <= 60
            and isinstance(layers, list) and len(layers) <= 100):
        _fail('Invalid project')
    if not all(isinstance(layer, dict) for layer in layers):
        _fail('Invalid layer')
    timed = [layer for layer in layers if layer.get('type') != 'mask']
    if timed and all(_int(l.get('start')) and _int(l.get('duration')) for l in timed):
        if max(1, *[l['start'] + l['duration'] for l in timed]) > math.ceil(fps * 120):
            _fail('This editor supports films up to two minutes.')
    ids = set()
    for layer in layers:
        t = layer.get('type')
        if (layer.get('id') in ids or not isinstance(layer.get('id'), str) or t not in LAYER_TYPES
                or not _int(layer.get('start')) or layer['start'] < 0 or not _int(layer.get('in')) or layer['in'] < 0
                or not _int(layer.get('duration')) or layer['duration'] < 1):
            _fail('Invalid layer')
        ids.add(layer['id'])
        if t not in ('text', 'shape') and layer.get('assetId') not in registered_asset_ids:
            _fail('A source file is missing.')
        if not _num(layer.get('volume')) or not 0 <= layer['volume'] <= 1:
            _fail('Invalid volume')
        if t != 'audio':
            tr = layer.get('transform')
            if not isinstance(tr, dict) or not tr or not all(_num(v) for v in tr.values()) \
                    or not _num(tr.get('width')) or not _num(tr.get('height')) or tr['width'] <= 0 or tr['height'] <= 0:
                _fail('Invalid transform')
        if t in ('text', 'shape') and not COLOUR.match(str(layer.get('color') or '')):
            _fail('Invalid layer colour')
        if t == 'text' and (not isinstance(layer.get('text'), str) or len(layer['text']) > 4000
                            or not _num(layer.get('fontSize')) or not 8 <= layer['fontSize'] <= 300):
            _fail('Invalid caption')
        if layer.get('textBaseHeight') is not None and (not _num(layer['textBaseHeight']) or layer['textBaseHeight'] <= 0):
            _fail('Invalid caption size')
        if t == 'audio' and (layer.get('role') not in AUDIO_ROLES or any(
                layer.get(k) is not None and (not _int(layer[k]) or layer[k] < 0) for k in ('fadeIn', 'fadeOut'))):
            _fail('Invalid audio timing')
    clips = {l['id'] for l in layers if l.get('type') != 'mask'}
    for layer in layers:                                   # graph links: masks hang off an existing clip
        if layer.get('type') == 'mask' and layer.get('parentClipId') not in clips:
            _fail('Mask layer is not attached to an existing clip')
    duck = project.get('ducking')
    if duck and (not isinstance(duck, dict) or not _num(duck.get('duckDb')) or duck['duckDb'] > 0
                 or duck['duckDb'] < -60 or not _int(duck.get('ramp')) or duck['ramp'] < 0):
        _fail('Invalid music ducking')
    return True
