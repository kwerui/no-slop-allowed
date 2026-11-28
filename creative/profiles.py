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
    elif rule is not None:
        raise GenerationError('profile_invalid', 'Unsupported duration rule')
    presets = profile.get('aspect_presets')
    if presets:
        try:
            params['image_size'] = presets[context['aspect_ratio']]
        except KeyError:
            raise GenerationError('profile_invalid', 'No documented image-size preset for this aspect ratio') from None
    return params
