"""Translate only documented dynamic endpoint fields; never guess model parameters."""

from copy import deepcopy
import math

from .pipeline import set_field
from .provider import GenerationError


def prepare_params(profile, context):
    params = deepcopy(profile.get('params', {}))
    for source, target in profile.get('parameter_fields', {}).items():
        if source not in context or not isinstance(target, str) or not target:
            raise GenerationError('profile_invalid', 'Unsupported profile parameter mapping')
        value = context[source]
        transform = profile.get('parameter_transforms', {}).get(source)
        if transform == 'ceil':
            value = math.ceil(value)
        elif transform is not None:
            raise GenerationError('profile_invalid', 'Unsupported parameter transform')
        set_field(params, target, value)
    rule = profile.get('duration_rule')
    if rule == 'wan_4n_plus_1':
        fps = params.get('frames_per_second', 24)
        frames = math.ceil(context['duration_s'] * fps / 4) * 4 + 1
        if not 17 <= frames <= 161:
            raise GenerationError('profile_duration', 'Wan profile supports 17..161 frames; split long shots in the upstream Plan')
        params['num_frames'] = frames
    elif rule == 'ltx_frame_count':
        fps = params.get('frame_rate', 24)
        # Explicit local generation cap, not a claimed provider schema limit.
        # Longer shots use rendering's existing freeze-tail duration policy.
        cap = profile.get('max_num_frames', 121)
        if isinstance(cap, bool) or not isinstance(cap, int) or not 9 <= cap <= 121 or (cap - 1) % 8:
            raise GenerationError('profile_invalid', 'LTX profile cap must be 8n+1 frames in [9,121]')
        params['num_frames'] = min(cap, math.ceil(context['duration_s'] * fps / 8) * 8 + 1)
    elif rule is not None:
        raise GenerationError('profile_invalid', 'Unsupported duration rule')
    presets = profile.get('aspect_presets')
    if presets:
        try:
            params['image_size'] = presets[context['aspect_ratio']]
        except KeyError:
            raise GenerationError('profile_invalid', 'No documented image-size preset for this aspect ratio') from None
    return params
