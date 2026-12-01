"""Bounded, non-interactive collection of explicitly approved source snapshots.

No open-ended search or inferred brand approval. Unavailable pages remain unavailable.
References are supplied separately with their own rights/identity provenance.
"""
import re
from .media import digest, fetch_bytes
import hashlib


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
            if not isinstance(text, str) or not 0 < len(text) <= 30_000:
                raise ValueError('Invalid source size')
            collected.append({'id': source['id'], 'text': text, 'approval': 'approved',
                              'url': source.get('url', ''), 'sha256': hashlib.sha256(text.encode()).hexdigest()})
        except (ValueError, KeyError, TimeoutError):
            limitations.append({'source_id': source['id'], 'state': 'NOT_VERIFIED',
                                'reason': 'Approved snapshot unavailable or hash/size check failed'})
    return collected, limitations
