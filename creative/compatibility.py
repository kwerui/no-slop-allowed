"""Read-only runtime source check against the upstream revision actually reviewed."""

import hashlib
import importlib
import json
from pathlib import Path
from typing import get_args

from .provider import GenerationError


def canonical_hash(text):
    return hashlib.sha256((text.replace('\r\n', '\n').strip() + '\n').encode('utf-8')).hexdigest()


def audit_core(*, required=True):
    record = json.loads((Path(__file__).with_name('compatibility') / 'core-agent.json').read_text(encoding='utf-8'))
    checks = {}
    try:
        for name, expected in record['source_checks'].items():
            module = importlib.import_module(name[:-3].replace('/', '.'))
            path = Path(module.__file__)
            actual = canonical_hash(path.read_text(encoding='utf-8'))
            checks[name] = {'sha256': actual, 'matches': actual == expected}
        from core.schemas import Candidate
        nullable = type(None) in get_args(Candidate.model_fields['cost_usd'].annotation)
    except ImportError as error:
        raise GenerationError('core_missing', 'Core contracts and offline planner must be available as a separate dependency') from error
    matched = all(check['matches'] for check in checks.values())
    result = {'repository': record['repository'], 'branch': record['branch'],
              'reviewed_revision': record['revision'], 'runtime_source_match': matched,
              'source_checks': checks, 'candidate_cost_nullable': nullable,
              'known_blockers': record['known_blockers']}
    if required and not matched:
        raise GenerationError('core_revision_unverified', 'Runtime core differs from the reviewed revision; rerun compatibility review before claiming it verified')
    return result
