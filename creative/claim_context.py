"""Conservative, source-bound quantity checks; not general semantic entailment."""
from __future__ import annotations

import re
import hashlib
from dataclasses import dataclass

QUANTITY = re.compile(r'[$£€]\s*\d[\d,]*(?:\.\d+)?|\b\d+(?:\.\d+)?\s*(?:%|GB\b|MP\b|mAh\b|watts?\b|hours?\b|years?\b)|(?<!\d)(?:18|19|20)\d{2}(?!\d)', re.I)
RELATIONS = {
    'price': (r'costs|is priced at|price is|price:', r'[$£€]\s*\d[\d,]*(?:\.\d+)?'),
    'capacity': (r'has a capacity of|capacity is|capacity:', r'\d+(?:\.\d+)?\s*(?:GB|mAh)'),
    'battery_life': (r'battery lasts|battery life is|battery life:', r'\d+(?:\.\d+)?\s*hours?'),
    'warranty': (r'has a warranty of|warranty is|warranty:', r'\d+(?:\.\d+)?\s*years?'),
    'discount': (r'offers a discount of|discount is|discount:', r'\d+(?:\.\d+)?\s*%'),
    'resolution': (r'resolution is|resolution:', r'\d+(?:\.\d+)?\s*MP'),
    'power': (r'power is|power:', r'\d+(?:\.\d+)?\s*watts?'),
    'founding_year': (r'was founded in|founded in|founding year:', r'(?:18|19|20)\d{2}'),
}


@dataclass(frozen=True)
class QuantityEvidence:
    entity: str
    relation: str
    literal: str
    statement: str
    source_id: str
    start: int
    end: int
    value_start: int
    value_end: int


def _clauses(text):
    # Do not split decimal quantities; only a period followed by whitespace
    # or a line break starts a new clause. Keep exact source offsets.
    for match in re.finditer(r'[^\n]+', text):
        line = match.group()
        for part in re.finditer(r'.+?(?:\.(?=\s|$)|$)', line):
            raw = part.group()
            statement = raw.strip()
            if statement:
                start = match.start() + part.start() + len(raw) - len(raw.lstrip())
                yield statement, start, start + len(statement)


def _key(text):
    return ' '.join(text.strip().rstrip('.').split())


def collect_quantity_evidence(direction):
    """Recognize explicit entity/relation/unit statements only, with narrowly scoped primary-brief descriptive forms.

    Bare values, unrelated entities, negatives and arbitrary paraphrases do not
    establish evidence. Source approval/hash validity remains planning's responsibility.
    """
    identity = direction['advertised_identity']
    result = []
    for source in direction['sources']:
        if source.get('approval') not in ('supplied_by_user', 'approved'):
            continue
        content = source.get('text')
        if not isinstance(content, str) or hashlib.sha256(content.encode('utf-8')).hexdigest() != source.get('sha256'):
            continue
        clauses = list(_clauses(content))
        for idx, (statement, start, end) in enumerate(clauses):
            for relation, (verb, value) in RELATIONS.items():
                match = re.fullmatch(r'(?i:(?:Product:\s*)?' + re.escape(identity) + r'\s+(?:' + verb + r'))\s*(?P<value>' + value + r')\.?', statement)
                if match:
                    result.append(QuantityEvidence(identity, relation, match['value'], statement, source['id'], start, end, start + match.start('value'), start + match.end('value')))
            # Backward-compatible event brief: title binds the advertised event;
            # an immediately preceding event-description clause and a canonical
            # teams-compete-for-prizes statement bind the amount to the prize pool.
            if source['id'] == 'brief' and idx > 0 and content.splitlines()[0].lstrip('# ').strip() == identity:
                previous, _, previous_end = clauses[idx-1]
                if '\n' not in content[previous_end:start] and re.fullmatch(r'A\s+[^.!?;]{0,160}\b(?:hackathon|competition|contest)\b[^.!?;]{0,160}\.?', previous, re.I):
                    match = re.fullmatch(r'Teams\s+[^.!?;]{0,180}\bcompete for\s+(?P<value>[$£€]\s*\d[\d,]*(?:\.\d+)?)\s+in prizes\.?', statement, re.I)
                    if match:
                        result.append(QuantityEvidence(identity, 'prize_pool', match['value'], statement, source['id'], start, end, start + match.start('value'), start + match.end('value')))
            # Existing supplied brand brief: the title binds its first descriptive
            # sentence only. Do not infer entity from a third-party catalog title.
            if (source['id'] == 'brief' and content.splitlines()[0].lstrip('# ').strip() == identity
                    and all(not prev[0].strip() or prev[0].startswith(('#', 'URL:')) for prev in clauses[:idx])):
                match = re.fullmatch(r'A[n]? [A-Za-z -]{1,80} founded in [A-Za-z -]{1,60} in (?P<value>(?:18|19|20)\d{2}) as a[n]? [A-Za-z -]{1,60}\.?', statement)
                if match:
                    result.append(QuantityEvidence(identity, 'founding_year', match['value'], statement, source['id'], start, end, start + match.start('value'), start + match.end('value')))
    # Conflicting amounts for the same entity/relation are not evidence for
    # choosing whichever source happens to suit a proposed advertisement.
    ambiguous = {e.relation for e in result if len({x.literal for x in result if x.relation == e.relation}) > 1}
    return [e for e in result if e.relation not in ambiguous]


def quantity_supported(text, evidence, *, fact=None, allow_bare=False):
    """Require each risky clause to be an exact supported assertion or bound display literal."""
    if not isinstance(text, str):
        return False
    if not QUANTITY.search(text):
        return True
    for statement, _, _ in _clauses(text):
        if not QUANTITY.search(statement):
            continue
        eligible = evidence
        if fact is not None:
            # The cited fact must overlap this exact source statement and contain
            # the quantity, not merely be a different fact with an identical number.
            eligible = [e for e in evidence if e.source_id == fact.get('source_id')
                        and type(fact.get('start')) is int and type(fact.get('end')) is int
                        and fact['start'] <= e.value_start
                        and fact['end'] >= e.value_end
                        and e.literal in fact.get('text', '')]
        if any(_key(statement) == _key(e.statement) and (fact is None or (fact['start'] <= e.start and fact['end'] >= e.end)) for e in eligible):
            continue
        if allow_bare:
            matches = [e for e in eligible if _key(statement) == _key(e.literal)]
            if matches and len({e.relation for e in matches}) == 1:
                continue
        return False
    return True


def quantity_claim_issues(concept, direction):
    """Check explicit claims, overlays and narrative strings; no new model calls."""
    evidence = collect_quantity_evidence(direction)
    facts = {f['id']: f for f in direction['facts']}
    issues = []
    for claim in concept.get('claims', []):
        if not isinstance(claim, dict):
            continue
        text = claim.get('text')
        if isinstance(text, str) and QUANTITY.search(text):
            fact = facts.get(claim.get('fact_id'))
            if not fact or not quantity_supported(text, evidence, fact=fact, allow_bare=True):
                issues.append(('UNSUPPORTED_FACT', None))
    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for key, child in value.items():
                if key in {'id', 'sha256', 'fact_id', 'fact_ids', 'brand_fact_ids', 'reference_ids', 'shot_id', 'capability_id', 'depends_on'}:
                    continue
                yield from strings(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from strings(child)
    narrative = {k:v for k,v in concept.items() if k not in ('claims', 'shots', 'assessment')}
    if any(not quantity_supported(s, evidence) for s in strings(narrative)):
        issues.append(('UNSUPPORTED_FACT', None))
    for shot in concept.get('shots', []):
        if not isinstance(shot, dict):
            continue
        sid = shot.get('shot_id')
        if any(not quantity_supported(s, evidence) for s in strings({k:v for k,v in shot.items() if k not in ('overlays', 'surface_text')})):
            issues.append(('UNSUPPORTED_FACT', sid))
        surface_claims = shot.get('surface_text', [])
        if isinstance(surface_claims, list):
            for row in surface_claims:
                if not isinstance(row, dict) or not isinstance(row.get('text'), str) or not QUANTITY.search(row['text']):
                    continue
                ids = row.get('fact_ids') if isinstance(row.get('fact_ids'), list) else []
                if not any(isinstance(fid, str) and fid in facts and
                           quantity_supported(row['text'], evidence, fact=facts[fid], allow_bare=True)
                           for fid in ids):
                    issues.append(('SURFACE_TEXT', sid))
        for overlay in shot.get('overlays', []):
            if not isinstance(overlay, dict):
                continue
            text = overlay.get('text')
            if not isinstance(text, str) or not QUANTITY.search(text):
                continue
            fact = facts.get(overlay.get('fact_id'))
            if overlay.get('role') == 'factual':
                ok = bool(fact) and quantity_supported(text, evidence, fact=fact, allow_bare=True)
            else:
                # Existing deterministic end-card may display exact primary-brief
                # required literals, but must not turn them into a new sentence.
                primary = [e for e in evidence if e.source_id == 'brief' and e.literal in direction.get('mandatory_copy', [])]
                ok = all(line in direction.get('mandatory_copy', []) for line in text.splitlines()) and quantity_supported(text, primary, allow_bare=True)
                ok = ok or quantity_supported(text, evidence)
            if not ok:
                issues.append(('OVERLAY_FACT', sid))
    return issues
