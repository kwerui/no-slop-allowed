"""Explicit limited SDR policy. Unsupported tagged profiles are blocked, never relabelled.

Untagged sources necessarily require a stated assumption; ffprobe metadata cannot
establish their actual mastering profile or ICC intent. No HDR tone mapping here.
"""
def input_policy(info,kind):
    metadata={key:getattr(info,key,None) for key in
        ('color_space','color_primaries','color_transfer','color_range')}
    def value(key):
        item=metadata[key]
        return None if item in (None,'unknown','unspecified','reserved') else item
    matrix,primaries,transfer,range_=map(value,metadata)
    matrices={'bt709':'bt709','smpte170m':'bt601','bt470bg':'bt601','fcc':'bt601','gbr':'bt709'}
    sdr={'bt709','smpte170m','bt470bg'}
    needs_conversion=primaries not in (None,'bt709') or transfer not in (None,'bt709')
    if (matrix is not None and matrix not in matrices or primaries not in (None,*sdr) or
        transfer not in (None,*sdr) or range_ not in (None,'tv','pc') or
        needs_conversion and (matrix not in sdr or primaries not in sdr or transfer not in sdr)):
        raise ValueError('Unsupported input color profile: HDR/wide-gamut or non-BT.709 transfer/primaries require explicit conversion')
    assumed=any(value(key) is None for key in ('color_space','color_primaries','color_transfer','color_range'))
    return {'source_metadata':metadata,'state':'ASSUMED_SDR_UNTAGGED' if assumed else 'VERIFIED_TAGGED_SDR',
        'conversion':{'matrix':matrix,'primaries':primaries,'transfer':transfer,'range':range_ or 'tv'} if needs_conversion else None,
        'input_matrix':'bt709' if needs_conversion else matrices.get(matrix,'bt709'),
        'input_range':'tv' if needs_conversion else range_ or ('pc' if kind=='image' else 'tv'),
        'output_matrix':'bt709','output_range':'tv',
        'limitation':'Untagged primaries/transfer assumed BT.709; untagged still range full, video range limited. ICC content not verified.' if assumed else None}


def conversion_filters(policy):
    conversion=(policy or {}).get('conversion')
    if not conversion:return []
    # These enums were verified from this FFmpeg build's colorspace filter help.
    if (any(conversion.get(k) not in {'bt709','smpte170m','bt470bg'} for k in ('matrix','primaries','transfer')) or
        conversion.get('range') not in {'tv','pc'}):
        raise ValueError('Unsupported color conversion profile')
    return ['colorspace=all=bt709:range=tv:format=yuv420p:fast=0:'
        f"ispace={conversion['matrix']}:iprimaries={conversion['primaries']}:itrc={conversion['transfer']}:irange={conversion['range']}"]
