"""HAPE-001/002/003/007/008/011 (A parts): schemas and source-grounded intent."""
import pytest
from pydantic import ValidationError

from creative.prompt_engine.intent import extract_atoms, validate_intent_manifest
from creative.prompt_engine.schemas import (IntentManifest, PromptVersion, ReferenceBinding, SourceDocument,
                                            SpatialConstraint, TemporalSegment, text_sha256)
from hape_fixtures import BRIEF_TEXT, brief, manifest, plan, version


def kinds(m):
    return {(a.kind, a.source_text) for a in m.atoms}


# HAPE-001 ─ exact bytes, spans, Unicode
def test_source_bytes_and_spans_are_exact():
    m = manifest()
    src = m.sources[0]
    assert src.text == BRIEF_TEXT and src.sha256 == text_sha256(BRIEF_TEXT)
    for a in m.atoms:
        s = next(x for x in m.sources if x.source_id == a.source_id)
        assert s.text[a.start_char:a.end_char] == a.source_text


def test_span_or_hash_mismatch_is_rejected():
    m = manifest()
    data = m.model_dump(mode="json")
    data["atoms"][0]["start_char"] += 1
    data["atoms"][0]["end_char"] += 1
    with pytest.raises(ValidationError, match="span"):
        IntentManifest.model_validate(data)
    with pytest.raises(ValidationError, match="sha256"):
        SourceDocument(source_id="x", origin="user", text="abc", sha256=text_sha256("abd"))


def test_unicode_is_not_normalized_and_exact_copy_kept():
    text = 'Café «Весна −20 %» "Ünïcödé ™"'          # decomposed é, Cyrillic, symbols
    m = extract_atoms(brief(text), plan(overlays=False, facts=False))
    assert m.sources[0].text == text                             # no NFC/NFD rewrite
    assert ("text", "Весна −20 %") in kinds(m) and ("text", "Ünïcödé ™") in kinds(m)


# HAPE-002 ─ atoms: counts, relations, order, negation, money, URL; stable ids
def test_compound_semantics_are_atomised():
    m = manifest()
    by = {a.kind: a for a in m.atoms}
    q = next(a for a in m.atoms if a.kind == "quantity" and a.subject)
    assert (q.value, q.relation, q.subject) == ("2", "exactly", "red bottles")
    rel = next(a for a in m.atoms if a.kind == "relation")
    assert rel.relation == "left of" and "bottles" in rel.subject and "glass" in rel.object
    assert any(a.kind == "prohibition" and a.polarity == "negative" and "does not move" in a.source_text for a in m.atoms)
    assert any(a.kind == "event_order" and a.relation == "then" for a in m.atoms)
    assert ("quantity", "$29.99") in kinds(m) and ("text", "shop.example.com") in kinds(m)
    assert ("text", "Spring Sale $29.99") in kinds(m) and "camera" in by


def test_atom_ids_are_stable_and_unique():
    a, b = manifest(), manifest()
    assert [x.atom_id for x in a.atoms] == [x.atom_id for x in b.atoms]
    assert len({x.atom_id for x in a.atoms}) == len(a.atoms) and a.content_hash() == b.content_hash()


def test_no_fake_facts_and_ungrounded_required_fact_is_a_conflict():
    from core.schemas import BriefFact
    p = plan().model_copy(update={"facts": [BriefFact(fact_id="fact:award", value="Best of 2026", source_id="x")]})
    m = extract_atoms(brief(), p)
    assert any(c.kind == "ungrounded_fact" for c in m.conflicts)
    assert not any("Best of 2026" in a.source_text for a in m.atoms)
    assert all(a.origin != "inferred" for a in m.atoms)


# HAPE-003 ─ empty extraction / coverage
def test_empty_extraction_cannot_pass_by_accident():
    m = manifest()
    with pytest.raises(ValidationError, match="empty extraction"):
        IntentManifest(**{**m.model_dump(), "atoms": [], "conflicts": [], "empty_reason": "", "coverage_state": "complete",
                          "uncovered": []})


def test_uncovered_sentence_makes_coverage_partial():
    m = extract_atoms(brief(BRIEF_TEXT + " The mood should feel like a quiet Sunday morning garden."), plan())
    assert m.coverage_state == "partial" and any("Sunday" in u for u in m.uncovered)


def test_brand_history_and_source_url_are_context_but_explicit_display_copy_is_required():
    from agent.planner import read_brief, template_plan
    from pathlib import Path

    lv = read_brief(Path(__file__).resolve().parents[1] / "briefs/hidden/louis-vuitton.md")
    p = template_plan(lv, 0, duration_s=30)
    m = extract_atoms(lv, p)
    assert m.coverage_state == "complete"
    assert not any(a.kind == "quantity" and a.value == "1854" for a in m.atoms)
    assert any(a.relation == "source_metadata" and not a.mandatory for a in m.atoms)
    explicit = lv.model_copy(update={"text": lv.text + f'\nShow "{lv.url}" on the last card.'})
    m = extract_atoms(explicit, p)
    assert any(a.kind == "text" and a.value == lv.url and a.mandatory for a in m.atoms)


def test_delegation_is_optional_permission():
    m = extract_atoms(brief("Two blue cups on a table. Style is up to you."), plan(overlays=False, facts=False))
    d = [a for a in m.atoms if a.kind == "delegation"]
    assert d and not d[0].mandatory


# HAPE-004 (intent level) ─ contradictions recorded
def test_plan_camera_contradicting_user_is_a_conflict():
    m = manifest(p=plan(camera="slow dolly in"))
    assert any(c.kind == "contradiction" and "camera" in c.detail for c in m.unresolved)


def test_validate_manifest_binds_brief_and_plan():
    m = manifest()
    validate_intent_manifest(m, brief=brief(), plan=plan())
    with pytest.raises(ValueError, match="brief"):
        validate_intent_manifest(m, brief=brief(BRIEF_TEXT + " "), plan=plan())
    with pytest.raises(ValueError, match="plan"):
        validate_intent_manifest(m, brief=brief(), plan=plan(camera="tripod"))


# HAPE-007 (A part) ─ reference binding
def test_unapproved_or_unhashed_reference_is_not_bound():
    m = manifest(p=plan(ref_approved=False))
    assert not m.references and any(c.kind == "reference_unverified" for c in m.conflicts)
    with pytest.raises(ValidationError):
        ReferenceBinding(reference_id="r", sha256="a" * 64, kind="product", role="identity", allowed_uses=["keyframe"],
                         approved=False)
    with pytest.raises(ValidationError):
        ReferenceBinding(reference_id="r", sha256="NOTAHASH", kind="product", role="identity", allowed_uses=["keyframe"])


# HAPE-008 (A part) ─ temporal and spatial records
@pytest.mark.parametrize("start,end", [(-1, 1), (2, 2), (3, 1), (float("nan"), 1), (0, float("inf")), (True, 2)])
def test_bad_intervals_rejected(start, end):
    with pytest.raises(ValidationError):
        TemporalSegment(segment_id="t", start_s=start, end_s=end, event="e")


def test_overlap_and_out_of_range_rejected_unless_justified():
    m, p = manifest(), plan()
    v = version(m, p)
    segs = [TemporalSegment(segment_id="a", start_s=0, end_s=3, event="x"),
            TemporalSegment(segment_id="b", start_s=2, end_s=4, event="y")]
    with pytest.raises(ValidationError, match="overlap"):
        PromptVersion(**{**v.content(), "temporal_segments": segs})
    segs[1] = segs[1].model_copy(update={"overlap_reason": "crossfade between actions"})
    PromptVersion(**{**v.content(), "temporal_segments": segs})
    with pytest.raises(ValidationError, match="ends after"):
        PromptVersion(**{**v.content(), "temporal_segments": [TemporalSegment(segment_id="z", start_s=4, end_s=6, event="x")]})
    with pytest.raises(ValidationError, match="native"):
        PromptVersion(**{**v.content(), "temporal_mode": "native"})


@pytest.mark.parametrize("box", [(0.5, 0, 0.4, 1), (0, 0, 1.2, 1), (0, float("nan"), 1, 1), (0, 0.5, 1, 0.5)])
def test_bad_spatial_boxes_rejected(box):
    with pytest.raises(ValidationError):
        SpatialConstraint(constraint_id="c", object_ids=["o"], relation="left of", box=box)


def test_spatial_without_measurement_is_labelled_inferred():
    c = SpatialConstraint(constraint_id="c", object_ids=["bottle"], relation="left of glass", box=(0, 0, 0.5, 1))
    assert c.basis == "inferred"


# HAPE-011 (schema part) ─ deep immutability, strictness
def test_versions_are_deeply_immutable_and_strict():
    m, p = manifest(), plan()
    v = version(m, p)
    h = v.content_hash()
    with pytest.raises(Exception):
        v.components.append(v.components[0])
    with pytest.raises(Exception):
        v.components[0].atom_ids.append("x")
    with pytest.raises(ValidationError):
        v.model_copy(update={}).__class__(**{**v.content(), "unexpected": 1})
    with pytest.raises(ValidationError):
        PromptVersion(**{**v.content(), "shot_id": "../etc"})
    assert v.content_hash() == h
    assert PromptVersion(**{**v.content(), "created_at": "2030-01-01T00:00:00Z"}).content_hash() == h
