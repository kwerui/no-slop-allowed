"""Realize explicit style through existing prompts and renderer controls, not a universal look."""
import math
import re

KEYS={'background','text_color','fit','box_opacity','caption_max_frac','end_card_max_frac',
      'min_frac','title_safe','max_lines','overlay_size_scale','overlay_y_fraction','font_id'}


def rendering_intent(art):
    requested=art.get('rendering',{})
    if not isinstance(requested,dict):
        raise ValueError('Art-direction rendering controls must be an object')
    unsupported=set(requested)-KEYS
    if unsupported:
        raise ValueError('Unsupported art-direction rendering controls: '+', '.join(sorted(unsupported))[:300])
    colors=re.findall(r'#[0-9a-fA-F]{6}\b',str(art.get('palette','')))
    result={**({'background':colors[0]} if colors else {}),
            **({'text_color':colors[1]} if len(colors)>1 else {}),**requested}
    for key in ('background','text_color'):
        if key in result and not re.fullmatch(r'#[0-9a-fA-F]{6}',str(result[key])):
            raise ValueError('Art-direction colors require exact #RRGGBB')
    if result.get('fit','contain') not in {'contain','cover'}:raise ValueError('Unsupported framing fit')
    if 'font_id' in result and (not isinstance(result['font_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',result['font_id'])):
        raise ValueError('Typography requires a configured font ID, never a generated filesystem path')
    bounds={'box_opacity':(0,1),'title_safe':(.5,1),'caption_max_frac':(.01,.3),
        'end_card_max_frac':(.01,.3),'min_frac':(.001,.3),'overlay_size_scale':(.5,2),
        'overlay_y_fraction':(.1,.9)}
    for key,(low,high) in bounds.items():
        value=result.get(key)
        if value is not None and (type(value) not in (float,int) or not math.isfinite(value) or not low<=value<=high):
            raise ValueError('Invalid art-direction '+key)
    if 'max_lines' in result and (type(result['max_lines']) is not int or not 1<=result['max_lines']<=8):
        raise ValueError('Invalid typography line limit')
    if result.get('min_frac',.03)>min(result.get('caption_max_frac',.065),result.get('end_card_max_frac',.09)):
        raise ValueError('Typography minimum exceeds selected maximum')
    return result


def resolve_font(design,fallback):
    if not design.get('font_id'):return fallback
    from pathlib import Path
    from .config import read_configuration
    from .media import digest
    config,base=read_configuration();fonts=config.get('approved_fonts',[])
    if not isinstance(fonts,list) or len(fonts)>16:raise ValueError('Approved font catalog is bounded to 16 entries')
    matches=[f for f in fonts if isinstance(f,dict) and f.get('id')==design['font_id']]
    if len(matches)!=1:raise ValueError('Required approved font is unavailable or ambiguous')
    font=matches[0]
    if font.get('approval')!='approved' or not font.get('license') or not font.get('provenance'):
        raise ValueError('Required font lacks approval/license provenance')
    path=Path(font['path']);path=path if path.is_absolute() else base/path
    if path.suffix.lower() not in {'.ttf','.otf','.ttc'} or not font.get('sha256') or digest(path)!=font['sha256']:
        raise ValueError('Approved font bytes/hash unavailable or changed')
    return str(path.resolve())


def typography_options(design,font):
    result={'font_file':font,'box_opacity':design.get('box_opacity',0),'color':design.get('text_color','#FFFFFF')}
    for key in ('caption_max_frac','end_card_max_frac','min_frac','title_safe','max_lines'):
        if key in design:result[key]=design[key]
    return result
