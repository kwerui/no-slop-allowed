"""Deterministic local Foley and room tone, emitted as individual editable PCM stems."""
from array import array
from math import exp, pi, sin
from random import Random
import wave

# Frequency, percussive decay, smoothing, noise fraction.
MATERIAL = {'leather': (125, 4, .12, .80), 'cloth': (50, 4, .12, .95),
    'paper': (200, 7, .58, .95), 'step': (75, 10, .14, .45), 'metal': (770, 9, .6, .18),
    'wood': (180, 12, .20, .35), 'air': (40, 2, .03, .98), 'water': (280, 3, .25, .82),
    'room': (52, 0, .008, .98)}


def write_cue(path, cue, duration, seed):
    rate = 48000
    rng = Random(seed)
    hz, decay, smoothing, noise = MATERIAL[cue]
    count = int(rate * duration)
    samples = array('h')
    filtered = 0.0
    for i in range(count):
        t = i / rate
        filtered += smoothing * (rng.uniform(-1, 1) - filtered)
        envelope = min(1.0, t / .01, (duration - t) / .06) * exp(-decay * t)
        partials = .73 * sin(2 * pi * hz * t) + .27 * sin(2 * pi * hz * 1.71 * t)
        samples.append(int(11500 * envelope * (noise * filtered + (1 - noise) * partials)))
    import sys
    if sys.byteorder != 'little':
        samples.byteswap()
    with wave.open(str(path), 'wb') as track:
        track.setparams((1, 2, rate, count, 'NONE', 'not compressed'))
        track.writeframes(samples.tobytes())
