import pytest
from creative.experiments.pilot_exposure import asset_items, pilot_subgraph_items


def items(keys, motions, samples=16):
    return asset_items(keyframes=keys, motions=motions, identity_samples=samples,
        frame_samples=6, vlm_endpoint='vlm', ocr_endpoint='ocr')


def counts(rows):
    return {r['route']: r['count'] for r in rows}


def test_keyframe_reference():
    assert counts(items([1], [])) == {'upload': 4, 'vlm': 2, 'ocr': 1}


def test_motion_reference():
    assert counts(items([], [1])) == {'upload': 38, 'vlm': 17}


def test_no_reference():
    assert counts(items([0], [0])) == {'upload': 8, 'vlm': 2, 'ocr': 1}


def test_multiple_references_and_repeated_invocations():
    assert counts(items([2, 2], [2], samples=8)) == {'upload': 40, 'vlm': 13, 'ocr': 2}


def requests():
    return ([{'id': f'k{i}', 'stage': 'keyframe', 'endpoint': 'image', 'reference_sha256': str(i)} for i in range(2)] +
            [{'id': f'm{i}{j}', 'stage': 'motion', 'endpoint': f'video{j}', 'depends_on': f'k{i}'} for i in range(2) for j in range(2)])


def report(req):
    return pilot_subgraph_items(req, identity_samples=16, frame_samples=6,
        vlm_endpoint='vlm', ocr_endpoint='ocr')


def test_flower_subgraph():
    rows = report(requests())
    assert sum(r['count'] for r in rows) == 240
    assert counts(rows)['upload'] == 160
    assert counts(rows)['vlm'] == 72
    assert counts(rows)['ocr'] == 2
    assert all('usd_each' not in r and r['max_attempts'] == 1 for r in rows)


def test_unknown_dependency_and_duplicate_id():
    req = requests()
    req[-1]['depends_on'] = 'missing'
    with pytest.raises(ValueError):
        report(req)
    req = requests()
    with pytest.raises(ValueError):
        report(req + req[:1])


@pytest.mark.parametrize('bad', [True, -1, 1.5])
def test_invalid_reference_counts(bad):
    with pytest.raises(ValueError):
        items([bad], [])
