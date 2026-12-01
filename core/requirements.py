"""Required-check inventory for a complete advertisement (QUA-001/002/003/004/005/012).

Built from the plan (shot intent, overlays, facts, references, must_keep) and the brief. Each required item
becomes a typed CheckResult; absence of evidence is NOT_VERIFIED, never a passing gate. Legacy scores
(VisualReport/SemanticReport) are read only for the item-level facts they actually contain.
"""
from __future__ import annotations

from typing import Any, Iterable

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


def inventory(plan: Plan, brief=None) -> list[Requirement]:
    """Every requirement a certified advertisement must satisfy (documentation + traceability)."""
    req = [Requirement(requirement_id=r, kind="technical") for r in
           ("technical:decode", "delivery:aspect", "delivery:duration", "provenance:candidate")]
    for f in plan.facts:
        if f.required:
            req.append(Requirement(requirement_id=f.fact_id, kind="fact", source_ids=[f.source_id]))
    for s, o, *_ in overlays(plan):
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
    for d in candidate.degradations():
        sid = d.split(":", 1)[0]
        shot = shots.get(sid)
        allowed = bool(shot and shot.allowed_fallbacks)
        out.append(_c(f"provenance:degradation@{sid}", "provenance", "FAIL" if not allowed else "PASS",
                      mandatory=True, shot_ids=[sid] if shot else [], observed={"degradation": d},
                      defects=[] if allowed else [f"undeclared substitution: {d}"],
                      evidence=[f"allowed_fallbacks={list(shot.allowed_fallbacks)}"] if allowed else [],
                      suggestion=None if allowed or not shot else CorrectionSuggestion(
                          operation="regenerate_shot", target=RepairTarget(shot_ids=[sid], stage="motion"),
                          must_remain_unchanged=[s for s in shots if s != sid])))
    return out


def visual_checks(visual, candidate_id: str) -> list[CheckResult]:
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
            out.append(_c(f"visual:{v.name}", fam, "FAIL", observed={"score": v.score}, defects=[v.evidence or v.name],
                          confidence=v.confidence, method=visual.producer,
                          time_s=(reg["t_start_s"], reg["t_end_s"]) if "t_start_s" in reg and "t_end_s" in reg else None,
                          region={"bbox": reg["bbox"]} if "bbox" in reg else None))
        else:   # warn/info: diagnostic only, legacy score kept for Q
            out.append(_c(f"visual:{v.name}", fam, "PASS", mandatory=False, observed={"score": v.score,
                          "severity": v.severity}, evidence=[v.evidence] if v.evidence else []))
    return out


def preservation_checks(semantic, plan: Plan, candidate_id: str) -> list[CheckResult]:
    """Per-item must_keep evidence (QUA-002). Missing item = NOT_VERIFIED; drifted/lost = FAIL."""
    items = list(dict.fromkeys(plan.must_keep))
    if not items:
        return []
    if semantic is None or semantic.candidate_id != candidate_id:
        why = "semantic measurement missing" if semantic is None else "semantic report is for another candidate"
        return [_c(f"preservation:{i}", "preservation", "NOT_VERIFIED", requirement_ids=[f"preservation:{i}"],
                   reason=why, suggestion=_remeasure()) for i in items]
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
    return out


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
                      if critical else "",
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
    for shot, o, a, b in overlays(plan):
        rid = [f"overlay:{shot.shot_id}:{o.overlay_id}", *o.fact_ids]
        # 1. spec: the planned text asserts the supplied facts exactly
        spec_defects = []
        for fid in o.fact_ids:
            f = facts.get(fid)
            if f is None:
                spec_defects.append(f"overlay references unknown fact {fid}")
                continue
            ok, d = textmatch.match(f.value, o.text)
            spec_defects += d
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
        if text_error or text_reads is None:
            out.append(_c(cid, "text", "NOT_VERIFIED", requirement_ids=rid, shot_ids=[shot.shot_id], time_s=(a, b),
                          expected={"text": o.text}, reason=f"OCR unavailable: {text_error}" if text_error
                          else "OCR not run", suggestion=_remeasure()))
            continue
        reads = [r for r in text_reads if r.time_s is None or a - 0.05 <= r.time_s <= b + 0.05]
        seen = " | ".join(r.text for r in reads)
        if not reads:
            out.append(_c(cid, "text", "NOT_VERIFIED", requirement_ids=rid, shot_ids=[shot.shot_id], time_s=(a, b),
                          expected={"text": o.text}, reason="no OCR sample inside the overlay interval",
                          suggestion=_remeasure()))
            continue
        # every sampled frame is checked on its own: one full match is required, and no frame may show a
        # contradicting amount/currency/URL (a one-frame typo in a critical element fails)
        per = [textmatch.match(o.text, r.text) for r in reads]
        contradictions = [d for _, ds in per for d in ds if d.startswith(("currency mismatch", "url mismatch"))]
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


def shot_evidence(plan: Plan, candidate, shot_reports: list[EvaluationReport]) -> list[CheckResult]:
    """Motion / identity per shot from clip reports bound to this candidate's assets (QUA-003)."""
    asset_sha = {(a.shot_id, a.stage): a.sha256 for a in getattr(candidate, "assets", []) if a.sha256}
    clips = {}
    for r in shot_reports:
        if r.kind != "clip" or len(r.shot_ids) != 1:
            continue
        sid = r.shot_ids[0]
        want = asset_sha.get((sid, "motion"))
        if want and r.subject_sha256 and want != r.subject_sha256:
            continue                                   # stale: report is about other bytes
        clips[sid] = r
    out = []
    for s in plan.shots:
        mr = s.motion_requirement
        if mr in ("none", "graphic"):
            out.append(_c(f"motion:{s.shot_id}", "action", "NOT_APPLICABLE", shot_ids=[s.shot_id],
                          reason=f"declared {s.modality} / motion_requirement={mr}: stillness is intentional"))
            continue
        if mr == "unspecified":
            out.append(_c(f"motion:{s.shot_id}", "intent", "NOT_VERIFIED", shot_ids=[s.shot_id],
                          reason="shot motion requirement not declared (legacy plan): intent unverifiable",
                          suggestion=CorrectionSuggestion(operation="none",
                                                          instructions="planner must declare shot intent")))
            continue
        r = clips.get(s.shot_id)
        if r is None:
            out.append(_c(f"motion:{s.shot_id}", "action", "NOT_VERIFIED", shot_ids=[s.shot_id],
                          reason="no temporal clip evaluation bound to this candidate's shot",
                          suggestion=_remeasure("run evaluate_clip on the shot clip")))
            continue
        out += [c for c in r.checks if c.mandatory and not c.check_id.startswith(("technical:", "delivery:"))]
    for s in plan.shots:                               # identity needs temporal evidence too
        if (s.identity_ids or s.reference_ids) and s.shot_id not in clips and s.motion_requirement in (
                "none", "graphic", "unspecified"):
            out.append(_c(f"identity@{s.shot_id}", "identity", "NOT_VERIFIED", shot_ids=[s.shot_id],
                          requirement_ids=list(dict.fromkeys(s.identity_ids + s.reference_ids)),
                          reason="no identity evidence for this shot", suggestion=_remeasure()))
    return out


def advertisement_checks(*, candidate, plan: Plan, digest: str | None, visual=None, semantic=None, brief=None,
                         text_reads: Iterable | None = None, text_error: str | None = None,
                         shot_reports: list[EvaluationReport] = ()) -> list[CheckResult]:
    reads = list(text_reads) if text_reads is not None else None
    return [*technical_qc(candidate, digest), *provenance(candidate, plan, digest),
            *visual_checks(visual, candidate.candidate_id), *preservation_checks(semantic, plan, candidate.candidate_id),
            *creative_finding_checks(semantic, plan), *text_checks(plan, brief, reads, text_error),
            *shot_evidence(plan, candidate, list(shot_reports))]
