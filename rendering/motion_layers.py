"""Storyboard `motion_graphics`: parameter-bound transparent HyperFrames layers on the canonical timeline.

Storyboard entry: {id, template, params, start_s, duration_s, asset_id}. The asset is the transparent render made by
`rendering.motion_graphics.render`, registered with its `motion_graphic` record. Compilation recomputes the
parameter hash for the delivery canvas, fps and duration and refuses a render made from other parameters, so an
edited parameter can never be exported with stale pixels.
"""
from __future__ import annotations

from fractions import Fraction

from . import motion_graphics as mg
from .rational import fps_str, seconds_to_ticks, to_fraction

ENTRY_KEYS = {'id', 'template', 'params', 'start_s', 'duration_s', 'asset_id'}
MAX_LAYERS = 12
ALPHA_PREFIXES = ('yuva', 'rgba', 'bgra', 'argb', 'abgr', 'gbrap', 'ya')


def manifest_entry(meta: dict, asset_id: str) -> dict:
    """assets.json record for a render returned by motion_graphics.render."""
    return {'asset_id': asset_id, 'kind': 'video', 'uri': meta['uri'], 'sha256': meta['sha256'],
            'width': meta['width'], 'height': meta['height'], 'duration_s': meta['duration_s'],
            'motion_graphic': {k: meta[k] for k in ('schema', 'template', 'template_version', 'params',
                                                    'params_sha256', 'font_sha256', 'renderer')}}


def compile_motion_graphics(spec, assets, width, height, fps: Fraction, total: int, problems: list) -> list[dict]:
    if spec is None:
        return []
    if not isinstance(spec, list) or len(spec) > MAX_LAYERS:
        problems.append(f'motion_graphics must be a list of at most {MAX_LAYERS} layers')
        return []
    out, seen = [], set()
    for index, entry in enumerate(spec):
        where = f'motion_graphics[{index}]'
        if not isinstance(entry, dict) or set(entry) - ENTRY_KEYS or not ENTRY_KEYS - {'params'} <= set(entry):
            problems.append(f'{where}: needs exactly {sorted(ENTRY_KEYS)}')
            continue
        mid = entry['id']
        if not isinstance(mid, str) or not mid or mid in seen:
            problems.append(f'{where}: id must be a unique non-empty string')
            continue
        seen.add(mid)
        try:
            start_s, dur_s = to_fraction(entry['start_s']), to_fraction(entry['duration_s'])
        except Exception:  # noqa: BLE001
            problems.append(f'{where}: start_s/duration_s must be numbers')
            continue
        start, dur = seconds_to_ticks(start_s, fps), seconds_to_ticks(dur_s, fps)
        if start < 0 or dur < 1 or start + dur > total:
            problems.append(f'{where}: layer must lie inside the {total}-frame timeline')
            continue
        try:
            params = mg.normalise(entry['template'], entry.get('params') or {}, width=width, height=height,
                                  duration_s=float(dur_s))
        except mg.MotionGraphicError as exc:
            problems.append(f'{where}: {exc}')
            continue
        asset = assets.assets.get(entry['asset_id'])
        if asset is None or asset.kind != 'video':
            problems.append(f'{where}: asset {entry["asset_id"]!r} is not a registered video asset')
            continue
        record = asset.extra.get('motion_graphic') or {}
        digest = mg.params_sha256(entry['template'], params, width=width, height=height, fps=fps_str(fps),
                                  duration_s=float(dur_s), font_sha256=record.get('font_sha256'))
        if record.get('params_sha256') != digest:
            problems.append(f'{where}: render {asset.asset_id!r} was made from different parameters, canvas, fps '
                            'or duration; re-render the motion graphic before export')
            continue
        if not str(asset.extra.get('pix_fmt') or '').startswith(ALPHA_PREFIXES):
            problems.append(f'{where}: render {asset.asset_id!r} has no alpha plane ({asset.extra.get("pix_fmt")})')
            continue
        if (asset.width, asset.height) != (width, height):
            problems.append(f'{where}: render is {asset.width}x{asset.height}, canvas is {width}x{height}')
            continue
        if asset.duration is None or seconds_to_ticks(asset.duration, fps) < dur:
            problems.append(f'{where}: render is shorter than the layer')
            continue
        out.append({'id': mid, 'template': entry['template'], 'params': params, 'params_sha256': digest,
                    'start_tick': start, 'duration_ticks': dur,
                    'asset': {'asset_id': asset.asset_id, 'sha256': asset.sha256, 'uri': asset.uri,
                              'path': str(asset.path)}})
    return out


def append_motion_graph(timeline, args, graph, current, idx):
    """Overlay every motion layer, in order, at its exact frame window. Returns (label, next input index)."""
    from .tools import media_arg
    fps_s = timeline['fps']
    for n, item in enumerate(timeline.get('motion_graphics', [])):
        args += ['-i', media_arg(item['asset']['path'])]
        layer, joined = f'mg{n}', f'mgjoin{n}'
        graph.append(f'[{idx}:v:0]fps={fps_s},trim=end_frame={item["duration_ticks"]},setpts=PTS-STARTPTS,'
                     f'format=yuva444p,tpad=start={item["start_tick"]}:color=black@0,settb=AVTB[{layer}]')
        graph.append(f'{current}[{layer}]overlay=x=0:y=0:eof_action=pass:repeatlast=0:format=auto,'
                     f'format=yuv420p[{joined}]')
        current, idx = f'[{joined}]', idx + 1
    return current, idx


def occluders(timeline) -> list[dict]:
    """Conservative boxes for protected-region checks. product_reveal is excluded by design: it frames the product
    box it is given (corner marks on the border and a translucent gleam) rather than covering other content."""
    if not timeline.get('motion_graphics'):
        return []
    w, h = timeline['canvas']['width'], timeline['canvas']['height']
    boxes = []
    for item in timeline.get('motion_graphics', []):
        p, t = item['params'], item['template']
        if t in ('kinetic_title', 'lower_third'):
            lines = p['text'].count('\n') + 1
            band = round(p['size'] * h * 1.15 * lines + h * 0.05)
            x, bw = (round(w * 0.07), round(w * 0.7)) if t == 'lower_third' else (round(w * 0.07), round(w * 0.86))
            y = round(p['y_fraction'] * h - band / 2)
        elif t == 'beat_pulse':
            x, bw, band = round(w * 0.29), round(w * 0.42), round(h * 0.06)
            y = round(p['y_fraction'] * h - band)
        else:
            continue
        y = max(0, y)
        boxes.append({'id': item['id'], 'box_xywh': [x, y, bw, min(band, h - y)], 'start_tick': item['start_tick'],
                      'end_tick': item['start_tick'] + item['duration_ticks']})
    return boxes
