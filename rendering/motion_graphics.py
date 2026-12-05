"""Editable motion graphics rendered by HyperFrames into transparent video layers.

A motion graphic is *parameters*, not pixels: {template, params} plus timing. The transparent ProRes 4444 render is a
derived cache bound to `params_sha256` (template, template version, params, canvas, fps, duration). Changing a
parameter in the editor invalidates the cache; native export re-renders from parameters instead of reusing stale
pixels. Exact text is a parameter and is written with textContent, never interpreted as markup.

HyperFrames (pinned source, K:/unflat-research/hyperframes @ b0e785d) is run under Node with tsx in its documented
source mode. Bun cannot drive Chrome over Puppeteer's pipe on Windows (see docs/recovery/LEAD_RECOVERY_LEDGER.md).
GSAP 3.14.2 (standard no-charge licence) is copied from that pinned install into each composition at render time.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

SCHEMA = 'unflat.motion_graphic/1'
TEMPLATE_VERSION = 6     # 6: transform-only luxury tracking; brand family only with its @font-face (HyperFrames lint)
HYPERFRAMES_COMMIT = 'b0e785d0afdb7abf9c52ab3938f063410a7fe804'
STYLES = ('luxury', 'energetic', 'cinematic')
COLOUR = re.compile(r'^#[0-9a-fA-F]{6}$')


class MotionGraphicError(ValueError):
    pass


# --------------------------------------------------------------------------------------------- parameter contracts
def _text(v, name, limit=120):
    if not isinstance(v, str) or not v.strip() or len(v) > limit or any(ord(c) < 32 and c != '\n' for c in v):
        raise MotionGraphicError(f'{name}: exact text of 1..{limit} printable characters required')
    return v


def _colour(v, name):
    if not isinstance(v, str) or not COLOUR.fullmatch(v):
        raise MotionGraphicError(f'{name}: #RRGGBB required')
    return v.lower()


def _beats(v, duration):
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > 256 or any(not isinstance(t, (int, float)) or not 0 <= t <= duration for t in v):
        raise MotionGraphicError('beats: up to 256 times inside the layer, in seconds from the layer start')
    return [round(float(t), 4) for t in sorted(v)]


def _box(v, w, h):
    if not isinstance(v, list) or len(v) != 4 or any(not isinstance(x, (int, float)) for x in v):
        raise MotionGraphicError('box_xywh: four canvas numbers required')
    x, y, bw, bh = v
    if bw < 8 or bh < 8 or x < 0 or y < 0 or x + bw > w or y + bh > h:
        raise MotionGraphicError('box_xywh must lie inside the canvas')
    return [round(float(t), 2) for t in v]


TEMPLATES = {
    'kinetic_title': {'text': True, 'fields': {'text', 'style', 'color', 'accent', 'beats', 'y_fraction', 'size'}},
    'lower_third': {'text': True, 'fields': {'text', 'style', 'color', 'accent', 'y_fraction', 'size'}},
    'product_reveal': {'text': False, 'fields': {'style', 'accent', 'box_xywh', 'beats'}},
    'beat_pulse': {'text': False, 'fields': {'style', 'accent', 'beats', 'energy', 'y_fraction'}},
}


def normalise(template: str, params: dict, *, width: int, height: int, duration_s: float) -> dict:
    """Validate and canonicalise parameters. Unknown fields are rejected, not ignored."""
    if template not in TEMPLATES:
        raise MotionGraphicError(f'unknown template {template!r} (have {", ".join(TEMPLATES)})')
    if not isinstance(params, dict) or set(params) - TEMPLATES[template]['fields']:
        raise MotionGraphicError(f'{template}: unsupported parameter(s) {sorted(set(params or {}) - TEMPLATES[template]["fields"])}')
    style = params.get('style', 'luxury')
    if style not in STYLES:
        raise MotionGraphicError(f'style must be one of {STYLES}')
    out = {'style': style, 'accent': _colour(params.get('accent', '#d8b46a'), 'accent')}
    if TEMPLATES[template]['text']:
        out['text'] = _text(params.get('text'), 'text')
        out['color'] = _colour(params.get('color', '#ffffff'), 'color')
        size = params.get('size', 0.075)
        if not isinstance(size, (int, float)) or not 0.02 <= size <= 0.2:
            raise MotionGraphicError('size: fraction of canvas height in [0.02, 0.2]')
        out['size'] = round(float(size), 4)
    if 'y_fraction' in TEMPLATES[template]['fields']:
        y = params.get('y_fraction', {'lower_third': 0.82, 'beat_pulse': 0.9}.get(template, 0.5))
        if not isinstance(y, (int, float)) or not 0.08 <= y <= 0.92:
            raise MotionGraphicError('y_fraction must be in [0.08, 0.92]')
        out['y_fraction'] = round(float(y), 4)
    if 'beats' in TEMPLATES[template]['fields']:
        out['beats'] = _beats(params.get('beats'), duration_s)
    if template == 'beat_pulse':
        energy = params.get('energy', [])
        if not isinstance(energy, list) or len(energy) > 600 or any(
                not isinstance(e, list) or len(e) != 2 or not 0 <= e[1] <= 1 for e in energy):
            raise MotionGraphicError('energy: [[t, 0..1], ...] up to 600 points')
        out['energy'] = [[round(float(t), 3), round(float(e), 3)] for t, e in energy]
        if not out['beats']:
            raise MotionGraphicError('beat_pulse needs beat times from the music analysis')
    if template == 'product_reveal':
        out['box_xywh'] = _box(params.get('box_xywh'), width, height)
    return out


def params_sha256(template: str, params: dict, *, width: int, height: int, fps: str, duration_s: float,
                  font_sha256: str | None = None) -> str:
    # The font is part of the layer's identity: the same copy set in another face is a different render.
    body = {'schema': SCHEMA, 'template': template, 'template_version': TEMPLATE_VERSION, 'params': params,
            'width': width, 'height': height, 'fps': str(Fraction(str(fps))), 'duration_s': round(float(duration_s), 6),
            'hyperframes': HYPERFRAMES_COMMIT, 'font_sha256': font_sha256}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


# ------------------------------------------------------------------------------------------------- composition
_STYLE_CSS = {
    'luxury': {'family': 'UnflatBrand, Georgia, serif', 'weight': 500, 'tracking': '0.14em', 'case': 'none'},
    'energetic': {'family': 'UnflatBrand, Arial Black, Arial, sans-serif', 'weight': 800, 'tracking': '0.01em',
                  'case': 'uppercase'},
    'cinematic': {'family': 'UnflatBrand, Georgia, serif', 'weight': 400, 'tracking': '0.22em', 'case': 'uppercase'},
}

_SCRIPT = r"""
const P = __PARAMS__; const T = __TEMPLATE__; const D = __DURATION__; const W = __W__; const H = __H__;
const root = document.getElementById('stage');
const tl = gsap.timeline({paused: true});
function fit(el, maxW) { let s = parseFloat(getComputedStyle(el).fontSize);
  while (el.getBoundingClientRect().width > maxW && s > 8) { s *= 0.96; el.style.fontSize = s + 'px'; } }
function words(el, text) { const out = []; text.split('\n').forEach((line, li) => {
  if (li) el.appendChild(document.createElement('br'));
  line.split(' ').forEach((w, wi) => { if (wi) el.appendChild(document.createTextNode(' '));
    const s = document.createElement('span'); s.className = 'w'; s.textContent = w; el.appendChild(s); out.push(s); }); });
  return out; }
const exitAt = Math.max(0.2, D - (P.style === 'energetic' ? 0.25 : 0.6));
if (T === 'kinetic_title' || T === 'lower_third') {
  const box = document.createElement('div'); box.className = 'title ' + P.style; root.appendChild(box);
  const inner = document.createElement('span'); inner.className = 'inner'; box.appendChild(inner);
  box.style.color = P.color; box.style.fontSize = (P.size * H) + 'px';
  if (T === 'lower_third') { box.style.left = (W * 0.07) + 'px'; box.style.textAlign = 'left'; }
  const ws = words(inner, P.text); fit(inner, W * (T === 'lower_third' ? 0.7 : 0.86));
  box.style.top = (P.y_fraction * H - box.offsetHeight / 2) + 'px';
  const r = inner.getBoundingClientRect();
  const bar = document.createElement('div'); bar.className = 'bar'; bar.style.background = P.accent; root.appendChild(bar);
  const bw = T === 'lower_third' ? r.width : r.width * 0.5;
  bar.style.left = (T === 'lower_third' ? r.left : (W - bw) / 2) + 'px'; bar.style.width = bw + 'px';
  bar.style.top = (r.bottom + H * 0.035) + 'px'; bar.style.height = Math.max(2, H * 0.004) + 'px';
  if (P.style === 'luxury') {
    // Tracking settles as a transform (word x spread), never as letterSpacing: layout properties snap to device
    // pixels and stutter under HyperFrames' seek-by-frame capture (gsap_non_transform_motion).
    const mid = (ws.length - 1) / 2, spread = P.size * H * 0.9;
    tl.fromTo(ws, {x: (i) => (i - mid) * spread}, {x: 0, duration: Math.min(2.2, D * 0.6), ease: 'power3.out'}, 0);
    tl.fromTo(ws, {opacity: 0, y: H * 0.02}, {opacity: 1, y: 0, duration: 0.9, ease: 'power2.out', stagger: 0.14}, 0.1);
    tl.fromTo(bar, {scaleX: 0}, {scaleX: 1, duration: 1.1, ease: 'power3.inOut', transformOrigin: '50% 50%'}, 0.5);
  } else if (P.style === 'energetic') {
    const at = (i) => (P.beats && P.beats.length > i) ? P.beats[i] : 0.08 * i;
    ws.forEach((w, i) => tl.fromTo(w, {opacity: 0, scale: 1.6, y: -H * 0.01}, {opacity: 1, scale: 1, y: 0, duration: 0.18, ease: 'back.out(2.2)'}, at(i)));
    tl.fromTo(bar, {scaleX: 0}, {scaleX: 1, duration: 0.22, ease: 'power4.out', transformOrigin: '0% 50%'}, at(0));
    (P.beats || []).slice(ws.length).forEach(b => { if (b < exitAt) tl.fromTo(inner, {scale: 1.06}, {scale: 1, duration: 0.2, ease: 'power2.out'}, b); });
  } else {
    tl.fromTo(box, {opacity: 0, scale: 1.0}, {opacity: 1, duration: 1.2, ease: 'power1.inOut'}, 0);
    tl.fromTo(inner, {scale: 1.0}, {scale: 1.045, duration: D, ease: 'none'}, 0);
    tl.fromTo(bar, {scaleX: 0, opacity: 0.0}, {scaleX: 1, opacity: 0.85, duration: 1.4, ease: 'power2.out', transformOrigin: '50% 50%'}, 0.6);
  }
  tl.to([box, bar], {opacity: 0, duration: D - exitAt, ease: 'power1.in'}, exitAt);
}
if (T === 'product_reveal') {
  const [x, y, bw, bh] = P.box_xywh; const L = Math.min(bw, bh) * 0.18; const th = Math.max(2, H * 0.004);
  const mk = (l, t, w, h, o) => { const d = document.createElement('div'); d.className = 'line';
    Object.assign(d.style, {left: l + 'px', top: t + 'px', width: w + 'px', height: h + 'px', background: P.accent, transformOrigin: o}); root.appendChild(d); return d; };
  const lines = [mk(x, y, L, th, '0 0'), mk(x, y, th, L, '0 0'), mk(x + bw - L, y, L, th, '100% 0'), mk(x + bw - th, y, th, L, '0 0'),
    mk(x, y + bh - th, L, th, '0 0'), mk(x, y + bh - L, th, L, '0 100%'), mk(x + bw - L, y + bh - th, L, th, '100% 0'), mk(x + bw - th, y + bh - L, th, L, '0 100%')];
  const clip = document.createElement('div'); clip.className = 'clipbox';
  Object.assign(clip.style, {left: x + 'px', top: y + 'px', width: bw + 'px', height: bh + 'px'}); root.appendChild(clip);
  const sweep = document.createElement('div'); sweep.className = 'sweep'; clip.appendChild(sweep);
  const t0 = (P.beats && P.beats.length) ? P.beats[0] : 0.15;
  tl.fromTo(lines, {scale: 0, opacity: 0}, {scale: 1, opacity: 1, duration: P.style === 'energetic' ? 0.18 : 0.6, ease: 'power3.out', stagger: 0.03}, t0);
  tl.fromTo(sweep, {xPercent: -160}, {xPercent: 330, duration: P.style === 'energetic' ? 0.45 : 1.3, ease: 'power2.inOut'}, t0 + 0.15);
  tl.to(lines, {opacity: 0, duration: 0.4}, Math.max(t0 + 0.8, D - 0.5));
}
if (T === 'beat_pulse') {
  const n = 24, gap = W * 0.006, bw = (W * 0.42 - gap * (n - 1)) / n, base = P.y_fraction * H;
  const bars = [];
  for (let i = 0; i < n; i++) { const b = document.createElement('div'); b.className = 'pulse';
    Object.assign(b.style, {left: (W * 0.29 + i * (bw + gap)) + 'px', top: (base - H * 0.06) + 'px', width: bw + 'px', height: (H * 0.06) + 'px', background: P.accent}); root.appendChild(b); bars.push(b); }
  const energyAt = t => { let e = 0.4; for (const [tt, v] of (P.energy || [])) { if (tt <= t) e = v; else break; } return e; };
  tl.set(bars, {scaleY: 0.08, transformOrigin: '50% 100%', opacity: 0.85}, 0);
  P.beats.forEach(b => { const e = energyAt(b);
    bars.forEach((bar, i) => { const shape = 0.35 + 0.65 * Math.abs(Math.sin((i + 1) * 1.7 + b * 3.1));
      tl.to(bar, {scaleY: Math.max(0.08, e * shape), duration: 0.06, ease: 'power4.out'}, b);
      tl.to(bar, {scaleY: 0.08, duration: 0.32, ease: 'power2.in'}, b + 0.06); }); });
}
window.__timelines['main'] = tl; tl.seek(0);
"""

_CSS = """*{margin:0;padding:0;box-sizing:border-box}
html,body{width:__W__px;height:__H__px;overflow:hidden;background:transparent}
#stage{position:relative;width:__W__px;height:__H__px}
__FONTFACE__
.title{position:absolute;left:0;right:0;text-align:center;line-height:1.15;white-space:pre;
  font-family:__FAMILY__;font-weight:__WEIGHT__;letter-spacing:__TRACKING__;text-transform:__CASE__}
.title .inner{display:inline-block}
.title .w{display:inline-block;will-change:transform,opacity}
.bar,.line,.pulse{position:absolute}
.clipbox{position:absolute;overflow:hidden}
.sweep{position:absolute;top:-20%;left:0;width:35%;height:140%;transform:skewX(-18deg);
  background:linear-gradient(90deg,rgba(255,255,255,0),rgba(255,255,255,.38),rgba(255,255,255,0))}
"""


def composition_html(template, params, *, width, height, duration_s, font_name=None):
    style = _STYLE_CSS[params['style']]
    face = f"@font-face{{font-family:UnflatBrand;src:url('{font_name}')}}" if font_name else ''
    # name the brand family only when its @font-face is present (otherwise HyperFrames cannot resolve it)
    family = style['family'] if font_name else style['family'].replace('UnflatBrand, ', '')
    css = (_CSS.replace('__W__', str(width)).replace('__H__', str(height)).replace('__FONTFACE__', face)
           .replace('__FAMILY__', family).replace('__WEIGHT__', str(style['weight']))
           .replace('__TRACKING__', style['tracking']).replace('__CASE__', style['case']))
    payload = json.dumps(params, ensure_ascii=True).replace('</', '<\\/')
    script = (_SCRIPT.replace('__PARAMS__', payload).replace('__TEMPLATE__', json.dumps(template))
              .replace('__DURATION__', repr(float(duration_s))).replace('__W__', str(width)).replace('__H__', str(height)))
    return ('<!doctype html><html lang="en"><head><meta charset="UTF-8" />'
            f'<meta name="viewport" content="width={width}, height={height}" />'
            '<script src="gsap.min.js"></script>'
            f'<style>{css}</style></head><body>'
            f'<div id="stage" data-composition-id="main" data-start="0" data-duration="{duration_s:.6f}" '
            f'data-width="{width}" data-height="{height}"></div>'
            f'<script>{script}</script></body></html>')


# ------------------------------------------------------------------------------------------------ HyperFrames run
def hyperframes_dir() -> Path:
    return Path(os.environ.get('UNFLAT_HYPERFRAMES_DIR', 'K:/unflat-research/hyperframes'))


def browser_path() -> str | None:
    if os.environ.get('HYPERFRAMES_BROWSER_PATH'):
        return os.environ['HYPERFRAMES_BROWSER_PATH']
    for p in (r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files\Google\Chrome\Application\chrome.exe'):
        if Path(p).is_file():
            return p
    return None


def available() -> tuple[bool, str]:
    root = hyperframes_dir()
    cli = root / 'packages' / 'cli' / 'src' / 'cli.ts'
    if not cli.is_file():
        return False, f'HyperFrames source not found at {root}'
    if not shutil.which('node'):
        return False, 'Node is required to run HyperFrames'
    if not (root / 'packages' / 'cli' / 'node_modules' / 'gsap-3.14.2' / 'dist' / 'gsap.min.js').is_file():
        return False, 'pinned GSAP runtime missing from the HyperFrames install'
    if not browser_path():
        return False, 'Chrome not found (set HYPERFRAMES_BROWSER_PATH)'
    return True, 'ok'


#: HyperFrames' capture no-progress budget (its default is 300 s per attempt, retried). A stalled capture then
#: surfaces as an explicit failure in about a minute per attempt instead of holding the job for many minutes.
CAPTURE_STALL_MS = '60000'


def _env():
    env = dict(os.environ)
    env.update(HYPERFRAMES_NO_TELEMETRY='1', DO_NOT_TRACK='1', HYPERFRAMES_NO_UPDATE_CHECK='1',
               NODE_OPTIONS='--conditions=bun', HYPERFRAMES_BROWSER_PATH=browser_path() or '')
    env.setdefault('HF_DE_STALL_MS', CAPTURE_STALL_MS)
    return env


def _run_tree(cmd, *, cwd, timeout):
    """Run the renderer; on timeout stop the WHOLE process tree (node and its headless Chrome) and return
    (None, output). Returns (returncode, combined output) otherwise."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                            creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
                            start_new_session=os.name != 'nt')
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out or ''
    except subprocess.TimeoutExpired:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True, timeout=60)
        else:
            import signal
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate(timeout=60)
        return None, out or ''


def render(template: str, params: dict, *, width: int, height: int, fps: str, duration_s: float, cache_dir,
           font_file=None, timeout: float = 600) -> dict:
    """Render (or reuse) the transparent layer for these exact parameters. Returns an assets.json-ready record."""
    params = normalise(template, params, width=width, height=height, duration_s=duration_s)
    font_sha256 = _sha(font_file) if font_file and TEMPLATES[template]['text'] else None
    digest = params_sha256(template, params, width=width, height=height, fps=fps, duration_s=duration_s,
                           font_sha256=font_sha256)
    cache_dir = Path(cache_dir)
    out = cache_dir / f'mg-{digest[:24]}.mov'
    meta_path = out.with_suffix('.json')
    if out.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        if meta.get('params_sha256') == digest and meta.get('sha256') == _sha(out):
            return meta
    ok, why = available()
    if not ok:
        raise MotionGraphicError('HyperFrames unavailable: ' + why)
    cache_dir.mkdir(parents=True, exist_ok=True)
    root = hyperframes_dir()
    with tempfile.TemporaryDirectory(prefix='unflat-mg-', dir=cache_dir) as tmp:
        comp = Path(tmp) / 'comp'
        comp.mkdir()
        shutil.copyfile(root / 'packages' / 'cli' / 'node_modules' / 'gsap-3.14.2' / 'dist' / 'gsap.min.js',
                        comp / 'gsap.min.js')
        font_name = None
        if font_file and TEMPLATES[template]['text']:
            font_name = 'brand' + Path(font_file).suffix.lower()
            shutil.copyfile(font_file, comp / font_name)
        (comp / 'index.html').write_text(composition_html(template, params, width=width, height=height,
                                                          duration_s=duration_s, font_name=font_name), encoding='utf-8')
        partial = Path(tmp) / 'out.mov'
        num, _, den = str(fps).partition('/')
        rate = str(round(int(num) / int(den or 1), 3)).rstrip('0').rstrip('.')
        cmd = ['node', '--import', 'tsx', 'src/cli.ts', 'render', str(comp), '--format', 'mov', '--output',
               str(partial), '--fps', rate, '--quality', 'high']
        returncode, output = _run_tree(cmd, cwd=root / 'packages' / 'cli', timeout=timeout)
        if returncode is None:
            raise MotionGraphicError(f'HyperFrames render timed out after {timeout:.0f}s (capture stalled); the renderer '
                                     'process tree was stopped and no layer was produced')
        if returncode or not partial.is_file():
            tail = '\n'.join(output.splitlines()[-25:])
            raise MotionGraphicError(f'HyperFrames render failed ({returncode}): {tail}')
        probe = _probe(partial)
        if not probe['alpha']:
            raise MotionGraphicError(f'HyperFrames output has no alpha plane ({probe["pix_fmt"]})')
        os.replace(partial, out)
    meta = {'schema': SCHEMA, 'template': template, 'template_version': TEMPLATE_VERSION, 'params': params,
            'params_sha256': digest, 'font_sha256': font_sha256, 'width': width, 'height': height, 'fps': str(fps), 'duration_s': duration_s,
            'uri': str(out), 'sha256': _sha(out), 'pix_fmt': _probe(out)['pix_fmt'],
            'renderer': {'name': 'hyperframes', 'commit': HYPERFRAMES_COMMIT, 'runtime': 'node+tsx source mode',
                         'gsap': '3.14.2 (standard no-charge licence)'}}
    meta_path.write_text(json.dumps(meta, indent=2), encoding='utf-8')
    return meta


def _sha(path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _probe(path) -> dict:
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=pix_fmt,width,height,nb_frames', '-of', 'json', str(path)],
                         capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    s = (json.loads(out.stdout or '{}').get('streams') or [{}])[0]
    pix = s.get('pix_fmt') or ''
    return {'pix_fmt': pix, 'alpha': pix.startswith(('yuva', 'rgba', 'bgra', 'argb', 'gbrap', 'ya'))}
