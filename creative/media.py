"""Bounded local inspection and transfer. Recovered digest/metadata ideas from 116f031.

No provider lifecycle lives here. Subprocesses are killed on timeout/cancellation;
downloads never run an unbounded blocking urlretrieve in the event loop.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


async def process(argv, timeout_s):
    if timeout_s <= 0:
        raise TimeoutError('No media operation allowance')
    child = await asyncio.create_subprocess_exec(*map(str, argv), stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(child.communicate(), timeout_s)
        if child.returncode:
            raise ValueError('Media command failed')  # never leak signed URLs from stderr
        return out
    except BaseException:
        if child.returncode is None:
            child.kill()
        await child.communicate()
        raise


async def inspect_media(path, kind, *, deadline, max_s=30):
    from rendering.tools import require_tool
    allowance = lambda: deadline.admit('media.inspect', min_s=.1, cap_s=max_s)
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= 256 * 1024 * 1024:
        raise ValueError('Missing/empty/oversized media')
    info = json.loads(await process([require_tool('ffprobe'), '-v', 'error', '-show_streams',
                                    '-show_format', '-of', 'json', path], allowance()))
    streams = info.get('streams', [])
    visual = next((s for s in streams if s.get('codec_type') == 'video'), None)
    if kind in ('image', 'video') and (not visual or min(visual.get('width', 0), visual.get('height', 0)) < 16):
        raise ValueError('Invalid visual media')
    is_image = visual and visual.get('codec_name') in {'png', 'mjpeg', 'webp', 'bmp', 'tiff'} and info.get('format', {}).get('format_name') in {'image2', 'png_pipe', 'jpeg_pipe', 'webp_pipe', 'bmp_pipe', 'tiff_pipe'}
    if kind == 'image' and not is_image:
        raise ValueError('Expected a decoded still image')
    if kind == 'video' and is_image:
        raise ValueError('Expected video, received still image')
    from rendering.probe import summarize
    duration = float(summarize(info).duration or 0)
    if kind in ('audio', 'video') and not 0 < duration <= 120:
        raise ValueError('Invalid/unbounded media duration')
    if kind == 'audio' and not any(s.get('codec_type') == 'audio' for s in streams):
        raise ValueError('Missing audio stream')
    # Probe metadata alone does not establish decodability. Decode the entire bounded clip.
    await process([require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', path,
                   '-map', '0:a:0' if kind == 'audio' else '0:v:0', '-f', 'null', '-'], allowance())
    return {'sha256': digest(path), 'duration_s': duration or None,
            'width': visual.get('width') if visual else None,
            'height': visual.get('height') if visual else None,
            'fps': visual.get('avg_frame_rate') if visual else None}


async def fetch_bytes(url, *, deadline, allowed_hosts, max_bytes, max_s=30):
    """HTTPS allowlist, no redirects, byte limit and one wall-clock allowance."""
    import httpx  # fal-client runtime dependency; no new network client service
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.hostname not in allowed_hosts or parts.username or parts.password:
        raise ValueError('Unapproved download origin')
    allowance = deadline.admit('media.download', min_s=.1, cap_s=max_s)
    async def receive():
        async with httpx.AsyncClient(timeout=allowance, follow_redirects=False, trust_env=False) as client:
            async with client.stream('GET', url) as response:
                response.raise_for_status()
                data = bytearray()
                async for block in response.aiter_bytes():
                    data.extend(block)
                    if len(data) > max_bytes:
                        raise ValueError('Download exceeds byte limit')
                return bytes(data)
    try:
        return await asyncio.wait_for(receive(), allowance)
    except asyncio.CancelledError:
        raise
    except Exception:
        raise ValueError('Bounded download failed') from None


async def materialize(uri, destination, *, deadline, allowed_hosts=()):
    destination = Path(destination)
    if str(uri).startswith('https://'):
        data = await fetch_bytes(uri, deadline=deadline, allowed_hosts=allowed_hosts,
                                 max_bytes=256 * 1024 * 1024)
        destination.write_bytes(data)
    else:
        source = Path(uri)
        if not source.is_file() or source.stat().st_size > 256 * 1024 * 1024:
            raise ValueError('Invalid local media result')
        destination.write_bytes(source.read_bytes())
    return destination
