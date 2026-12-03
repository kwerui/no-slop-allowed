"""Source-grounded atomic intent (HAPE-001..004, 007). Pure and deterministic: no network, no LLM.

The baseline extractor finds requirements it can ground exactly (quoted copy, prices/URLs/percentages, counts,
negations, spatial relations, event order, camera behaviour, durations, colours, delegation) plus the plan's
per-shot action/end state/camera and required BriefFacts. Every atom carries the exact source span. A sentence no
atom covers makes coverage `partial`: downstream verification is then UNKNOWN for that text, never PASS.
"""
from __future__ import annotations

import re
from typing import Iterable

from core.lineage import canonical_hash
from core.schemas import Brief, Plan

from .schemas import (IntentAtom, IntentConflict, IntentManifest, ReferenceBinding, SourceDocument, text_sha256)

EXTRACTOR_VERSION = "hape-intent/2"

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "single": 1, "pair of": 2, "dozen": 12}
COLOURS = ("red", "orange", "yellow", "green", "blue", "purple", "violet", "pink", "black", "white", "grey", "gray",
           "brown", "gold", "silver", "beige", "teal", "navy", "crimson", "turquoise")
STATIC_CAMERA = ("static", "locked-off", "locked off", "tripod", "fixed camera", "still camera", "no camera movement",
                 "camera does not move", "not a handheld", "no handheld")
MOVING_CAMERA = ("handheld", "hand-held", "dolly", "pan", "tilt", "zoom", "tracking", "orbit", "crane", "push in",
                 "push-in", "pull back", "whip", "drone", "steadicam", "arc shot")
RELATIONS = ("to the left of", "to the right of", "left of", "right of", "in front of", "behind", "above", "below",
             "on top of", "under", "beside", "next to", "inside", "between")
NEGATION = re.compile(r"(?i)\b(no|not|never|without|avoid|don't|do not|doesn't|does not|mustn't|must not|nothing)\b")
ORDER = re.compile(r"(?i)\b(then|after that|afterwards|followed by|before|after|finally|until)\b")
DELEGATION = re.compile(r"(?i)\b(creative freedom|up to you|your choice|any style|surprise me|open to ideas|"
                        r"free hand|you decide)\b")
QUOTED = re.compile(r"\"([^\"\n]{1,400})\"|“([^”\n]{1,400})”|«([^»\n]{1,400})»|'([^'\n]{2,400})'(?=[\s.,;:!?)]|$)")
MONEY = re.compile(r"(?:[$€£¥₽]\s?\d(?:[\d.,]*\d)?|\d[\d.,]*\s?(?:USD|EUR|GBP|RUB|руб\.?|₽|\$|€|£))")
URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s\"'<>]+|\b(?:[a-z0-9-]+\.)+(?:com|io|ai|org|net|ru|co|app|dev)\b(?:/[^\s]*)?")
PERCENT = re.compile(r"\d+(?:[.,]\d+)?\s?%")
DURATION = re.compile(r"(?i)\b\d+(?:[.,]\d+)?\s?(?:s|sec|secs|second|seconds|сек)\b")
COUNT = re.compile(r"(?i)\b(?:(exactly|only|precisely)\s+)?(\d+|" + "|".join(NUMBER_WORDS) + r")\s+((?:[a-z-]+\s){0,2}[a-z-]+?s)\b")
SENTENCE = re.compile(r"[^.!?\n;]+[.!?;]?")
BRAND_BACKGROUND = re.compile(
    r"(?i)(?:A [\w -]{1,80} founded in [\w -]{1,80} in \d{4} as an? [\w -]{1,80}"
    r"|Its collections include [\w ,&-]{1,200})\.")


def facts_pattern_hits(text: str) -> list[str]:
    """Factual tokens (prices, URLs, percentages) a generator prompt must not invent."""
    return [m.group(0).strip() for p in (MONEY, URL, PERCENT) for m in p.finditer(text)]


def _source(source_id: str, text: str, origin: str) -> SourceDocument:
    return SourceDocument(source_id=source_id, origin=origin, text=text, sha256=text_sha256(text))


class _Builder:
    def __init__(self):
        self.atoms: dict[str, IntentAtom] = {}

    def add(self, src: SourceDocument, start: int, end: int, kind: str, **kw) -> str:
        text = src.text[start:end]
        # trim whitespace without breaking the exact-span invariant
        lead = len(text) - len(text.lstrip())
        start, end = start + lead, end - (len(text) - len(text.rstrip()))
        if end <= start:
            return ""
        atom_id = f"atom:{kind}:{canonical_hash([src.sha256, start, end, kind])[:12]}"
        if atom_id not in self.atoms:
            self.atoms[atom_id] = IntentAtom(atom_id=atom_id, kind=kind, source_id=src.source_id,
                                             source_sha256=src.sha256, start_char=start, end_char=end,
                                             source_text=src.text[start:end], **kw)
        return atom_id


def _sentences(text: str) -> Iterable[tuple[int, int]]:
    for m in SENTENCE.finditer(text):
        if m.group(0).strip():
            yield m.start(), m.end()


def _phrase(text: str, a: int, b: int) -> tuple[int, int]:
    """Clause around [a,b) bounded by punctuation/conjunction (keeps compound negations intact)."""
    left = max(text.rfind(ch, 0, a) for ch in ".;!?\n,") + 1
    right = min([i for i in (text.find(ch, b) for ch in ".;!?\n,") if i != -1] or [len(text)])
    return left, right


def _extract_text(src: SourceDocument, b: _Builder, *, origin: str, shot_ids: list[str], mandatory: bool,
                  source_url: str | None = None) -> None:
    t, low = src.text, src.text.lower()
    common = dict(origin=origin, shot_ids=shot_ids)
    for m in QUOTED.finditer(t):
        g = next(i for i in range(1, 5) if m.group(i) is not None)
        b.add(src, m.start(g), m.end(g), "text", value=m.group(g), mandatory=mandatory, **common)
    for pat in (MONEY, URL, PERCENT):
        for m in pat.finditer(t):
            if pat is URL and m.group(0)==source_url:
                line_start=t.rfind("\n",0,m.start())+1
                line_end=t.find("\n",m.end())
                if t[line_start:m.start()].strip().casefold()=='url:' and not t[m.end():line_end if line_end!=-1 else len(t)].strip():
                    b.add(src,m.start(),m.end(),"entity",relation="source_metadata",mandatory=False,**common)
                    continue  # a standalone source pointer is not display copy
            b.add(src, m.start(), m.end(), "quantity" if pat is not URL else "text", value=m.group(0).strip(),
                  mandatory=mandatory, **common)
    for m in DURATION.finditer(t):
        b.add(src, m.start(), m.end(), "duration", value=m.group(0), mandatory=mandatory, **common)
    for m in COUNT.finditer(t):
        if m.group(3).casefold().split()[-1] in {
            "as", "is", "was", "has", "secs", "seconds", "minutes", "mins", "hours", "frames", "fps", "percent",
        }:
            continue
        n = m.group(2).lower()
        value = str(NUMBER_WORDS.get(n, n))
        b.add(src, m.start(), m.end(), "quantity", subject=m.group(3), value=value,
              relation="exactly" if m.group(1) else "count", mandatory=mandatory, **common)
    for colour in COLOURS:
        for m in re.finditer(rf"\b{colour}\s+([a-z-]+)", low):
            b.add(src, m.start(), m.end(), "attribute", subject=m.group(1), value=colour, mandatory=mandatory, **common)
    for rel in RELATIONS:
        for m in re.finditer(rf"\b{re.escape(rel)}\b", low):
            a, z = _phrase(t, m.start(), m.end())
            left, right = low[a:m.start()].split(), low[m.end():z].split()
            b.add(src, a, z, "relation", subject=" ".join(left[-3:]), relation=rel, object=" ".join(right[:3]),
                  mandatory=mandatory, **common)
    for m in NEGATION.finditer(t):
        a, z = _phrase(t, m.start(), m.end())
        b.add(src, a, z, "prohibition", polarity="negative", value=t[m.end():z].strip(), mandatory=mandatory, **common)
    for m in ORDER.finditer(t):
        a, z = _phrase(t, m.start(), m.end())
        sa, _ = next(((s, e) for s, e in _sentences(t) if s <= m.start() < e), (a, z))
        b.add(src, sa, z, "event_order", relation=m.group(1).lower(), mandatory=mandatory, **common)
    for words, value in ((STATIC_CAMERA, "static"), (MOVING_CAMERA, "moving")):
        for w in words:
            for m in re.finditer(rf"\b{re.escape(w)}\b", low):
                a, z = _phrase(t, m.start(), m.end())
                negated = bool(NEGATION.search(t[a:m.start()])) and value == "moving"
                b.add(src, a, z, "camera", value="static" if negated else value,
                      polarity="negative" if negated else "affirmative", mandatory=mandatory, **common)
    for m in DELEGATION.finditer(t):
        a, z = _phrase(t, m.start(), m.end())
        b.add(src, a, z, "delegation", value="style", mandatory=False, origin=origin, shot_ids=shot_ids)
    for start,end in _sentences(t):
        if BRAND_BACKGROUND.fullmatch(t[start:end].strip()):
            # Keep literal provenance without turning descriptive history into a shot requirement.
            b.add(src,start,end,"entity",relation="brand_background",mandatory=False,**common)


def _coverage(src: SourceDocument, atoms: list[IntentAtom]) -> list[str]:
    spans = [(a.start_char, a.end_char) for a in atoms if a.source_id == src.source_id]
    out = []
    for s, e in _sentences(src.text):
        words = re.findall(r"\w+", src.text[s:e])
        if len(words) >= 3 and not any(a < e and z > s for a, z in spans):
            out.append(src.text[s:e].strip()[:400])
    return out


def bind_references(plan: Plan) -> tuple[list[ReferenceBinding], list[IntentConflict]]:
    """Existing ReferenceAsset is the authority: approved + hashed refs bind; a shot naming any other fails."""
    bindings, conflicts = [], []
    refs = {r.reference_id: r for r in plan.references}
    used = {rid: [s.shot_id for s in plan.shots if rid in s.reference_ids] for rid in refs}
    for rid, r in refs.items():
        if r.approved and r.sha256:
            role = "identity" if r.kind in ("product", "person", "logo") else "style" if r.kind == "style" else "context"
            bindings.append(ReferenceBinding(reference_id=rid, sha256=r.sha256, kind=r.kind, role=role,
                                             allowed_uses=["keyframe", "motion", "evaluation"], shot_ids=used[rid]))
    bound = {x.reference_id for x in bindings}
    for s in plan.shots:
        for rid in s.reference_ids:
            if rid not in bound:
                conflicts.append(IntentConflict(conflict_id=f"conflict:ref:{s.shot_id}:{rid}"[:128],
                                                kind="reference_unverified",
                                                detail=f"shot {s.shot_id} uses reference {rid} that is missing, "
                                                       "unapproved or has no verified sha256"))
    return bindings, conflicts


def extract_atoms(brief: Brief, plan: Plan, *, approved_sources: Iterable[tuple[str, str]] = (),
                  reference_bindings: Iterable[ReferenceBinding] | None = None) -> IntentManifest:
    """Build the IntentManifest for one plan. `approved_sources` are (source_id, exact text) pairs."""
    b = _Builder()
    brief_src = _source(f"brief:{brief.brief_id}"[:128], brief.text, "user")
    sources = [brief_src]
    _extract_text(brief_src, b, origin="user", shot_ids=[], mandatory=True, source_url=brief.url)
    for sid, text in approved_sources:
        src = _source(sid, text, "approved_source")
        sources.append(src)
        _extract_text(src, b, origin="approved_source", shot_ids=[], mandatory=True)
    conflicts: list[IntentConflict] = []
    # required BriefFacts must be grounded in an exact source span (CR-014 keeps fact validation; we only bind)
    for fact in plan.facts:
        if fact.inferred or not fact.required:
            continue
        hit = next(((s, s.text.find(fact.value)) for s in sources if fact.value and fact.value in s.text), None)
        if hit is None:
            conflicts.append(IntentConflict(conflict_id=f"conflict:fact:{fact.fact_id}"[:128], kind="ungrounded_fact",
                                            detail=f"required fact {fact.fact_id} has no exact source span"))
            continue
        s, at = hit
        b.add(s, at, at + len(fact.value), "text", value=fact.value, subject=fact.fact_id, mandatory=True,
              origin="user" if s.origin == "user" else "approved_source")
    # plan shot requirements: the selected concept's observable action / end state / camera, shot-scoped
    for shot in plan.shots:
        for field in ("action", "end_state", "camera"):
            value = getattr(shot, field)
            if not value.strip():
                continue
            src = _source(f"plan:{plan.plan_id}:{shot.shot_id}:{field}"[:128], value, "plan")
            sources.append(src)
            kind = {"action": "action", "end_state": "event_order", "camera": "camera"}[field]
            extra = {}
            if field == "camera":
                low = value.lower()
                extra["value"] = "moving" if any(w in low for w in MOVING_CAMERA) and not NEGATION.search(low) \
                    else "static" if any(w in low for w in STATIC_CAMERA) else ""
            b.add(src, 0, len(value), kind, mandatory=True, origin="plan", shot_ids=[shot.shot_id],
                  relation="ends_with" if field == "end_state" else "", **extra)
    if reference_bindings is None:
        references, ref_conflicts = bind_references(plan)
    else:
        references, ref_conflicts = list(reference_bindings), []
    conflicts += ref_conflicts
    for rb in references:
        if rb.role == "identity":
            src = _source(f"ref:{rb.reference_id}"[:128], rb.reference_id, "approved_reference")
            sources.append(src)
            b.add(src, 0, len(rb.reference_id), "identity", value=rb.sha256, mandatory=True,
                  origin="approved_reference", shot_ids=list(rb.shot_ids))
    atoms = sorted(b.atoms.values(), key=lambda a: (a.source_id, a.start_char, a.kind))
    conflicts += _contradictions(atoms)
    uncovered = [u for s in sources if s.origin in ("user", "approved_source") for u in _coverage(s, atoms)]
    return IntentManifest(brief_sha256=text_sha256(brief.text), plan_sha256=canonical_hash(plan), sources=sources,
                          atoms=atoms, references=references, conflicts=conflicts,
                          coverage_state="partial" if uncovered else "complete", uncovered=uncovered,
                          empty_reason="" if atoms else "no requirement found in a fully covered source",
                          extractor_version=EXTRACTOR_VERSION)


def _contradictions(atoms: list[IntentAtom]) -> list[IntentConflict]:
    """User/approved constraints that the plan contradicts: static vs moving camera, conflicting counts/colours."""
    out = []
    cams = [a for a in atoms if a.kind == "camera" and a.value]
    for u in (a for a in cams if a.origin != "plan"):
        for p in (a for a in cams if a.origin == "plan"):
            if u.value != p.value:
                out.append(IntentConflict(conflict_id=f"conflict:camera:{u.atom_id[-12:]}:{p.atom_id[-12:]}",
                                          kind="contradiction", atom_ids=[u.atom_id, p.atom_id],
                                          detail=f"requested {u.value} camera, plan shot {p.shot_ids} is {p.value}"))
    for kind, key in (("quantity", "value"), ("attribute", "value")):
        groups: dict[str, set] = {}
        for a in atoms:
            if a.kind == kind and a.subject and a.origin != "inferred":
                groups.setdefault(a.subject.rstrip("s"), set()).add((getattr(a, key), a.atom_id))
        for subject, vals in groups.items():
            if len({v for v, _ in vals}) > 1 and kind == "quantity":
                out.append(IntentConflict(conflict_id=f"conflict:{kind}:{canonical_hash(sorted(vals))[:12]}",
                                          kind="contradiction", atom_ids=sorted(i for _, i in vals),
                                          detail=f"different {kind} values for {subject}"))
    return out


def validate_intent_manifest(manifest: IntentManifest, *, brief: Brief, plan: Plan) -> None:
    """Fail closed when a manifest is not bound to these exact bytes / plan or loses a required fact."""
    if manifest.brief_sha256 != text_sha256(brief.text):
        raise ValueError("intent manifest is bound to different brief bytes")
    if manifest.plan_sha256 != canonical_hash(plan):
        raise ValueError("intent manifest is bound to a different plan")
    brief_src = next((s for s in manifest.sources if s.origin == "user"), None)
    if brief_src is None or brief_src.text != brief.text:
        raise ValueError("intent manifest does not keep the exact brief text")
    values = {a.value for a in manifest.atoms} | {a.source_text for a in manifest.atoms}
    flagged = {c.conflict_id for c in manifest.conflicts}
    for fact in plan.facts:
        if fact.required and not fact.inferred and fact.value not in values \
                and f"conflict:fact:{fact.fact_id}"[:128] not in flagged:
            raise ValueError(f"required fact {fact.fact_id} is neither an atom nor a recorded conflict")
    shots = {s.shot_id for s in plan.shots}
    for a in manifest.atoms:
        if set(a.shot_ids) - shots:
            raise ValueError(f"atom {a.atom_id} is scoped to an unknown shot")


def atoms_for(manifest: IntentManifest, shot_id: str, *, mandatory_only: bool = False) -> list[IntentAtom]:
    return [a for a in manifest.atoms if (not a.shot_ids or shot_id in a.shot_ids)
            and (a.mandatory or not mandatory_only)]
