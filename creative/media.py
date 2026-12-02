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
from core.fileops import sha256_file, assert_not_alias, temp_beside, publish


def digest(path):
    return sha256_file(path)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


async def offload(fn, *, deadline, operation, max_s=None, pass_deadline=False, **kwargs):
    """Use W1's tracked, capped workers; cancellation is not reported as worker termination."""
    from core.modules import call
    allowance = deadline.admit(operation, min_s=.05, cap_s=max_s)
    def work(*, deadline):
        deadline.admit(operation, min_s=.01)
        if pass_deadline:
            kwargs['deadline'] = deadline
        return fn(**kwargs)
    return await asyncio.wait_for(call(work, deadline=deadline), allowance)


async def process(argv, timeout_s):
    from core import procs
    from core.deadline import Deadline
    from core.execution import current_deadline
    deadline = current_deadline() or Deadline.after(timeout_s)
    result = await offload(procs.run_bounded, deadline=deadline, operation='creative.media.process',
        max_s=timeout_s, args=list(map(str, argv)), timeout_s=timeout_s, pass_deadline=True)
    if not result.ok or not result.reaped:
        raise ValueError('Media command failed or timed out')  # no provider URLs from stderr
    return result.stdout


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
    summary=summarize(info)
    color=None
    if kind in ('image','video'):
        from rendering.color import input_policy
        color=input_policy(summary,kind)
    duration = float(summary.duration or 0)
    if kind in ('audio', 'video') and not 0 < duration <= 120:
        raise ValueError('Invalid/unbounded media duration')
    if kind == 'audio' and not any(s.get('codec_type') == 'audio' for s in streams):
        raise ValueError('Missing audio stream')
    # Probe metadata alone does not establish decodability. Decode the entire bounded clip.
    await process([require_tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', path,
                   '-map', '0:a:0' if kind == 'audio' else '0:v:0', '-f', 'null', '-'], allowance())
    return {'sha256': await offload(digest, deadline=deadline, operation='media.hash', path=path), 'duration_s': duration or None,
            'width': visual.get('width') if visual else None,
            'height': visual.get('height') if visual else None,
            'fps': visual.get('avg_frame_rate') if visual else None,'color_policy':color}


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


def copy_local(source, destination, *, deadline, max_bytes=256 * 1024 * 1024, expected_sha256=None):
    """Stream into a sibling temporary file, then publish without ever overwriting a source."""
    source, destination = Path(source), Path(destination)
    assert_not_alias(destination, source)
    if not source.is_file() or not 0 < source.stat().st_size <= max_bytes:
        raise ValueError('Invalid local media result')
    tmp = temp_beside(destination)
    try:
        n, sha = 0, hashlib.sha256()
        with source.open('rb') as src, tmp.open('wb') as dst:
            while block := src.read(1024 * 1024):
                deadline.admit('media.copy', min_s=.01)
                n += len(block)
                if n > max_bytes:
                    raise ValueError('Local media exceeds byte limit')
                sha.update(block)
                dst.write(block)
        if expected_sha256 is not None and sha.hexdigest() != expected_sha256:
            raise ValueError('Copied media hash mismatch')
        deadline.admit('media.publish', min_s=.01)
        return publish(tmp, destination, sources=(source,))
    finally:
        tmp.unlink(missing_ok=True)


def write_json(destination, value):
    """Atomic cache/manifest publication; an interrupted write keeps the previous valid document."""
    tmp = temp_beside(destination)
    try:
        tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        return publish(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path,*,max_bytes=2*1024*1024):
    path=Path(path)
    if not 0<path.stat().st_size<=max_bytes:
        raise ValueError('Production JSON is empty or exceeds its byte allowance')
    with path.open('rb') as stream:
        data=stream.read(max_bytes+1)
    if len(data)>max_bytes:raise ValueError('Production JSON exceeds its byte allowance')
    return json.loads(data.decode('utf-8'))


async def materialize(uri, destination, *, deadline, allowed_hosts=(), allowed_local_roots=()):
    destination = Path(destination)
    if str(uri).startswith('https://'):
        from core.fetch import fetch
        parts = urlsplit(uri)
        if parts.username or parts.password:
            raise ValueError('Unapproved HTTPS credentials')
        # The shared fetch streams, bounds redirects/bytes/time and atomically publishes.
        await offload(fetch, deadline=deadline, operation='media.download', max_s=120,
            url=uri, dst=destination, allowed_hosts=tuple(allowed_hosts),
            max_bytes=256 * 1024 * 1024, pass_deadline=True)
    else:
        # Local provider results exist only for explicit offline fixtures. Never trust a
        # provider-returned filename merely because the file exists on this machine.
        if '://' in str(uri) or str(uri).startswith(('data:', 'file:')):
            raise ValueError('Provider results require approved HTTPS or explicit local fixtures')
        source = Path(uri).resolve()
        if not any(source.is_relative_to(Path(root).resolve()) for root in allowed_local_roots):
            raise ValueError('Unapproved local provider result')
        await offload(copy_local, deadline=deadline, operation='media.copy', source=source,
            destination=destination, pass_deadline=True)
    return destination
