"""Bounded approved catalog discovery and source snapshot collection.

No open-ended search or inferred brand approval. Unavailable pages remain unavailable.
References are supplied separately with their own rights/identity provenance.
"""
import re
import asyncio
from pathlib import Path
from .media import fetch_bytes,offload,read_json
from core.deadline import DeadlineExceeded
import hashlib
import unicodedata
from urllib.parse import parse_qsl,urlencode,urlsplit,urlunsplit
from html import unescape
import json
import ssl
import tempfile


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

async def cinematic_references(brief, *, deadline, planning_dir=None):
    """Select technique references from public source notes or a configured bounded evidence catalog."""
    from .config import read_configuration

    def select():
        config, _ = read_configuration()
        built_in = read_json(Path(__file__).with_name('cinematic_sources.json'))
        configured = config.get('cinematic_reference_catalog', [])
        if not isinstance(configured,list) or len(configured) > 24:
            raise ValueError('Cinematic reference catalog exceeds its bound')
        catalog = [*built_in,*configured]
        if not isinstance(catalog, list) or len(catalog) > 48:
            raise ValueError('Cinematic reference catalog exceeds its bound')
        terms = set(re.findall(r'\w+', (brief.title + ' ' + brief.text).casefold()))
        result, rejected, seen = [], [], set()
        for index, row in enumerate(catalog):
            try:
                sid = row['id']
                url = urlsplit(row['url'])
                techniques = row['techniques']
                tags = row['tags']
                if (not re.fullmatch(r'[a-z0-9-]{1,60}', sid) or sid in seen
                        or url.scheme != 'https' or not url.hostname or url.username or url.query or url.fragment
                        or row['kind'] not in {'film','photography','fashion_film','campaign','visual_art','music_video'}
                        or not isinstance(row['title'],str) or not 1 <= len(row['title']) <= 160
                        or not isinstance(row['evidence'],str) or not 1 <= len(row['evidence']) <= 1200
                        or not isinstance(tags,list) or not 1 <= len(tags) <= 24
                        or not all(isinstance(tag,str) and 0 < len(tag) <= 80 for tag in tags)
                        or not isinstance(techniques,list) or not 1 <= len(techniques) <= 6
                        or index >= len(built_in) and not row.get('snapshot')):
                    raise ValueError('Invalid source record')
                seen.add(sid)
                tools = {}
                for slug, instruction in techniques:
                    tid = f'{sid}:{slug}'
                    if (not re.fullmatch(r'[a-z0-9-]{1,60}',slug) or tid in tools
                            or not isinstance(instruction,str) or not 1 <= len(instruction) <= 480):
                        raise ValueError('Invalid technique record')
                    tools[tid] = instruction
                matches = [tag for tag in tags if set(re.findall(r'\w+', tag.casefold())) <= terms]
                if matches or index < len(built_in):
                    result.append((sid, matches, row, tools))
            except (KeyError, TypeError, ValueError, AttributeError):
                rejected.append({'source_id':row.get('id') if isinstance(row,dict) else None,
                                 'reason':'Invalid cinematic reference catalog record'})
        return result[:24], rejected, config.get('cinematic_web_research',True) is True

    async def inspect(row, looks, tools, stage):
        snapshot = row.get('snapshot')
        if snapshot is not None:
            if not isinstance(snapshot,dict):
                raise ValueError('Invalid snapshot')
            articles, _ = await collect_sources([{**snapshot,'id':row['id'],'url':row['url']}],deadline=stage)
            if not articles or ' '.join(row['evidence'].split()) not in ' '.join(articles[0]['text'].split()):
                raise ValueError('Cinematic evidence unavailable or absent from the approved snapshot')
            source_hash = articles[0]['approved_snapshot_sha256']
            scope = 'approved_source_text_excerpt'
        else:
            source_hash = source_text_hash(row['evidence'])
            scope = 'published_documentation_summary'
        links = row.get('evidence_urls', [])
        if (not isinstance(links,list) or len(links) > 4 or not all(
                isinstance(url,str) and urlsplit(url).scheme == 'https' and urlsplit(url).hostname
                and not any((urlsplit(url).query,urlsplit(url).fragment,urlsplit(url).username)) for url in links)):
            raise ValueError('Invalid additional evidence citation')
        return {**{key:row[key] for key in ('id','title','url','kind','evidence')}, 'evidence_urls':links,
                'techniques':tools, 'evidence_scope':scope, 'evidence_sha256':source_hash,
                'selection_reason':('Matched brief terms: ' + ', '.join(looks) if looks else
                    'Transferable production hook for this brief; consider fit before using')}

    stage = deadline.child(12,name='creative.research.cinematic')
    try:
        candidates, rejected, discover_web = await offload(select,deadline=stage,operation='creative.research.cinematic')
    except (DeadlineExceeded, TimeoutError, OSError, ValueError) as exc:
        return {'references':[], 'limitations':[{'reason':f'Reference catalog unavailable ({type(exc).__name__})'}]}
    results = await asyncio.gather(*(inspect(row,matches,tools,stage) for _,matches,row,tools in candidates),
                                   return_exceptions=True)
    available = []
    for (sid, *_), result in zip(candidates, results):
        if isinstance(result,BaseException):
            if not isinstance(result,(DeadlineExceeded,TimeoutError,OSError,ValueError,KeyError)):
                raise result
            rejected.append({'source_id':sid,'reason':'Source unavailable or invalid; no analysis recorded'})
        else:
            available.append(result)
    web = await web_references(brief, deadline=deadline, planning_dir=planning_dir) if discover_web else {
        'references':[],'limitations':[],'operations':{'searches':0,'downloads':0}}
    selected = (web['references'] + available)[:20]
    rejected.extend(web['limitations'])
    if len(selected) < 15:
        rejected.append({'reason':f'Only {len(selected)} verified reference candidates available; no invented sources added'})
    return {'references':selected, 'limitations':rejected, 'research_operations':{
        'catalog_selections':1, 'sources_inspected':len(candidates),
        'remote_snapshot_reads_bound':sum(isinstance(row.get('snapshot'),dict) and row['snapshot'].get('text') is None
                                    for _,_,row,_ in candidates),
        'web':web['operations'], 'creative_llm_requests':0}}

COMMONS_API = 'https://commons.wikimedia.org/w/api.php'
COMMONS_HEADERS = {'User-Agent':'UNFLAT-HAPE/1.0 (https://github.com/kwerui/no-slop-allowed)'}
SEARCH_CATEGORIES = {'film':'short film','campaign':'commercial advertisement','fashion_film':'fashion film',
                     'music_video':'music video','photography':'photograph'}
CATEGORY_TERMS = {'film':('film','cinematography','animation'), 'campaign':('commercial','advertisement','advert','campaign'),
                  'fashion_film':('fashion','runway','couture'), 'music_video':('music video','music promo','music clip')}
TOPICS = ('leather','fashion','craft','sports','outdoors','food','travel','architecture','dance','technology',
          'portrait','nature','city','music','jewelry','furniture','running','car','ocean','night','trunk')


def commons_candidates(data, category, topics=()):
    from .reference_media import FORMATS

    if not isinstance(data,dict) or data.get('error'):
        raise ValueError('Commons search did not return a usable response')
    hits = []
    for page in data.get('query',{}).get('pages',[])[:8]:
        try:
            info, = page['imageinfo']
            metadata = info['extmetadata']
            def attr(name, limit=250):
                return unescape(re.sub(r'<[^>]+>',' ',metadata.get(name,{}).get('value',''))).strip()[:limit]
            words = ' '+' '.join(re.findall(r'\w+', (' '.join((page['title'],attr('ImageDescription',1500),
                                                                 attr('Categories',1500)))).casefold()))+' '
            if (topics and not any(' '+term+' ' in words for term in topics)
                    or category in CATEGORY_TERMS and not any(' '+term+' ' in words for term in CATEGORY_TERMS[category])):
                continue
            license_name,license_url,artist = attr('LicenseShortName'),attr('LicenseUrl'),attr('Artist')
            mime = info['mime']
            if mime=='application/ogg':
                mime = 'video/ogg' if info.get('width') else 'audio/ogg'
            width,height = info.get('width'),info.get('height')
            size = info['size']
            media_url = info['url']
            variant = 'original'
            if mime.startswith('image/') and info.get('thumburl'):
                media_url,mime = info['thumburl'],info.get('thumbmime',mime)
                width,height = info.get('thumbwidth'),info.get('thumbheight')
                size = None
                variant = 'published_thumbnail'
            source,media = urlsplit(info['descriptionurl']),urlsplit(media_url)
            permitted_hosts = {'upload.wikimedia.org','thumb.wikimedia.org'} if size is None else {'upload.wikimedia.org'}
            if (source.scheme!='https' or source.netloc!='commons.wikimedia.org'
                    or media.scheme!='https' or media.netloc not in permitted_hosts
                    or any(key not in {'utm_source','utm_campaign','utm_content'} for key,_ in parse_qsl(media.query,keep_blank_values=True))
                    or media.fragment or not source.path.startswith('/wiki/File:')
                    or not media.path.startswith('/wikipedia/commons/')
                    or mime not in FORMATS or (size is not None and (type(size) is not int or not 0<size<=8_000_000))
                    or not re.fullmatch(r'(?:CC BY(?:-SA)? [1-4]\.0|CC0(?: 1\.0)?|Public domain)',license_name,re.I)
                    or (license_name.upper().startswith('CC BY') and
                        (not artist or urlsplit(license_url).netloc!='creativecommons.org'))
                    or type(page['pageid']) is not int):
                continue
            if mime.startswith(('video/','image/')) and (not 16<=width<=1920 or not 16<=height<=1920):
                continue
            hits.append({'id':f"commons-{page['pageid']}",'title':page['title'].removeprefix('File:')[:160],
                         'url':urlunsplit((source.scheme,source.netloc,source.path,'','')),
                         'media_url':urlunsplit((media.scheme,media.netloc,media.path,'','')),'size':size,'mime':mime,
                         'media_variant':variant,'kind':category,'license':license_name,
                         'license_url':license_url,'author':artist})
        except (KeyError,TypeError,ValueError,AttributeError):
            continue
    return hits


async def web_references(brief, *, deadline, planning_dir):
    """Read public Commons metadata and decode at most three licensed small files locally."""
    from .cinematic_direction import saved_step
    from .reference_media import observations
    from core.fileops import publish, temp_beside
    from .media import digest, write_json

    stage = deadline.child(28,name='creative.research.web')
    terms = set(re.findall(r'\w+', (brief.title+' '+brief.text).casefold()))
    topics = [term for term in TOPICS if term in terms][:2]
    workspace = planning_dir/'web' if planning_dir is not None else None
    tls = ssl.create_default_context()
    limitations = []
    operations = {'searches':0,'downloads':0}
    async def search(category, genre):
        # Only controlled public topic descriptors leave the process, never the brief, brand facts or assets.
        query = ' '.join([*topics,genre,*(['filetype:video'] if category!='photography' else [])])
        url = COMMONS_API+'?'+urlencode({'action':'query','format':'json','formatversion':2,
            'generator':'search','gsrsearch':query,'gsrnamespace':6,'gsrlimit':8,
            'prop':'imageinfo','iiprop':'url|size|mime|extmetadata|thumbmime','iiurlwidth':640,
            'iiextmetadatafilter':'LicenseShortName|LicenseUrl|Artist|ImageDescription|Categories'})
        async def lookup():
            operations['searches']+=1
            raw = await fetch_bytes(url,deadline=stage,allowed_hosts=['commons.wikimedia.org'],
                                    max_bytes=350_000,max_s=5,headers=COMMONS_HEADERS,verify=tls)
            return commons_candidates(json.loads(raw),category,topics)
        return await saved_step(workspace,'search-'+category,url,lookup)
    waves = await asyncio.gather(*(search(k,v) for k,v in SEARCH_CATEGORIES.items()),return_exceptions=True)
    seen = set()
    candidates = []
    for category,rows in zip(SEARCH_CATEGORIES,waves):
        if isinstance(rows,BaseException):
            if not isinstance(rows,(DeadlineExceeded,TimeoutError,OSError,ValueError)):
                raise rows
            limitations.append({'category':category,'reason':'Web discovery unavailable'})
            continue
        if not rows:
            limitations.append({'category':category,'reason':'No licensed, size-bounded result'})
        for row in rows:
            if row['id'] not in seen:
                seen.add(row['id'])
                candidates.append(row)
                break
    # Include temporal and still evidence when both are available.
    videos = [row for row in candidates if row['mime'].startswith('video/')]
    stills = [row for row in candidates if row['mime'].startswith('image/')]
    sample = (videos[:1]+stills[:1]+[row for row in candidates if row not in videos[:1]+stills[:1]])[:3]

    async def measure(row, folder):
        path = folder/(row['id']+'.media')
        receipt = folder/(row['id']+'-bytes.json')
        async def acquire():
            if receipt.is_file():
                info = read_json(receipt)
                if info['url']!=row['media_url'] or not path.is_file() or digest(path)!=info['sha256']:
                    raise ValueError('Saved reference bytes do not match the receipt')
                sha = info['sha256']
            else:
                operations['downloads']+=1
                raw = await fetch_bytes(row['media_url'],deadline=stage,
                                        allowed_hosts=['upload.wikimedia.org','thumb.wikimedia.org'],
                                        max_bytes=row['size'] or 1_500_000,max_s=6,headers=COMMONS_HEADERS,verify=tls)
                if not raw or (row['size'] is not None and len(raw)!=row['size']):
                    raise ValueError('Reference bytes differ from the licensed file size')
                sha = hashlib.sha256(raw).hexdigest()
                temporary = temp_beside(path)
                try:
                    temporary.write_bytes(raw)
                    publish(temporary,path)
                finally:
                    temporary.unlink(missing_ok=True)
                write_json(receipt,{'url':row['media_url'],'sha256':sha})
            observed = await observations(path,row['mime'],stage)
            tools = {row['id']+':'+k:v for k,v in observed.pop('techniques').items()}
            details = {row['id']+':'+k:v for k,v in observed.pop('technique_evidence').items()}
            return {**row,'techniques':tools,'technique_evidence':details,'analysis':observed,
                    'evidence_scope':'locally_decoded_media_samples','evidence_sha256':sha,
                    'evidence': 'Bounded decoded pixel and audio measurements. See per-technique evidence.',
                    'selection_reason':'Public topic search: '+', '.join([*topics, row['kind']])}
        return await saved_step(folder,row['id']+'-analysis',row,acquire)

    async def collect(folder):
        folder.mkdir(parents=True,exist_ok=True)
        found = []
        results = await asyncio.gather(*(measure(row,folder) for row in sample),return_exceptions=True)
        for row,result in zip(sample,results):
            if isinstance(result,BaseException):
                if not isinstance(result,(DeadlineExceeded,TimeoutError,OSError,ValueError,RuntimeError)):
                    raise result
                limitations.append({'source_id':row['id'],'url':row['url'],'reason':'Licensed media unavailable or undecodable'})
            else:
                found.append(result)
        return found
    if workspace is not None:
        selected = await collect(workspace)
    else:
        with tempfile.TemporaryDirectory(prefix='unflat-ref-') as work:
            selected = await collect(Path(work))
    return {'references':selected,'limitations':limitations,'operations':operations}
