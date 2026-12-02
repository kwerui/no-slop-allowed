"""Offline CR-011/012 unit regressions; no artistic or live-quality claim."""
from copy import deepcopy
from creative.concept_selection import (
    advisory_rank, bounded_pair_reviews, diverse_representatives, local_duplicate_basis,
)


def concept():
    return {'central_idea': 'A blank page becomes a stage for decisions',
            'narrative_device': 'single_visual_metaphor',
            'story_logic': 'Show a blank page then reveal a deliberate choice',
            'art_direction': {'palette': 'yellow'},
            'shots': [{'modality': 'deterministic_graphics', 'subject': 'A paper rectangle',
                       'keyframe': 'An empty page surrounded by generous negative space',
                       'camera_movement': 'hold', 'end_state': 'An empty page remains', 'subject_actions': []},
                      {'modality': 'deterministic_graphics', 'subject': 'A paper rectangle',
                       'keyframe': 'Three deliberate marks appear on the same page',
                       'camera_movement': 'hold', 'end_state': 'A marked page remains', 'subject_actions': []}]}


def item(index, *, ready=True, state='PASS', originality=2, feasibility=5, brand=4):
    return {'index': index, 'validation': {'preproduction_ready': ready, 'state': state},
            'advisory_ratings': {'brand_specificity': brand, 'originality': originality,
                                 'message_clarity': 4, 'visual_storytelling': 4,
                                 'emotional_potential': 3, 'technical_feasibility': feasibility}}


def test_cr011_paraphrased_idea_same_visual_beats_is_duplicate():
    a = concept(); b = deepcopy(a)
    b.update(central_idea='An unmarked sheet symbolises purposeful creative choice',
             story_logic='Begin with empty paper; resolve with a visible decision')
    b['art_direction']['palette'] = 'blue'
    b['shots'][0]['keyframe'] = 'AN EMPTY PAGE surrounded by generous negative space.'
    assert local_duplicate_basis(a, b)['source'] == 'ordered_visual_beats'
    assert diverse_representatives([a, b], [item(0), item(1)])[0] == [0]


def test_cr011_shared_mechanism_does_not_erase_distinct_visual_narrative():
    a = concept(); b = deepcopy(a)
    b['shots'][0]['keyframe'] = 'A room full of people choosing physical objects'
    assert local_duplicate_basis(a, b) is None
    assert diverse_representatives([a, b], [item(0), item(1)])[0] == [0, 1]


def pair(a, b):
    return {'left_index': 0, 'right_index': 1, 'verdict': 'duplicate',
            'left_mechanism': a['story_logic'], 'right_mechanism': b['story_logic'],
            'left_visual': [{'shot_index': i, 'quote': a['shots'][i]['keyframe']} for i in (0, 1)],
            'right_visual': [{'shot_index': i, 'quote': b['shots'][i]['keyframe']} for i in (0, 1)],
            'reason': 'Both use the same empty-to-marked-page metaphor and visual sequence.'}


def test_cr011_bounded_grounded_semantic_review_covers_visual_paraphrase():
    a = concept(); b = deepcopy(a)
    b['story_logic'] = 'From untouched sheet to visible decision'
    b['shots'][0]['keyframe'] = 'A blank sheet floats within open space'
    b['shots'][1]['keyframe'] = 'The paper bears three purposeful strokes'
    assert local_duplicate_basis(a, b) is None
    review = pair(a, b)
    kept, rejected = diverse_representatives([a, b], [item(0), item(1)], [review])
    assert kept == [0] and rejected[1]['source'] == 'planner_semantic_advisory'
    assert rejected[1]['representative_index'] == 0


def test_cr011_unbound_malformed_and_conflicting_reviews_do_not_exclude():
    a = concept(); b = deepcopy(a)
    b['shots'][0]['keyframe'] = 'An open sheet of blank paper'
    valid = pair(a, b)
    for reviews in ([{**valid, 'left_visual': 'fabricated quote'}],
                    [{**valid, 'left_visual': valid['left_visual'][:1]}],
                    [{**valid, 'left_visual': list(reversed(valid['left_visual']))}],
                    [{**valid, 'left_index': True}], [{**valid, 'left_index': 9}],
                    [valid, {**valid, 'verdict': 'distinct'}], [valid]*4,
                    [{**valid, 'verdict': 'uncertain'}], None, 'not a list'):
        assert bounded_pair_reviews([a, b], reviews) == {}
        assert diverse_representatives([a, b], [item(0), item(1)], reviews)[0] == [0, 1]


def test_cr011_invalid_or_unready_first_proposal_cannot_suppress_ready_duplicate():
    a = concept(); b = deepcopy(a)
    assert diverse_representatives([a, b], [item(0, state='FAIL', ready=False), item(1)])[0] == [1]
    kept, rejected = diverse_representatives([a, b], [item(0, state='NOT_VERIFIED', ready=False), item(1)])
    assert kept == [1] and rejected[0]['representative_index'] == 1


def test_cr012_originality_can_win_among_ready_concepts_but_not_bypass_readiness():
    generic = item(0, originality=1, feasibility=5)
    original = item(1, originality=5, feasibility=3)
    assert advisory_rank(original) > advisory_rank(generic)
    original['validation']['preproduction_ready'] = False
    assert advisory_rank(original) < advisory_rank(generic)


def test_cr012_novelty_alone_does_not_force_selection():
    generic = item(0, originality=3, feasibility=5, brand=5)
    original = item(1, originality=5, feasibility=3, brand=1)
    original['advisory_ratings']['message_clarity'] = 1
    assert advisory_rank(generic) > advisory_rank(original)
