"""Offline fixtures and conservative metadata inspection; no media libraries required."""

import hashlib
import json
import math
import shutil
import struct
import subprocess
import wave
import zlib
from fractions import Fraction
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def png_fixture(path, key, width, height):
    color = bytes.fromhex(key[:6])
    def chunk(kind, content):
        return struct.pack('>I', len(content)) + kind + content + struct.pack('>I', zlib.crc32(kind + content))
    # A stripe makes this recognisable as a test card, not a generated product image.
    rows = b''.join(b'\0' + (color if y < height * 3 // 4 else b'\xff\x00\xff') * width for y in range(height))
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def wav_fixture(path, duration_s, tone_hz=0):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        if tone_hz:
            if not isinstance(tone_hz, (int, float)) or not math.isfinite(tone_hz) or not 20 <= tone_hz <= 3000:
                raise ValueError('Fixture tone frequency must be between 20 and 3000 Hz')
            samples = (struct.pack('<h', round(3000 * math.sin(2 * math.pi * tone_hz * i / 8000)))
                       for i in range(round(duration_s * 8000)))
            stream.writeframes(b''.join(samples))
        else:
            stream.writeframes(b'\0\0' * round(duration_s * 8000))


def avi_fixture(path, key, duration_s):
    """Tiny uncompressed RGB AVI, fixed 32x32 at 2 fps, useful without FFmpeg."""
    width = height = 32
    fps = 2
    frames = max(1, round(duration_s * fps))
    frame_bytes = width * height * 3
    def chunk(tag, value):
        return tag + struct.pack('<I', len(value)) + value + (b'\0' if len(value) % 2 else b'')
    def listing(tag, value):
        return chunk(b'LIST', tag + value)
    avih = struct.pack('<14I', 1000000 // fps, frame_bytes * fps, 0, 0x10, frames, 0, 1, frame_bytes, width, height, 0, 0, 0, 0)
    strh = struct.pack('<4s4sIHH8I4h', b'vids', b'DIB ', 0, 0, 0, 0, 1, fps, 0, frames, frame_bytes, 0xffffffff, 0, 0, 0, width, height)
    strf = struct.pack('<IiiHHIIiiII', 40, width, height, 1, 24, 0, frame_bytes, 0, 0, 0, 0)
    header = listing(b'hdrl', chunk(b'avih', avih) + listing(b'strl', chunk(b'strh', strh) + chunk(b'strf', strf)))
    data, index, offset = [], [], 4
    base = bytes.fromhex(key[:6])
    for i in range(frames):
        pixels = bytes((base[0], base[1], (base[2] + i * 13) % 256)) * (width * height)
        frame = chunk(b'00db', pixels)
        data.append(frame)
        index.append(struct.pack('<4sIII', b'00db', 0x10, offset, len(pixels)))
        offset += len(frame)
    payload = b'AVI ' + header + listing(b'movi', b''.join(data)) + chunk(b'idx1', b''.join(index))
    Path(path).write_bytes(chunk(b'RIFF', payload))


def metadata(path):
    """Unknown metadata is null; never use requested dimensions as observations."""
    path = Path(path)
    result = dict(width=None, height=None, fps=None, duration_s=None)
    with path.open('rb') as stream:
        head = stream.read(256)
    if head.startswith(b'\x89PNG\r\n\x1a\n') and len(head) >= 24:
        result['width'], result['height'] = struct.unpack('>II', head[16:24])
    elif head[:4] == b'RIFF' and head[8:12] == b'WAVE':
        with wave.open(str(path)) as stream:
            result['duration_s'] = stream.getnframes() / stream.getframerate()
    elif head[:4] == b'RIFF' and head[8:12] == b'AVI ' and head[24:28] == b'avih':
        microseconds = struct.unpack_from('<I', head, 32)[0]
        frames = struct.unpack_from('<I', head, 48)[0]
        result.update(width=struct.unpack_from('<I', head, 64)[0], height=struct.unpack_from('<I', head, 68)[0],
                      fps=1000000 / microseconds, duration_s=frames * microseconds / 1000000)
    executable = shutil.which('ffprobe')
    if executable:
        probe = subprocess.run([executable, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
                               capture_output=True, text=True, timeout=30)
        if probe.returncode:
            raise ValueError('Media failed ffprobe decode inspection')
        info = json.loads(probe.stdout)
        video = next((s for s in info.get('streams', []) if s.get('codec_type') == 'video'), {})
        if video:
            result.update(width=video.get('width'), height=video.get('height'))
            rate = video.get('avg_frame_rate', '0/0')
            if rate != '0/0' and path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
                result['fps'] = float(Fraction(rate))
        if info.get('format', {}).get('duration'):
            result['duration_s'] = float(info['format']['duration'])
    return result
