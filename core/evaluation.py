"""Evaluation contract 2.1: keyframe, clip, complete-advertisement evaluation and candidate comparison.

Every evaluator returns an `EvaluationReport` of requirement-level `CheckResult`s:

  * mandatory checks are correctness gates (PASS / FAIL / NOT_VERIFIED / NOT_APPLICABLE);
  * diagnostic checks (mandatory=False) and `ArtisticObservation`s never change the verdict;
  * missing, stale or unavailable evidence is NOT_VERIFIED, never PASS;
  * every NOT_VERIFIED / NOT_APPLICABLE says why; every blocking check may carry a
    `CorrectionSuggestion` with an exact `RepairTarget` (never an implied full reroll).

Deterministic checks (decode, dimensions, duration, hashes, exact text) run locally. Judgements that need
perception (identity, subject visibility, artefacts, action) come from injected `Analyzers`; without one
the check is NOT_VERIFIED. Remote analyzers must go through core.providers.ProviderGateway (see
core/analyzers.py); this module never calls a provider itself.

See docs/recovery/SHARED_CONTRACTS.md section 9.
"""
from __future__ import annotations

import hashlib
import logging
import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .schemas import (CheckResult, CheckState, ComparisonResult, CorrectionSuggestion, EvaluationReport, Plan,
                      RepairTarget, Shot)

log = logging.getLogger("core.evaluation")

EVALUATOR_VERSION = "unflat-eval/2.4.0"
ASPECTS = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0}
ASPECT_TOLERANCE = 0.02          # relative; covers even-dimension rounding, not a different framing
DURATION_TOLERANCE_S = 0.10      # about two frames at 24 fps
MIN_ANALYZER_S = 5.0             # do not start a perception call with less time than this left
# BUG-01: an OCR read is conclusive on its own only when it is localized and confident. Florence-2 (and the
# textcheck backends) return plain text with neither, so a stray read must be corroborated by image inspection.
OCR_CONCLUSIVE_CONFIDENCE = 0.8
TEXT_CORROBORATION_MIN_CONFIDENCE = 0.5   # an image-inspection "no lettering" below this does not clear OCR


# ── analyzer hooks ─────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Judgement:
    """One perception judgement from an analyzer. state NOT_VERIFIED needs `reason`."""
    state: CheckState
    confidence: float | None = None
    evidence: tuple[str, ...] = ()
    defects: tuple[str, ...] = ()
    observed: dict = field(default_factory=dict)
    region: dict | None = None
    time_s: tuple[float, float] | None = None
    reason: str = ""
    method: str = ""


@dataclass(frozen=True)
class Question:
    """A perception question asked of an image or a frame sequence."""
    question_id: str          # becomes the check id
    family: str               # CheckFamily
    prompt: str               # what must be true, phrased as a yes/no fact about the media
    shot_id: str | None = None
    mandatory: bool = True


@dataclass(frozen=True)
class TextRead:
    text: str
    confidence: float | None = None
    bbox: tuple[int, int, int, int] | None = None   # x, y, w, h
    time_s: float | None = None
    surface_key: tuple[str, str] | None = None


@dataclass
class Analyzers:
    """Injected perception capabilities. None = unavailable (checks become NOT_VERIFIED).

    ocr(path, *, deadline) -> list[TextRead]                          (raise on failure)
    inspect_image(path, questions, *, deadline) -> dict[question_id, Judgement]
    inspect_frames(frames: list[(time_s, path)], questions, *, deadline) -> dict[question_id, Judgement]
    identity(subject_path, reference_paths: dict[ref_id, path], *, deadline, time_s=None) -> Judgement
    artistic(subject_path, plan, *, deadline) -> list[ArtisticObservation]
    """
    ocr: Callable[..., list[TextRead]] | None = None
    inspect_image: Callable[..., dict[str, Judgement]] | None = None
    inspect_frames: Callable[..., dict[str, Judgement]] | None = None
    identity: Callable[..., Judgement] | None = None
    artistic: Callable[..., list] | None = None


# ── helpers ────────────────────────────────────────────────────────────────────────────────────
def sha256_file(path: str | Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _local(uri: str | None) -> Path | None:
    if not uri or "://" in uri and not uri.startswith("file://"):
        return None
    p = Path(uri[7:] if uri.startswith("file://") else uri)
    return p if p.exists() else None


def _time_left(deadline) -> float | None:
    return None if deadline is None else deadline.remaining()


def _check(check_id: str, family: str, state: str, *, mandatory: bool = True, **kw) -> CheckResult:
    return CheckResult(check_id=check_id, family=family, state=state, mandatory=mandatory, **kw)  # type: ignore[arg-type]


def _from_judgement(q: Question, j: Judgement | None, *, suggestion: CorrectionSuggestion | None = None,
                    missing_reason: str = "no analyzer available for this check") -> CheckResult:
    if j is None:
        return _check(q.question_id, q.family, "NOT_VERIFIED", mandatory=q.mandatory,
                      shot_ids=[q.shot_id] if q.shot_id else [], expected={"fact": q.prompt},
                      reason=missing_reason, suggestion=CorrectionSuggestion(operation="remeasure"))
    reason = j.reason or ("" if j.state in ("PASS", "FAIL") else "analyzer could not decide")
    return _check(q.question_id, q.family, j.state, mandatory=q.mandatory,
                  shot_ids=[q.shot_id] if q.shot_id else [], expected={"fact": q.prompt}, observed=dict(j.observed),
                  defects=list(j.defects), confidence=j.confidence, method=j.method, evidence=list(j.evidence),
                  region=j.region, time_s=j.time_s, reason=reason,
                  suggestion=suggestion if j.state == "FAIL" else
                  (CorrectionSuggestion(operation="remeasure") if j.state == "NOT_VERIFIED" else None))


def _ask(fn, subject, questions: list[Question], deadline, *, suggestion_for: Callable[[Question], Any],
         label: str) -> tuple[list[CheckResult], bool]:
    """Run one analyzer over a list of questions. Returns (checks, deadline_limited)."""
    if not questions:
        return [], False
    if fn is None:
        return [_from_judgement(q, None) for q in questions], False
    left = _time_left(deadline)
    if left is not None and left < MIN_ANALYZER_S:
        return [_from_judgement(q, None, missing_reason=f"not enough time left for {label} ({left:.1f}s)")
                for q in questions], True
    try:
        answers = fn(subject, questions, deadline=deadline) or {}
    except Exception as e:                    # noqa: BLE001 - evaluator failure is evidence, not a crash
        log.warning("%s analyzer failed: %s", label, e)
        return [_from_judgement(q, None, missing_reason=f"{label} analyzer failed: {type(e).__name__}: {e}"[:300])
                for q in questions], False
    return [_from_judgement(q, answers.get(q.question_id), suggestion=suggestion_for(q),
                            missing_reason=f"{label} analyzer returned no answer") for q in questions], False


def _references(shot: Shot, plan: Plan) -> tuple[dict[str, Path], dict[str, str], list[CheckResult]]:
    """Resolve the shot's approved references: paths for comparison, actual hashes, provenance checks."""
    refs = {r.reference_id: r for r in plan.references}
    paths, hashes, checks = {}, {}, []
    for rid in shot.reference_ids:
        r = refs.get(rid)
        cid = f"provenance:reference:{rid}@{shot.shot_id}"
        if r is None:
            checks.append(_check(cid, "provenance", "FAIL", shot_ids=[shot.shot_id], requirement_ids=[rid],
                                 reason="", defects=["reference id not declared in plan.references"],
                                 suggestion=CorrectionSuggestion(operation="provide_reference")))
            continue
        if not r.approved:
            checks.append(_check(cid, "provenance", "FAIL", shot_ids=[shot.shot_id], requirement_ids=[rid],
                                 defects=["reference not approved for conditioning"],
                                 suggestion=CorrectionSuggestion(operation="provide_reference")))
            continue
        p = _local(r.uri)
        actual = sha256_file(p) if p else None
        if p is None:
            checks.append(_check(cid, "provenance", "NOT_VERIFIED", shot_ids=[shot.shot_id], requirement_ids=[rid],
                                 reason=f"reference not available locally ({r.uri[:80]})",
                                 suggestion=CorrectionSuggestion(operation="provide_reference")))
            continue
        hashes[rid] = actual or ""
        if r.sha256 and actual and r.sha256 != actual:
            checks.append(_check(cid, "provenance", "FAIL", shot_ids=[shot.shot_id], requirement_ids=[rid],
                                 expected={"sha256": r.sha256}, observed={"sha256": actual},
                                 defects=["reference bytes differ from the approved hash (stale or replaced)"],
                                 suggestion=CorrectionSuggestion(operation="provide_reference")))
            continue
        paths[rid] = p
        checks.append(_check(cid, "provenance", "PASS", shot_ids=[shot.shot_id], requirement_ids=[rid],
                             observed={"sha256": actual}, method="sha256"))
    return paths, hashes, checks


def _intent_check(shot: Shot, plan: Plan) -> CheckResult:
    if shot.intent_declared:
        return _check(f"intent:declared@{shot.shot_id}", "intent", "PASS", shot_ids=[shot.shot_id],
                      observed={"modality": shot.modality, "motion_requirement": shot.motion_requirement},
                      method="plan")
    return _check(f"intent:declared@{shot.shot_id}", "intent", "NOT_VERIFIED", shot_ids=[shot.shot_id],
                  reason="shot modality / motion requirement not declared: intent cannot be verified",
                  suggestion=CorrectionSuggestion(operation="none",
                                                  instructions="planner must declare modality and motion_requirement"))


def _target(shot_id: str, stage: str, instructions: str = "") -> RepairTarget:
    return RepairTarget(shot_ids=[shot_id], stage=stage, instructions=instructions)  # type: ignore[arg-type]


def _identity_checks(subject: Path, shot: Shot, ref_paths: dict[str, Path], analyzers: Analyzers, deadline,
                     stage: str, time_s=None) -> tuple[list[CheckResult], bool]:
    ids = list(dict.fromkeys(shot.identity_ids + list(ref_paths)))
    if not ids:
        return [], False
    cid = f"identity@{shot.shot_id}"
    if not ref_paths:
        return [_check(cid, "identity", "NOT_VERIFIED", shot_ids=[shot.shot_id], requirement_ids=ids,
                       reason="identity required but no approved local reference to compare against",
                       suggestion=CorrectionSuggestion(operation="provide_reference"))], False
    if analyzers.identity is None:
        return [_check(cid, "identity", "NOT_VERIFIED", shot_ids=[shot.shot_id], requirement_ids=ids,
                       reason="no identity analyzer available",
                       suggestion=CorrectionSuggestion(operation="remeasure"))], False
    left = _time_left(deadline)
    if left is not None and left < MIN_ANALYZER_S:
        return [_check(cid, "identity", "NOT_VERIFIED", shot_ids=[shot.shot_id], requirement_ids=ids,
                       reason=f"not enough time left for identity ({left:.1f}s)",
                       suggestion=CorrectionSuggestion(operation="remeasure"))], True
    try:
        j = analyzers.identity(subject, ref_paths, deadline=deadline, time_s=time_s)
    except Exception as e:                    # noqa: BLE001
        return [_check(cid, "identity", "NOT_VERIFIED", shot_ids=[shot.shot_id], requirement_ids=ids,
                       reason=f"identity analyzer failed: {type(e).__name__}: {e}"[:300],
                       suggestion=CorrectionSuggestion(operation="remeasure"))], False
    q = Question(cid, "identity", f"subject matches approved references {sorted(ref_paths)}", shot.shot_id)
    c = _from_judgement(q, j, suggestion=CorrectionSuggestion(
        operation="regenerate_keyframe" if stage == "keyframe" else "regenerate_motion",
        target=_target(shot.shot_id, stage, "restore the referenced identity"),
        must_remain_unchanged=["other shots"]))
    return [c.model_copy(update={"requirement_ids": ids})], False


# ── keyframe ───────────────────────────────────────────────────────────────────────────────────
def _image_technical(path: Path, plan: Plan, shot: Shot) -> tuple[list[CheckResult], Any]:
    import cv2
    import numpy as np
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        return [_check("technical:decode", "technical", "FAIL", shot_ids=[shot.shot_id], method="cv2.imread",
                       defects=["image does not decode"],
                       suggestion=CorrectionSuggestion(operation="regenerate_keyframe",
                                                       target=_target(shot.shot_id, "keyframe")))], None
    h, w = img.shape[:2]
    out = [_check("technical:decode", "technical", "PASS", shot_ids=[shot.shot_id], method="cv2.imread",
                  observed={"width": w, "height": h})]
    want = ASPECTS.get(plan.aspect_ratio)
    got = w / h
    ok = want is not None and abs(got - want) / want <= ASPECT_TOLERANCE
    out.append(_check("delivery:aspect", "delivery", "PASS" if ok else "FAIL", shot_ids=[shot.shot_id],
                      expected={"aspect_ratio": plan.aspect_ratio}, observed={"aspect": round(got, 4)},
                      method="pixel dimensions", defects=[] if ok else ["wrong aspect ratio"],
                      suggestion=None if ok else CorrectionSuggestion(operation="regenerate_keyframe",
                                                                      target=_target(shot.shot_id, "keyframe"))))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    std, mean = float(gray.std()), float(gray.mean())
    # Degenerate-image test only (a uniform field has no content at all); not a quality threshold.
    blank = std < 1.0
    out.append(_check("technical:not_blank", "technical", "FAIL" if blank else "PASS", shot_ids=[shot.shot_id],
                      observed={"luma_std": round(std, 3), "luma_mean": round(mean, 2)}, method="luma statistics",
                      defects=["uniform image (no content)"] if blank else [],
                      suggestion=CorrectionSuggestion(operation="regenerate_keyframe",
                                                      target=_target(shot.shot_id, "keyframe")) if blank else None))
    return out, np.asarray(img)


def ocr_read_conclusive(read) -> bool:
    """A read that localizes its text and states a high confidence is evidence on its own (BUG-01)."""
    return bool(getattr(read, "bbox", None)) and getattr(read, "confidence", None) is not None \
        and read.confidence >= OCR_CONCLUSIVE_CONFIDENCE


def _quoted(items, n=6, width=60) -> str:
    return ", ".join(repr(str(x)[:width]) for x in list(dict.fromkeys(str(i) for i in items if str(i).strip()))[:n])


def text_corroboration_question(check_id: str, shot_id: str, texts, *, permitted=(), overlays=(),
                                image: str | None = None, question_id: str | None = None) -> Question:
    """Image-inspection statement that decides an unlocalized OCR read (BUG-01). TRUE = no unauthorized writing is
    visible; FALSE = unauthorized writing is legibly present (the read is real); null = cannot tell.

    Follow-up 2: text the plan permits (shot permitted text, reference names) and the deterministic overlays on
    screen at this moment are named, so their presence does not decide the statement. They are allowed only
    exactly as written: an altered, misspelt or re-numbered version is unauthorized here, and the exact-copy check
    (`text:rendered`) still verifies every overlay independently. OCR strings are quoted only as a hint of where to
    look; all quoted strings are bounded and never become prompt instructions."""
    where = f"In {image}, the" if image else "The"
    allowed = _quoted(permitted)
    shown = _quoted(overlays)
    exemptions = ""
    if shown:
        exemptions += (f" Deterministic text overlays placed by the editor are expected on screen: {shown}; they are "
                       "not unauthorized.")
    if allowed:
        exemptions += f" Lettering the brief permits in the picture: {allowed}; it is not unauthorized."
    if exemptions:
        exemptions += (" A permitted or overlay text counts as authorized only when it reads exactly as quoted; any "
                       "other word, letter or digit, or a misspelt, altered or re-numbered version, is unauthorized.")
    return Question(question_id or check_id + "#corroboration", "text",
                    f"{where} image contains NO unauthorized legible writing anywhere: no letters, digits, numerals, "
                    "words, signage, labels, captions, or printed, stitched, embossed or engraved writing."
                    f"{exemptions} Stitches, tools, hardware, seams, textures, grain and reflections that merely "
                    f"resemble characters are not writing. An automatic OCR pass reported {_quoted(texts, 3, 40)}; "
                    "inspect where such characters could be. FALSE if any unauthorized written character is legibly "
                    "present.", shot_id)


def resolve_text_evidence(ocr_fail: CheckResult, corroboration: CheckResult | None) -> CheckResult:
    """Combine an unlocalized OCR stray-text FAIL with its image-inspection corroboration (BUG-01).

    Visible writing confirmed -> FAIL (unchanged suggestion). Positively established false positive -> PASS, with
    both measurements kept as evidence. Anything else (no answer, undecided, low-confidence clearance, analyzer
    unavailable) -> NOT_VERIFIED with a remeasure suggestion; never a silent pass."""
    ocr_obs = dict(ocr_fail.observed)
    if corroboration is None:
        return ocr_fail.model_copy(update={
            "state": "NOT_VERIFIED", "method": "ocr+vlm", "defects": [], "observed": {**ocr_obs, "corroboration": None},
            "reason": "unlocalized OCR read without confidence; no image inspection available to corroborate it",
            "suggestion": CorrectionSuggestion(operation="remeasure")})
    corro = {"state": corroboration.state, "method": corroboration.method, "confidence": corroboration.confidence,
             "evidence": list(corroboration.evidence)[:3], "reason": corroboration.reason}
    evidence = [*ocr_fail.evidence, *corroboration.evidence][:8]
    if corroboration.state == "FAIL":
        return ocr_fail.model_copy(update={
            "method": "ocr+vlm", "observed": {**ocr_obs, "corroboration": corro}, "evidence": evidence,
            "region": ocr_fail.region or corroboration.region,
            "defects": [*ocr_fail.defects, *[f"image inspection: {d}"[:200] for d in corroboration.defects]][:6]})
    clear = corroboration.state == "PASS" and (
        corroboration.confidence is None or corroboration.confidence >= TEXT_CORROBORATION_MIN_CONFIDENCE)
    if clear:
        return ocr_fail.model_copy(update={
            "state": "PASS", "method": "ocr+vlm", "defects": [], "suggestion": None, "evidence": evidence,
            "observed": {**ocr_obs, "corroboration": corro, "ocr_false_positive": True},
            "reason": "OCR read not corroborated: image inspection finds no visible writing"})
    return ocr_fail.model_copy(update={
        "state": "NOT_VERIFIED", "method": "ocr+vlm", "defects": [], "evidence": evidence,
        "observed": {**ocr_obs, "corroboration": corro},
        "reason": ("unlocalized OCR read; image inspection could not confirm or exclude visible writing: "
                   + (corroboration.reason or corroboration.state))[:300],
        "suggestion": CorrectionSuggestion(operation="remeasure")})


def _keyframe_text_check(path: Path, plan: Plan, shot: Shot, analyzers: Analyzers, deadline):
    """Keyframes must not carry model-drawn text: exact text is a deterministic overlay (OverlaySpec).

    Returns (check, corroboration question or None). A stray read that is not itself conclusive is decided by the
    image inspection the keyframe already receives (one request; BUG-01)."""
    cid = f"text:unintended@{shot.shot_id}"
    if analyzers.ocr is None:
        return _check(cid, "text", "NOT_VERIFIED", shot_ids=[shot.shot_id], reason="no OCR available",
                      suggestion=CorrectionSuggestion(operation="remeasure")), None
    try:
        reads = analyzers.ocr(path, deadline=deadline)
    except Exception as e:                    # noqa: BLE001
        return _check(cid, "text", "NOT_VERIFIED", shot_ids=[shot.shot_id],
                      reason=f"OCR failed: {type(e).__name__}: {e}"[:300],
                      suggestion=CorrectionSuggestion(operation="remeasure")), None
    from .requirements import shot_permitted_text, stray_text
    allowed = shot_permitted_text(shot, plan)
    stray = [r for r in reads if stray_text(r.text, allowed)]
    if not stray:
        return _check(cid, "text", "PASS", shot_ids=[shot.shot_id], method="ocr",
                      observed={"reads": [r.text for r in reads]}), None
    r0 = stray[0]
    fail = _check(cid, "text", "FAIL", shot_ids=[shot.shot_id], method="ocr",
                  observed={"unintended": [r.text for r in stray]},
                  region={"bbox": list(r0.bbox)} if r0.bbox else None,
                  confidence=min((r.confidence for r in stray if r.confidence is not None), default=None),
                  defects=[f"model-drawn text: {r.text!r}" for r in stray][:5],
                  suggestion=CorrectionSuggestion(operation="regenerate_keyframe",
                                                  target=_target(shot.shot_id, "keyframe",
                                                                 "no text in the image; text is overlaid later")))
    if any(ocr_read_conclusive(r) for r in stray):
        return fail, None
    return fail, text_corroboration_question(cid, shot.shot_id, [r.text for r in stray], permitted=allowed)


def asset_required_checks(plan, shot, stage):
    """Required evidence independent of what an evaluator happens to return."""
    from .requirements import keyframe_art_direction, subject_ending
    from .temporal_events import required_ids

    sid = shot.shot_id
    ids = ['technical:decode', 'delivery:aspect']
    ids.extend(f'provenance:reference:{ref}@{sid}' for ref in shot.reference_ids)
    if shot.identity_ids or shot.reference_ids:
        ids.append(f'identity@{sid}')
    if stage == 'motion':
        ids.append('delivery:duration')
        if shot.modality == 'generated_video':
            ids += [f'provenance:keyframe@{sid}', f'temporal:single_take@{sid}']
        if shot.motion_requirement in {'subject', 'subject_and_camera'}:
            ids.append(f'action:{sid}')
        if shot.motion_requirement in {'camera', 'subject_and_camera'}:
            ids.append(f'camera:{sid}')
        if subject_ending(shot):
            ids.append(f'end_state:{sid}')
        ids += required_ids(plan, sid)
    else:
        ids += [f'composition:subject_visible@{sid}', f'artifact:severe@{sid}']
        if shot.modality.startswith('generated_'):
            ids.append(f'composition:single_frame@{sid}')
        if keyframe_art_direction(plan, shot):
            ids.append(f'composition:art_direction@{sid}')
        if shot.motion_requirement in {'subject', 'subject_and_camera', 'camera'}:
            ids.append(f'action:start_compatible@{sid}')
    return ids


def evaluate_keyframe(*, image_uri: str, shot: Shot, plan: Plan, workdir: str | Path | None = None,
                      deadline=None, analyzers: Analyzers | None = None,
                      candidate_id: str | None = None) -> EvaluationReport:
    """Gate a keyframe before it is sent to motion. Only verdict PASS may be animated."""
    analyzers = analyzers or Analyzers()
    path = _local(image_uri)
    base = dict(kind="keyframe", subject_uri=image_uri, plan_id=plan.plan_id, shot_ids=[shot.shot_id],
                candidate_id=candidate_id, evaluator_version=EVALUATOR_VERSION, plan_hash=plan_hash(plan))
    if path is None:
        return EvaluationReport(**base, checks=[_check("technical:available", "technical", "NOT_VERIFIED",
                                                       shot_ids=[shot.shot_id], reason="keyframe not available locally",
                                                       suggestion=CorrectionSuggestion(operation="remeasure"))])
    checks: list[CheckResult] = [_intent_check(shot, plan)]
    tech, img = _image_technical(path, plan, shot)
    checks += tech
    ref_paths, ref_hashes, prov = _references(shot, plan)
    checks += prov
    limited = False
    if img is not None:
        idc, lim = _identity_checks(path, shot, ref_paths, analyzers, deadline, "keyframe")
        checks += idc
        limited |= lim
        text_check, corroborate = _keyframe_text_check(path, plan, shot, analyzers, deadline)
        regen = CorrectionSuggestion(operation="regenerate_keyframe", target=_target(shot.shot_id, "keyframe"))
        qs = [Question(f"composition:subject_visible@{shot.shot_id}", "composition",
                       f"The intended subject is clearly visible and unobstructed: {shot.description}", shot.shot_id),
              Question(f"artifact:severe@{shot.shot_id}", "artifact",
                       "No severe artefact: no malformed hands/faces/limbs, melted or duplicated product, "
                       "broken geometry", shot.shot_id)]
        if shot.modality.startswith('generated_'):
            qs.append(Question(f"composition:single_frame@{shot.shot_id}", "composition",
                "This is one coherent camera view at one instant. FAIL a collage, split-screen, "
                "storyboard tile or juxtaposed independent scenes. Windows, reflections and tiled "
                "objects in one coherent perspective are valid.", shot.shot_id))
        # BUG-59: concrete, plan-derived art direction rides on the same image-inspection request. Only what the
        # approved plan states is asked; no universal aesthetic.
        from .requirements import keyframe_art_direction
        direction = keyframe_art_direction(plan, shot)
        if direction:
            qs.append(Question(f"composition:art_direction@{shot.shot_id}", "composition",
                               "The frame clearly follows the approved art direction (" + "; ".join(direction) +
                               "). Answer FAIL only for a clear contradiction, not a stylistic variation.", shot.shot_id))
        if shot.motion_requirement in ("subject", "subject_and_camera", "camera"):
            qs.append(Question(f"action:start_compatible@{shot.shot_id}", "action",
                               f"This frame is a plausible first frame for: {shot.action or shot.description}",
                               shot.shot_id))
        if corroborate is not None:
            qs.append(corroborate)
        got, lim = _ask(analyzers.inspect_image, path, qs, deadline, suggestion_for=lambda q: regen,
                        label="image inspection")
        if corroborate is not None:
            answer = next(c for c in got if c.check_id == corroborate.question_id)
            got = [c for c in got if c is not answer]
            # no inspection analyzer at all -> nothing measured the image: NOT_VERIFIED, never a pass
            text_check = resolve_text_evidence(text_check, answer if analyzers.inspect_image else None)
        checks.append(text_check)
        checks += got
        limited |= lim
    return EvaluationReport(**base, subject_sha256=sha256_file(path), reference_hashes=ref_hashes, checks=checks,
                            expected_checks=asset_required_checks(plan, shot, "keyframe"), deadline_limited=limited)


# ── clip ───────────────────────────────────────────────────────────────────────────────────────
def _probe(path: Path, deadline, timeout_cap: float = 60.0):
    from rendering.probe import decode_errors, ffprobe_json, summarize
    left = _time_left(deadline)
    t = timeout_cap if left is None else max(1.0, min(timeout_cap, left))
    info = summarize(ffprobe_json(path, timeout=t))
    left = _time_left(deadline)
    t = timeout_cap if left is None else max(1.0, min(timeout_cap, left))
    return info, decode_errors(path, timeout=t)


def _video_technical(path: Path, plan: Plan, *, shot_ids: list[str], want_duration: float | None, deadline,
                     stage: str, need_audio: bool = False) -> tuple[list[CheckResult], Any]:
    sid = shot_ids[0] if len(shot_ids) == 1 else None
    regen = (CorrectionSuggestion(operation="regenerate_motion", target=_target(sid, "motion")) if sid else
             CorrectionSuggestion(operation="remeasure", instructions="re-encode / re-package the final cut"))
    try:
        info, errors = _probe(path, deadline)
    except Exception as e:                    # noqa: BLE001
        return [_check("technical:decode", "technical", "NOT_VERIFIED", shot_ids=shot_ids,
                       reason=f"probe failed: {type(e).__name__}: {e}"[:300],
                       suggestion=CorrectionSuggestion(operation="remeasure"))], None
    out = []
    ok = info.has_video and not info.is_still and not errors
    out.append(_check("technical:decode", "technical", "PASS" if ok else "FAIL", shot_ids=shot_ids,
                      method="ffprobe+ffmpeg decode", observed=info.to_json(),
                      defects=[] if ok else (["no video stream"] if not info.has_video else
                                             ["still image, not video"] if info.is_still else errors[:5]),
                      suggestion=None if ok else regen))
    if not info.has_video:
        return out, info
    if info.width and info.height:
        want = ASPECTS.get(plan.aspect_ratio)
        got = info.width / info.height
        a_ok = want is not None and abs(got - want) / want <= ASPECT_TOLERANCE
        out.append(_check("delivery:aspect", "delivery", "PASS" if a_ok else "FAIL", shot_ids=shot_ids,
                          expected={"aspect_ratio": plan.aspect_ratio},
                          observed={"width": info.width, "height": info.height}, method="ffprobe",
                          defects=[] if a_ok else ["wrong aspect ratio"], suggestion=None if a_ok else regen))
    if want_duration:
        dur = float(info.duration) if info.duration is not None else None
        if dur is None:
            out.append(_check("delivery:duration", "delivery", "NOT_VERIFIED", shot_ids=shot_ids,
                              expected={"duration_s": want_duration}, reason="container reports no duration",
                              suggestion=CorrectionSuggestion(operation="remeasure")))
        else:
            d_ok = dur + DURATION_TOLERANCE_S >= want_duration if stage == "motion" else \
                abs(dur - want_duration) <= max(DURATION_TOLERANCE_S, 0.02 * want_duration)
            out.append(_check("delivery:duration", "delivery", "PASS" if d_ok else "FAIL", shot_ids=shot_ids,
                              expected={"duration_s": want_duration}, observed={"duration_s": round(dur, 3)},
                              method="ffprobe", defects=[] if d_ok else ["duration does not match"],
                              suggestion=None if d_ok else regen))
    if need_audio:
        out.append(_check("audio:present", "audio", "PASS" if info.has_audio else "FAIL", shot_ids=shot_ids,
                          observed={"audio_codec": info.audio_codec}, method="ffprobe",
                          defects=[] if info.has_audio else ["required audio track missing"],
                          suggestion=None if info.has_audio else
                          CorrectionSuggestion(operation="remix_audio",
                                               target=RepairTarget(stage="audio", full_cut=True,
                                                                   instructions="add the required audio"))))
    return out, info


def evaluate_clip(*, video_uri: str, shot: Shot, plan: Plan, workdir: str | Path | None = None,
                  keyframe_uri: str | None = None, deadline=None, analyzers: Analyzers | None = None,
                  candidate_id: str | None = None) -> EvaluationReport:
    """Evaluate one generated/source shot clip from temporal evidence; expose usable intervals."""
    analyzers = analyzers or Analyzers()
    path = _local(video_uri)
    base = dict(kind="clip", subject_uri=video_uri, plan_id=plan.plan_id, shot_ids=[shot.shot_id],
                candidate_id=candidate_id, evaluator_version=EVALUATOR_VERSION, plan_hash=plan_hash(plan))
    if path is None:
        return EvaluationReport(**base, checks=[_check("technical:available", "technical", "NOT_VERIFIED",
                                                       shot_ids=[shot.shot_id], reason="clip not available locally",
                                                       suggestion=CorrectionSuggestion(operation="remeasure"))])
    checks: list[CheckResult] = [_intent_check(shot, plan)]
    tech, info = _video_technical(path, plan, shot_ids=[shot.shot_id], want_duration=shot.duration_s,
                                  deadline=deadline, stage="motion")
    checks += tech
    ref_paths, ref_hashes, prov = _references(shot, plan)
    checks += prov
    intervals, limited = [], False
    if keyframe_uri:
        kp = _local(keyframe_uri)
        checks.append(_check(f"provenance:keyframe@{shot.shot_id}", "provenance",
                             "PASS" if kp else "NOT_VERIFIED", shot_ids=[shot.shot_id], method="sha256",
                             observed={"keyframe_sha256": sha256_file(kp)} if kp else {},
                             reason="" if kp else "source keyframe not available locally"))
    if info is not None and info.has_video and not info.is_still:
        from . import clip_checks                      # temporal analysis (optical flow, duplicates, flicker)
        tchecks, intervals, lim = clip_checks.temporal_checks(path, shot, plan, analyzers=analyzers,
                                                              ref_paths=ref_paths, deadline=deadline,
                                                              workdir=workdir)
        checks += tchecks
        limited |= lim
    from .temporal_events import is_stage_check, required_ids, stage_checks
    if required_ids(plan, shot.shot_id) and not any(is_stage_check(c.check_id) for c in checks):
        checks += stage_checks(plan, shot, [])
    return EvaluationReport(**base, subject_sha256=sha256_file(path), reference_hashes=ref_hashes, checks=checks,
                            expected_checks=asset_required_checks(plan, shot, "motion"),
                            usable_intervals=intervals, deadline_limited=limited)


def advertisement_inventory(plan: Plan, brief=None) -> list[str]:
    """Every mandatory check id a complete-cut report must hold before it can PASS (CORE-030)."""
    from . import requirements
    from creative.audio import foreground_cue
    intent = audio_intent(plan)
    return ["technical:decode", "delivery:aspect", "delivery:duration",
            *(check for shot in plan.shots for check in requirements.motion_inventory(shot)),
            *(["audio:present"] if intent == "required" else ["audio:silence"] if intent == "silence" else []),
            *(f"foreground_audio:{shot.shot_id}" for shot in plan.shots if foreground_cue(shot)),
              *requirements.expected_inventory(plan), *requirements.essential_visual_requirements(brief)]


def validate_advertisement_report(rep: EvaluationReport, candidate, plan: Plan, *, brief=None,
                                  evaluator_version: str = EVALUATOR_VERSION) -> str | None:
    """BUG-20: Core's own check that a report judges this candidate's exact bytes against this plan with the
    current evaluator and the complete mandatory inventory. Returns the reason it cannot be used, or None."""
    if rep.kind != "advertisement":
        return "not a complete-cut evaluation"
    if rep.candidate_id != candidate.candidate_id:
        return "evaluation is for another candidate"
    path = _local(candidate.asset_uri)
    actual = sha256_file(path) if path is not None else None
    if not rep.subject_sha256 or rep.subject_sha256 != (candidate.sha256 or actual) or (
            actual is not None and rep.subject_sha256 != actual):
        return "evaluated bytes are not this candidate's bytes"
    if rep.plan_hash != plan_hash(plan) or rep.plan_id != plan.plan_id:
        return "evaluation is bound to another plan"
    if rep.evaluator_version != evaluator_version:
        return "evaluation is not from the evaluator configured for this run"
    missing = [e for e in advertisement_inventory(plan, brief) if e not in rep.expected_checks]
    if missing:
        return "evaluation omits mandatory inventory: " + ", ".join(missing[:5])
    return None


# ── complete advertisement ─────────────────────────────────────────────────────────────────────
END_STATE_STRIDE = 3          # delivered frames between the closing samples of a shot


def delivered_end_states(*, candidate, plan, path, digest, analyzers, workdir, deadline):
    """Inspect the last frame of each required shot in the actual, hash-bound delivered cut."""
    from .clip_checks import sample_frames
    from .rendered import rendered_spans
    from .requirements import subject_ending

    spans = rendered_spans(candidate) or []
    ends = {span["shot_id"]: min(span["end_frame"], spans[i+1]["start_frame"])
            if i+1 < len(spans) else span["end_frame"] for i, span in enumerate(spans)}
    starts = {span["shot_id"]: max(span["start_frame"], spans[i-1]["end_frame"])
              if i else span["start_frame"] for i, span in enumerate(spans)}
    checks = []
    for shot in plan.shots:
        if not subject_ending(shot):
            continue
        q = Question(f"delivered_end_state:{shot.shot_id}", "action",
                     f"In these final delivered frames of the shot (the last one is the cut), the required end state "
                     f"is visible: {shot.end_state}", shot.shot_id)
        span = next((row for row in spans if row["shot_id"] == shot.shot_id), None)
        left = _time_left(deadline)
        frames = []
        if span and ends[shot.shot_id] > starts[shot.shot_id] and analyzers.inspect_frames and (left is None or left >= MIN_ANALYZER_S):
            index = ends[shot.shot_id] - 1
            time_s = math.floor(index / span["fps"] * 1000) / 1000
            # Several closing frames, not one: a single frame can catch a blink, blur or transition sample.
            first = max(starts[shot.shot_id], index - 2 * END_STATE_STRIDE)
            times = [math.floor(i / span["fps"] * 1000) / 1000 for i in range(first, index + 1, END_STATE_STRIDE)]
            if times[-1] != time_s:
                times.append(time_s)
            try:
                frames = sample_frames(path, span["end_s"], Path(workdir or path.parent) / "delivered-endings", 0,
                                       timeout_s=min(20.0, left) if left is not None else 20.0, times=times)
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
                frames = []
        if not frames:
            checks.append(_from_judgement(q, None, missing_reason="last delivered frame could not be verified"))
            continue
        repair = CorrectionSuggestion(operation="regenerate_motion",
                                      target=RepairTarget(shot_ids=[shot.shot_id], stage="motion"))
        got, _ = _ask(analyzers.inspect_frames, frames, [q], deadline, suggestion_for=lambda _: repair,
                      label="delivered end state")
        checks.append(got[0].model_copy(update={"time_s": (times[0], time_s), "observed": {
            **got[0].observed, "delivered_sha256": digest, "delivered_frame": index,
            "delivered_span_frames": [span["start_frame"], span["end_frame"]],
        }}))
    return checks


def evaluate_advertisement(*, candidate, plan: Plan, brief=None, workdir: str | Path | None = None,
                           visual=None, semantic=None, text_reads: Iterable[TextRead] | None = None,
                           text_error: str | None = None, deadline=None, analyzers: Analyzers | None = None,
                           shot_reports: Iterable[EvaluationReport] = ()) -> EvaluationReport:
    """Mandatory-correctness evaluation of a complete cut (the exact bytes that would be delivered).

    `visual` / `semantic` are the legacy module reports for the same candidate; `text_reads` are OCR reads
    of the cut (None = OCR not run, `text_error` = OCR failed); `shot_reports` are clip/keyframe reports
    already produced for this candidate's shots."""
    from . import requirements
    analyzers = analyzers or Analyzers()
    path = _local(candidate.asset_uri)
    base = dict(kind="advertisement", subject_uri=candidate.asset_uri, candidate_id=candidate.candidate_id,
                plan_id=plan.plan_id, shot_ids=[s.shot_id for s in plan.shots], evaluator_version=EVALUATOR_VERSION)
    if path is None:
        return EvaluationReport(**base, checks=[_check("technical:available", "technical", "NOT_VERIFIED",
                                                       reason="final cut not available locally",
                                                       suggestion=CorrectionSuggestion(operation="remeasure"))])
    digest = sha256_file(path)
    intent = audio_intent(plan)
    checks, _ = _video_technical(path, plan, shot_ids=[], want_duration=plan.duration_s, deadline=deadline,
                                 stage="full_cut", need_audio=intent == "required")
    if intent == "silence":
        checks.append(_silence_check(path, deadline))
    checks += requirements.advertisement_checks(candidate=candidate, plan=plan, digest=digest, visual=visual, brief=brief,
                                                semantic=semantic, text_reads=text_reads, text_error=text_error,
                                                shot_reports=list(shot_reports))
    checks = corroborate_cut_text(checks, path, analyzers=analyzers, workdir=workdir, deadline=deadline)
    checks += delivered_end_states(candidate=candidate, plan=plan, path=path, digest=digest, analyzers=analyzers,
                                   workdir=workdir, deadline=deadline)
    checks += requirements.essential_visual_checks(brief, candidate, digest, semantic)
    from creative.foreground_audio import cut_checks
    checks.extend(cut_checks(plan, candidate, digest, path, deadline))
    expected = advertisement_inventory(plan, brief)
    return EvaluationReport(**base, subject_sha256=digest, plan_hash=plan_hash(plan), checks=checks,
                            expected_checks=expected)


def current_reference_hashes(shot: Shot, plan: Plan) -> dict[str, str]:
    """sha256 of each of the shot's approved references as they are on disk now (unresolvable ones omitted)."""
    refs = {r.reference_id: r for r in plan.references}
    out = {}
    for rid in shot.reference_ids:
        r = refs.get(rid)
        p = _local(r.uri) if r is not None and r.approved else None
        if p is not None:
            out[rid] = sha256_file(p)
    return out


def missing_asset_checks(report, required, *, unresolved=False):
    """Inventory is authoritative; evidence may bind without covering it."""
    checks = {c.check_id:c for c in report.checks if c.mandatory}
    return [key for key in required if key not in checks
            or (unresolved and checks[key].state not in {"PASS", "FAIL"})
            or (key != "technical:decode" and (checks[key].family == "text"
                or (checks[key].method or "").lower().startswith(("ocr", "textcheck"))))]


def resolve_motion_anchor(candidate, asset, shot, plan):
    """The same active, approved opening bytes used by generation and paid remeasurement."""
    if shot.modality != "generated_video":
        return None
    matches = [a for a in candidate.assets if a.asset_id == getattr(asset, "keyframe_asset_id", None)]
    if len(matches) != 1:
        raise ValueError("motion anchor is missing or ambiguous")
    anchor = matches[0]
    uri = getattr(asset, "keyframe_uri", None)
    conditioning = getattr(asset, "conditioning", {}) or {}
    if (anchor.stage != "keyframe" or anchor.shot_id != shot.shot_id or anchor.validation != "PASS"
            or not anchor.sha256 or list(asset.source_hashes) != [anchor.sha256]
            or list(conditioning.get("input_hashes", ())) != [anchor.sha256]
            or list(conditioning.get("input_ids", ())) != ["asset:" + anchor.asset_id]
            or not uri):
        raise ValueError("motion anchor identity or conditioning differs")
    path = _local(anchor.uri)
    origin = _local(uri)
    if path is None or origin is None or sha256_file(path) != anchor.sha256 or (
            origin.resolve() != path.resolve() and sha256_file(origin) != anchor.sha256):
        raise ValueError("motion anchor bytes differ")
    from PIL import Image
    with Image.open(path) as image:
        image.verify()
    from creative.production import validate_report
    validate_report(getattr(anchor, "evaluation", None), anchor, shot, plan, version=EVALUATOR_VERSION)
    return str(path)


def merge_clip_measurements(previous, fresh):
    """Acquire missing coverage without reversing an observed defect on identical bytes."""
    if previous is None:
        return fresh
    checks = {c.check_id: c for c in previous.checks}
    checks.update({c.check_id: c for c in fresh.checks
                   if c.check_id not in checks or (checks[c.check_id].state != "FAIL"
                                                  and c.state in {"PASS", "FAIL"})})
    return fresh.model_copy(update={"checks":list(checks.values())})


def bound_clip_report(raw, *, asset, shot: Shot, plan: Plan, digest: str | None = None,
                      ref_hashes: dict[str, str] | None = None):
    """A2: the one validity predicate for a stored motion-clip report (core.analyzers.default_evaluate uses it to
    decide what to re-evaluate, core.final_cut._clip_items to quote exactly that). A report counts only when it
    parses and is bound to this shot, these media bytes, this plan, the current evaluator and the references now
    on disk. Returns (report | None, reason)."""
    try:
        r = raw if isinstance(raw, EvaluationReport) else EvaluationReport.model_validate(raw)
    except Exception as e:                          # noqa: BLE001 - malformed report = missing evidence
        return None, f"malformed report: {type(e).__name__}"
    if r.kind != "clip" or r.shot_ids != [asset.shot_id]:
        return None, "report not bound to this shot's clip"
    if not asset.sha256 or r.subject_sha256 != asset.sha256:
        return None, "report bound to other media bytes"
    if r.plan_id not in (None, plan.plan_id) or r.plan_hash != (digest or plan_hash(plan)):
        return None, "report bound to another plan"
    if r.evaluator_version != EVALUATOR_VERSION:
        return None, f"report from evaluator {r.evaluator_version or 'unknown'}"
    now = current_reference_hashes(shot, plan) if ref_hashes is None else ref_hashes
    if any(r.reference_hashes.get(rid) != sha for rid, sha in now.items()):
        return None, "report bound to other reference bytes"
    if shot.modality in {'generated_video', 'source_video'}:
        if set(now) != set(shot.reference_ids) or r.reference_hashes != now:
            return None, "missing or additional reference evidence"
        checks = {c.check_id: c for c in r.checks if c.mandatory}
        if len({c.check_id for c in r.checks}) != len(r.checks):
            return None, "duplicate clip check IDs"
        required = asset_required_checks(plan, shot, 'motion')
        if shot.modality == 'generated_video':
            anchor = checks.get(f'provenance:keyframe@{shot.shot_id}')
            if not anchor or not asset.source_hashes or anchor.observed.get('keyframe_sha256') != asset.source_hashes[0]:
                return None, "unverified motion anchor"
        missing = missing_asset_checks(r, required, unresolved=True)
        if missing:
            return r, "incomplete mandatory clip measurements: " + ",".join(missing)
    return r, None


def clip_report_plan(candidate, plan: Plan):
    """(valid reports, motion assets that need a fresh clip evaluation, rejected [(asset_id, reason)])."""
    params = candidate.params or {}
    # canonical key is "clip_reports"; "shot_reports" is accepted as a legacy alias (CORE-001)
    raws = [*(params.get("clip_reports") or []), *(params.get("shot_reports") or [])]
    shots = {s.shot_id: s for s in plan.shots}
    digest = plan_hash(plan)
    valid, missing, rejected = [], [], []
    for a in getattr(candidate, "assets", []) or []:
        if a.stage != "motion" or a.shot_id not in shots:
            continue
        refs = current_reference_hashes(shots[a.shot_id], plan)
        found, why = None, "no report for this clip"
        for raw in raws:
            if (raw.get("shot_ids") if isinstance(raw, dict) else getattr(raw, "shot_ids", None)) != [a.shot_id]:
                continue
            bound, reason = bound_clip_report(raw, asset=a, shot=shots[a.shot_id], plan=plan,
                                              digest=digest, ref_hashes=refs)
            if bound is not None:
                found = merge_clip_measurements(found, bound)
            elif found is None:
                why = reason
        shot = shots[a.shot_id]
        if found is not None:
            _, why = bound_clip_report(found, asset=a, shot=shot, plan=plan, digest=digest, ref_hashes=refs)
        needs_measurement = found is None or bool(why)
        if shot.modality in {"generated_video", "source_video"}:
            try:
                source = _local(a.uri)
                if source is None or sha256_file(source) != a.sha256:
                    raise ValueError("motion source bytes differ")
                resolve_motion_anchor(candidate, a, shot, plan)
                if set(refs) != set(shot.reference_ids):
                    raise ValueError("approved reference bytes unavailable")
            except (ValueError, OSError) as error:
                rejected.append((a.asset_id, str(error)))
                continue
        if found is not None:
            valid.append(found)
        if needs_measurement:
            missing.append(a)
            rejected.append((a.asset_id, why))
    return valid, missing, rejected


CUT_CORROBORATION_MAX_FRAMES = 5   # = the samples unexpected_text_checks records per shot; admission counts the same


def corroborate_cut_text(checks: list[CheckResult], path: Path, *, analyzers: Analyzers, workdir,
                         deadline) -> list[CheckResult]:
    """BUG-01 at the final cut: an unexpected-text FAIL resting only on unlocalized, confidence-free OCR reads is
    decided by image inspection of the exact delivered frames OCR read (follow-up 1): every distinct suspicious
    frame is extracted, bound by its SHA-256 and inspected in ONE bounded multi-image request per shot (at most
    CUT_CORROBORATION_MAX_FRAMES uploads; priced in core.final_cut.items). Clearance needs every frame cleared;
    one confirmed frame fails the shot; anything else is NOT_VERIFIED. Exact-copy and fact checks are untouched."""
    out = []
    for c in checks:
        samples = c.observed.get("samples") if c.check_id.startswith("text:unexpected@") else None
        if c.state != "FAIL" or not samples or any(x.get("conclusive") for x in samples):
            out.append(c)
            continue
        out.append(_corroborate_cut_check(c, samples, path, analyzers=analyzers, workdir=workdir,
                                          deadline=deadline))
    return out


def _corroborate_cut_check(c: CheckResult, samples, path: Path, *, analyzers: Analyzers, workdir, deadline):
    sid = c.check_id.split("@", 1)[1]
    times: dict[float, list[dict]] = {}
    for x in samples:
        if x.get("time_s") is not None:
            times.setdefault(round(float(x["time_s"]), 3), []).append(x)
    if not times or len(times) > CUT_CORROBORATION_MAX_FRAMES or len(times) < len(
            {round(float(x["time_s"]), 3) if x.get("time_s") is not None else None for x in samples}):
        return resolve_text_evidence(c, None if not times else _from_judgement(
            text_corroboration_question(c.check_id, sid, []), None,
            missing_reason="suspicious OCR samples without a bounded set of frame times"))
    inspect_many = analyzers.inspect_frames if len(times) > 1 else None
    if analyzers.inspect_image is None or (len(times) > 1 and inspect_many is None):
        return resolve_text_evidence(c, None)
    left = _time_left(deadline)
    if left is not None and left < MIN_ANALYZER_S:
        return resolve_text_evidence(c, _from_judgement(
            text_corroboration_question(c.check_id, sid, []), None,
            missing_reason=f"not enough time left for text corroboration ({left:.1f}s)"))
    try:
        from .procs import run_bounded
        from rendering.tools import require_tool
        frames = []                                    # (time_s, path, sha256, samples) per distinct frame
        for t, xs in sorted(times.items()):
            frame = Path(workdir or path.parent) / f"text-corroboration-{sid}-{t:.3f}.png"
            frame.parent.mkdir(parents=True, exist_ok=True)
            frame.unlink(missing_ok=True)              # never inspect a frame left by an earlier extraction
            run_bounded([require_tool("ffmpeg"), "-nostdin", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}",
                         "-i", str(path), "-frames:v", "1", str(frame)],
                        timeout_s=60, deadline=deadline, operation="eval.text_corroboration.frame", check=True)
            if not frame.is_file() or frame.stat().st_size == 0:
                raise RuntimeError(f"no frame decoded at {t:.3f}s")
            frames.append((t, frame, sha256_file(frame), xs))
        unique = list({sha: (t, f, sha, xs) for t, f, sha, xs in frames}.values())   # identical frames: one image
        multi = len(unique) > 1
        questions = []
        for k, (t, f, sha, xs) in enumerate(unique):
            same = [x for tt, _, s2, ys in frames if s2 == sha for x in ys]
            questions.append(text_corroboration_question(
                c.check_id, sid, [x.get("text", "") for x in same],
                permitted=[p for x in same for p in x.get("permitted", ())],
                overlays=[o for x in same for o in x.get("overlays", ())],
                image=f"image {k + 1} of {len(unique)} (the frame at {t:.2f}s)" if multi else None,
                question_id=f"{c.check_id}#corroboration" + (f"@{k}" if multi else "")))
        if multi:
            answers = inspect_many([(t, f) for t, f, _, _ in unique], questions, deadline=deadline) or {}
        else:
            answers = analyzers.inspect_image(unique[0][1], questions, deadline=deadline) or {}
        per = []
        for (t, f, sha, _), q in zip(unique, questions):
            got = _from_judgement(q, answers.get(q.question_id), missing_reason="image inspection returned no answer")
            per.append((t, sha, got))
    except Exception as e:                    # noqa: BLE001 - evaluator failure is missing evidence
        return resolve_text_evidence(c, _from_judgement(
            text_corroboration_question(c.check_id, sid, []), None,
            missing_reason=f"text corroboration failed: {type(e).__name__}: {e}"[:300]))
    bound = [{"time_s": t, "frame_sha256": sha, "state": g.state, "confidence": g.confidence} for t, sha, g in per]
    evidence = [f"frame_sha256@{t:.3f}s:{sha}" for t, sha, _ in per]
    failed = [g for _, _, g in per if g.state == "FAIL"]
    cleared = all(g.state == "PASS" and (g.confidence is None or g.confidence >= TEXT_CORROBORATION_MIN_CONFIDENCE)
                  for _, _, g in per)
    if failed:
        combined = failed[0]
    elif cleared:
        combined = per[0][2].model_copy(update={
            "confidence": min((g.confidence for _, _, g in per if g.confidence is not None), default=None)})
    else:
        undecided = next(g for _, _, g in per if not (g.state == "PASS" and (
            g.confidence is None or g.confidence >= TEXT_CORROBORATION_MIN_CONFIDENCE)))
        combined = undecided.model_copy(update={
            "state": "NOT_VERIFIED" if undecided.state == "PASS" else undecided.state,
            "reason": undecided.reason or "a suspicious frame was not cleared with sufficient confidence"})
    combined = combined.model_copy(update={"evidence": [*evidence, *combined.evidence][:8]})
    resolved = resolve_text_evidence(c, combined)
    return resolved.model_copy(update={"observed": {**resolved.observed, "corroboration_frames": bound},
                                       "evidence": [*evidence, *[e for e in resolved.evidence
                                                                 if e not in evidence]][:12]})


SILENCE_WORDS = ("silence", "silent", "no audio", "no sound", "mute", "muted", "без звука", "тишина")


def audio_intent(plan: Plan) -> str:
    """'required' | 'silence' | 'none' for the whole cut (CORE-012).

    Explicit `audio_intent` wins. A legacy free-text cue that only says silence is intentional silence;
    any other non-empty cue requires audio. No cue at all = no audio requirement."""
    kinds = []
    for s in plan.shots:
        ai = getattr(s, "audio_intent", "unspecified")
        if ai != "unspecified":
            kinds.append("silence" if ai == "silence" else "required")
        elif s.audio.strip():
            cue = s.audio.strip().lower()
            kinds.append("silence" if any(w in cue for w in SILENCE_WORDS) and not any(
                w in cue for w in ("music", "voice", "vo ", "sfx", "track", "beat")) else "required")
    if "required" in kinds:
        return "required"
    return "silence" if kinds else "none"


def _silence_check(path: Path, deadline) -> CheckResult:
    """Intentional silence passes when there is no audio track or the track is digitally near-silent."""
    from .procs import run_bounded
    from rendering.tools import find_tool
    info, _ = None, None
    try:
        info, _ = _probe(path, deadline)
    except Exception as e:                    # noqa: BLE001
        return _check("audio:silence", "audio", "NOT_VERIFIED", reason=f"probe failed: {type(e).__name__}",
                      suggestion=CorrectionSuggestion(operation="remeasure"))
    if not info.has_audio:
        return _check("audio:silence", "audio", "PASS", method="ffprobe", observed={"audio": None},
                      expected={"audio_intent": "silence"})
    ff = find_tool("ffmpeg")
    try:
        r = run_bounded([ff, "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0", "-af", "volumedetect",
                         "-f", "null", "-"], timeout_s=60, deadline=deadline, operation="audio.volumedetect")
    except Exception as e:                    # noqa: BLE001
        return _check("audio:silence", "audio", "NOT_VERIFIED", reason=f"volumedetect not run: {type(e).__name__}",
                      suggestion=CorrectionSuggestion(operation="remeasure"))
    import re as _re
    m = _re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", r.text(limit=20000))
    if not r.ok or not m:
        return _check("audio:silence", "audio", "NOT_VERIFIED", reason="volumedetect gave no measurement",
                      suggestion=CorrectionSuggestion(operation="remeasure"))
    peak = float("-inf") if m.group(1) == "-inf" else float(m.group(1))
    ok = peak <= -50.0
    return _check("audio:silence", "audio", "PASS" if ok else "FAIL", method="ffmpeg volumedetect",
                  expected={"audio_intent": "silence", "max_peak_dbfs": -50.0}, observed={"max_volume_db": peak},
                  defects=[] if ok else ["audible audio where the plan intends silence"],
                  suggestion=None if ok else CorrectionSuggestion(
                      operation="remix_audio", target=RepairTarget(stage="audio", full_cut=True,
                                                                   instructions="remove audio (intentional silence)")))


def plan_hash(plan: Plan) -> str:
    from .lineage import canonical_hash
    return canonical_hash(plan)


# ── comparison ─────────────────────────────────────────────────────────────────────────────────
def compare_candidates(reports: Iterable[EvaluationReport]) -> ComparisonResult:
    """Eligibility (mandatory verdict PASS) first; artistic observations only order eligible candidates.

    No artistic score can lift an ineligible candidate above an eligible one. `best_effort_id` names the
    least-bad ineligible candidate (fewest blocking FAILs, then fewest NOT_VERIFIED) and is never certified."""
    reports = list(reports)
    key = {r.report_id: (r.candidate_id or r.report_id) for r in reports}
    eligible = [r for r in reports if r.eligible]
    inel = {key[r.report_id]: [c.check_id for c in r.blocking] for r in reports if not r.eligible}

    def art(r: EvaluationReport) -> float:
        s = [o.score for o in r.artistic if o.score is not None]
        return sum(s) / len(s) if s else 0.0

    art_basis = artistic_basis(eligible)
    if art_basis:                                       # CORE-004: one source, the same dimensions for all
        src, dims = art_basis["source"], set(art_basis["dimensions"])
        ranked = sorted(eligible, key=lambda r: -_rubric_mean(r, src, dims))
    else:
        ranked = list(eligible)
    # CORE-013: the candidates that can win must have been judged by the same evaluator against the same
    # plan and mandatory inventory, on hash-identified bytes. Ineligible candidates never win, so their
    # (possibly partial) reports do not block a choice among eligible ones.
    pool = eligible if eligible else reports
    versions = {r.evaluator_version for r in pool}
    inventories = {frozenset(c.check_id.split("@")[0] for c in r.checks if c.mandatory) for r in pool}
    plans = {r.plan_hash for r in pool}
    hashless = any(not r.subject_sha256 for r in pool)
    comparable = len(versions) <= 1 and len(inventories) <= 1 and len(plans) <= 1 and not hashless
    best_effort = None
    if not eligible and reports:
        worst = sorted(reports, key=lambda r: (sum(c.state == "FAIL" for c in r.blocking),
                                               sum(c.state == "NOT_VERIFIED" for c in r.blocking), -art(r)))
        best_effort = key[worst[0].report_id]
    basis = ("no candidate passed every mandatory check" if not eligible else
             f"eligible by mandatory checks; ordered by mean {art_basis['source']} score over "
             f"{', '.join(art_basis['dimensions'])} (advisory)" if art_basis else
             "eligible by mandatory checks; no artistic scores comparable across every eligible candidate "
             "(same source and dimensions), order is input order")
    if not comparable:                                  # CORE-013: no winner from incomparable evidence
        basis = ("reports are not comparable (evaluator version, plan, mandatory inventory or subject hash "
                 "differ/missing): remeasure every candidate with the same evaluator before choosing")
        ranked = []
    return ComparisonResult(ranking=[key[r.report_id] for r in ranked],
                            winner_id=key[ranked[0].report_id] if ranked else None,
                            best_effort_id=best_effort, ineligible=inel, basis=basis, comparable=comparable,
                            artistic_basis=art_basis if ranked else {})


ARTISTIC_SOURCE_PREFERENCE = ("human_review", "model_prediction")    # measured craft notes carry no score


def artistic_basis(reports: list[EvaluationReport]) -> dict:
    """The advisory rubric basis shared by EVERY report (CORE-004): the most trusted scored source that all of
    them have, and the dimensions all of them were scored on by that source. {} when there is none, so a
    candidate is never ranked on a model opinion against another's human rating, or on different dimensions."""
    if len(reports) < 2:
        return {}
    for src in ARTISTIC_SOURCE_PREFERENCE:
        dims = None
        for r in reports:
            mine = {o.dimension for o in r.artistic if o.source == src and o.score is not None}
            dims = mine if dims is None else dims & mine
        if dims:
            return {"source": src, "dimensions": sorted(dims),
                    "observations": {r.candidate_id or r.report_id: {
                        d: [o.score for o in r.artistic if o.source == src and o.dimension == d and o.score is not None]
                        for d in sorted(dims)} for r in reports}}
    return {}


def _rubric_mean(r: EvaluationReport, src: str, dims: set) -> float:
    per_dim = []
    for d in dims:
        v = [o.score for o in r.artistic if o.source == src and o.dimension == d and o.score is not None]
        per_dim.append(sum(v) / len(v))
    return sum(per_dim) / len(per_dim)
