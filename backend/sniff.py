"""Upload content verification (BE-012): the declared MIME type must match the file's signature, images must
decode safely within pixel bounds, and JSON must parse. The client's Content-Type is never trusted alone."""

from __future__ import annotations

import json
from pathlib import Path

from .store import APIError

MAX_IMAGE_PIXELS = 40_000_000          # decoded-size bound (e.g. 8000x5000)
MAX_IMAGE_SIDE = 16384

# mime -> predicate over the first 64 bytes
SIGNATURES = {
    'image/png': lambda h: h.startswith(b'\x89PNG\r\n\x1a\n'),
    'image/jpeg': lambda h: h.startswith(b'\xff\xd8\xff'),
    'image/gif': lambda h: h[:6] in (b'GIF87a', b'GIF89a'),
    'image/webp': lambda h: h[:4] == b'RIFF' and h[8:12] == b'WEBP',
    'video/mp4': lambda h: h[4:8] == b'ftyp',
    'video/quicktime': lambda h: h[4:8] in (b'ftyp', b'moov', b'mdat', b'wide', b'free'),
    'video/webm': lambda h: h.startswith(b'\x1a\x45\xdf\xa3'),
    'audio/webm': lambda h: h.startswith(b'\x1a\x45\xdf\xa3'),
    'audio/mpeg': lambda h: h.startswith(b'ID3') or (len(h) > 1 and h[0] == 0xFF and h[1] & 0xE0 == 0xE0),
    'audio/wav': lambda h: h[:4] == b'RIFF' and h[8:12] == b'WAVE',
    'audio/x-wav': lambda h: h[:4] == b'RIFF' and h[8:12] == b'WAVE',
    'audio/mp4': lambda h: h[4:8] == b'ftyp',
    'audio/aac': lambda h: len(h) > 1 and h[0] == 0xFF and h[1] & 0xF0 == 0xF0,
    'application/pdf': lambda h: h.startswith(b'%PDF-'),
}


def verify_upload(path: Path, mime: str) -> dict:
    """Raise APIError('unsupported_media'|'invalid_media'|'image_too_large') unless the bytes are what the
    declared type says. Returns verified metadata (e.g. image dimensions)."""
    with open(path, 'rb') as f:
        head = f.read(64)
    if mime == 'application/json':
        try:
            json.loads(Path(path).read_text(encoding='utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise APIError('invalid_media', 'Declared JSON does not parse', 415) from None
        return {}
    if mime == 'application/octet-stream':
        return {}                                   # opaque reference bytes; never interpreted as media
    check = SIGNATURES.get(mime)
    if check is None:
        raise APIError('unsupported_media', f'Uploads of {mime} are not accepted', 415)
    if not check(head):
        raise APIError('invalid_media', 'File content does not match the declared media type', 415)
    if mime.startswith('image/'):
        return _image(path)
    return {}


def _image(path: Path) -> dict:
    from PIL import Image
    try:
        with Image.open(path) as image:            # header only: dimensions before any pixel decode
            width, height = image.size
            if width <= 0 or height <= 0 or width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE \
                    or width * height > MAX_IMAGE_PIXELS:
                raise APIError('image_too_large', 'Image dimensions exceed the decoded-size limit', 413)
            image.verify()                         # structural check without a full decode
    except APIError:
        raise
    except Exception:
        raise APIError('invalid_media', 'Image could not be decoded safely', 415) from None
    return {'width': width, 'height': height}
