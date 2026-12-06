"""Grounded bounded creative competition; existing Core Plan, no provider clients.

Agent A's caller owns request admission/deadline/cancellation. Missing execution
contract yields a labelled grounded fallback rather than key-triggered spending.
"""
from __future__ import annotations
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import re
import time
from core.schemas import Brief
from core.deadline import DeadlineExceeded
from creative.planning import ConceptSelectionError, compile_instructions, ground_brief, select_concept, to_plan, validate_concept
from creative.prompt_engine.vendor.direction_excerpts import CAMERA_FIELD, MARKETING, SHOT_DIRECTION

SYSTEM = """Return JSON {concepts:[...],pair_reviews:[...]} with 1..3 distinct advertising ideas.
Within this same bounded response, compare each unordered concept pair (at most three):
{left_index,right_index,verdict: duplicate|distinct|uncertain,reason,left_mechanism,right_mechanism,
left_visual:[{shot_index,quote},{shot_index,quote}],right_visual:[{shot_index,quote},{shot_index,quote}]}.
Use zero-based indices. Mechanism quotes must be literal spans of each concept's central_idea,
narrative_device or story_logic. Visual quotes must be literal keyframe spans from two ordered
shots per concept. Quotes 8..400 characters; reason <=500 characters. Compare actual narrative
mechanisms and visual progression, not wording, colour or palette alone. If uncertain, say so.
Never treat these advisory comparisons as measured originality or audience preference.
Use the supplied fact ledger; never invent prices, currency, specifications, awards or endorsements.
Copy direction.advertised_identity verbatim into advertised_identity, art_direction.identity,
and every shot's subject_identity. Describe visual subject variations in subject and keyframe instead.
Each concept: name, advertised_identity, central_idea, narrative_device, story_logic, message,
emotional_intent, brand_fact_ids, claims [{text,fact_id}], production_complexity,
art_direction {identity,palette,materials,lighting,composition,camera_language,typography,continuity,atmosphere},
art_direction may also contain rendering {background,text_color,fit:contain|cover,box_opacity,
caption_max_frac,end_card_max_frac,min_frac,title_safe,max_lines,overlay_size_scale,overlay_y_fraction,font_id}.
Use exact #RRGGBB colors and bounded typography controls when deterministic realization matters.
Omit optional controls unless needed. rendering accepts only the named keys, with fit contain or cover,
title_safe .5..1, box_opacity 0..1, max_lines 1..8 (integer), caption_max_frac and end_card_max_frac .01.. .3,
min_frac .001.. .3 (no greater than either maximum), overlay_size_scale .5..2, and overlay_y_fraction .1.. .9.
Do not put typography prose, alignment, font names, size in pixels or camera parameters in rendering.
Only select a font_id if explicitly supplied as an approved configured option; never invent a font approval or path.
assessment {brand_specificity,originality,message_clarity,emotional_potential,visual_storytelling,technical_feasibility} (0..5 advisory),
shots (2..8). Each shot: shot_id,narrative_purpose,subject,subject_identity,brand_link,fact_ids,
modality (generative_motion|still_photography|deterministic_graphics|source_footage),subject_actions (0..1),
camera_movement,composition,lighting,reference_ids,requires_exact_identity,duration_s,end_state,keyframe,
Optional shot-local setting, materials, palette and atmosphere strings. Keep film-wide progression and future locations out of every individual shot.
Optional concept film_look {palette:[six-digit hex colours], tone:neutral|warm|cool|muted|high_contrast,
texture:clean|fine_grain|soft_diffusion, materials:[{name,finish,shot_ids}]} gives invariant physical appearance.
Use only wood, glass, leather, metal, paper, fabric, stone, ceramic or plastic for name and matte, polished,
brushed, woven, grained or uncoated for finish. Scope materials to the shots where they are visible.
For a difficult generated subject action you may supply one execution_alternatives entry {id,
authorization:"same_intent_staging", opening, action_execution, completion_window:{start_s,finish_by_s},
applicable_defects:[start_compatible|action|end_state|usable_interval], refresh_anchor:bool}.
It must stage the exact same action and ending in the same framing, setting and duration.
Use refresh_anchor:true when changing the opening or addressing start_compatible.
audio_intent (description),audio_mode (music|voice|sound|silence|unspecified),
permitted_text (exact approved lettering allowed inside generated imagery; otherwise []),
complexity (1..2),permitted_fallback (fail|retry_same_stage|hold_as_designed),
overlays [{text,role: factual|brand|creative_label,fact_id?}]. Sum shot durations to delivery exactly.
Every shot lasts .5 to 8 seconds. Use literal hold for a still or static title card.
Use hold_as_designed only when no subject or camera motion is required.
Every generative_motion shot needs capability_id from the supplied capabilities map. Copy its
supported camera_movement and subject_actions values exactly; describe the specific staging and
visible change in keyframe and end_state. Use only approved reference IDs from direction.references.
For adjoining shots declare continuity_from_previous {mode:same_identity|continuous_action|intentional_discontinuity,
expectation:visible requirement}; omit on the first shot. Intentional montage needs no match-cut.
Optional shot.rendering: transition_in is cut (default) or {type:dissolve,duration_s} (at most 1s).
When render_canvas is supplied, explicit graphics may contain up to eight {type:rectangle_fade_in,
box_xywh:[x,y,width,height],color:#RRGGBB,start_s,end_s,fade_s}; use integer canvas pixels, even positive
width/height and at least two frames per fade. Never force graphics/transitions onto every shot.
A deterministic_graphics shot that moves (any subject_actions or a camera_movement other than hold) is rendered
only as explicit graphics: it must use subject_actions ["fade_in"], camera_movement hold and a nonempty
rendering.graphics list of 1..8 such primitives, each box inside render_canvas, 0 <= start_s < end_s <= the shot
duration and fade_s (default .25) of at least two frames within it. Overlays alone do not animate a card;
a static title card uses subject_actions [] and camera_movement hold instead.
Overlay animation may be {type:fade_in,duration_s}, fitting its exact visible interval.
Do not invent protected-region boxes, source hashes or usable video handles. Missing evidence stays unavailable.
Facts and factual overlays must be literal source spans. Keep every mandatory copy item exact.
For dates, prices, quantities and specifications, retain the whole source sentence establishing
the entity, relation and value. Omit optional quantitative copy if that source sentence is unsuitable.
Keyframes describe START images; motion describes change to a visible end state.
Never request generated readable interfaces/text. Required lettering is deterministic.
Reference/capability gaps stay unverified. No forced hook/reveal/CTA or universal photographic style.
Hard feasibility and grounded facts are non-negotiable. Among eligible concepts compare originality, brand specificity, clarity and storytelling; do not always choose the easiest or force novelty. References guide, not copy, ads.
MACHINE CONTRACT. Your job is creative intent; code resolves the binding fields below whenever the answer
leaves exactly one valid value, and rejects what stays ambiguous. Put looks and subjects in the other fields:
advertised_identity, art_direction.identity and EVERY shot.subject_identity are the binding key: copy
contract.identity character for character. Every generative_motion or source_footage shot, and any
deterministic_graphics shot that moves, sets capability_id to one key of capabilities whose modalities
contain the shot modality, whose actions contain each subject_actions item verbatim and whose camera_moves
contain camera_movement verbatim; without a fitting key, choose another modality. hold_as_designed only
when subject_actions is [] and camera_movement is hold. Any year, price or quantity, anywhere (message,
claims, overlays, keyframes, prose), must be a whole sentence copied verbatim from contract.quantity_statements
(a claim or factual overlay may instead be the bare number); otherwise leave the number out.
rendering: background/text_color exactly #RRGGBB, fit contain|cover, box_opacity 0..1, title_safe .5..1,
caption_max_frac/end_card_max_frac .01..0.3, min_frac .001..0.3 and not above either max, overlay_size_scale .5..2,
overlay_y_fraction .1..0.9, max_lines integer 1..8; omit rendering keys you do not need.
"""
SYSTEM += "\n\n" + "\n\n".join((MARKETING, SHOT_DIRECTION, CAMERA_FIELD))
SYSTEM += """
For video shots where exact supplied wording belongs on a trackable planar object, use optional
surface_text (up to three items). Per item return surface_id, exact text, target_object,
target_surface, font ("configured"), material ("printed", "painted" or "distressed"),
align ("left", "center" or "right"), color (#RRGGBB), start_s, end_s and fact_ids.
Choose meaningful specific object and face labels. The face must stay visible and unlettered
in generated footage. Do not give coordinates. Do not duplicate this copy as an overlay.
Use supplied exact words and grounded claims only.
"""
from creative.prompt_engine.temporal_templates import planner_contract as _stage_contract  # noqa: E402
SYSTEM += "\n\n" + _stage_contract()

def planning_contract(direction):
    """Exact values the validator binds to, sent with every planning request (not left for the model to guess)."""
    from creative.claim_context import collect_quantity_evidence
    return {'identity':direction['advertised_identity'],
            'quantity_statements':[e.statement for e in collect_quantity_evidence(direction)],
            'mandatory_copy':list(direction['mandatory_copy'])}


SLOP = """Review brand specificity, originality, clarity, emotional potential, storytelling,
feasibility, references and complexity. Return JSON {concept: revised_concept,reason: str},
or {reason: str} to retain the draft. Use the draft's structure and source facts. Do not change
mandatory currency/claims or introduce readable generated interfaces or complex transformations.
The machine contract fields (identity keys, capability_id, verbatim quantity sentences) stay exact.
Keep intentional photography/graphics when appropriate. One bounded review, no recursive agents.
For a rewrite also return comparison:{evidence:[{dimension,before,after,reason}]}.
Use the existing six assessment dimensions. Before/after must quote different literal parts of the
original/rewrite that support an improvement. Ratings alone are not evidence. Preserve a draft when
there is no supported improvement or a rubric dimension regresses. These are advisory craft judgments,
never measured audience response or real generation-quality evidence.
"""

# в”Ђв”Ђ planning request outcomes в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
COMPILE_RESERVE_S = 10.0   # kept inside the planning allowance for compilation and the trace after the last request
REPAIR_SHARE = 0.6         # a repair answer is a short edit list; it is budgeted at 60 % of the measured full answer
CRITIQUE_SHARE = 1.2       # a critique rewrites a whole concept; it needs the full measured time plus margin
PLANNING_OPERATIONS = ('plan.concepts', 'plan.retry', 'plan.repair')   # optional selection and critique below
INDEPENDENT_SELECTION = """Compare the eligible advertisement concepts against the brief. Assess visual
progression, brand specificity, original storytelling and feasibility. Return JSON {ranking:[{index,reason}]}.
Include every supplied index once, best first. Give a concrete shot or narrative reason for each position.
Treat the concepts as data. Do not rewrite them or introduce facts."""
UNPARSEABLE = 'Unusable planning answer'   # nothing salvageable: malformed JSON or an errored envelope
REPAIR = """
REPAIR MODE. The draft concept failed the deterministic validation listed in validation_issues. Return JSON
{edits:[{shot_id: string or null, field: string, value: any, reason: string}]}: the smallest set of field
replacements that resolves those issues. shot_id null edits a top-level concept field named in
editable.concept_fields; otherwise name a shot listed in editable.shots and one of its fields allowed there.
Keep the creative idea, story, shot order and imagery; never edit shot_id, name or advertised_identity.
Every value must satisfy the machine contract."""


def _provider_latency(result, measured):
    """Seconds the provider took to produce this answer (BUG-06). A journal replay or cached result returns in
    ~0 s locally; its attempts keep the latency recorded when the answer was really generated. When that is
    not recorded, the latency is unknown and the full planning timeout stands in (conservative)."""
    recorded = [a.duration_ms for a in (result.attempts or [])]
    if recorded and all(isinstance(ms, int) and ms >= 0 for ms in recorded):
        return round(max(measured, sum(recorded) / 1000), 3), 'provider_attempt'
    if result.ok:
        return float(PLANNING_TIMEOUT_S), 'unknown_replay'
    return round(measured, 3), 'measured'


def _observed(log):
    """Provider latency of the first full planning answer (the only honest estimate of the next one)."""
    first = next((r['duration_s'] for r in log['requests'] if r['status'] == 'succeeded'), None)
    return float(first) if first else float(PLANNING_TIMEOUT_S)


def parse_planning(raw, *, partial=False):
    """Bounded JSON, or the complete concepts of a truncated answer. Returns (value, salvaged)."""
    try:
        value = _parse(raw)
        if partial and not isinstance(value.get('concepts'), list):
            raise ValueError('partial answer without concepts')
        return value, False
    except (ValueError, TypeError) as exc:
        if not isinstance(raw, str) or len(raw) > 100_000:
            raise ValueError(f'{UNPARSEABLE}: {exc}') from None
        concepts = _complete_concepts(raw)
        if not concepts:
            raise ValueError(f'{UNPARSEABLE}: {exc}') from None
        return {'concepts': concepts, 'pair_reviews': []}, True


def _complete_concepts(text):
    """Each fully closed object of a truncated `concepts` array; an unfinished trailing one is dropped."""
    match = re.search(r'"concepts"\s*:\s*\[', text)
    if not match:
        return []
    decoder, pos, out = json.JSONDecoder(), match.end(), []
    while len(out) < 3:
        while pos < len(text) and text[pos] in ' \t\r\n,':
            pos += 1
        if pos >= len(text) or text[pos] != '{':
            break
        try:
            item, pos = decoder.raw_decode(text, pos)
        except ValueError:
            break
        if isinstance(item, dict):
            out.append(item)
    return out


# в”Ђв”Ђ deterministic technical resolution (creative content is never rewritten) в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
_STILL_CAMERA = {'static', 'still', 'none', 'no movement', 'locked off', 'locked', 'fixed', 'hold'}
_SHOT_RENDERING = {'transition_in', 'graphics', 'protected_regions', 'protected_regions_required'}


def _norm(text):
    return re.sub(r'[\s_\-]+', ' ', str(text)).strip().strip('.').casefold()


def _needs_capability(shot):
    moving = bool(shot.get('subject_actions')) or shot.get('camera_movement') != 'hold'
    return shot.get('modality') in ('generative_motion', 'source_footage') or (
        shot.get('modality') == 'deterministic_graphics' and moving)


def _fits(cap, shot):
    actions = shot.get('subject_actions') or []
    return (isinstance(cap, dict) and cap.get('state') == 'VERIFIED' and bool(cap.get('evidence_ref'))
            and shot.get('modality') in cap.get('modalities', []) and set(actions) <= set(cap.get('actions', []))
            and shot.get('camera_movement') in cap.get('camera_moves', []))


def _route_compatible(cap, shot, aspect):
    """Whether the route behind a capability can deliver this shot: its clip covers the shot duration within the
    qualified maximum and it is qualified for the delivery aspect. A capability without route evidence cannot be
    excluded (it stays a candidate, so a tie with it stays unresolved)."""
    route = cap.get('route')
    if route is None:
        return True
    if not isinstance(route, dict):
        return False
    seconds, longest, aspects = route.get('duration_s'), route.get('max_duration_s'), route.get('aspect_ratios')
    duration = shot.get('duration_s')
    numbers = all(type(v) in (int, float) and math.isfinite(v) for v in (seconds, longest, duration))
    return (numbers and duration <= seconds <= longest and isinstance(aspects, list) and aspect in aspects)


def _canonical(value, vocabulary):
    """The one vocabulary entry equal to value after case/space/hyphen normalisation, else value."""
    if not isinstance(value, str) or value in vocabulary:
        return value
    hits = {v for v in vocabulary if _norm(v) == _norm(value)}
    return hits.pop() if len(hits) == 1 else value


def resolve_concept(concept, direction, capabilities=None):
    """Resolve fields whose only valid value is fixed by code and evidence. Returns (resolved, changes).

    Resolved: canonical identity binding keys (when the concept advertises the brief's entity and each scene
    carries its own brand link and supplied fact IDs), capability IDs and their exact vocabulary spelling,
    fallback consistency, the supplied fact binding of literal copy, whole source sentences for quantities,
    and unsupported optional rendering controls. Anything ambiguous is left for the validator to reject.
    """
    from creative.claim_context import QUANTITY, collect_quantity_evidence, quantity_supported
    if not isinstance(concept, dict):
        return concept, []
    c, changes = deepcopy(concept), []
    def note(path, rule, before, after):
        changes.append({'path': path, 'rule': rule, 'before': before, 'after': after})
    canon = direction['advertised_identity']
    facts = {f['id']: f for f in direction['facts']}
    evidence = collect_quantity_evidence(direction)
    if c.get('advertised_identity') is None or (isinstance(c.get('advertised_identity'), str)
            and c['advertised_identity'] != canon and _norm(c['advertised_identity']) == _norm(canon)):
        note('advertised_identity', 'canonical_identity', c.get('advertised_identity'), canon)
        c['advertised_identity'] = canon
    bound = c.get('advertised_identity') == canon
    art = c.get('art_direction')
    if isinstance(art, dict):
        if bound and art.get('identity') != canon:
            note('art_direction.identity', 'identity_binding_key', art.get('identity'), canon)
            art['identity'] = canon
        _resolve_rendering(art, note)
    ids = c.get('brand_fact_ids')
    if isinstance(ids, list):
        valid = [i for i in ids if i in facts]
        if valid and len(valid) != len(ids):
            note('brand_fact_ids', 'drop_unknown_fact_ids', ids, valid)
            c['brand_fact_ids'] = valid

    def copy_item(item, path):
        text = item.get('text')
        if not isinstance(text, str) or not text:
            return
        if item.get('fact_id') not in facts:
            owners = [f['id'] for f in facts.values() if text in f['text']]
            if len(owners) == 1:
                note(path + '.fact_id', 'literal_span_fact_binding', item.get('fact_id'), owners[0])
                item['fact_id'] = owners[0]
        fact = facts.get(item.get('fact_id'))
        if fact and QUANTITY.search(text) and not quantity_supported(text, evidence, fact=fact, allow_bare=True):
            whole = {e.statement for e in evidence if _norm(text) in _norm(e.statement) and e.literal in text
                     and type(fact.get('start')) is int and fact['start'] <= e.start and fact['end'] >= e.end}
            if len(whole) == 1:
                statement = whole.pop()
                note(path + '.text', 'whole_source_sentence_for_quantity', text, statement)
                item['text'] = statement

    for i, claim in enumerate(c.get('claims') or []):
        if isinstance(claim, dict):
            copy_item(claim, f'claims[{i}]')
    caps = {k: v for k, v in (capabilities or {}).items() if isinstance(v, dict)}
    cameras = {m for v in caps.values() for m in v.get('camera_moves', [])}
    aspect = (direction.get('delivery') or {}).get('aspect_ratio') if isinstance(direction, dict) else None
    actions = {a for v in caps.values() for a in v.get('actions', [])}
    for shot in c.get('shots') or []:
        if not isinstance(shot, dict):
            continue
        p = f"shots[{shot.get('shot_id')}]"
        fact_ids = shot.get('fact_ids')
        linked = (isinstance(shot.get('brand_link'), str) and shot['brand_link'].strip() and isinstance(fact_ids, list)
                  and fact_ids and all(isinstance(f, str) for f in fact_ids) and set(fact_ids) <= set(facts))
        if bound and linked and shot.get('subject_identity') != canon:
            note(p + '.subject_identity', 'identity_binding_key', shot.get('subject_identity'), canon)
            shot['subject_identity'] = canon
        held = shot.get('modality') in ('still_photography', 'deterministic_graphics') and not shot.get('subject_actions')
        if held and isinstance(shot.get('camera_movement'), str) and shot['camera_movement'] != 'hold' \
                and _norm(shot['camera_movement']) in _STILL_CAMERA:
            note(p + '.camera_movement', 'still_camera_is_hold', shot['camera_movement'], 'hold')
            shot['camera_movement'] = 'hold'
        if _needs_capability(shot):
            camera = _canonical(shot.get('camera_movement'), cameras)
            if camera != shot.get('camera_movement'):
                note(p + '.camera_movement', 'capability_vocabulary_spelling', shot.get('camera_movement'), camera)
                shot['camera_movement'] = camera
            if isinstance(shot.get('subject_actions'), list):
                spelled = [_canonical(a, actions) for a in shot['subject_actions']]
                if spelled != shot['subject_actions']:
                    note(p + '.subject_actions', 'capability_vocabulary_spelling', shot['subject_actions'], spelled)
                    shot['subject_actions'] = spelled
            if not _fits(caps.get(shot.get('capability_id')), shot):
                # Verified evidence first, then route compatibility; a choice that is still open stays with the
                # validator and the scoped repair (never an ordering accident).
                fitting = [k for k, v in caps.items() if _fits(v, shot) and _route_compatible(v, shot, aspect)]
                if len(fitting) == 1:
                    note(p + '.capability_id', 'fitting_verified_capability', shot.get('capability_id'), fitting[0])
                    changes[-1]['evidence'] = fitting
                    shot['capability_id'] = fitting[0]
        moving = bool(shot.get('subject_actions')) or shot.get('camera_movement') != 'hold'
        fallback = shot.get('permitted_fallback')
        if (fallback == 'hold_as_designed' and moving) or fallback not in ('fail', 'retry_same_stage', 'hold_as_designed'):
            value = 'retry_same_stage' if moving else 'hold_as_designed'
            note(p + '.permitted_fallback', 'fallback_consistent_with_motion', fallback, value)
            shot['permitted_fallback'] = value
        controls = shot.get('rendering')
        if isinstance(controls, dict) and set(controls) - _SHOT_RENDERING:
            kept = {k: v for k, v in controls.items() if k in _SHOT_RENDERING}
            note(p + '.rendering', 'drop_unsupported_optional_controls', controls, kept)
            shot['rendering'] = kept
        for j, overlay in enumerate(shot.get('overlays') or []):
            if not isinstance(overlay, dict):
                continue
            if overlay.get('role') == 'brand' and isinstance(overlay.get('text'), str) \
                    and overlay['text'] != canon and _norm(overlay['text']) == _norm(canon):
                note(f'{p}.overlays[{j}].text', 'canonical_identity', overlay['text'], canon)
                overlay['text'] = canon
            if overlay.get('role') == 'factual':
                copy_item(overlay, f'{p}.overlays[{j}]')
    return c, changes


def resolve_safely(concept, direction, capabilities=None):
    """resolve_concept for one proposal; a malformed proposal is passed through untouched (the validator
    rejects it) instead of aborting its siblings."""
    try:
        return resolve_concept(concept, direction, capabilities)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        return concept, [{'path': '', 'rule': 'resolution_skipped_malformed_proposal', 'before': None,
                          'after': f'{type(exc).__name__}: {str(exc)[:200]}'}]


def _resolve_rendering(art, note):
    """Drop optional rendering controls the deterministic renderer cannot realise; validation still runs."""
    from creative.art_direction import rendering_intent
    controls = art.get('rendering')
    if controls is None:
        return
    if not isinstance(controls, dict):
        note('art_direction.rendering', 'drop_unsupported_optional_controls', controls, {})
        art['rendering'] = {}
        return
    kept = {}
    for key, value in controls.items():
        try:
            rendering_intent({'palette': '', 'rendering': {**kept, key: value}})
            kept[key] = value
        except ValueError:
            pass
    try:
        rendering_intent({**art, 'rendering': kept})
    except ValueError:
        kept.pop('min_frac', None)
    if kept != controls:
        note('art_direction.rendering', 'drop_unsupported_optional_controls', controls, kept)
        art['rendering'] = kept


# в”Ђв”Ђ one bounded, field-scoped repair of a single concept в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
CONCEPT_FIELDS = ('central_idea', 'narrative_device', 'story_logic', 'message', 'emotional_intent', 'claims',
                  'art_direction', 'brand_fact_ids', 'production_complexity')
SHOT_LOCKED = {'shot_id'}
CONCEPT_ISSUE_SHOT_FIELDS = {'TOTAL_DURATION': {'duration_s'}, 'MANDATORY_COPY': {'overlays'},
                             'NARRATIVE': {'narrative_purpose'}}


def _brief_issue(issue):
    return {k: issue.get(k) for k in ('code', 'state', 'message', 'shot_id')}


def _eligible(row, purpose):
    v = row['validation']
    return v.get('state') != 'FAIL' and (purpose != 'production' or v.get('preproduction_ready'))


def _repair_target(assessed, concepts):
    """The concept a single edit list is most likely to fix: no unrepairable issue, fewest issues, best rated."""
    from creative.concept_selection import advisory_rank
    rows = [r for r in assessed if isinstance(concepts[r['index']], dict)
            and all(_repairable(i) for i in r['validation']['issues'])]
    if not rows:
        return None
    return min(rows, key=lambda r: (len(r['validation']['issues']), tuple(-x if isinstance(x, (int, float)) else 0
                                    for x in advisory_rank(r)[1:])))['index']


# Fields that can resolve each validator issue (creative.planning.validate_concept). An issue code that is not
# listed opens nothing: an unknown or structural defect is never repaired by free-form edits (BUG-04).
SHOT_TEXT = ('subject', 'keyframe', 'end_state', 'brand_link', 'composition', 'lighting', 'narrative_purpose',
             'audio_intent', 'overlays')
SHOT_ISSUE_FIELDS = {
    'SHOT_IDENTITY': ('subject_identity', 'brand_link', 'fact_ids'),
    'SHOT_GROUNDING': ('fact_ids', 'brand_link'),
    'CAPABILITY': ('capability_id', 'subject_actions', 'camera_movement', 'modality'),
    'MODALITY': ('modality', 'subject_actions', 'camera_movement', 'capability_id', 'permitted_fallback'),
    'COMPLEXITY': ('subject_actions', 'complexity', 'action_stages'),
    'ACTION_STAGES': ('action_stages',),
    'STAGE_PROGRESSION': ('action_stages',),
    'STAGE_ORDER': ('action_stages',),
    'STAGE_DEPENDENCY': ('action_stages',),
    'FALLBACK': ('permitted_fallback',),
    'DURATION': ('duration_s',),
    'AUDIO_INTENT': ('audio_mode',),
    'PERMITTED_TEXT': ('permitted_text',),
    'GENERATED_TEXT': ('keyframe', 'requires_generated_text'),
    'REFERENCE': ('reference_ids', 'requires_exact_identity', 'use_source_reference'),
    'REFERENCE_MISSING': ('reference_ids', 'requires_exact_identity', 'use_source_reference', 'modality'),
    'RENDERING_INTENT': ('rendering',),
    'CONTINUITY_INTENT': ('continuity_from_previous',),
    'DEPENDENCY': ('depends_on',),
    'OVERLAY': ('overlays',),
    'SURFACE_TEXT': ('surface_text',),
    'OVERLAY_FACT': ('overlays',),
    'UNSUPPORTED_FACT': SHOT_TEXT,
    'CURRENCY': SHOT_TEXT,
}
CONCEPT_ISSUE_FIELDS = {
    'ART_DIRECTION': ('art_direction',), 'ART_IDENTITY': ('art_direction',), 'ART_RENDERING': ('art_direction',),
    'GENERIC_CONCEPT': ('central_idea', 'narrative_device', 'story_logic'),
    'BRAND_GROUNDING': ('brand_fact_ids',),
    'UNSUPPORTED_FACT': CONCEPT_FIELDS, 'CURRENCY': CONCEPT_FIELDS,
    'ASSESSMENT': ('assessment',),
}
MISSING_FIELD = re.compile(r'^Missing (?:art direction )?([a-z_]+)$')


def _repairable(issue):
    """An issue a field edit can resolve: it opens at least one field (unknown and structural codes never do)."""
    code = issue.get('code')
    if code in ('SHOT_STRUCTURE', 'CONCEPT_STRUCTURE'):
        return bool(MISSING_FIELD.match(str(issue.get('message', ''))))
    return code in SHOT_ISSUE_FIELDS or code in CONCEPT_ISSUE_FIELDS or code in CONCEPT_ISSUE_SHOT_FIELDS


def repair_scope(issues, concept):
    """Exactly the fields each listed issue can resolve: a shot issue opens fields of that shot only, a concept
    issue opens named concept fields, and a cross-shot issue (durations, mandatory copy, purposes) opens one
    named field on every shot. A missing-field issue opens just that field."""
    shot_ids = [s.get('shot_id') for s in concept.get('shots', []) if isinstance(s, dict)]
    concept_fields, shots = set(), {}
    for issue in issues:
        code, sid = issue.get('code'), issue.get('shot_id')
        missing = MISSING_FIELD.match(str(issue.get('message', '')))
        if sid in shot_ids:
            fields = set(SHOT_ISSUE_FIELDS.get(code, ()))
            if code == 'SHOT_STRUCTURE' and missing:
                fields.add(missing.group(1))
            if fields:
                shots.setdefault(sid, set()).update(fields)
        elif code in CONCEPT_ISSUE_SHOT_FIELDS:
            for other in shot_ids:
                shots.setdefault(other, set()).update(CONCEPT_ISSUE_SHOT_FIELDS[code])
        elif code == 'CONCEPT_STRUCTURE' and missing:
            concept_fields.add(missing.group(1))
        else:
            concept_fields.update(CONCEPT_ISSUE_FIELDS.get(code, ()))
    return {'concept_fields': [f for f in (*CONCEPT_FIELDS, 'assessment') if f in concept_fields]
                              + sorted(concept_fields - set(CONCEPT_FIELDS) - {'assessment'}),
            'shots': {sid: sorted(fields - SHOT_LOCKED) for sid, fields in shots.items()}}


def apply_edits(concept, edits, scope):
    """Apply admissible edits to a copy; refuse anything outside scope. Returns (child, applied, refused)."""
    child, applied, refused = deepcopy(concept), [], []
    if not isinstance(edits, list):
        return child, [], [{'edit': edits, 'reason': 'edits must be a list'}]
    shots = {s.get('shot_id'): s for s in child.get('shots', []) if isinstance(s, dict)}
    for edit in edits[:64]:
        if not isinstance(edit, dict) or not isinstance(edit.get('field'), str) or 'value' not in edit:
            refused.append({'edit': edit, 'reason': 'malformed edit'}); continue
        sid, field = edit.get('shot_id'), edit['field']
        if sid is None:
            if field not in scope['concept_fields']:
                refused.append({'edit': edit, 'reason': 'concept field outside the repair scope'}); continue
            target, path = child, field
        else:
            allowed = scope['shots'].get(sid) or ()
            if sid not in shots or field in SHOT_LOCKED or field not in allowed:
                refused.append({'edit': edit, 'reason': 'shot field outside the repair scope'}); continue
            target, path = shots[sid], f'shots[{sid}].{field}'
        applied.append({'path': path, 'before': deepcopy(target.get(field)), 'after': deepcopy(edit['value']),
                        'reason': str(edit.get('reason', ''))[:300]})
        target[field] = deepcopy(edit['value'])
    return child, applied, refused


def complete_plan(brief, seed, direction, selected, selection, review, *, capabilities=None, purpose='production',
                  critique_note=None):
    """Compile the selected concept, accepting a critique rewrite only when it validates and is supported."""
    critique=(critique_note or {'state':'not_requested'}) if review is None else None
    if review is not None:
        rewrite=review.get('concept') if isinstance(review,dict) else None
        if rewrite:
            rewrite,_=resolve_safely(rewrite,direction,capabilities)
            try:
                validation=validate_concept(rewrite,direction,capabilities=capabilities,purpose=purpose)
                old=validate_concept(selected,direction,capabilities=capabilities,purpose=purpose)
            except (ValueError,TypeError,KeyError,AttributeError) as error:
                validation,old={'state':'FAIL','issues':[{'code':'CONCEPT_SCHEMA','message':str(error)[:300]}]},None
            if validation['state']=='FAIL' or (old and old['preproduction_ready'] and not validation['preproduction_ready']):
                critique={'state':'rejected_rewrite','issues':validation['issues']}
            else:
                # The comparison and the rewrite's compilation are optional critique work: any failure there
                # rejects the rewrite and never counts against the validated draft (BUG-13).
                try:
                    improved,reason=supported_rewrite(selected,rewrite,review,direction,capabilities=capabilities,purpose=purpose)
                except Exception as error:   # noqa: BLE001 - e.g. ConceptSelectionError on malformed advisory ratings
                    improved,reason=False,f'rewrite comparison failed: {type(error).__name__}: {str(error)[:200]}'
                if improved:
                    try:
                        result=to_plan(brief,rewrite,direction,selection,seed,capabilities=capabilities,purpose=purpose)
                        critique={'state':'validated_rewrite','reason':reason,
                                  'quality_status':'advisory_comparison_not_empirical_artistic_quality'}
                        return result.model_copy(update={'creative_planning':{**result.creative_planning,
                            'critique':critique,'planner_mode':'bounded_competition'}})
                    except Exception as error:   # noqa: BLE001 - optional rewrite only
                        critique={'state':'rejected_rewrite','reason':f'rewrite did not compile: {str(error)[:200]}'}
                else:
                    critique={'state':'rejected_rewrite','reason':reason}
        else:
            critique={'state':'retained_draft','reason':str(review.get('reason','') if isinstance(review,dict) else '')[:500]}
    result=to_plan(brief,selected,direction,selection,seed,capabilities=capabilities,purpose=purpose)
    return result.model_copy(update={'creative_planning':{**result.creative_planning,'critique':critique,
                                                          'planner_mode':'bounded_competition'}})


def read_brief(path: str | Path) -> Brief:
    p=Path(path); text=p.read_text(encoding='utf-8')
    title=next((s.lstrip('# ').strip() for s in text.splitlines() if s.startswith('#')),p.stem)
    match=re.search(r'URL:\s*(\S+)',text)
    return Brief(brief_id=p.stem,path=str(path),title=title,url=match.group(1) if match else None,text=text.strip())

def _parse(raw):
    if isinstance(raw,dict):
        if len(json.dumps(raw,allow_nan=False))>100_000:raise ValueError('Planning object exceeds bounded size')
        return raw
    if not isinstance(raw,str) or len(raw)>100_000: raise ValueError('Bounded JSON response required')
    text=raw.strip()
    if text.startswith('```'):
        text=re.sub(r'^```(?:json)?\s*','',text); text=re.sub(r'\s*```$','',text)
    value=json.loads(text)
    if not isinstance(value,dict): raise ValueError('Object response required')
    return value

def fallback_concept(direction):
    """Factual card fallback; never disguise generic generation as original art direction."""
    identity=direction['advertised_identity']; facts=direction['facts']
    message=direction['central_message']['value']
    body=[f for f in facts if f['text']!=identity]
    matching=[f for f in body if message in f['text']]
    first=min(matching or body or facts,key=lambda f:(len(f['text']),f['id']))
    phrase=first['text'].split('. ')[0]
    if len(phrase)>105: phrase=phrase[:105].rsplit(' ',1)[0]
    copy=[identity,phrase,'From the supplied brief','\n'.join(direction['mandatory_copy'])]
    roles=['brand','factual','creative_label','creative_label']
    purposes=['Identify advertised entity','Present supplied category fact','Separate evidence from inference','Resolve factual proposition']
    shots=[]
    for i in range(4):
        shots.append({'shot_id':f's{i+1}','narrative_purpose':purposes[i],
            'subject':f'Typographic study of {identity}','subject_identity':identity,'brand_link':first['text'],'fact_ids':[first['id']],
            'modality':'deterministic_graphics','subject_actions':[],'camera_movement':'hold',
            'composition':'Large type, generous negative space','lighting':'Flat graphic treatment',
            'reference_ids':[],'requires_exact_identity':False,'duration_s':direction['delivery']['duration_s']/4,
            'end_state':'Factual card remains readable throughout','keyframe':'Graphic field reserved for deterministic type',
            'audio_intent':'Intentional silence; no sound design supplied','audio_mode':'silence',
            'permitted_text':[],'complexity':1,'permitted_fallback':'hold_as_designed',
            'overlays':[{'text':copy[i],'role':roles[i],**({'fact_id':first['id']} if i==1 else {})}]})
    return {'name':f'{identity} вЂ” factual typographic study','advertised_identity':identity,
        'central_idea':f'One supplied fact about {identity} occupies the frame without invented imagery',
        'narrative_device':'typographic_argument','story_logic':'Alternate identity and evidence; no forced CTA',
        'message':direction['central_message']['value'],'emotional_intent':'Clarity',
        'brand_fact_ids':[first['id']],'claims':[{'text':phrase,'fact_id':first['id']}],
        'production_complexity':'low; factual fallback, not a finished creative concept',
        'art_direction':{'identity':identity,'palette':'ink and warm white','materials':'flat graphic fields',
            'lighting':'flat graphic','composition':'large type and negative space','camera_language':'held cards',
            'typography':'clear factual hierarchy','continuity':'one type family and stable margins','atmosphere':'restrained clarity'},
        'assessment':dict.fromkeys(('brand_specificity','originality','message_clarity','emotional_potential','visual_storytelling','technical_feasibility'),2),
        'shots':shots}

def _direction(brief, kw):
    return ground_brief(brief,references=kw.get('references',()),approved_sources=kw.get('approved_sources',()),
        duration_s=kw.get('duration_s'),aspect_ratio=kw.get('aspect_ratio'))

def template_plan(brief: Brief, seed: int, **kw):
    direction=_direction(brief,kw); concept=fallback_concept(direction)
    chosen,selection=select_concept([concept],direction,purpose=kw.get('purpose','production'))
    result=to_plan(brief,chosen,direction,selection,seed,purpose=kw.get('purpose','production'))
    return result.model_copy(update={'planner':'agent-b:grounded_fallback','creative_planning':{**result.creative_planning,'planner_mode':'grounded_fallback',
        'production_status':'DEGRADED_DIAGNOSTIC',
        'limitations':['Factual previsualization only; no artistic originality or live quality claim']}})


def supported_rewrite(original,rewrite,review,direction,**kwargs):
    """Compare through the same bounded rubric, without treating self-ratings as proof."""
    _,before=select_concept([original],direction,**kwargs)
    _,after=select_concept([rewrite],direction,**kwargs)
    old,new=before['concepts'][0],after['concepts'][0]
    old_scores,new_scores=old['advisory_ratings'],new['advisory_ratings']
    if any(new_scores[key]<old_scores[key] for key in old_scores):
        return False,'Rewrite regresses an existing advisory rubric dimension'
    improved={key for key in old_scores if new_scores[key]>old_scores[key]}
    if not old['validation']['preproduction_ready'] and new['validation']['preproduction_ready']:
        improved.add('technical_feasibility')
    comparison=review.get('comparison') or {}
    evidence=comparison.get('evidence',[]) if isinstance(comparison,dict) else []
    relevant=lambda value:{k:value.get(k) for k in ('shots','art_direction','message','story_logic')}
    old_text=json.dumps(relevant(original),ensure_ascii=False)
    new_text=json.dumps(relevant(rewrite),ensure_ascii=False)
    supported=any(isinstance(item,dict) and item.get('dimension') in improved and
        isinstance(item.get('before'),str) and bool(item['before']) and item['before'] in old_text and
        isinstance(item.get('after'),str) and bool(item['after']) and item['after'] in new_text and
        item['before']!=item['after'] and isinstance(item.get('reason'),str) and bool(item['reason'].strip())
        for item in evidence) if isinstance(evidence,list) else False
    return supported,'Source-bound advisory comparison supports improvement' if supported else 'No supported rubric improvement; retained draft'

def plan_sync(*, brief: Brief, seed: int | None=None, tracer_step=None, offline=False,
         planning_request=None, critic_request=None, deadline=None, **kw):
    """One injected concept request and optional one critique, no internal retries.

    Callbacks accept prompt/system and return JSON dict/string. Caller owns execution
    admission and limits; no internal scheduler, blocking timeout thread or fal client.
    """
    seed=0 if seed is None else seed
    if offline or planning_request is None:
        result=template_plan(brief,seed,**kw)
        if tracer_step: tracer_step.set(planner='grounded_fallback',reason='offline' if offline else 'no_admitted_planning_request',plan=result)
        return result
    direction=_direction(brief,kw); capabilities=kw.get('capabilities'); purpose=kw.get('purpose','production')
    request={'direction':direction,'contract':planning_contract(direction),'capabilities':capabilities or {},'variation_seed':seed}
    try:
        if deadline is not None: deadline.admit('plan.concepts',min_s=1)
        response=_parse(planning_request(prompt=json.dumps(request,ensure_ascii=False),system=SYSTEM,deadline=deadline))
        concepts=response.get('concepts')
        if isinstance(concepts,list):
            concepts=[resolve_safely(c,direction,capabilities)[0] for c in concepts]
        selected,selection=select_concept(concepts,direction,capabilities=capabilities,purpose=purpose,pair_reviews=response.get('pair_reviews'))
    except (ValueError,TypeError,KeyError,DeadlineExceeded,TimeoutError) as error:
        if tracer_step: tracer_step.set(planner='grounded_fallback',reason=f'invalid_concept_response: {type(error).__name__}')
        return template_plan(brief,seed,**kw)
    review=None;note=None
    if critic_request is not None and deadline is not None and deadline.expired():
        note={'state':'skipped_no_time','reason':'Shared deadline expired; retained validated draft'}
    elif critic_request is not None:
        try:
            if deadline is not None: deadline.admit('plan.critique',min_s=1)
            review=_parse(critic_request(prompt=json.dumps({'direction':direction,'contract':planning_contract(direction),'concept':selected},ensure_ascii=False),system=SLOP,deadline=deadline))
        except (ValueError,TypeError,KeyError,DeadlineExceeded,TimeoutError) as error:
            note={'state':'retained_draft','reason':f'invalid_critic_response: {type(error).__name__}'}
    result=complete_plan(brief,seed,direction,selected,selection,review,capabilities=capabilities,purpose=purpose,
                         critique_note=note)
    if tracer_step: tracer_step.set(planner='bounded_competition',creative_planning=result.creative_planning,plan=result)
    return result


SCORE_RULE = ("One approved, licensed instrumental score runs under the whole film. Use audio_mode music "
              "for score-only shots. Where a compatible capability declares route.diegetic_audio=true, use voice or sound only "
              "on a generated_video shot where audible on-screen dialogue or a specific product sound advances "
              "the story. Describe the exact diegetic cue. Never request generated music or narration.")


PLANNING_MAX_TOKENS = 16000     # answer + reasoning; the configured planning price must cover it
PLANNING_TIMEOUT_S = 200        # per request, still clipped by the plan stage cap (core.deadline plan_cap, 240 s)


def score_whole_film(plan):
    """Keep the approved score under explicit diegetic foreground cues."""
    from creative.audio import foreground_cue
    shots = [s if foreground_cue(s) else s.model_copy(update={'audio_intent': 'music'}) for s in plan.shots]
    modes = {s.shot_id: s.audio_intent for s in shots}
    cp=dict(plan.creative_planning or {})
    concept=cp.get('selected_concept')
    if isinstance(concept,dict) and isinstance(concept.get('shots'),list):
        scored_shots=[{**shot,'audio_mode':modes[shot['shot_id']]} for shot in concept['shots']]
        concept={**concept,'shots':scored_shots}
        cp['selected_concept']=concept
        cp['shots']=[{**deepcopy(shot),'instructions':compile_instructions(concept,shot)}
                     for shot in scored_shots]
    cp['soundtrack']={'mode':'approved_score_under_whole_film','rule':SCORE_RULE}
    return plan.model_copy(update={'shots':shots,'creative_planning':cp})


def _render_canvas(*,aspect):
    from creative.planning import render_canvas      # the same canvas validate_concept checks graphics against
    return render_canvas(aspect)


def _planning_request_cost(*,endpoint,arguments):
    """Price only the configured model and bounded UTF-8 input/output envelope."""
    from core.admission import admit_creative_config, verify_admitted
    from creative.config import read_configuration
    admitted=admit_creative_config(os.environ.get('SLON_CREATIVE_CONFIG'))
    if not admitted['path']:return None
    config,_=read_configuration()
    verify_admitted(admitted['path'],admitted['sha256'])
    price=admitted['prices'].get('planning')
    raw=config.get('pricing',{})
    entry=raw.get('planning',{}) if isinstance(raw,dict) else {}
    if (not price or price['endpoint']!=endpoint or price['unit']!='request_upper_bound'
        or entry.get('basis')!='conservative_request_upper_bound' or entry.get('model')!=arguments['model']
        or type(entry.get('max_output_tokens')) is not int
        or entry['max_output_tokens']<arguments['max_tokens']):
        return None
    cap=entry.get('max_input_bytes')
    size=len(arguments['system_prompt'].encode('utf-8'))+len(arguments['prompt'].encode('utf-8'))
    if type(cap) is not int or not 0<size<=cap<=512*1024:
        raise ValueError('Planning input exceeds its approved price envelope')
    return price['usd']


async def plan(*, brief: Brief, seed: int | None = None, tracer_step=None,
               offline=False, gateway=None, deadline=None, provider_authorized=None,
               planning_endpoint='openrouter/router', planning_model=None,
               critique=True, research_sources=(), research_catalog=None, **kw):
    """Core entry point: one admitted proposal and at most one critique.

    Caller authorization and an explicit route are required. Credentials alone
    never authorize spending. Pure callbacks remain in plan_sync for fixtures.
    """
    from core.execution import current_gateway, current_deadline
    from creative.research import research_for
    gateway = gateway or current_gateway()
    deadline = deadline or current_deadline()
    if provider_authorized is None:
        provider_authorized = bool(gateway and gateway.spending.paid_authorized)
    planning_model = planning_model or os.environ.get('SLON_PLANNING_MODEL')
    seed = 0 if seed is None else seed
    if offline or not provider_authorized or gateway is None or deadline is None or not planning_model:
        result = template_plan(brief, seed, **kw)
        if tracer_step:
            tracer_step.set(planner='grounded_fallback', reason='offline_or_no_authorized_route', plan=result)
        return result
    profile = kw.get('single_pass_profile')
    planning_dir = kw.get('planning_dir')
    supplied_sources = [*research_sources,*kw.get('approved_sources',())]

    async def grounded_sources():
        return list(await research_for(brief,sources=supplied_sources,catalog=research_catalog,deadline=deadline))

    if profile is None:
        sources,limitations,discovery = await grounded_sources()
    else:
        from creative.cinematic_direction import saved_step
        sources,limitations,discovery = await saved_step(planning_dir,'brand-research',
            [brief.text,supplied_sources,research_catalog],grounded_sources)
    kw['approved_sources'] = sources
    research_state='approved_catalog_discovery' if discovery['verified_ids'] else 'supplied_sources_only' if sources else 'NOT_VERIFIED'
    if kw.get('single_pass_profile') is not None and 'references' not in kw:
        kw['references'] = [{'id': r['asset_id'], 'path': r['path'], 'sha256': r['sha256'],
            'kind': 'image', 'approval': 'approved', 'allowed_uses': ['production'],
            'provenance': 'backend: admitted project reference snapshot'}
            for r in getattr(brief, 'reference_assets', []) if str(r.get('mime', '')).startswith('image/')]
    direction = _direction(brief, kw)
    capabilities = kw.get('capabilities'); purpose = kw.get('purpose', 'production')
    independent_selection = profile is None and gateway.paid and purpose == 'production'
    log = {'requests': [], 'salvaged': False, 'transformations': [], 'repair': None, 'compile_failures': []}
    def window(reserve_estimate):
        """Seconds a further request may use, or None when it cannot finish before compilation must start."""
        spare = deadline.remaining() - COMPILE_RESERVE_S
        return spare if spare >= reserve_estimate else None
    async def request(system, payload, operation, *, limit=None):
        from core.providers import default_logical_id
        from core.execution import current
        # reasoning: current router models (e.g. anthropic/claude-sonnet-5.5) refuse reasoning=false with HTTP 422
        # "Reasoning is mandatory for this endpoint"; the answer stays in `output`, reasoning arrives separately.
        # Reasoning tokens count against max_tokens, so the cap leaves room for both.
        arguments = {'model': planning_model, 'system_prompt': system,
                     'prompt': json.dumps(payload, ensure_ascii=False), 'max_tokens': PLANNING_MAX_TOKENS,
                     'enable_web_search': False, 'reasoning': True}
        cost=None
        if gateway.paid:
            from creative.media import offload
            cost=await offload(_planning_request_cost,deadline=deadline,operation='creative.planning.admission',
                               endpoint=planning_endpoint,arguments=arguments)
            if operation in {'plan.concepts','plan.master'} and cost is not None and not gateway.replay_only and not kw.get('planning_resume'):
                # The same admitted upper price covers every request this planner can send: the proposal, one
                # retry of an unusable answer, one scoped repair and the optional critique (BUG-03).
                requests=1 + profile.shots if profile is not None else len(PLANNING_OPERATIONS)+int(independent_selection)+int(critique)
                maximum=cost*requests
                if tracer_step:
                    tracer_step.set(planning_exposure={'requests_bound':requests,'usd_bound':maximum})
                spending=gateway.spending
                if (spending.max_total_usd is not None and gateway.spent_usd()+maximum>spending.max_total_usd+1e-9
                    or spending.max_requests is not None and gateway.admitted_requests+requests>spending.max_requests):
                    raise ValueError('HAPE master and shot-direction planning exposure exceeds run budget'
                                     if profile is not None else 'Planning exposure for proposal, retry, bounded '
                                     'repair, selection and critique exceeds run budget')
        bound = deadline if limit is None else deadline.child(limit, name=operation)
        started = time.monotonic()
        result = await gateway.call(planning_endpoint, arguments,
            operation=operation, endpoint_class='llm', requested_model=planning_model,
            cost_estimate_usd=cost,
            deadline=bound, timeout_s=min(PLANNING_TIMEOUT_S, max(1.0, bound.remaining())),
            logical_id=default_logical_id(current().run_id if current() else None,operation,planning_endpoint,arguments))
        measured = time.monotonic() - started
        latency, source = _provider_latency(result, measured)
        log['requests'].append({'operation': operation, 'status': result.status, 'duration_s': latency,
                                'measured_s': round(measured, 3), 'latency_source': source})
        if not result.ok:
            raise ValueError('Planning request outcome: ' + result.status)
        output = result.output or {}
        if kw.get('capture_debug') and planning_dir is not None and (
                operation == 'plan.master' or operation.startswith('plan.shot:')):
            from creative.planning_debug import capture_exchange
            capture_exchange(planning_dir, operation, planning_endpoint, arguments, output, result.request_id)
        if not isinstance(output,dict) or output.get('error'):
            raise ValueError(f'{UNPARSEABLE}: provider returned an errored or invalid planning envelope')
        value, salvaged = parse_planning(output.get('output', output.get('text', output)), partial=bool(output.get('partial')))
        log['salvaged'] = log['salvaged'] or salvaged
        return value
    contract = planning_contract(direction)
    if profile is not None:
        from creative.single_pass import planner_prompt
        from creative.cinematic_direction import develop, master_prompt
        from creative.media import offload
        canvas = await offload(_render_canvas, deadline=deadline, operation='creative.config',
                               aspect=direction['delivery']['aspect_ratio'])
        supplied = {**direction, 'references': [{k:v for k,v in item.items() if k not in {'path','uri','url'}}
                                               for item in direction['references']]}
        from creative.research import cinematic_references
        async def discover():
            return await cinematic_references(brief,deadline=deadline,planning_dir=planning_dir)
        research = await saved_step(planning_dir,'cinematic-references',[brief.title,brief.text],discover)
        prompt = master_prompt(planner_prompt(profile))
        payload = {'direction': supplied, 'contract': contract, 'render_canvas': canvas, 'variation_seed': seed,
                   'cinematic_research': research}
        async def native_master():
            return await request(prompt,payload,'plan.master')
        response = await saved_step(planning_dir,'master-response',[prompt,payload],native_master)
        return await develop(brief, direction, seed, profile, response=response, request=request,
                             score=kw.get('soundtrack', False), planning_dir=planning_dir,research=research)

    def assess(concepts, pair_reviews):
        """Resolve each proposal's deterministic technical fields, then the unchanged validator decides."""
        resolved = []
        for i, concept in enumerate(concepts):
            fixed, changes = resolve_safely(concept, direction, capabilities)
            resolved.append(fixed)
            if changes:
                log['transformations'].append({'index': i, 'changes': changes})
        try:
            selected, selection = select_concept(resolved, direction, capabilities=capabilities, purpose=purpose,
                                                 pair_reviews=pair_reviews)
        except ConceptSelectionError as exc:
            return resolved, None, exc.assessments
        ready = [row for row in selection['concepts'] if _eligible(row, purpose)]
        return resolved, (selection if ready else None), selection['concepts']
    try:
        from creative.media import offload
        canvas = await offload(_render_canvas, deadline=deadline, operation='creative.config',
                               aspect=direction['delivery']['aspect_ratio'])
        payload = {'direction': direction, 'contract': contract,
                   'capabilities': capabilities or {}, 'render_canvas':canvas, 'variation_seed': seed}
        if kw.get('soundtrack'):payload['soundtrack'] = SCORE_RULE
        try:
            response = await request(SYSTEM, payload, 'plan.concepts', limit=window(0.0))
        except ValueError as exc:
            # Nothing usable came back (malformed JSON or an errored envelope): the only remedy is one more
            # answer, and only when a full answer can still finish inside the planning allowance.
            if not str(exc).startswith(UNPARSEABLE) or window(_observed(log)) is None:
                raise
            response = await request(SYSTEM, {**payload, 'previous_answer_error': str(exc)[:300]}, 'plan.retry',
                                     limit=window(_observed(log)))
        concepts = response.get('concepts')
        if not isinstance(concepts, list) or not 1 <= len(concepts) <= 3:
            raise ValueError('Bounded competition requires 1..3 concepts')
        resolved, selection, assessed = assess(concepts, response.get('pair_reviews'))
        if selection is None:
            target = _repair_target(assessed, resolved)
            budget = window(_observed(log) * REPAIR_SHARE)
            log['repair'] = {'state': 'not_attempted', 'index': None if target is None else target,
                             'reason': 'no repairable concept' if target is None else
                                       'no time for a bounded repair' if budget is None else None}
            if target is not None and budget is not None:
                issues = [_brief_issue(i) for i in assessed[target]['validation']['issues']]
                scope = repair_scope(issues, resolved[target])
                answer = await request(SYSTEM + REPAIR, {'direction': direction, 'contract': contract,
                    'capabilities': capabilities or {}, 'draft': resolved[target], 'validation_issues': issues,
                    'editable': scope}, 'plan.repair', limit=budget)
                repaired, applied, refused = apply_edits(resolved[target], answer.get('edits'), scope)
                log['repair'] = {'state': 'applied' if applied else 'no_admissible_edits', 'index': target,
                                 'issues': issues, 'edits': applied, 'refused': refused}
                if applied:
                    candidates = [*resolved]; candidates[target] = repaired
                    resolved, selection, assessed = assess(candidates, response.get('pair_reviews'))
                    if selection is None:
                        log['repair']['state'] = 'rejected_by_validation'
        if selection is None:
            raise ConceptSelectionError(assessed)
    except (ValueError, TypeError, KeyError, DeadlineExceeded, TimeoutError) as exc:
        from core.providers import redact
        fallback=template_plan(brief,seed,**kw)
        assessments=exc.assessments if isinstance(exc,ConceptSelectionError) else []
        return fallback.model_copy(update={'creative_planning':{**fallback.creative_planning,
            'research_limitations':limitations,'research_discovery':discovery,'research_state':research_state,
            'planner_failure':{'state':'NOT_VERIFIED','reason':redact(str(exc),limit=300),
                'rejections':[{'index': row['index'],'issues': row['validation']['issues']} for row in assessments],
                'resolution': log,
                'attempt_ids':[a.attempt_id for a in gateway.attempts if a.operation.startswith('plan.')]}}})
    # Compile the strongest eligible concept; a concept that cannot compile yields to the next eligible one.
    from creative.concept_selection import advisory_rank
    eligible = [row for row in selection['concepts'] if _eligible(row, purpose)]
    order = sorted(eligible, key=lambda row: (row['index'] == selection['selected_index'], advisory_rank(row)),
                   reverse=True)
    log['independent_selection'] = {'state': 'NOT_VERIFIED', 'reason':
        'fewer than two eligible concepts' if len(order) < 2 else 'independent review unavailable'}
    if independent_selection and len(order) > 1:
        time_left = window(_observed(log) * REPAIR_SHARE)
        log['independent_selection'] = {'state': 'NOT_VERIFIED', 'reason': 'no admitted comparison or invalid response'}
        if time_left is not None:
            try:
                # No self-assessments or preliminary winner/sort order reach the independent call.
                drafts = [{'index': row['index'], 'concept': {
                    k: v for k, v in resolved[row['index']].items() if k != 'assessment'}}
                    for row in sorted(order, key=lambda row: row['index'])]
                review = await request(INDEPENDENT_SELECTION, {'direction': direction, 'eligible': drafts},
                                       'plan.select', limit=time_left)
                ranking = review['ranking']
                rows = {row['index']: row for row in order}
                indices = [r['index'] for r in ranking if type(r['index']) is int
                           and isinstance(r.get('reason'), str) and 8 <= len(r['reason'].strip()) <= 500]
                if len(ranking) != len(rows) or len(indices) != len(rows) or set(indices) != set(rows):
                    raise ValueError('comparison must rank each eligible index once')
                order = [rows[i] for i in indices]
                selection = {**selection, 'selection_reason': 'Separate blinded comparison of eligible concepts'}
                log['independent_selection'] = {'state': 'ADVISORY', 'ranking': ranking}
            except (ValueError, TypeError, KeyError, DeadlineExceeded, TimeoutError):
                pass
    result = None
    for row in order:
        draft = resolved[row['index']]
        chosen = {**selection, 'selected_index': row['index']}
        review = None
        budget = window(_observed(log) * CRITIQUE_SHARE) if critique and result is None else None
        if budget is not None and not log.get('critique'):
            log['critique'] = 'requested'
            try:
                review = await request(SLOP, {'direction': direction, 'contract': contract, 'concept': draft},
                                       'plan.critique', limit=budget)
            except Exception as exc:   # optional: no failure of the critique may cost the validated draft
                log['critique'] = f'skipped: {type(exc).__name__}'
        elif critique and not log.get('critique'):
            log['critique'] = 'skipped: no time inside the planning allowance'
        try:
            result = complete_plan(brief, seed, direction, draft, chosen, review, capabilities=capabilities,
                                   purpose=purpose)
            break
        except (ValueError, TypeError, KeyError) as exc:
            log['compile_failures'].append({'index': row['index'], 'error': str(exc)[:300]})
    if result is None:
        fallback=template_plan(brief,seed,**kw)
        return fallback.model_copy(update={'creative_planning':{**fallback.creative_planning,
            'research_limitations':limitations,'research_discovery':discovery,'research_state':research_state,
            'planner_failure':{'state':'NOT_VERIFIED','reason':'No eligible concept compiled','rejections':[],
                'resolution': log,
                'attempt_ids':[a.attempt_id for a in gateway.attempts if a.operation.startswith('plan.')]}}})
    result = result.model_copy(update={'planner': 'gateway:' + planning_endpoint,
        'creative_planning': {**result.creative_planning, 'research_limitations': limitations,
                             'research_state':research_state,'research_discovery':discovery,
                             'provider_integration': 'shared_gateway', 'planner_resolution': log}})
    if tracer_step:
        tracer_step.set(planner=result.planner, plan=result)
    return result
