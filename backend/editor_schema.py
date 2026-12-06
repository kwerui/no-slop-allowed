"""Server-side validation of the frontend-owned `unflat.editor/1` project (BE-016, FE-015/FE-051).

Mirrors Agent B's `validateProject` (frontend/src/editor-state.js) rule for rule, so the Backend never stores a
project the editor itself would reject. Shared conformance: frontend/tests/fixtures/editor-validation-cases.json
runs against both validators (frontend/tests/editor-state.test.mjs, backend/tests/test_editor_conformance.py).

`assets` maps registered asset id -> {id, kind, duration, hasAudio} built by the server from ITS OWN records and
measurements (`asset_views`), never from the client. Keep in step with editor-state.js (SHARED_CONTRACTS §14).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping

from .store import APIError

LAYER_TYPES = ('video', 'image', 'audio', 'text', 'shape', 'semantic', 'mask', 'motion')
MOTION_TEMPLATES = ('kinetic_title', 'lower_third', 'product_reveal', 'beat_pulse')
EDITOR_TRANSITIONS = ('dip_black', 'dip_white', 'wipe_left', 'wipe_right')
AUDIO_ROLES = ('Original audio', 'Music', 'Voiceover')
COLOUR = re.compile(r'^#[0-9a-f]{6}$|^(black|white)$', re.I)
IDENTIFIER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$')
TRANSFORM_FIELDS = ('x', 'y', 'width', 'height', 'rotation')
SAFE_INT = 2 ** 53 - 1


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _safe(v):
    return _int(v) and -SAFE_INT <= v <= SAFE_INT


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _ident(v):
    return isinstance(v, str) and IDENTIFIER.fullmatch(v) is not None


def _fail(message):
    raise APIError('editor_schema', message)


def _duration(project):
    timed = [layer for layer in project['layers'] if layer.get('type') != 'mask']
    return max([1] + [l['start'] + l['duration'] for l in timed if _int(l.get('start')) and _int(l.get('duration'))])


def validate_editor_project(project, assets):
    if not isinstance(assets, Mapping):
        _fail('Validation needs the server asset map (id -> kind/duration/hasAudio)')
    if not isinstance(project, dict) or not _ident(project.get('id')):
        _fail('Invalid project identity or assets.')
    w, h, fps, layers = project.get('width'), project.get('height'), project.get('fps'), project.get('layers')
    if not (project.get('schema') == 'unflat.editor/1' and _int(w) and _int(h) and 16 <= w <= 1920
            and 16 <= h <= 1920 and _num(fps) and 1 <= fps <= 60 and isinstance(layers, list) and len(layers) <= 100):
        _fail('Invalid project')
    if not all(isinstance(layer, dict) for layer in layers):
        _fail('Invalid layer')
    if _duration(project) > math.ceil(fps * 120):
        _fail('This editor supports films up to two minutes.')
    ids = set()
    for layer in layers:
        t = layer.get('type')
        if (not _ident(layer.get('id')) or layer['id'] in ids or t not in LAYER_TYPES
                or not _safe(layer.get('start')) or layer['start'] < 0 or not _safe(layer.get('in')) or layer['in'] < 0
                or not _safe(layer.get('duration')) or layer['duration'] < 1):
            _fail('Invalid layer')
        ids.add(layer['id'])
        if not isinstance(layer.get('visible'), bool) or not isinstance(layer.get('locked'), bool) \
                or layer.get('loop') is not None and not isinstance(layer['loop'], bool):
            _fail('Invalid layer flags.')
        fade = layer.get('opacityFadeIn')
        if fade is not None and (not _safe(fade) or fade < 0 or fade > layer['duration'] or fade == 1):
            _fail('Invalid frame-based visual fade.')
        if t not in ('text', 'shape'):
            aid = layer.get('assetId')
            if not _ident(aid) or aid not in assets:
                _fail('A source file is missing.')
            source = assets[aid]
            if not isinstance(source, Mapping) or source.get('id') != aid:
                _fail('Source identity does not match the asset map.')
            kind = source.get('kind')
            compatible = (kind == 'audio' or kind == 'video' and source.get('hasAudio') is True) if t == 'audio' \
                else kind == 'image' if t == 'image' else kind == 'video'
            if not compatible:
                _fail('Layer type does not match its source media.')
            if t == 'motion':
                params = layer.get('params')
                if (layer['in'] != 0 or layer.get('loop') or layer.get('freezeTail')
                        or layer.get('template') not in MOTION_TEMPLATES or not isinstance(params, dict)
                        or len(json.dumps(params, separators=(',', ':'), ensure_ascii=False)) > 16384):
                    _fail('Invalid motion graphic.')
            elif t not in ('image', 'mask'):
                d, hold = source.get('duration'), layer.get('freezeTail')
                hold = 0 if hold is None else hold
                frames = math.floor(d * fps + 1e-6) if _num(d) else None
                if (not _num(d) or d <= 0 or not _safe(frames) or not _safe(hold) or hold < 0
                        or hold >= layer['duration'] or layer['in'] >= frames
                        or not layer.get('loop') and layer['in'] + layer['duration'] - hold > frames):
                    _fail('The layer interval exceeds its verified source.')
        tr_in = layer.get('transitionIn')
        if tr_in is not None and (not isinstance(tr_in, dict) or set(tr_in) != {'type', 'duration'}
                                  or tr_in['type'] not in EDITOR_TRANSITIONS or not _safe(tr_in['duration'])
                                  or not 2 <= tr_in['duration'] <= layer['duration'] or layer.get('opacityFadeIn')
                                  or t in ('audio', 'text', 'mask')):
            _fail('Invalid transition.')
        if not _num(layer.get('volume')) or not 0 <= layer['volume'] <= 1:
            _fail('Invalid volume')
        if t != 'audio':
            tr, limit = layer.get('transform'), max(w, h) * 16
            if (not isinstance(tr, dict) or not all(_num(tr.get(k)) for k in TRANSFORM_FIELDS)
                    or set(tr) - set(TRANSFORM_FIELDS) or tr['width'] <= 0 or tr['height'] <= 0
                    or tr['width'] > limit or tr['height'] > limit or abs(tr['x']) > limit or abs(tr['y']) > limit
                    or abs(tr['rotation']) > 360):
                _fail('Invalid transform')
        if t in ('text', 'shape') and not COLOUR.match(str(layer.get('color') or '')):
            _fail('Invalid layer colour')
        if t == 'text' and (not isinstance(layer.get('text'), str) or len(layer['text']) > 4000
                            or not _num(layer.get('fontSize')) or not 8 <= layer['fontSize'] <= 300):
            _fail('Invalid caption')
        if 'environmental_text' in layer:
            from rendering.environmental import validate_surfaces
            from rendering.errors import CompileError
            if t != 'video':
                _fail('Environmental text requires a video layer.')
            try:
                validate_surfaces(layer['environmental_text'], asset_sha=source.get('sha256'))
            except CompileError as error:
                _fail(str(error))
        if layer.get('textBaseHeight') is not None and (not _num(layer['textBaseHeight']) or layer['textBaseHeight'] <= 0):
            _fail('Invalid caption size')
        if layer.get('sourceRole') == 'foreground' and (t != 'audio' or layer.get('role') != 'Original audio'
                or not layer.get('linkedGroupId') or layer.get('loop') or layer.get('freezeTail')):
            _fail('Foreground sound must stay linked to its video.')
        if layer.get('pan') is not None and (t != 'audio' or not _num(layer['pan']) or not -1 <= layer['pan'] <= 1):
            _fail('Invalid audio pan')
        if t == 'audio' and (layer.get('role') not in AUDIO_ROLES or any(
                layer.get(k) is not None and (not _int(layer[k]) or layer[k] < 0) for k in ('fadeIn', 'fadeOut'))):
            _fail('Invalid audio timing')
    by_id = {l['id']: l for l in layers}
    for layer in layers:                                   # graph links: masks hang off an existing video clip
        if layer.get('type') == 'mask':
            parent = by_id.get(layer.get('parentClipId'))
            if not _ident(layer.get('maskId')) or not parent or parent.get('type') != 'video' \
                    or parent.get('assetId') != layer.get('assetId'):
                _fail('Attached mask has an invalid parent or source.')
    groups = {}
    for layer in layers:
        if layer.get('linkedGroupId') is not None:
            if not _ident(layer['linkedGroupId']):
                _fail('Invalid linked group.')
            groups.setdefault(layer['linkedGroupId'], []).append(layer)
    for group in groups.values():
        video = next((layer for layer in group if layer.get('type') == 'video'), None)
        audio = next((layer for layer in group if layer.get('type') == 'audio'
                      and layer.get('role') == 'Original audio'), None)
        source = audio.get('assetId') if audio else None
        if audio and audio.get('sourceRole') == 'foreground':
            source = audio.get('sourceVideoAssetId') or source
        if (len(group) != 2 or not video or not audio or source != video.get('assetId')
                or any((audio.get(k) or 0) != (video.get(k) or 0)
                       for k in ('start', 'in', 'duration', 'loop', 'freezeTail'))):
            _fail('Linked original audio must retain its source and video clock.')
    duck = project.get('ducking')
    if duck and (not isinstance(duck, dict) or not _num(duck.get('duckDb')) or duck['duckDb'] > 0
                 or duck['duckDb'] < -60 or not _int(duck.get('ramp')) or duck['ramp'] < 0):
        _fail('Invalid music ducking')
    return True


def _float(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def asset_views(store, project_id, referenced, *, measure=None):
    """Server-side asset map for validation: kind from the verified MIME type, duration/audio from the asset's
    own metadata or, when absent, a bounded ffprobe of the stored bytes. Unreferenced assets are not probed."""
    if measure is None:
        from .adapters import media_info as measure
    views = {}
    for record in store.assets(project_id):
        aid, kind = record['id'], (record.get('mime') or '').split('/')[0]
        if aid not in referenced or kind not in ('image', 'video', 'audio'):
            views[aid] = {'id': aid, 'kind': kind}
            continue
        meta = record.get('metadata') or {}
        duration, has_audio = _float(meta.get('duration_s', meta.get('duration'))), meta.get('has_audio')
        if kind != 'image' and (duration is None or has_audio is None):
            info = measure(store.asset_path(project_id, aid))
            duration, has_audio = _float(info.get('duration_s')), info.get('has_audio')
        views[aid] = {'id': aid, 'kind': kind, 'sha256': record.get('sha256'), 'duration': 5 if kind == 'image' else duration,
                      'hasAudio': has_audio is True}
    return views
