"""Bounded advisory concept comparison for CR-011/012; no provider calls.

Local checks compare mechanisms and ordered visual beats, not palette variants.
A pair review from the existing planner response can cover paraphrases; its
quotes are checked against the actual proposals, not treated as empirical proof.
"""
from __future__ import annotations

import re
import unicodedata


def _tokens(value):
    if not isinstance(value, str):
        return ()
    return tuple(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', value).casefold()))


def _beat(shot):
    fields = ('modality', 'subject', 'keyframe', 'camera_movement', 'end_state')
    actions = shot.get('subject_actions', [])
    if not isinstance(actions, list):
        return None
    beat = tuple(_tokens(shot.get(key)) for key in fields)
    if not all(beat):
        return None
    return (*beat, tuple(_tokens(action) for action in actions))


def local_duplicate_basis(a, b):
    """Conservative structural evidence, independent of proposed ratings."""
    mechanism = _tokens(a.get('narrative_device'))
    if not mechanism or mechanism != _tokens(b.get('narrative_device')):
        return None
    shots_a, shots_b = a.get('shots'), b.get('shots')
    if not isinstance(shots_a, list) or not isinstance(shots_b, list):
        return None
    if not 2 <= len(shots_a) == len(shots_b) <= 8:
        return None
    if any(not isinstance(s, dict) for s in shots_a + shots_b):
        return None
    beats_a, beats_b = tuple(map(_beat, shots_a)), tuple(map(_beat, shots_b))
    if None not in beats_a and beats_a == beats_b:
        return {'source': 'ordered_visual_beats', 'mechanism': a['narrative_device'],
                'shot_count': len(beats_a)}
    return None


def _quoted(concept, quote, fields):
    return (isinstance(quote, str) and 8 <= len(quote.strip()) and len(quote) <= 400
            and any(isinstance(value, str) and quote in value for value in fields(concept)))


def _mechanism_fields(concept):
    return [concept.get(key) for key in ('central_idea', 'narrative_device', 'story_logic')]


def _visual_quotes(concept, quotes):
    """Require two ordered keyframe anchors, not just a shared subject word."""
    shots = concept.get('shots', [])
    if not isinstance(shots, list) or not isinstance(quotes, list) or len(quotes) != 2:
        return False
    previous = -1
    for anchor in quotes:
        if not isinstance(anchor, dict):
            return False
        index = anchor.get('shot_index')
        if (type(index) is not int or not previous < index < len(shots)
                or not isinstance(shots[index], dict)):
            return False
        if not _quoted(shots[index], anchor.get('quote'), lambda shot: [shot.get('keyframe')]):
            return False
        previous = index
    return True


def bounded_pair_reviews(concepts, reviews):
    """Accept at most one grounded advisory comparison per unordered pair.

    Missing, malformed or contradictory reviews do not prove duplication.
    A model's semantic verdict is advisory even when its quoted evidence binds.
    """
    if not isinstance(reviews, list) or len(reviews) > 3:
        return {}
    out, seen = {}, set()
    for review in reviews:
        if not isinstance(review, dict):
            continue
        left, right = review.get('left_index'), review.get('right_index')
        if (type(left) is not int or type(right) is not int or left == right
                or not 0 <= left < len(concepts) or not 0 <= right < len(concepts)):
            continue
        pair = tuple(sorted((left, right)))
        if pair in seen:
            out.pop(pair, None)
            continue
        seen.add(pair)
        reason = review.get('reason')
        if (review.get('verdict') != 'duplicate' or not isinstance(reason, str)
                or not 0 < len(reason.strip()) or len(reason) > 500):
            continue
        if not all(_quoted(concepts[index], review.get(prefix + '_mechanism'), _mechanism_fields)
                   and _visual_quotes(concepts[index], review.get(prefix + '_visual'))
                   for index, prefix in ((left, 'left'), (right, 'right'))):
            continue
        out[pair] = {'source': 'planner_semantic_advisory', 'review': {
            'left_index': left, 'right_index': right, 'verdict': 'duplicate', 'reason': reason,
            **{prefix + '_mechanism': review[prefix + '_mechanism'] for prefix in ('left', 'right')},
            **{prefix + '_visual': [{'shot_index': a['shot_index'], 'quote': a['quote']}
                                  for a in review[prefix + '_visual']] for prefix in ('left', 'right')},
        }}
    return out


def advisory_rank(item):
    """Hard readiness first; originality matters among feasible concepts."""
    s = item['advisory_ratings']
    craft = (2*s['brand_specificity'] + 2*s['originality'] + 2*s['message_clarity']
             + s['visual_storytelling'] + s['emotional_potential']) / 8
    return (item['validation']['preproduction_ready'], craft,
            min(s['brand_specificity'], s['message_clarity']),
            s['technical_feasibility'], -item['index'])


def diverse_representatives(concepts, assessed, reviews=None):
    """Compare only eligible concepts, retaining the best representative.

    An invalid earlier proposal cannot disqualify an eligible later proposal.
    Return (retained indices, rejected-index -> comparison evidence).
    """
    pairs = bounded_pair_reviews(concepts, reviews)
    retained, rejected = [], {}
    eligible = [item for item in assessed if item['validation']['state'] != 'FAIL']
    for item in sorted(eligible, key=advisory_rank, reverse=True):
        index = item['index']
        for other in retained:
            basis = local_duplicate_basis(concepts[index], concepts[other])
            if basis is None:
                basis = pairs.get(tuple(sorted((index, other))))
            if basis is not None:
                rejected[index] = {**basis, 'representative_index': other}
                break
        else:
            retained.append(index)
    return retained, rejected
