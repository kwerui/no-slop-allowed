"""Read-only unattended-config checks: never instantiate a provider or make requests."""

import argparse
import importlib.util
import json
import os
from typing import get_args

from .compatibility import audit_core
from .config import load_config
from .provider import GenerationError


def inspect_config(source):
    cfg = load_config(source, validate_authorization=False)
    blockers = []
    if cfg['provider'] == 'fal':
        if not cfg['allow_paid'] or cfg['budget_usd'] is None:
            blockers.append({'code': 'paid_disabled', 'owner': 'Damir',
                             'detail': 'Explicit budget approval is required; enable allow_paid and set the approved positive budget only afterwards'})
        if not os.environ.get('FAL_KEY'):
            blockers.append({'code': 'missing_key', 'owner': 'operator', 'detail': 'FAL_KEY must be set in the environment'})
        if importlib.util.find_spec('fal_client') is None:
            blockers.append({'code': 'missing_dependency', 'owner': 'operator', 'detail': 'Install creative/requirements-live.txt'})
        from core.schemas import Candidate
        if type(None) not in get_args(Candidate.model_fields['cost_usd'].annotation):
            blockers.append({'code': 'cost_contract', 'owner': 'Nikolay', 'detail': 'Candidate.cost_usd still cannot represent unknown cost'})
        for role in cfg['kinds']:
            profile = cfg['profiles'].get(role)
            if not isinstance(profile, dict) or not profile.get('model') or not profile.get('input_fields', {}).get('prompt'):
                blockers.append({'code': 'profile_missing', 'owner': 'creative', 'detail': f'Missing complete {role} profile'})
    compatibility = audit_core(required=False)
    if not compatibility['runtime_source_match']:
        blockers.append({'code': 'core_revision_unverified', 'owner': 'creative', 'detail': 'Runtime differs from reviewed integration'})
    return {'ready': not blockers, 'provider': cfg['provider'],
            'video_model': cfg['profiles'].get('video', {}).get('model'),
            'reviewed_revision': compatibility['reviewed_revision'], 'blockers': blockers,
            'warnings': ['No global spending cap is implemented by creative',
                         'Core OCR/planner/evaluators have separate authorization requirements',
                         'LTX profile caps generated clips at 121 frames; longer shots use renderer freeze-tail'],
            'network_calls': 0, 'paid_calls': 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    args = parser.parse_args(argv)
    try:
        result = inspect_config(args.config)
    except (GenerationError, OSError, ValueError, ImportError) as error:
        result = {'ready': False, 'blockers': [{'code': getattr(error, 'code', type(error).__name__)}],
                  'network_calls': 0, 'paid_calls': 0}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ready'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
