"""Phase 2 rhythm analysis: vendored upstream integrity and real (Bun + FFmpeg) analysis of generated audio.

The synthetic tracks have known ground truth; real-music accuracy was measured separately on annotated music
(K:/unflat-research/realmusic/validation_rows.json: HF steady & confidence >= 0.3 -> 9/26 accepted, mean F 0.716)
and is the reason analysis exposes confidence instead of a bare grid.
"""
import hashlib
import json
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest

from rendering.rhythm import metrics
from rendering.rhythm.vendor.openkatana import sfx

VENDOR = Path(__file__).resolve().parents[1] / 'rendering' / 'rhythm' / 'vendor'
needs_bun = pytest.mark.skipif(not shutil.which('bun') or not shutil.which('ffmpeg'), reason='Bun and FFmpeg required')


def test_vendored_upstream_bytes_match_pinned_provenance():
    manifest = json.loads((VENDOR / 'PROVENANCE.json').read_text(encoding='utf-8'))
    for package, info in manifest['packages'].items():
        assert len(info['commit']) == 40
        for name, digest in info['files'].items():
            assert hashlib.sha256((VENDOR / package / name).read_bytes()).hexdigest() == digest, (package, name)


def _write_wav(path, x, sr=44100):
    x = np.clip(x, -1, 1)
    with wave.open(str(path), 'wb') as f:
        f.setparams((2, 2, sr, 0, 'NONE', 'not compressed'))
        f.writeframes((np.repeat(x[:, None], 2, axis=1) * 32767).astype('<i2').tobytes())


def click_track(path, bpm=120.0, seconds=16.0, sr=44100, offset=0.25):
    n = int(seconds * sr); x = np.zeros(n); period = 60 / bpm; beats = []
    t, k = offset, 0
    while t < seconds - 0.1:
        i = int(t * sr); m = int(0.05 * sr)
        env = np.exp(-np.arange(m) / (0.008 * sr))
        tone = np.sin(2 * np.pi * (1500 if k % 4 == 0 else 1000) * np.arange(m) / sr)
        x[i:i + m] += env[:n - i] * tone[:n - i] * (0.9 if k % 4 == 0 else 0.6)
        kick = np.sin(2 * np.pi * 60 * np.arange(m) / sr) * np.exp(-np.arange(m) / (0.03 * sr))
        x[i:i + m] += 0.5 * kick[:n - i]
        beats.append(round(t, 4)); t += period; k += 1
    _write_wav(path, x, sr)
    return beats


@needs_bun
def test_hyperframes_beats_and_openkatana_energy_on_known_tempo(tmp_path):
    from rendering.rhythm.music import analyze_music
    ref = click_track(tmp_path / 'click.wav')
    a = analyze_music(tmp_path / 'click.wav', cache_dir=tmp_path / 'cache')
    assert a['steady_beat'] is True
    assert metrics.octave_label(a['tempo_bpm'], 120) == 'ok'
    assert metrics.f_measure(a['beats'], ref) >= 0.9
    assert a['source_sha256'] == hashlib.sha256((tmp_path / 'click.wav').read_bytes()).hexdigest()
    assert a['energy'] and a['sections'] and all(0 <= e['energy'] <= 1 for e in a['energy'])
    again = analyze_music(tmp_path / 'click.wav', cache_dir=tmp_path / 'cache')
    assert again == a


@needs_bun
def test_noise_is_reported_without_a_fabricated_beat_grid(tmp_path):
    from rendering.rhythm.music import analyze_music
    rng = np.random.default_rng(7)
    _write_wav(tmp_path / 'noise.wav', rng.standard_normal(44100 * 10) * 0.2)
    a = analyze_music(tmp_path / 'noise.wav')
    assert a['steady_beat'] is False


def test_openkatana_sfx_are_deterministic_and_licence_free(tmp_path):
    a = sfx.ensure(tmp_path, 'whoosh', 2)
    assert a.is_file() and sfx.generate('whoosh', 2).tobytes() == sfx.generate('whoosh', 2).tobytes()
