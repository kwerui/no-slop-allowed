import hashlib
from creative.claim_context import collect_quantity_evidence, quantity_supported, quantity_claim_issues


def direction(text, identity='Aqua', source_id='brief'):
    return {'advertised_identity': identity, 'sources': [{'id':source_id, 'text':text, 'sha256':hashlib.sha256(text.encode()).hexdigest(), 'approval':'supplied_by_user' if source_id=='brief' else 'approved'}], 'facts':[{'id':'f', 'source_id':source_id, 'text':text, 'start':0, 'end':len(text)}], 'mandatory_copy':[]}


def test_other_product_price_is_not_advertised_product_evidence():
    d=direction('Aqua Pro costs $50.', source_id='catalog')
    assert not collect_quantity_evidence(d)
    assert quantity_claim_issues({'claims':[{'text':'$50','fact_id':'f'}]}, d)
    assert quantity_claim_issues({'message':'Aqua costs $50.'}, d)


def test_exact_assertion_and_bound_quantity():
    d=direction('Aqua costs $50.', source_id='catalog')
    e=collect_quantity_evidence(d)
    assert len(e)==1 and e[0].relation=='price'
    assert quantity_supported('Aqua costs $50.',e)
    assert quantity_supported('$50',e,fact=d['facts'][0],allow_bare=True)
    assert not quantity_supported('Aqua offers a discount of $50.',e)
    assert not quantity_supported('Aqua costs $500.',e)
    assert not quantity_supported('Aqua does not cost $50.',e)


def test_capacity_cannot_become_battery_life():
    d=direction('Aqua capacity is 50 GB.')
    e=collect_quantity_evidence(d)
    assert quantity_supported('Aqua capacity is 50 GB.',e)
    assert not quantity_supported('Aqua battery life is 50 hours.',e)
    assert not quantity_supported('Aqua capacity is 50 mAh.',e)
    assert not quantity_supported('Aqua capacity is 50 Gb.',e)


def test_same_literal_from_wrong_source_cannot_be_used():
    d=direction('Aqua costs $50.',source_id='catalog')
    e=collect_quantity_evidence(d)
    assert not quantity_supported('$50',e,fact={**d['facts'][0],'source_id':'other'},allow_bare=True)


def test_legacy_event_prize_context():
    text='# Event\n\nA one-day creative AI hackathon from 36 Labs and fal at Ramen Space in Dalston, London. Teams build systems that turn briefs into finished videos and compete for $4,000 in prizes.\n'
    d=direction(text,identity='Event')
    d['mandatory_copy']=['Event','$4,000']
    e=collect_quantity_evidence(d)
    assert len(e)==1 and e[0].relation=='prize_pool'
    assert quantity_supported(text,e)
    assert not quantity_supported('Event costs $4,000.',e)
    assert not quantity_claim_issues({'shots':[{'shot_id':'s1','overlays':[{'role':'creative_label','text':'Event\n$4,000'}]}]},d)


def test_wrong_context_with_same_numeric_literal_in_overlay():
    d=direction('Aqua costs $50.', source_id='catalog')
    assert quantity_claim_issues({'shots':[{'shot_id':'s1','overlays':[{'role':'factual','text':'Aqua costs $50.' ,'fact_id':'missing'}]}]},d)


def test_unverified_source_hash_and_case_sensitive_units():
    d=direction('Aqua costs $50.')
    d['sources'][0]['sha256']='0'*64
    assert not collect_quantity_evidence(d)
    assert not collect_quantity_evidence(direction('Aqua capacity is 50 Gb.'))


def test_conflicting_prices_do_not_authorize_either():
    d=direction('Aqua costs $50.\nAqua costs $60.')
    assert not collect_quantity_evidence(d)


def test_literal_span_cannot_certify_full_statement():
    d=direction('Aqua costs $50.')
    e=collect_quantity_evidence(d)
    f={**d['facts'][0], 'start':11, 'end':14, 'text':'$50'}
    assert quantity_supported('$50',e,fact=f,allow_bare=True)
    assert not quantity_supported('Aqua costs $50.',e,fact=f,allow_bare=True)


def test_founding_year_and_unrelated_year():
    d=direction('Aqua was founded in 1854.')
    assert quantity_supported('Aqua was founded in 1854.',collect_quantity_evidence(d))
    assert not quantity_supported('Aqua Pro was founded in 1854.',collect_quantity_evidence(d))
    assert not collect_quantity_evidence(direction('Aqua Pro was founded in 1854.'))


def test_existing_louis_vuitton_brief():
    d=direction('# Louis Vuitton\n\nURL: https://www.louisvuitton.com/\n\nA French fashion house founded in Paris in 1854 as a trunk maker. Its collections include luggage, handbags, clothing, shoes and accessories.\n',identity='Louis Vuitton')
    e=collect_quantity_evidence(d)
    assert quantity_supported('A French fashion house founded in Paris in 1854 as a trunk maker.',e)


def test_nonsemantic_identifiers_are_not_commercial_assertions():
    d=direction('Aqua is a fictional product.')
    assert not quantity_claim_issues({'brand_fact_ids':['fact_2026_xyz'],'shots':[{'shot_id':'shot_2026','fact_ids':['fact_1854'],'reference_ids':['ref_2025']}]},d)
