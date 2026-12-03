"""CR-014 through the planner itself (not only creative.claim_context): validate_concept accepts a quantity only
when an approved source states it for the ADVERTISED entity with a recognised relation and unit. Another
product's identical literal, or an unrecognised relation, fails closed. Conservative, not general entailment."""
from copy import deepcopy

import pytest

from agent.planner import fallback_concept
from core.schemas import Brief
from creative.planning import ground_brief, validate_concept
from creative.research import source_text_hash

BRIEF = Brief(brief_id='b', path='fixture', title='Aqua',
              text='# Aqua\nAqua keeps water cold all day.\nDelivery: 12 seconds, 16:9.')
QUANTITY = 'Quantitative assertion lacks matching advertised-entity/relation/unit source context'


def direction(text):
    return ground_brief(BRIEF, approved_sources=[{'id': 'catalog', 'approval': 'approved', 'text': text,
                                                  'sha256': source_text_hash(text)}])


def claim(d, text, fact_text=None):
    concept = deepcopy(fallback_concept(d))
    overlay = concept['shots'][1]['overlays'][0]
    overlay['text'] = text
    if fact_text is not None:
        overlay['fact_id'] = next(f['id'] for f in d['facts'] if f['text'] == fact_text)
    return validate_concept(concept, d)


def quantity_failures(result):
    return [i for i in result['issues'] if i['message'] == QUANTITY]


def test_advertised_entity_price_with_its_own_source_passes():
    d = direction('Aqua costs $50.')
    result = claim(d, 'Aqua costs $50.', 'Aqua costs $50.')
    assert result['state'] == 'PASS' and not quantity_failures(result)


@pytest.mark.parametrize('copy', ['Aqua costs $50.', 'Aqua Pro costs $50.'])
def test_another_products_literal_is_not_evidence_for_the_advertised_product(copy):
    d = direction('Aqua Pro costs $50.\nAqua is a steel bottle.')
    assert validate_concept(fallback_concept(d), d)['state'] == 'PASS'          # the unrelated fact alone is inert
    result = claim(d, copy, 'Aqua Pro costs $50.' if copy.startswith('Aqua Pro') else None)
    assert result['state'] == 'FAIL' and quantity_failures(result)


def test_unrecognised_relation_fails_closed():
    d = direction('Aqua stores 64 GB.')
    result = claim(d, 'Aqua stores 64 GB.', 'Aqua stores 64 GB.')
    assert result['state'] == 'FAIL' and quantity_failures(result)
