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


# Deterministic creative grade (single-pass looks; editable after export). Parameters stay in a bounded range so a
# planner choice can never clip a shot to black or white. Applied per clip before fitting, in the SDR policy above.
LOOKS = {
    'neutral': {},
    'warm': {'contrast': 1.04, 'saturation': 1.05, 'warmth': .05},
    'golden_hour': {'contrast': 1.06, 'saturation': 1.1, 'warmth': .1, 'exposure': .02},
    'cool': {'contrast': 1.03, 'saturation': .95, 'warmth': -.06},
    'muted': {'contrast': .96, 'saturation': .78, 'warmth': .02},
    'high_contrast': {'contrast': 1.15, 'saturation': 1.04},
    'noir': {'contrast': 1.18, 'saturation': 0.0},
    'teal_orange': {'contrast': 1.06, 'saturation': 1.06, 'split': .06},
}
GRADE_RANGES = {'contrast': (.8, 1.3), 'saturation': (0.0, 1.5), 'warmth': (-.2, .2), 'exposure': (-.2, .2),
                'split': (0.0, .15)}


def normalise_grade(value):
    """{'look': name, overrides...} or a look name -> canonical parameters. Raises ValueError when invalid."""
    if isinstance(value, str):
        value = {'look': value}
    if not isinstance(value, dict) or set(value) - {'look', *GRADE_RANGES}:
        raise ValueError('grade must be a look name or {look, contrast, saturation, warmth, exposure, split}')
    look = value.get('look', 'neutral')
    if look not in LOOKS:
        raise ValueError(f"unknown grade look {look!r} (have {', '.join(LOOKS)})")
    out = {'look': look, 'contrast': 1.0, 'saturation': 1.0, 'warmth': 0.0, 'exposure': 0.0, 'split': 0.0,
           **LOOKS[look]}
    for key, (lo, hi) in GRADE_RANGES.items():
        if key in value:
            v = value[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f'grade.{key} must be within {lo}..{hi}')
            out[key] = float(v)
    return out


def grade_filters(grade):
    if not grade:
        return []
    g = normalise_grade(grade)
    out = []
    if (g['contrast'], g['saturation'], g['exposure']) != (1.0, 1.0, 0.0):
        out.append(f"eq=contrast={g['contrast']:.4f}:saturation={g['saturation']:.4f}:brightness={g['exposure']:.4f}")
    w, s = g['warmth'], g['split']
    if w or s:
        # warmth lifts red / lowers blue in mids+highs; split adds teal shadows and orange highlights
        out.append(f"colorbalance=rs={-s:.4f}:bs={s:.4f}:rm={w:.4f}:bm={-w:.4f}:rh={w / 2 + s:.4f}:bh={-w / 2 - s:.4f}")
    return out
