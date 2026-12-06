"""Required-check inventory for a complete advertisement (QUA-001/002/003/004/005/012).

Built from the plan (shot intent, overlays, facts, references, must_keep) and the brief. Each required item
becomes a typed CheckResult; absence of evidence is NOT_VERIFIED, never a passing gate. Legacy scores
(VisualReport/SemanticReport) are read only for the item-level facts they actually contain.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, NamedTuple

from . import textmatch
from .schemas import CheckResult, CorrectionSuggestion, EvaluationReport, Plan, RepairTarget, Requirement

FACTUAL_FINDINGS = {"product_identity", "brand_consistency", "visual_continuity"}   # identity/brand claims
GEOMETRY_CHECKS = {"geometry", "physics"}


def _c(check_id, family, state, *, mandatory=True, **kw) -> CheckResult:
    return CheckResult(check_id=check_id, family=family, state=state, mandatory=mandatory, **kw)


def _remeasure(why: str = "") -> CorrectionSuggestion:
    return CorrectionSuggestion(operation="remeasure", instructions=why)


def _shot_start(plan: Plan) -> dict[str, float]:
    t, out = 0.0, {}
    for s in plan.shots:
        out[s.shot_id] = t
        t += s.duration_s
    return out


def overlays(plan: Plan) -> list[tuple[Any, Any, float, float]]:
    """(shot, overlay-like, abs_start, abs_end) for every planned on-screen text (legacy on_screen_text too)."""
    from .schemas import OverlaySpec
    start = _shot_start(plan)
    out = []
    for s in plan.shots:
        specs = list(s.overlays)
        if not specs and s.on_screen_text.strip():
            specs = [OverlaySpec(overlay_id=f"legacy:{s.shot_id}", text=s.on_screen_text)]
        for o in specs:
            a = start[s.shot_id] + (o.start_s or 0.0)
            b = start[s.shot_id] + (o.end_s if o.end_s is not None else s.duration_s)
            out.append((s, o, a, b))
    return out


def surface_text(plan: Plan):
    """Requirements shared by admission and verification before any coordinates exist."""
    from .schemas import OverlaySpec
    starts = _shot_start(plan)
    authored = getattr(plan, "production_environmental_text", {}) or {}
    for shot in plan.shots:
        rows = getattr(shot, "surface_text", None) or authored.get(shot.shot_id, [])
        for row in rows if isinstance(rows, list) else [rows]:
            spec = OverlaySpec(overlay_id="surface:" + row.get("surface_id", "surface"),
                               text=row["text"], fact_ids=row.get("fact_ids", []))
            start = starts[shot.shot_id]
            yield shot, spec, start + row.get("start_s", 0), start + row.get("end_s", shot.duration_s)


def _text_items(plan):
    for item in overlays(plan):
        yield (*item, None)
    for shot, spec, start, end in surface_text(plan):
        yield shot, spec, start, end, (shot.shot_id, spec.overlay_id.removeprefix("surface:"))


GENERATIVE = ("generated_video", "generated_still", "unspecified")   # unspecified legacy shots are generated


def _required_facts(plan: Plan):
    return [f for f in plan.facts if f.required and not f.inferred]


def expected_inventory(plan: Plan) -> list[str]:
    """CORE-030: every mandatory check id an advertisement report must contain before its verdict can be PASS
    (beyond technical/delivery/motion/audio). A report that omits any of them is NOT_VERIFIED, never PASS.

    - each planned overlay: the spec check (text asserts the supplied facts) and the rendered OCR check;
    - each supplied required fact: a coverage check (it is carried by an overlay and so verifiable);
    - each must_keep item: a preservation/compliance check;
    - each shot with identities/references: hash-bound identity evidence;
    - each generative shot: the unexpected-text check (TXT-005)."""
    ids: list[str] = []
    for s, o, *_ in _text_items(plan):
        ids += [f"fact:spec:{o.overlay_id}@{s.shot_id}", f"text:rendered:{o.overlay_id}@{s.shot_id}"]
    ids += [f"fact:coverage:{f.fact_id}" for f in _required_facts(plan)]
    ids += [f"preservation:{i}" for i in dict.fromkeys(plan.must_keep)]
    from .temporal_events import required_ids
    for s in plan.shots:
        ids.extend(required_ids(plan, s.shot_id))
        if subject_ending(s):
            ids.append(f"delivered_end_state:{s.shot_id}")
        if s.identity_ids or s.reference_ids:
            ids.append(f"identity@{s.shot_id}")
        if s.modality in GENERATIVE:
            ids.append(f"text:unexpected@{s.shot_id}")
    ids.extend(cid for _,_,_,cid in delivered_boundaries(plan))
    if getattr(plan,"production_visual_rhythm",None):
        ids.append("progression:physical")
    return list(dict.fromkeys(ids))


def subject_ending(shot) -> bool:
    return shot.motion_requirement in {"subject", "subject_and_camera"} and bool((shot.end_state or "").strip())


def keyframe_art_direction(plan, shot) -> list[str]:
    from creative.shot_direction import from_plan
    local = from_plan(plan, shot)
    if local:
        return [f"{label}: {value}" for label, value in local.visual_fields().items()]
    direction = (("overall style", plan.style), ("background/setting", getattr(shot, "background", None)))
    return [f"{label}: {value}" for label, value in direction if isinstance(value, str) and value.strip()]


def essential_visual_requirements(brief) -> dict[str, str]:
    """Only explicit visual directives are mandatory in the supervised pilot."""
    values = re.findall(r"^\s*(?:Required visual\s*:\s*|The advertisement must communicate\s+)([^\n]+)",
                        getattr(brief, "text", "") or "", re.I | re.M)
    return {f"brief:visual:{i}": value.strip() for i, value in enumerate(dict.fromkeys(values), 1) if value.strip()}


def essential_visual_checks(brief, candidate, digest, semantic) -> list[CheckResult]:
    usable = (semantic is not None and semantic.candidate_id == candidate.candidate_id
              and getattr(semantic, "essential_visual_sha256", None) == digest)
    measured = getattr(semantic, "essential_visual_evidence", {}) if usable else {}
    checks = []
    for key, requirement in essential_visual_requirements(brief).items():
        row = measured.get(key) or {}
        holds, evidence = row.get("holds"), row.get("evidence", "")
        verified = type(holds) is bool and isinstance(evidence, str) and bool(evidence.strip())
        state = ("PASS" if holds else "FAIL") if verified else "NOT_VERIFIED"
        checks.append(_c(key, "intent", state, expected={"requirement": requirement},
                         observed={"frame_indices": row.get("frame_indices", [])},
                         evidence=[evidence] if verified else [],
                         defects=[evidence] if state == "FAIL" else [],
                         reason="" if verified else "explicit brief requirement lacks frame-bound evidence"))
    return checks


class OCRSample(NamedTuple):
    time_s: float
    surface_key: tuple[str, str] | None = None
    fraction: float | None = None


def ocr_sample_plan(plan: Plan, max_frames: int, *, detailed=False):
    """Admit generic overlays, separate surface crops, then remaining generative midpoints.

    Surface crops at the same time are distinct OCR requests. Legacy callers can
    request just the timestamps. Admission and execution use the detailed list.
    """
    start = _shot_start(plan)
    want = sorted({round(a + (b - a) * f, 2) for _, _, a, b in overlays(plan) for f in (0.2, 0.5, 0.8)})
    probes = []
    for s in plan.shots:
        if s.modality not in GENERATIVE:
            continue
        a, b = start[s.shot_id], start[s.shot_id] + s.duration_s
        if not any(a <= t <= b for t in want):
            probes.append(round(a + s.duration_s / 2, 2))
    ordered = [OCRSample(t) for t in want]
    for shot, spec, a, b in surface_text(plan):
        key = (shot.shot_id, spec.overlay_id.removeprefix("surface:"))
        ordered.extend(OCRSample(a + (b-a)*fraction, key, fraction) for fraction in (.2, .5, .8))
    ordered.extend(OCRSample(t) for t in dict.fromkeys(probes))
    cap = max(0, int(max_frames))
    if not detailed:
        ordered = [sample.time_s for sample in ordered]
    return ordered[:cap], ordered[cap:]


def inventory(plan: Plan, brief=None) -> list[Requirement]:
    """Every requirement a certified advertisement must satisfy (documentation + traceability)."""
    req = [Requirement(requirement_id=r, kind="technical") for r in
           ("technical:decode", "delivery:aspect", "delivery:duration", "provenance:candidate")]
    for f in plan.facts:
        if f.required:
            req.append(Requirement(requirement_id=f.fact_id, kind="fact", source_ids=[f.source_id]))
    for s, o, *_ in _text_items(plan):
        req.append(Requirement(requirement_id=f"overlay:{s.shot_id}:{o.overlay_id}", kind="overlay",
                               source_ids=list(o.fact_ids), shot_ids=[s.shot_id]))
    for item in plan.must_keep:
        req.append(Requirement(requirement_id=f"preservation:{item}", kind="identity"))
    for s in plan.shots:
        for rid in dict.fromkeys(s.identity_ids + s.reference_ids):
            req.append(Requirement(requirement_id=f"identity:{rid}", kind="identity", source_ids=[rid],
                                   shot_ids=[s.shot_id]))
        req.append(Requirement(requirement_id=f"motion:{s.shot_id}", kind="motion", shot_ids=[s.shot_id],
                               required=s.motion_requirement not in ("none", "graphic")))
        if s.audio.strip():
            req.append(Requirement(requirement_id=f"audio:{s.shot_id}", kind="audio", shot_ids=[s.shot_id]))
    return req


# ── individual families ────────────────────────────────────────────────────────────────────────
def technical_qc(candidate, digest: str | None) -> list[CheckResult]:
    """Renderer QC is reused only when bound to the exact final bytes (QUA-012)."""
    render = (candidate.params or {}).get("render") or {}
    qc = render.get("qc") if isinstance(render, dict) else None
    if not isinstance(qc, dict) or "technical_pass" not in qc:
        return [_c("technical:renderer_qc", "technical", "NOT_APPLICABLE",
                   reason="renderer QC not reported; final-byte decode/stream checks apply")]
    bound = render.get("sha256")
    if bound and digest and bound != digest:
        return [_c("technical:renderer_qc", "technical", "NOT_VERIFIED", expected={"sha256": bound},
                   observed={"sha256": digest}, reason="renderer QC refers to different bytes (stale)",
                   suggestion=_remeasure("re-run renderer QC on the delivered file"))]
    if qc["technical_pass"] is False:
        failed = [c.get("name", "?") for c in qc.get("checks", []) if isinstance(c, dict) and not c.get("passed")]
        return [_c("technical:renderer_qc", "technical", "FAIL", method="rendering.qc", observed={"failed": failed},
                   defects=[f"renderer QC failed: {', '.join(failed) or 'unspecified'}"],
                   suggestion=CorrectionSuggestion(operation="remeasure",
                                                   instructions="re-render the timeline; no regeneration needed"))]
    if not bound:
        return [_c("technical:renderer_qc", "technical", "PASS", mandatory=False, method="rendering.qc",
                   evidence=["QC passed but not hash-bound; final-byte checks are authoritative"])]
    return [_c("technical:renderer_qc", "technical", "PASS", method="rendering.qc", observed={"sha256": digest})]


def provenance(candidate, plan: Plan, digest: str | None) -> list[CheckResult]:
    out = []
    if candidate.sha256 and digest and candidate.sha256 != digest:
        out.append(_c("provenance:candidate", "provenance", "FAIL", expected={"sha256": candidate.sha256},
                      observed={"sha256": digest}, defects=["delivered bytes differ from the candidate's hash"],
                      suggestion=_remeasure("package the candidate that was evaluated")))
    else:
        out.append(_c("provenance:candidate", "provenance", "PASS" if digest else "NOT_VERIFIED",
                      observed={"sha256": digest}, method="sha256", reason="" if digest else "file not hashable"))
    shots = {s.shot_id: s for s in plan.shots}
    typed = {}                                     # degradation text -> actual media type of the asset
    for a in getattr(candidate, "assets", []):
        if a.degraded:
            typed[f"{a.shot_id or '-'}:{a.stage}:{a.intended_media_type}->{a.actual_media_type}:"
                  f"{a.fallback_reason or 'no reason given'}"] = a.actual_media_type
    for n, d in enumerate(candidate.degradations()):
        sid = d.split(":", 1)[0]
        shot = shots.get(sid)
        allowed, why = degradation_allowed(shot, typed.get(d), d)
        out.append(_c(f"provenance:degradation@{sid}" + (f"#{n}" if n else ""), "provenance",
                      "PASS" if allowed else "FAIL", mandatory=True, shot_ids=[sid] if shot else [],
                      observed={"degradation": d}, defects=[] if allowed else [why],
                      evidence=[why] if allowed else [],
                      suggestion=None if allowed or not shot else CorrectionSuggestion(
                          operation="regenerate_shot", target=RepairTarget(shot_ids=[sid], stage="motion"),
                          must_remain_unchanged=[s for s in shots if s != sid])))
    return out


MEDIA_OF_MODALITY = {"generated_video": "video", "source_video": "video", "generated_still": "image",
                     "source_photo": "image", "motion_graphic": "graphic", "title_card": "graphic"}
MOVING = ("subject", "camera", "subject_and_camera")


def degradation_allowed(shot, actual_media: str | None, text: str) -> tuple[bool, str]:
    """CORE-021: a substitution is acceptable only when the plan declared that fallback for that shot, and
    never when the shot requires real motion and the substitute is a still or a graphic card."""
    if shot is None:
        return False, f"degradation of an unknown shot: {text}"
    low = text.lower()
    still = actual_media in ("image", "graphic") or (actual_media is None and ("still" in low or "image" in low))
    if shot.motion_requirement in MOVING and still:
        return False, f"required {shot.motion_requirement} motion degraded to a still: {text}"
    if not shot.allowed_fallbacks:
        return False, f"undeclared substitution: {text}"
    if actual_media is not None and actual_media != "unspecified":
        ok = any(MEDIA_OF_MODALITY.get(m) == actual_media for m in shot.allowed_fallbacks)
        if not ok:
            return False, (f"substitute media {actual_media} is not among the declared fallbacks "
                           f"{list(shot.allowed_fallbacks)}: {text}")
    return True, f"declared fallback (allowed_fallbacks={list(shot.allowed_fallbacks)}): {text}"


def _localized_visual_defect(plan, candidate, region):
    """Use a decoded delivery span that belongs to exactly one unblended shot."""
    from rendering.rational import parse_fps

    start, end = region.get("t_start_s"), region.get("t_end_s")
    if not all(type(t) in (int, float) and math.isfinite(t) for t in (start, end)) or not 0 <= start <= end:
        return None
    reports = (candidate.params.get("render") or {}).get("reports") or {}
    timeline = reports.get("timeline") or {}
    track = timeline.get("video_track") or []
    try:
        rate = float(parse_fps(timeline["fps"]))
        first, last = math.floor(start * rate), math.floor(end * rate)
        owners = [s["shot_id"] for s in track if first < s["timeline_in"] + s["duration_ticks"]
                  and last >= s["timeline_in"]]
        if len(owners) != 1:
            return None
        span = next(s for s in track if s["shot_id"] == owners[0])
        if not span["timeline_in"] <= first <= last < span["timeline_in"] + span["duration_ticks"]:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return next((shot for shot in plan.shots if shot.shot_id == owners[0]), None)


def visual_checks(visual, candidate_id: str, *, plan=None, candidate=None) -> list[CheckResult]:
    if visual is None:
        return [_c("visual:report", "artifact", "NOT_VERIFIED", reason="visual measurement missing",
                   suggestion=_remeasure())]
    if visual.candidate_id != candidate_id:
        return [_c("visual:report", "artifact", "NOT_VERIFIED", reason="visual report is for another candidate",
                   suggestion=_remeasure())]
    if not visual.checks:
        return [_c("visual:report", "artifact", "NOT_VERIFIED", reason="visual report has no checks",
                   suggestion=_remeasure())]
    out = [_c("visual:report", "artifact", "PASS", method=visual.producer)]
    for v in visual.checks:
        fam = "deformation" if v.name in GEOMETRY_CHECKS else "artifact"
        if v.severity == "fail":
            reg = v.region or {}
            shot = _localized_visual_defect(plan, candidate, reg) if plan is not None and candidate is not None else None
            suggestion = None
            if (shot is not None and shot.modality == "generated_video" and v.evidence
                    and v.name in {"geometry", "physics", "motion", "stability"}
                    and v.confidence is not None and v.confidence >= .8):
                suggestion = CorrectionSuggestion(operation="regenerate_motion",
                    target=RepairTarget(shot_ids=[shot.shot_id], stage="motion",
                        instructions="Correct the measured temporal visual defect while preserving the approved opening."),
                    must_remain_unchanged=["keyframe", "other shots", "exact copy", "soundtrack"])
            out.append(_c(f"visual:{v.name}", fam, "FAIL", observed={"score": v.score}, defects=[v.evidence or v.name],
                          confidence=v.confidence, method=visual.producer,
                          time_s=(reg["t_start_s"], reg["t_end_s"]) if "t_start_s" in reg and "t_end_s" in reg else None,
                          region={"bbox": reg["bbox"]} if "bbox" in reg else None,
                          shot_ids=[shot.shot_id] if shot is not None else [], suggestion=suggestion,
                          reason="" if suggestion else "No verified, supported shot-local visual correction"))
        else:   # warn/info: diagnostic only, legacy score kept for Q
            out.append(_c(f"visual:{v.name}", fam, "PASS", mandatory=False, observed={"score": v.score,
                          "severity": v.severity}, evidence=[v.evidence] if v.evidence else []))
    return out


def must_keep_kind(item: str, plan: Plan) -> str:
    """'text' for a fact/price/wording requirement (verified by exact OCR text checks, never by a mask),
    'visual' for an object/person/logo identity (SEM-002)."""
    low = item.casefold().strip()
    if textmatch.money(item) or any(ch.isdigit() for ch in item):
        return "text"
    for f in plan.facts:
        if low and low in (f.value or "").casefold():
            return "text"
    for _, o, *_ in _text_items(plan):
        if low and low in o.text.casefold() and len(low) > 3:
            return "text"
    return "visual"


def _identity_covered(item: str, plan: Plan) -> bool:
    return bool(_identity_cover(item, plan))


def _identity_cover(item: str, plan: Plan) -> list[str]:
    """The identity checks that verify a must_keep item against its approved reference."""
    low = item.casefold().strip()
    return [f"identity@{s.shot_id}" for s in plan.shots
            if low in (i.casefold() for i in (s.identity_ids + s.reference_ids))]


def _text_cover(item: str, plan: Plan) -> list[str]:
    """The exact OCR overlay checks that verify a text/fact must_keep item."""
    return [f"text:rendered:{o.overlay_id}@{s.shot_id}" for s, o, *_ in _text_items(plan)
            if item.casefold() in o.text.casefold() or textmatch.match(item, o.text)[0]]


def preservation_checks(semantic, plan: Plan, candidate_id: str, candidate=None) -> list[CheckResult]:
    """Per-item must_keep evidence (QUA-002). Missing item = NOT_VERIFIED; drifted/lost = FAIL.

    SEM-001: preservation compares a revision with its parent. An *initial* candidate has no parent, so its
    must_keep items are checked as reference compliance by the identity checks; an item that no identity
    requirement covers stays NOT_VERIFIED (never silently passed).
    SEM-002: text/fact items are verified by the exact OCR text checks, never by a segmentation mask."""
    items = list(dict.fromkeys(plan.must_keep))
    if not items:
        return []
    initial = candidate is not None and getattr(candidate, "parent_id", None) is None
    out_typed = []
    visual = []
    for i in items:
        rid = [f"preservation:{i}"]
        if must_keep_kind(i, plan) == "text":
            cover = _text_cover(i, plan)
            covered = bool(cover)
            out_typed.append(_c(f"preservation:{i}", "preservation", "NOT_APPLICABLE" if covered else "NOT_VERIFIED",
                                requirement_ids=rid, method="routing", observed={"covered_by": cover},
                                reason=("text/fact requirement: verified by the exact OCR overlay checks" if covered
                                        else "text/fact requirement is not rendered by any planned overlay"),
                                suggestion=None if covered else CorrectionSuggestion(
                                    operation="none", instructions=f"plan an overlay that states: {i}")))
        elif initial:
            cover = _identity_cover(i, plan)
            covered = bool(cover)
            out_typed.append(_c(f"preservation:{i}", "preservation", "NOT_APPLICABLE" if covered else "NOT_VERIFIED",
                                requirement_ids=rid, method="routing", observed={"covered_by": cover},
                                reason=("initial candidate (no parent): compliance with the approved reference is "
                                        "checked by the identity requirements" if covered else
                                        "initial candidate: no identity/reference requirement covers this item"),
                                suggestion=None if covered else _remeasure()))
        else:
            visual.append(i)
    if not visual:
        return out_typed
    items = visual
    if semantic is None or semantic.candidate_id != candidate_id:
        why = "semantic measurement missing" if semantic is None else "semantic report is for another candidate"
        return out_typed + [_c(f"preservation:{i}", "preservation", "NOT_VERIFIED",
                               requirement_ids=[f"preservation:{i}"], reason=why, suggestion=_remeasure())
                            for i in items]
    unavailable = getattr(semantic, "unavailable_preservation", None) or []
    unavailable = {(u.get("element") if isinstance(u, dict) else str(u)).lower() for u in unavailable}
    by = {p.element.lower(): p for p in semantic.preservation}
    out = []
    for i in items:
        p = by.get(i.lower())
        rid = [f"preservation:{i}"]
        if p is None:
            out.append(_c(f"preservation:{i}", "preservation", "NOT_VERIFIED", requirement_ids=rid,
                          reason="unavailable: " + i if i.lower() in unavailable else "item not reported",
                          suggestion=_remeasure()))
        elif p.status == "kept":
            out.append(_c(f"preservation:{i}", "preservation", "PASS", requirement_ids=rid, observed={"score": p.score},
                          evidence=[p.evidence] if p.evidence else [], method="semantic"))
        else:
            out.append(_c(f"preservation:{i}", "preservation", "FAIL", requirement_ids=rid,
                          observed={"score": p.score, "status": p.status}, defects=[f"{i} {p.status}"],
                          evidence=[p.evidence] if p.evidence else [], method="semantic",
                          suggestion=CorrectionSuggestion(
                              operation="restore_identity",
                              instructions=f"restore {i} from an approved reference; do not lock the wrong object")))
    return out_typed + out


def creative_finding_checks(semantic, plan: Plan) -> list[CheckResult]:
    """Adapt structured VLM findings (QUA-005). A model allegation of a factual/identity defect blocks
    certification as NOT_VERIFIED (needs corroboration); craft findings stay diagnostic."""
    findings = getattr(semantic, "creative_findings", None) or [] if semantic is not None else []
    shots = {s.shot_id for s in plan.shots}
    out = []
    for n, f in enumerate(findings):
        if not isinstance(f, dict):
            continue
        sid, sev, cat = f.get("shot_id"), f.get("severity"), f.get("category")
        t = f.get("timestamp_seconds")
        critical = sev == "fail" and cat in FACTUAL_FINDINGS
        out.append(_c(f"finding:{cat}#{n}@{sid}", "identity" if cat in FACTUAL_FINDINGS else "intent",
                      "NOT_VERIFIED" if critical else ("FAIL" if sev == "fail" else "PASS"),
                      mandatory=critical, shot_ids=[sid] if sid in shots else [],
                      time_s=(float(t), float(t)) if isinstance(t, (int, float)) else None,
                      confidence=f.get("confidence"), method="vlm:creative_findings",
                      defects=[f.get("evidence", "")], evidence=[f.get("evidence", "")],
                      reason="model allegation of a factual/identity defect; needs corroborating evidence"
                      if critical else ("manual craft review required; independent corroboration is unavailable"
                                        if sev == "fail" else ""),
                      suggestion=CorrectionSuggestion(
                          operation="remeasure" if critical else "none",
                          instructions=f.get("suggested_correction", ""),
                          must_remain_unchanged=list(f.get("must_remain_unchanged") or []))))
    return out


def text_checks(plan: Plan, brief, text_reads, text_error: str | None) -> list[CheckResult]:
    """Overlay spec vs supplied facts, then rendered copy vs spec (QUA-004)."""
    facts = {f.fact_id: f for f in plan.facts}
    brief_money = set(textmatch.money(getattr(brief, "text", "") or ""))
    fact_money = {m for f in plan.facts for m in textmatch.money(f.value)}
    out = []
    for shot, o, a, b, surface_key in _text_items(plan):
        rid = [f"overlay:{shot.shot_id}:{o.overlay_id}", *o.fact_ids]
        # 1. spec: the planned text asserts the supplied facts exactly
        spec_defects = []
        cited = []
        for fid in o.fact_ids:
            f = facts.get(fid)
            if f is None:
                spec_defects.append(f"overlay references unknown fact {fid}")
                continue
            cited.append(f.value)
        if cited and not any(textmatch.match(value, o.text)[0] for value in cited):
            # An overlay may quote an excerpt: every critical element it asserts (words, numbers, money, URLs)
            # must come from the cited facts. A partial quote is not a defect; an invented element is.
            ok, d = textmatch.match(o.text, " ".join(cited))
            spec_defects += [f"overlay asserts what the cited facts do not: {x}" for x in d]
        allowed_money = fact_money | brief_money
        for m in textmatch.money(o.text):
            if allowed_money and m not in allowed_money:
                spec_defects.append(f"amount {m[0]}{m[1]} not supplied by the brief")
        spec_state = "FAIL" if spec_defects else ("PASS" if (o.fact_ids or allowed_money or not textmatch.money(o.text))
                                                  else "NOT_VERIFIED")
        out.append(_c(f"fact:spec:{o.overlay_id}@{shot.shot_id}", "fact", spec_state, requirement_ids=rid,
                      shot_ids=[shot.shot_id], expected={"text": o.text}, defects=spec_defects, method="textmatch",
                      reason="" if spec_state != "NOT_VERIFIED" else "no supplied fact to check the amount against",
                      suggestion=CorrectionSuggestion(operation="rerender_overlay",
                                                      target=RepairTarget(shot_ids=[shot.shot_id], stage="overlay",
                                                                          instructions="use the supplied wording"))
                      if spec_defects else None))
        # 2. rendered: OCR over the overlay interval matches the spec exactly
        cid = f"text:rendered:{o.overlay_id}@{shot.shot_id}"
        if text_reads is None:
            out.append(_c(cid, "text", "NOT_VERIFIED", requirement_ids=rid, shot_ids=[shot.shot_id], time_s=(a, b),
                          expected={"text": o.text}, reason=f"OCR unavailable: {text_error}" if text_error
                          else "OCR not run", suggestion=_remeasure()))
            continue
        # partial OCR (TXT-004): reads that succeeded are used; an overlay without a sample stays NOT_VERIFIED
        reads = [r for r in text_reads if getattr(r, "surface_key", None) == surface_key
                 and (surface_key is not None or r.time_s is None or a - 0.05 <= r.time_s <= b + 0.05)]
        seen = " | ".join(r.text for r in reads)
        if not reads:
            out.append(_c(cid, "text", "NOT_VERIFIED", requirement_ids=rid, shot_ids=[shot.shot_id], time_s=(a, b),
                          expected={"text": o.text}, reason="no OCR sample inside the overlay interval"
                          + (f" ({text_error})" if text_error else ""), suggestion=_remeasure()))
            continue
        # every sampled frame is checked on its own: one full match is required, and no frame may show a
        # contradicting amount/currency/URL (a one-frame typo in a critical element fails)
        per = [textmatch.match(o.text, r.text) for r in reads]
        # CORE-029: a frame that *shows a different critical value* fails the overlay even when another frame
        # is correct. A frame that merely misses words (fade in/out, motion blur) is not a contradiction.
        contradictions = [d for _, ds in per for d in ds if d.startswith(
            ("currency mismatch", "url mismatch", "percent missing", "quantity association changed"))]
        want_money = textmatch.money(o.text)
        for r in reads:
            for cur, amt in textmatch.money(r.text):
                if want_money and not any(amt == wa and textmatch.same_currency(cur, wc) for wc, wa in want_money):
                    contradictions.append(f"wrong amount shown at {r.time_s}s: {cur}{amt}")
        if surface_key is not None:
            from unicodedata import normalize
            expected = normalize("NFC", " ".join(o.text.split()))
            wrong = [r for r in reads if normalize("NFC", " ".join(r.text.split())) != expected]
            contradictions += [f"surface OCR differs at {r.time_s}s: {r.text!r}" for r in wrong]
        ok = any(m for m, _ in per) and not contradictions
        defects = sorted(set(contradictions)) if contradictions else ([] if ok else per[0][1])
        out.append(_c(cid, "text", "PASS" if ok else "FAIL", requirement_ids=rid, shot_ids=[shot.shot_id],
                      time_s=(a, b), expected={"text": o.text}, observed={"ocr": seen[:300]}, defects=defects,
                      method="ocr+textmatch", confidence=min((r.confidence for r in reads if r.confidence is not None),
                                                             default=None),
                      suggestion=None if ok else CorrectionSuggestion(
                          operation="rerender_overlay",
                          target=RepairTarget(shot_ids=[shot.shot_id], stage="overlay",
                                              instructions=f"render exactly: {o.text}"),
                          must_remain_unchanged=["keyframe", "motion", "audio"])))
    return out


def fact_coverage_checks(plan: Plan) -> list[CheckResult]:
    """CORE-030: a supplied required fact must be carried by a planned overlay, or it cannot be verified in
    the cut. Exact rendering is then checked by the overlay's fact:spec / text:rendered checks."""
    ovs = [*overlays(plan), *surface_text(plan)]
    out = []
    for f in _required_facts(plan):
        carriers = [f"{o.overlay_id}@{s.shot_id}" for s, o, *_ in ovs
                    if f.fact_id in o.fact_ids or textmatch.match(f.value, o.text)[0]]
        cid = f"fact:coverage:{f.fact_id}"
        if carriers:
            out.append(_c(cid, "fact", "PASS", requirement_ids=[f.fact_id], method="plan",
                          observed={"overlays": carriers},
                          reason="carried by planned overlay(s); exact rendering checked by text:rendered"))
        else:
            out.append(_c(cid, "fact", "NOT_VERIFIED", requirement_ids=[f.fact_id], method="plan",
                          expected={"text": f.value},
                          reason="required supplied fact is not carried by any on-screen overlay: unverifiable",
                          suggestion=CorrectionSuggestion(operation="none",
                                                          instructions=f"plan an overlay that states: {f.value}")))
    return out


_TEXT_TOKEN = re.compile(r"[$€£¥]?\d+(?:[.,]\d+)*%?|\w+", re.UNICODE)


def _text_tokens(text: str) -> list[str]:
    """Ordered tokens with numbers kept whole, including currency and percent ("$499", "50%", "2024")."""
    grouped = textmatch._group(textmatch.canon(text))
    return [textmatch._fold(t).casefold() for t in _TEXT_TOKEN.findall(grouped) if t.strip("_")]


def shot_permitted_text(shot, plan: Plan | None = None) -> list[str]:
    """Lettering this shot itself permits (BUG-16): its permitted_text and its own references' names. Facts,
    must_keep items and other shots' references are not blanket permission for generated lettering."""
    refs = set(getattr(shot, "reference_ids", []) or [])
    names = [r.reference_id.split(":")[-1] for r in (plan.references if plan is not None else [])
             if r.reference_id in refs]
    return [*getattr(shot, "permitted_text", []), *names]


def stray_text(text: str, phrases, rendered=()) -> list[str]:
    """Unauthorized spans of an OCR read (BUG-16). A permitted phrase present in full is accepted. Any other run
    of words must be a fragment of ONE permitted phrase and carry no number; a price, year or percentage is
    accepted only inside its whole permitted phrase, and fragments of different phrases may not combine."""
    seqs = sorted({tuple(_text_tokens(p)) for p in phrases if _text_tokens(p)}, key=len, reverse=True)
    toks = _text_tokens(text)
    covered = [False] * len(toks)
    for seq in seqs:
        n = len(seq)
        for i in range(len(toks) - n + 1):
            if not any(covered[i:i + n]) and tuple(toks[i:i + n]) == seq:
                covered[i:i + n] = [True] * n
    # A read aligned word for word with an overlay on screen, differing only in its numbers, is that overlay
    # misrendered: the exact text:rendered check owns (and fails) it, not the generated picture.
    digit = lambda t: any(c.isdigit() for c in t)
    for seq in sorted({tuple(_text_tokens(p)) for p in rendered if _text_tokens(p)}, key=len, reverse=True):
        n = len(seq)
        for i in range(len(toks) - n + 1):
            window = toks[i:i + n]
            if not any(covered[i:i + n]) and all(a == b or (digit(a) and digit(b)) for a, b in zip(window, seq)):
                covered[i:i + n] = [True] * n
    def fragment(run):
        return any(any(tuple(seq[j:j + len(run)]) == tuple(run) for j in range(len(seq) - len(run) + 1))
                   for seq in seqs)
    stray, run = [], []
    for tok, ok in [*zip(toks, covered), (None, True)]:
        if not ok:
            run.append(tok)
            continue
        meaningful = [t for t in run if len(t) >= 2 or any(c.isdigit() for c in t)]
        if meaningful and (any(any(c.isdigit() for c in t) for t in run) or not fragment(run)):
            stray.append(" ".join(run))
        run = []
    return stray


CUT_TEXT_SAMPLES = 5   # stray-text samples recorded per shot; core.evaluation corroborates each distinct frame


def cut_text_corroboration_frames(plan: Plan, max_frames: int) -> dict[str, int]:
    """Upper bound of distinct delivered frames per generative shot that corroborate_cut_text may inspect: the
    admitted generic (non-surface) OCR samples inside the shot, capped at CUT_TEXT_SAMPLES (follow-up 1)."""
    start = _shot_start(plan)
    times = sorted({round(x.time_s, 3) for x in ocr_sample_plan(plan, max_frames, detailed=True)[0]
                    if getattr(x, "surface_key", None) is None})
    out = {}
    for s in plan.shots:
        if s.modality not in GENERATIVE:
            continue
        a, b = start[s.shot_id], start[s.shot_id] + s.duration_s
        n = sum(a - 0.05 <= t <= b + 0.05 for t in times)
        if n:
            out[s.shot_id] = min(n, CUT_TEXT_SAMPLES)
    return out


def unexpected_text_checks(plan: Plan, text_reads, text_error: str | None) -> list[CheckResult]:
    """TXT-005: OCR inside each generative shot may show only planned overlay text or permitted text
    (must_keep, facts, references, Shot.permitted_text). Gibberish or stray lettering on a text-free product
    fails; intentional permitted text is not penalised; a shot without an OCR sample stays NOT_VERIFIED."""
    from .evaluation import ocr_read_conclusive
    start = _shot_start(plan)
    ovs = [*overlays(plan), *surface_text(plan)]
    out = []
    for s in plan.shots:
        if s.modality not in GENERATIVE:
            continue
        cid = f"text:unexpected@{s.shot_id}"
        a, b = start[s.shot_id], start[s.shot_id] + s.duration_s
        common = dict(shot_ids=[s.shot_id], time_s=(a, b), requirement_ids=[cid])
        if text_reads is None:
            out.append(_c(cid, "text", "NOT_VERIFIED", **common, suggestion=_remeasure(),
                          reason=f"OCR unavailable: {text_error}" if text_error else "OCR not run"))
            continue
        reads = [r for r in text_reads if getattr(r, "surface_key", None) is None
                 and r.time_s is not None and a - 0.05 <= r.time_s <= b + 0.05]
        if not reads:
            out.append(_c(cid, "text", "NOT_VERIFIED", **common, suggestion=_remeasure(),
                          reason="no OCR sample inside this generative shot"
                                 + (f" ({text_error})" if text_error else "")))
            continue
        base = shot_permitted_text(s, plan)
        stray = []
        for r in reads:
            on_screen = [o.text for sh, o, oa, ob in ovs if sh.shot_id == s.shot_id and oa - 0.05 <= r.time_s <= ob + 0.05]
            extra = stray_text(r.text, [*base, *on_screen], rendered=on_screen)
            if extra:
                stray.append((r, extra, on_screen))
        if not stray:
            out.append(_c(cid, "text", "PASS", **common, method="ocr",
                          observed={"reads": [r.text[:120] for r in reads]}))
            continue
        r0 = stray[0][0]
        out.append(_c(cid, "text", "FAIL", **common, method="ocr",
                      observed={"unexpected": [r.text[:120] for r, _, _ in stray],
                                # BUG-01: where each stray read was sampled and whether it is conclusive on its own;
                                # the permitted text and the overlays on screen then let the corroboration tell
                                # unauthorized lettering from authorized copy (follow-up 2)
                                "samples": [{"time_s": r.time_s, "text": r.text[:120], "spans": e[:6],
                                             "conclusive": ocr_read_conclusive(r),
                                             "permitted": [x[:120] for x in base][:6],
                                             "overlays": [x[:120] for x in shown][:6]}
                                            for r, e, shown in stray][:CUT_TEXT_SAMPLES]},
                      defects=[f"unplanned text at {r.time_s}s: {', '.join(e[:6])}" for r, e, _ in stray][:5],
                      region={"bbox": list(r0.bbox)} if getattr(r0, "bbox", None) else None,
                      suggestion=CorrectionSuggestion(
                          operation="regenerate_keyframe" if s.modality == "generated_still" else "regenerate_motion",
                          target=RepairTarget(shot_ids=[s.shot_id],
                                              stage="keyframe" if s.modality == "generated_still" else "motion",
                                              instructions="no lettering in the generated picture; exact text is "
                                                           "overlaid deterministically"),
                          must_remain_unchanged=["overlays", "other shots"])))
    return out


def motion_inventory(shot) -> list[str]:
    if shot.motion_requirement == "camera":
        return [f"camera:{shot.shot_id}"]
    if shot.motion_requirement == "subject_and_camera":
        return [f"action:{shot.shot_id}", f"camera:{shot.shot_id}"]
    return [f"motion:{shot.shot_id}|action:{shot.shot_id}"]


def _bound_evidence(report: EvaluationReport, plan: Plan, sid: str) -> bool:
    """Reusable shot evidence names the plan requirements it judged (plan_hash), the exact approved reference
    bytes it compared against, and the current evaluator; anything else is stale."""
    from .evaluation import EVALUATOR_VERSION, plan_hash
    shot = next((s for s in plan.shots if s.shot_id == sid), None)
    if shot is None or report.evaluator_version != EVALUATOR_VERSION or report.plan_hash != plan_hash(plan):
        return False
    refs = {r.reference_id: r.sha256 for r in plan.references}
    return report.reference_hashes == {rid: refs.get(rid) for rid in shot.reference_ids}


def shot_evidence(plan: Plan, candidate, shot_reports: list[EvaluationReport], *, delivered_digest=None) -> list[CheckResult]:
    """Motion / identity per shot from clip reports bound to this candidate's assets (QUA-003)."""
    asset_sha = {(a.shot_id, a.stage): a.sha256 for a in getattr(candidate, "assets", []) if a.sha256}
    clips, stills, seen = {}, {}, set()
    for r in shot_reports:
        if r.report_id in seen or len(r.shot_ids) != 1 or r.kind not in ("clip", "keyframe"):
            continue
        seen.add(r.report_id)                          # each report consumed once (CORE-001)
        if r.plan_id and r.plan_id != plan.plan_id:
            continue                                   # about another plan
        sid = r.shot_ids[0]
        if not _bound_evidence(r, plan, sid):
            continue                                   # BUG-21: stale requirement/reference/evaluator binding
        stages = ("motion",) if r.kind == "clip" else ("keyframe", "still", "image")
        want = next((asset_sha[(sid, st)] for st in stages if (sid, st) in asset_sha), None)
        # CORE-027: evidence must name the exact bytes; a hashless or unbound report satisfies nothing
        if not want or not r.subject_sha256 or want != r.subject_sha256:
            continue
        (clips if r.kind == "clip" else stills)[sid] = r
    from .temporal_events import delivered_checks, delivered_timeline, is_stage_check, required_ids
    out = []
    timeline = delivered_timeline(candidate, delivered_digest) if any(required_ids(plan,s.shot_id) for s in plan.shots) else None
    for s in plan.shots:
        out.extend(delivered_checks(plan, s, clips.get(s.shot_id), timeline))
        mr = s.motion_requirement
        if mr in ("none", "graphic"):
            cover = f"intent:declared@{s.shot_id}"
            intentional = (mr == "none" and s.modality in ("generated_still", "source_photo", "title_card")
                           or mr == "graphic" and s.modality == "motion_graphic")
            if intentional:
                out.append(_c(cover, "intent", "PASS", shot_ids=[s.shot_id], method="plan",
                              observed={"modality": s.modality, "motion_requirement": mr}))
            out.append(_c(f"motion:{s.shot_id}", "action", "NOT_APPLICABLE", shot_ids=[s.shot_id],
                          observed={"covered_by": [cover]},
                          reason=f"{s.modality} / motion_requirement={mr} requires explicit non-video intent"))
            continue
        if mr == "unspecified":
            out.append(_c(f"motion:{s.shot_id}", "intent", "NOT_VERIFIED", shot_ids=[s.shot_id],
                          reason="shot motion requirement not declared (legacy plan): intent unverifiable",
                          suggestion=CorrectionSuggestion(operation="none",
                                                          instructions="planner must declare shot intent")))
            continue
        r = clips.get(s.shot_id)
        if r is None:
            checks = []
        else:
            checks = [c for c in r.checks if c.mandatory and not is_stage_check(c.check_id)
                      and not c.check_id.startswith(("technical:", "delivery:"))]
        if s.modality in {"generated_video", "source_video"}:
            from .evaluation import asset_required_checks, missing_asset_checks
            required = asset_required_checks(plan, s, "motion")
            missing = missing_asset_checks(r, required, unresolved=True) if r is not None else required
            if missing:
                out.append(_c(f"asset_coverage@{s.shot_id}", "provenance", "NOT_VERIFIED",
                              shot_ids=[s.shot_id], observed={"missing":missing},
                              reason="mandatory clip evidence is incomplete", suggestion=_remeasure()))
        out += checks
        for requirement in motion_inventory(s):
            ids = requirement.split("|")
            if not any(c.check_id in ids for c in checks):
                cid = ids[0]
                out.append(_c(cid, "camera" if cid.startswith("camera:") else "action", "NOT_VERIFIED",
                              shot_ids=[s.shot_id], reason="required motion check missing from the bound clip report",
                              suggestion=_remeasure("run evaluate_clip on the shot clip")))
    for s in plan.shots:                               # CORE-028: identity is required in every modality
        if not (s.identity_ids or s.reference_ids) or s.shot_id in clips:
            continue
        kr = stills.get(s.shot_id)
        ident = [c for c in (kr.checks if kr else []) if c.mandatory and c.family == "identity"]
        if ident:
            out += ident
        else:
            out.append(_c(f"identity@{s.shot_id}", "identity", "NOT_VERIFIED", shot_ids=[s.shot_id],
                          requirement_ids=list(dict.fromkeys(s.identity_ids + s.reference_ids)),
                          reason="no hash-bound identity evidence for this shot", suggestion=_remeasure()))
    return out


def delivered_boundaries(plan):
    from creative.continuity import boundary_intents
    intents = boundary_intents(getattr(plan, 'creative_planning', None) or {})
    for left, right in zip(plan.shots, plan.shots[1:]):
        mode = intents.get(right.shot_id, {}).get("mode")
        if mode in {"same_identity","continuous_action"}:
            yield left, right, mode, f"continuity:{left.shot_id}:{right.shot_id}"


def production_edit_checks(plan, candidate, digest):
    """Use only evidence tied to the cut and return narrow targets to existing Core repair."""
    from fractions import Fraction
    import json
    from pathlib import Path
    from .evaluation import plan_hash
    from .fileops import sha256_file
    from .temporal_events import delivered_timeline

    params = candidate.params or {}
    boundaries = list(delivered_boundaries(plan))
    board = params.get('storyboard_snapshot') or {}
    rhythm = ((board.get('production_timeline') or {}).get('visual_rhythm')
              or params.get('progression_required') or getattr(plan,'production_visual_rhythm',None))
    if not boundaries and not rhythm:
        return []
    timeline = delivered_timeline(candidate,digest)
    clips = {c["shot_id"]:c for c in (timeline or {}).get("video_track", [])}
    checks = []
    for left,right,mode,cid in boundaries:
        shot_ids=[left.shot_id,right.shot_id]
        family="identity" if mode=="same_identity" else "temporal"
        matches=[c for c in params.get("continuity_checks",[]) if c.get("check_id")==cid]
        row=matches[0] if len(matches)==1 else {}
        observed=row.get("observed",{})
        assets=[(clips.get(sid) or {}).get("asset") for sid in shot_ids]
        hashes={sid:a["sha256"] for sid,a in zip(shot_ids,assets) if a}
        incoming=clips.get(right.shot_id,{}).get("transition_in")
        overlap=incoming["duration_ticks"] if isinstance(incoming,dict) else 0
        spans=observed.get("frames",[])
        left_clip,right_clip=(clips.get(sid,{}) for sid in shot_ids)
        starts=[left_clip.get("source_in_ticks"),right_clip.get("source_in_ticks")]
        duration=left_clip.get("duration_ticks",0)
        bound=(timeline is not None and len(hashes)==2 and observed.get("source_hashes")==hashes
               and observed.get("plan_hash")==plan_hash(plan) and observed.get("mode")==mode
               and row.get("shot_ids")==shot_ids and observed.get("transition_overlap_ticks")==overlap
               and observed.get("media_clock")==str(Fraction(timeline["fps"]))
               and all(v is not None for v in starts) and len(spans)==4
               and spans[-2].get("source_tick")==starts[1]
               and spans[1].get("source_tick")==starts[0]+(duration-1))
        if not bound or row.get("state") not in {"PASS","FAIL"} or not row.get("evidence"):
            checks.append(_c(cid,family,"NOT_VERIFIED",shot_ids=shot_ids,
                             reason="No verified continuity judgement matched the delivered sources and cut",suggestion=_remeasure()))
            continue
        suggestion=None
        if row["state"]=="FAIL":
            stage=("motion" if mode=="continuous_action" and right.modality=="generated_video" else
                   "keyframe" if mode=="same_identity" and right.modality in {"generated_video","generated_still"} else None)
            if stage:
                operation="regenerate_motion" if stage=="motion" else "regenerate_keyframe"
                instruction="Restore the declared adjoining-shot continuity on the right shot only."
                suggestion=CorrectionSuggestion(operation=operation,instructions=instruction,
                    target=RepairTarget(shot_ids=[right.shot_id],stage=stage,instructions=instruction),
                    must_remain_unchanged=["left shot","other shots","exact copy","soundtrack"])
        checks.append(CheckResult.model_validate({**row,"mandatory":True,"suggestion":suggestion}))

    if not rhythm:
        return checks
    cid="progression:physical"
    reports=(params.get("render") or {}).get("reports",{})
    try:
        path=Path(reports["visual_progression"])
        if sha256_file(path)!=reports["visual_progression_sha256"]:
            raise ValueError("report bytes changed")
        proof=json.loads(path.read_text(encoding="utf-8"))
        if (timeline is None or proof["source_sha256"]!=digest or proof["timeline_id"]!=timeline["timeline_id"]
                or proof["schema"]!="unflat.visual_progression/1"
                or proof["physical_status"] not in {"PASS","FAIL","NOT_VERIFIED"}):
            raise ValueError("report not bound to this delivery")
    except (OSError,ValueError,TypeError,KeyError):
        checks.append(_c(cid,"temporal","NOT_VERIFIED",reason="Missing hash-bound final progression report",method="decoded_final_frames"))
        return checks
    target=None
    if proof["physical_status"]=="FAIL":
        for repair in proof.get("recommended_corrections",[]):
            ids=repair.get("shot_ids",[])
            if repair.get("stage")!="edit" or repair.get("kind")!="footage" or len(ids)!=1:
                continue
            shot=next((s for s in plan.shots if s.shot_id==ids[0]),None)
            if (shot is None or shot.modality not in {"generated_video","source_video"}
                    or shot.motion_requirement not in {"subject","camera","subject_and_camera"}
                    or shot.overlays or shot.on_screen_text or getattr(shot,"surface_text",None)
                    or clips.get(shot.shot_id,{}).get("environmental_text")
                    or (getattr(shot,"rendering",{}) or {}).get("protected_regions")):
                continue
            clip = clips.get(shot.shot_id,{})
            source = clip.get("asset") or {}
            report = next((r for r in reversed(params.get("clip_reports", []))
                           if r.get("shot_ids")==ids and r.get("plan_hash")==plan_hash(plan)
                           and r.get("subject_sha256")==source.get("sha256")), None)
            alternate = False
            if report and source.get("duration_s"):
                from creative.production import select_interval
                try:
                    fps = float(Fraction(timeline["fps"]))
                    outgoing = clip.get("transition_handle_ticks", 0)
                    incoming = clip.get("transition_in")
                    select_interval(shot, float(source["duration_s"]), EvaluationReport.model_validate(report),
                                    fps=fps, delivery_ticks=clip["duration_ticks"]-outgoing,
                                    outgoing_ticks=outgoing, avoid_start=clip["source_in_ticks"]/fps,
                                    clear_start_ticks=incoming["duration_ticks"] if isinstance(incoming,dict) else 0)
                    alternate = True
                except (ValueError, KeyError, TypeError):
                    pass
            if alternate:
                target=CorrectionSuggestion(operation="trim",
                    target=RepairTarget(shot_ids=ids,stage="edit",instructions="Select another verified usable interval."),
                    must_remain_unchanged=["complete action","other shots","exact copy","soundtrack"])
            elif shot.modality == "generated_video" and any(
                    a.shot_id == shot.shot_id and a.stage == "keyframe" and a.validation == "PASS"
                    for a in getattr(candidate,"assets",[])):
                target=CorrectionSuggestion(operation="regenerate_motion",
                    target=RepairTarget(shot_ids=ids,stage="motion",instructions="Restore coherent progression from the approved keyframe."),
                    must_remain_unchanged=["keyframe","complete action","other shots","exact copy","soundtrack"])
            if target:
                break
    status = proof["physical_status"]
    checks.append(_c(cid,"temporal",status,method="decoded_final_frames",
        reason="Decoded output remains inconclusive; an identical measurement cannot add evidence"
               if status=="NOT_VERIFIED" else "",
        evidence=[reports["visual_progression_sha256"]],
        defects=["Confirmed final-cut progression defect"] if proof["physical_status"]=="FAIL" else [],
        observed={"longest_confirmed_dead_zone":proof.get("longest_confirmed_dead_zone"),
                  "semantic_status":proof.get("semantic_status")},suggestion=target))
    return checks


def advertisement_checks(*, candidate, plan: Plan, digest: str | None, visual=None, semantic=None, brief=None,
                         text_reads: Iterable | None = None, text_error: str | None = None,
                         shot_reports: list[EvaluationReport] = ()) -> list[CheckResult]:
    reads = list(text_reads) if text_reads is not None else None
    return [*technical_qc(candidate, digest), *provenance(candidate, plan, digest),
            *visual_checks(visual, candidate.candidate_id, plan=plan, candidate=candidate),
            *preservation_checks(semantic, plan, candidate.candidate_id, candidate),
            *creative_finding_checks(semantic, plan), *text_checks(plan, brief, reads, text_error),
            *fact_coverage_checks(plan), *unexpected_text_checks(plan, reads, text_error),
            *shot_evidence(plan, candidate, list(shot_reports), delivered_digest=digest),
            *production_edit_checks(plan,candidate,digest)]
