"""Bounded approved catalog discovery and source snapshot collection.

No open-ended search or inferred brand approval. Unavailable pages remain unavailable.
References are supplied separately with their own rights/identity provenance.
"""
import re
from .media import fetch_bytes,offload
from core.deadline import DeadlineExceeded
import hashlib
import unicodedata
from urllib.parse import urlsplit,urlunsplit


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


def configured_catalog():
    from .config import read_configuration
    config,_=read_configuration()
    return config.get('approved_source_catalog',[])


def discover_sources(brief,catalog,*,exclude_ids=(),limit=3):
    """Discover relevant preapproved snapshots; a matching entity is not brand approval.

    No web-search tool, paid request, external reference transfer or inferred source
    permission. The supplied catalog is independently bounded from the three-page cap.
    """
    if not isinstance(catalog,(list,tuple)) or len(catalog)>64 or type(limit) is not int or not 0<=limit<=3:
        raise ValueError('Approved research catalog limited to 64 entries / three selected sources')
    normalized=lambda text:' '.join(re.findall(r'\w+',text.casefold()))
    title=normalized(brief.title);body=normalized(brief.text)
    found=[];seen=set()
    for source in catalog:
        if not isinstance(source,dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(source.get('id',''))):
            raise ValueError('Approved research requires stable source IDs')
        if source['id'] in seen:raise ValueError('Duplicate approved research source ID')
        seen.add(source['id'])
        entities=source.get('identities',[])
        if (not isinstance(entities,list) or not 1<=len(entities)<=16 or
            any(not isinstance(v,str) or not 1<=len(v.strip())<=120 for v in entities)):
            raise ValueError('Research catalog requires bounded explicit entity scope')
        if (source.get('approval')!='approved' or not isinstance(source.get('provenance'),str) or
            not source['provenance'].strip() or source['id'] in exclude_ids):
            continue
        matches=[entity for entity in entities if normalized(entity) and
            (' '+normalized(entity)+' ' in ' '+title+' ' or ' '+normalized(entity)+' ' in ' '+body+' ')]
        if not matches:continue
        rank=0 if any(normalized(entity)==title for entity in matches) else 1
        found.append((rank,source['id'],{**source,'discovery_scope':matches}))
    chosen=[row[2] for row in sorted(found,key=lambda row:row[:2])[:limit]]
    return chosen,{'state':'PASS' if chosen else 'NOT_VERIFIED','method':'bounded_approved_catalog_entity_match',
        'selected_ids':[s['id'] for s in chosen],'catalog_entries':len(catalog),'maximum_sources':3,
        'reason':'Approved snapshots selected; content/hash availability checked separately' if chosen else
            'No approved source matches this brief; no web research or brand approval fabricated'}


async def research_for(brief,*,sources=(),catalog=None,deadline):
    stage=deadline.child(12,name='creative.research')
    if len(sources)>3 or any(not isinstance(s,dict) for s in sources):
        raise ValueError('Research limited to three approved source objects')
    if len({s.get('id') for s in sources})!=len(sources):raise ValueError('Duplicate supplied research source ID')
    try:
        if catalog is None:
            catalog=await offload(configured_catalog,deadline=stage,operation='creative.research.catalog')
        discovered,discovery=await offload(discover_sources,deadline=stage,operation='creative.research.discover',
            brief=brief,catalog=catalog,exclude_ids=[s.get('id') for s in sources],limit=3-len(sources))
    except (DeadlineExceeded,TimeoutError):
        return [],[{'state':'NOT_VERIFIED','reason':'Bounded approved research deadline exhausted'}],{
            'state':'NOT_VERIFIED','selected_ids':[],'verified_ids':[],'reason':'Research not completed before its deadline'}
    collected,limitations=await collect_sources([*sources,*discovered],deadline=stage)
    if not collected and not limitations:
        limitations.append({'state':'NOT_VERIFIED','reason':discovery['reason']})
    discovery['verified_ids']=[s['id'] for s in collected if s['id'] in discovery['selected_ids']]
    if discovery['selected_ids'] and len(discovery['verified_ids'])<len(discovery['selected_ids']):
        discovery={**discovery,'state':'NOT_VERIFIED','reason':'Some or all selected research content could not be verified'}
    return collected,limitations,discovery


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
            original_url=source.get('url','');parts=urlsplit(original_url)
            public_url=urlunsplit((parts.scheme,parts.netloc.rsplit('@',1)[-1],parts.path,'',''))
            collected.append({'id': source['id'], 'text': text, 'approval': 'approved',
                              'url':public_url,'url_sha256':hashlib.sha256(original_url.encode('utf-8')).hexdigest() if original_url else None,
                              'sha256': text_hash,
                              'approved_snapshot_sha256':source['sha256'],
                              'text_normalization':'Unicode NFC, UTF-8, LF newlines',
                              'provenance':source.get('provenance','Explicitly supplied approved snapshot'),
                              'discovery_scope':source.get('discovery_scope',[])})
        except (ValueError, KeyError, TimeoutError,DeadlineExceeded,UnicodeDecodeError):
            limitations.append({'source_id': source['id'], 'state': 'NOT_VERIFIED',
                                'reason': 'Approved snapshot unavailable or hash/size check failed'})
    return collected, limitations
