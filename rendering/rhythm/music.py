"""Music rhythm and energy analysis for rhythm-aware editing.

Beats, downbeats, meter and tempo come from HyperFrames' local signal analysis (vendored unmodified, run by Bun):
it was the most accurate tracker in the Phase 2.0 investigation and the only one that refuses beatless audio.
Musical energy, level sections, onsets, silence and loudness come from OpenKatana's audio_analysis (vendored
unmodified). OpenKatana's own beat grid is not used (defects OK-D1/OK-D2: confident grids on noise, octave errors).

The result is bound to the exact bytes analysed (SHA-256). An unsteady or absent beat is reported as such; callers
must not fabricate a beat grid from it.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .vendor.openkatana import audio_analysis as ok

SCHEMA = 'unflat.music_analysis/1'
HERE = Path(__file__).resolve().parent
ENTRY = HERE / 'hf_rhythm_entry.ts'
UPSTREAM = {'hyperframes': 'b0e785d0afdb7abf9c52ab3938f063410a7fe804',
            'openkatana': 'b9282bf0740a7df5b5a8862b5e289ef4cd642641'}
ENERGY_HOP_S = 0.1


class RhythmUnavailable(RuntimeError):
    """The rhythm runtime (Bun) or the audio could not be analysed; no beat grid is produced."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def bun_path() -> str:
    found = os.environ.get('UNFLAT_BUN') or shutil.which('bun')
    if not found:
        raise RhythmUnavailable('Bun is required for rhythm analysis (set UNFLAT_BUN or put bun on PATH)')
    return found


def quiet_env() -> dict:
    """Subprocess environment for upstream JS tools: no telemetry, no update checks."""
    env = dict(os.environ)
    env.update(HYPERFRAMES_NO_TELEMETRY='1', DO_NOT_TRACK='1', HYPERFRAMES_NO_UPDATE_CHECK='1')
    return env


def _probe_audio(path: Path, timeout: float) -> tuple[int, int, float]:
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                          'stream=sample_rate,channels:format=duration', '-of', 'json', str(path)],
                         capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    info = json.loads(out.stdout or '{}')
    streams = info.get('streams') or []
    if out.returncode or not streams:
        raise RhythmUnavailable(f'No audio stream in {path.name}')
    return int(streams[0]['sample_rate']), int(streams[0]['channels']), float(info['format']['duration'])


def hyperframes_rhythm(path: Path, *, timeout: float = 120) -> dict:
    """Decode at the native rate and layout (as HyperFrames' own CLI does) and run the vendored rhythm()."""
    rate, channels, _ = _probe_audio(path, timeout)
    with tempfile.TemporaryDirectory(prefix='unflat-rhythm-') as tmp:
        pcm = Path(tmp) / 'pcm.f32'
        dec = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(path), '-map', '0:a:0',
                              '-f', 'f32le', '-acodec', 'pcm_f32le', str(pcm)],
                             capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        if dec.returncode or not pcm.is_file() or not pcm.stat().st_size:
            raise RhythmUnavailable(f'Could not decode {path.name}: {dec.stderr[-300:]}')
        run = subprocess.run([bun_path(), str(ENTRY), str(pcm), str(rate), str(channels)], capture_output=True,
                             text=True, timeout=timeout, env=quiet_env(), cwd=str(HERE), stdin=subprocess.DEVNULL)
    if run.returncode:
        raise RhythmUnavailable(f'HyperFrames rhythm failed: {run.stderr[-500:]}')
    return json.loads(run.stdout)


def energy_curve(x: np.ndarray, hop_s: float = ENERGY_HOP_S) -> list[dict]:
    """Short-time RMS level (dB) and 0-1 energy on a fixed hop, from the same mono decode OpenKatana analyses."""
    win = max(1, int(hop_s * ok.SR))
    n = len(x) // win
    if not n:
        return []
    rms = np.sqrt(np.mean(x[:n * win].reshape(n, win) ** 2, axis=1))
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    lo, hi = np.percentile(db, 5), np.percentile(db, 99)
    norm = np.clip((db - lo) / max(hi - lo, 1e-6), 0, 1)
    return [{'t': round(i * hop_s, 3), 'db': round(float(db[i]), 2), 'energy': round(float(norm[i]), 3)} for i in range(n)]


def analyze_music(path, *, cache_dir=None, timeout: float = 180) -> dict:
    """Full analysis of one music file. Cached by content hash when `cache_dir` is given."""
    path = Path(path).resolve()
    sha = _sha256(path)
    cache = Path(cache_dir) / f'music-{sha[:24]}.json' if cache_dir else None
    if cache and cache.is_file():
        cached = json.loads(cache.read_text(encoding='utf-8'))
        if cached.get('source_sha256') == sha and cached.get('schema') == SCHEMA:
            return cached
    hf = hyperframes_rhythm(path, timeout=timeout)
    x = ok.decode(path)
    dur = len(x) / ok.SR
    mag = ok.spectrogram(x)
    full, _low, _detrended = ok.envelopes(mag)
    onsets = ok.peaks(full)
    strengths = np.array([o[1] for o in onsets]) if onsets else np.zeros(0)
    strong = [o for o in onsets if strengths.size and o[1] >= strengths.mean() + .5 * strengths.std()]
    beats = [round(float(b), 4) for b in hf['beats']]
    downbeats = [round(float(b), 4) for b in hf['downbeats']]
    steady = bool(beats) and (hf['confidence'] or 0) >= hf['steady_threshold']
    sections = ok.level_sections(x, beats, downbeats, strong, dur)
    result = {
        'schema': SCHEMA, 'source': path.name, 'source_sha256': sha, 'duration_s': round(dur, 4),
        'beats': beats, 'downbeats': downbeats, 'meter': hf['meter'], 'tempo_bpm': hf['tempo_bpm'],
        'tempo_curve': hf['tempo_curve'], 'beat_confidence': hf['confidence'], 'steady_beat': steady,
        'beat_reason': hf['reason'], 'downbeat_confidence': hf['downbeat_confidence'],
        'onsets': [round(o[0], 4) for o in onsets], 'strong_onsets': [round(o[0], 4) for o in strong],
        'sections': sections, 'silence': ok.silent_spans(x), 'loudness': ok.loudness(path, 0.0, None),
        'energy': energy_curve(x),
        'provenance': {'beats': 'hyperframes packages/core/src/audioRhythm.ts rhythm()',
                       'sections_energy_onsets': 'openkatana audio_analysis level_sections/envelopes/peaks/silent_spans',
                       'upstream_commits': UPSTREAM},
    }
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(result), encoding='utf-8')
    return result


def energy_at(analysis: dict, t0: float, t1: float) -> float:
    """Mean 0-1 musical energy over [t0, t1)."""
    vals = [e['energy'] for e in analysis['energy'] if t0 <= e['t'] < t1]
    return float(np.mean(vals)) if vals else 0.0
