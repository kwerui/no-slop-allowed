"""Bounded, non-interactive collection of explicitly approved source snapshots.

No open-ended search or inferred brand approval. Unavailable pages remain unavailable.
References are supplied separately with their own rights/identity provenance.
"""
import re
from .media import digest, fetch_bytes
import hashlib
import unicodedata


def normalize_source_text(text):
    if not isinstance(text,str) or not 0 < len(text) <= 30_000:
        raise ValueError('Invalid approved source size')
    return unicodedata.normalize('NFC',text.replace('\r\n','\n').replace('\r','\n'))


def source_text_hash(text):
    return hashlib.sha256(normalize_source_text(text).encode('utf-8')).hexdigest()


def approved_source_text(source):
    text=normalize_source_text(source.get('text'))
    if not source.get('sha256') or source_text_hash(text)!=source['sha256']:
        raise ValueError('Approved source text hash is missing or does not match')
    return text


async def collect_sources(sources, *, deadline):
    if len(sources) > 3:
        raise ValueError('Research limited to three approved sources')
    collected, limitations = [], []
    for source in sources:
        if source.get('approval') != 'approved' or not source.get('id'):
            raise ValueError('Research requires source-bound approval')
        try:
            text = source.get('text')
            if text is None:
                raw = await fetch_bytes(source['url'], deadline=deadline,
                    allowed_hosts=source.get('allowed_hosts', []), max_bytes=200_000, max_s=10)
                if not source.get('sha256') or hashlib.sha256(raw).hexdigest() != source['sha256']:
                    raise ValueError('Research snapshot hash not approved')
                text = raw.decode('utf-8')
                text = re.sub(r'<(script|style)\b[^>]*>.*?</\1>', '', text, flags=re.S | re.I)
                text = re.sub('<[^>]+>', ' ', text)
                text=normalize_source_text(text)
                text_hash=source_text_hash(text)
            else:
                text=approved_source_text(source)
                text_hash=source_text_hash(text)
            if not isinstance(text, str) or not 0 < len(text) <= 30_000:
                raise ValueError('Invalid source size')
            collected.append({'id': source['id'], 'text': text, 'approval': 'approved',
                              'url': source.get('url', ''), 'sha256': text_hash,
                              'approved_snapshot_sha256':source['sha256'],
                              'text_normalization':'Unicode NFC, UTF-8, LF newlines'})
        except (ValueError, KeyError, TimeoutError):
            limitations.append({'source_id': source['id'], 'state': 'NOT_VERIFIED',
                                'reason': 'Approved snapshot unavailable or hash/size check failed'})
    return collected, limitations
