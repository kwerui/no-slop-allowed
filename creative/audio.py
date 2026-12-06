"""Bounded selection of explicitly authorized local music; never inferred rights or inference.

This is metadata matching, not an assessment of musical or artistic quality.
SLON_CREATIVE_CONFIG is the existing CLI/Backend configuration channel. Only the
approved_audio_sources section is consumed here; it cannot authorize provider spend.
"""
from pathlib import Path
import re
from .media import digest


VEO_AUDIO_ENDPOINT = 'fal-ai/veo3.1/image-to-video'
VEO_AUDIO_USD_PER_SECOND = 0.40


def foreground_cue(shot):
    """Treat only explicit, visible-source dialogue and effects as native audio."""
    if shot.modality == 'generated_video' and shot.audio_intent in {'voice', 'sound'}:
        cue = shot.audio.strip()
        if not cue:
            raise ValueError(f'{shot.shot_id}: foreground audio requires a concrete sound cue')
        return cue
    return None


def foreground_prompt(shot):
    cue = foreground_cue(shot)
    if cue:
        return (f'Synchronized diegetic foreground audio: {cue}. Keep it clean and clearly audible. '
                'No score, music, singing, narrator or unrelated sounds. Use only sounds motivated by this shot.')
    return ''


def configured_sources():
    from .config import read_configuration
    config,base=read_configuration()
    sources=config.get('approved_audio_sources',[])
    if not isinstance(sources,list) or len(sources)>32:
        raise ValueError('Audio catalog must contain at most 32 sources')
    result=[]
    for source in sources:
        if not isinstance(source,dict):
            raise ValueError('Audio catalog entry must be an object')
        item=dict(source)
        if isinstance(item.get('path'),str):
            candidate=Path(item['path']).expanduser()
            item['path']=str((base/candidate).resolve() if not candidate.is_absolute() else candidate.resolve())
        result.append(item)
    return result


def select_music(plan,sources):
    if not isinstance(sources,(list,tuple)) or len(sources)>32:
        raise ValueError('Audio catalog must contain at most 32 sources')
    words=lambda value:set(re.findall(r'\w+',value.casefold()))
    master=(getattr(plan,'creative_planning',None) or {}).get('master_direction',{}).get('direction',{})
    music_direction=[master.get(key,'') for key in ('music_direction','sound_direction','visual_rhythm')]
    intent=words(' '.join([plan.style,plan.concept,*music_direction,*[s.audio for s in plan.shots]]))
    candidates=[];seen=set()
    for source in sources:
        if not isinstance(source,dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(source.get('id',''))):
            raise ValueError('Audio catalog requires stable source IDs')
        if source['id'] in seen:
            raise ValueError('Duplicate audio source ID')
        seen.add(source['id'])
        if (source.get('approval')!='approved' or 'production' not in source.get('allowed_uses',[]) or
            not isinstance(source.get('provenance'),str) or not source['provenance'].strip() or
            not isinstance(source.get('license'),str) or not source['license'].strip()):
            continue
        if source.get('kind')!='music':
            continue  # a music track cannot stand in for required speech or sound effects
        tags=source.get('tags',[])
        if not isinstance(tags,list) or len(tags)>32 or any(not isinstance(t,str) or len(t)>80 for t in tags):
            raise ValueError('Invalid audio source tags')
        matched=sorted(intent & words(' '.join(tags)))
        candidates.append((-len(matched),source['id'],source,matched))
    if not candidates:
        raise ValueError('Required music unavailable: no approved production source')
    _,_,source,matched=min(candidates,key=lambda row:row[:2])
    if not source.get('sha256') or digest(source['path'])!=source['sha256']:
        raise ValueError('Selected approved music bytes changed or unavailable')
    selection={k:source[k] for k in ('id','sha256','license','provenance','allowed_uses')}
    selection.update(method='deterministic_approved_catalog_metadata',matched_tags=matched,
        artistic_suitability='NOT_VERIFIED')
    audio={k:source[k] for k in ('path','sha256','approval')}
    for key in ('gain_db','fade_in_s','fade_out_s'):
        if key in source:audio[key]=source[key]
    audio['catalog_source_id']=source['id']
    return audio,selection
