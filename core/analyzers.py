"""Default perception analyzers for core.evaluation, backed by the run's ProviderGateway.

Nothing here calls a provider directly: every request goes through `core.providers.SyncGateway`, so paid
authorization, upload authorization, the spending limit, the deadline and trace recording all apply. Without
a gateway (or without authorization) the analyzers are absent and the evaluator reports NOT_VERIFIED.

VLM judgements are model allegations. A VLM answer is mapped to PASS/FAIL only when the model returns an
explicit boolean with evidence; anything else is NOT_VERIFIED. Confidence is the model's self-report and is
labelled as such (`method`), not a calibrated probability.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .evaluation import Analyzers, Judgement, Question, TextRead

import logging

from .vlm_contract import (VLM_ENDPOINT, VLM_MODEL, vision_arguments, vision_output,
                           require_transfer_preflight)
log = logging.getLogger(__name__)
OCR_ENDPOINT = "fal-ai/florence-2-large/ocr"
# fal queue latency for Florence OCR includes queueing and a model cold load: the LV live run measured 59.8 s for a
# completed request and timed out two more at 60 s (textcheck documents ~100 s cold loads). A timeout leaves a
# paid outcome unknown, so the OCR wait is bounded separately from the VLM; the caller deadline still caps it.
OCR_TIMEOUT_S = 180.0
SYSTEM = ("You are a strict video QA inspector. For each numbered statement answer whether it is TRUE for the "
          "images, using only what is visible. Reply with JSON only: {\"answers\": [{\"id\": <id>, "
          "\"holds\": true|false|null, \"confidence\": 0..1, \"evidence\": \"<what you see>\", "
          "\"bbox\": [x, y, w, h] or null}]}. Use null when you cannot tell.")


def _parse(raw: str) -> dict[str, dict]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, list):
        return {}
    out, seen = {}, set()
    for a in answers:
        if isinstance(a, dict) and type(a.get("id")) in (int, str):
            aid = str(a["id"])
            if aid in seen:
                out.pop(aid, None)
            else:
                out[aid] = a
                seen.add(aid)
    return out


def _judgement(a: dict | None, method: str, time_s=None) -> Judgement:
    if not a:
        return Judgement("NOT_VERIFIED", reason="model gave no answer", method=method)
    holds, ev = a.get("holds"), a.get("evidence")
    conf = a.get("confidence")
    if not isinstance(ev, str) or not ev.strip() or (conf is not None and
            (type(conf) not in (int, float) or not 0 <= conf <= 1)):
        return Judgement("NOT_VERIFIED", reason="malformed model evidence or confidence", method=method)
    ev = ev.strip()
    conf = float(conf) if conf is not None else None
    bbox = a.get("bbox") if isinstance(a.get("bbox"), list) and len(a["bbox"]) == 4 else None
    if holds is True and ev:
        return Judgement("PASS", conf, (ev,), method=method, time_s=time_s)
    if holds is False and ev:
        return Judgement("FAIL", conf, (ev,), defects=(ev,), region={"bbox": bbox} if bbox else None,
                         method=method, time_s=time_s)
    return Judgement("NOT_VERIFIED", conf, (ev,) if ev else (), reason="model could not decide", method=method)


class GatewayVLM:
    """inspect_image / inspect_frames / identity through the gateway (uploads need authorization)."""

    def __init__(self, gw, *, timeout_s: float = 60.0, cost_estimate_usd: float | None = None,
                 ocr_cost_estimate_usd: float | None = None, ocr_timeout_s: float = OCR_TIMEOUT_S):
        self.gw, self.timeout_s, self.cost = gw, timeout_s, cost_estimate_usd
        self.ocr_timeout_s = ocr_timeout_s
        self.ocr_cost = ocr_cost_estimate_usd

    def _upload(self, path, *, deadline=None) -> str:
        res = self.gw.upload(path, operation="eval.upload", timeout_s=self.timeout_s, deadline=deadline)
        if not res.ok:
            raise RuntimeError(f"upload {res.status}: {res.error}")
        return res.output["url"]

    def _ask(self, image_paths, statements: list[tuple[str, str]], context: str, deadline=None) -> dict[str, dict]:
        prompt = context + "\n" + "\n".join(f"{i}. {text}" for i, text in statements)
        args = vision_arguments(prompt=prompt, system_prompt=SYSTEM,
                                image_urls=["PENDING_UPLOAD"] * len(image_paths))
        require_transfer_preflight(self.gw, cost_estimate_usd=self.cost, image_count=len(image_paths))
        args["image_urls"] = [self._upload(p, deadline=deadline) for p in image_paths]
        res = self.gw.call(VLM_ENDPOINT, args, operation="eval.vlm", endpoint_class="vlm",
                           timeout_s=self.timeout_s, cost_estimate_usd=self.cost, deadline=deadline,
                           requested_model=VLM_MODEL)
        if not res.ok:
            raise RuntimeError(f"vlm {res.status}: {res.error}")
        return _parse(vision_output(res.output))

    def inspect_image(self, path, questions: list[Question], *, deadline=None) -> dict[str, Judgement]:
        st = [(str(i), q.prompt) for i, q in enumerate(questions)]
        ans = self._ask([path], st, "One keyframe image.", deadline)
        return {q.question_id: _judgement(ans.get(str(i)), f"vlm:{VLM_MODEL}") for i, q in enumerate(questions)}

    def inspect_frames(self, frames, questions: list[Question], *, deadline=None) -> dict[str, Judgement]:
        times = ", ".join(f"{t:.2f}s" for t, _ in frames)
        st = [(str(i), q.prompt + (
            " Return subject_motion:true only if the named subject itself performs the stated action."
            " Return false for background or camera movement alone, and null if uncertain."
            " For holds=true also return frame_range:[first,last] using zero-based indices into these frames."
            " Bracket the complete subject action; exclude background movement, parallax and camera motion."
            if q.question_id.startswith("action:") else
            " For holds=true also return frame_range:[first,last] using zero-based indices into these frames."
            if q.question_id.startswith("event:") else "")) for i, q in enumerate(questions)]
        ans = self._ask([p for _, p in frames], st, f"Frames of one shot in time order at {times}.", deadline)
        result = {}
        for i, q in enumerate(questions):
            raw = ans.get(str(i))
            judgement = _judgement(raw, f"vlm:{VLM_MODEL}:frames")
            if q.question_id.startswith(("action:", "event:")) and judgement.state == "PASS":
                bounds = raw.get("frame_range")
                if q.question_id.startswith("action:") and raw.get("subject_motion") is not True:
                    judgement = Judgement("NOT_VERIFIED", reason="named subject action was not positively verified",
                                          method=judgement.method)
                elif (not isinstance(bounds, list) or len(bounds) != 2 or any(type(n) is not int for n in bounds)
                        or not 0 <= bounds[0] <= bounds[1] < len(frames)
                        or q.question_id.startswith("action:") and bounds[0] == bounds[1]):
                    judgement = Judgement("NOT_VERIFIED", reason="complete subject action was not located in sampled frames",
                                          method=judgement.method)
                else:
                    from dataclasses import replace
                    start, end = frames[bounds[0]][0], frames[bounds[1]][0]
                    if math.isfinite(start) and math.isfinite(end) and 0 <= start <= end and (start < end or q.question_id.startswith("event:")):
                        judgement = replace(judgement, time_s=(start, end))
                    else:
                        judgement = Judgement("NOT_VERIFIED", reason="invalid sample times for subject action",
                                              method=judgement.method)
            result[q.question_id] = judgement
        return result

    def identity(self, subject, refs: dict, *, deadline=None, time_s=None) -> Judgement:
        ids = sorted(refs)
        st = [("0", f"The product/person in the LAST image is the same identity (shape, colour, logo, details) as "
                    f"in the reference image(s) {ids}.")]
        ans = self._ask([*refs.values(), subject], st, "Reference image(s) first, then the image to check.",
                        deadline)
        return _judgement(ans.get("0"), f"vlm:{VLM_MODEL}:identity", time_s=time_s)

    def ocr(self, path, *, deadline=None) -> list[TextRead]:
        require_transfer_preflight(self.gw, cost_estimate_usd=self.ocr_cost, image_count=1)
        url = self._upload(path, deadline=deadline)
        res = self.gw.call(OCR_ENDPOINT, {"image_url": url}, operation="eval.ocr", endpoint_class="ocr",
                            timeout_s=self.ocr_timeout_s, cost_estimate_usd=self.ocr_cost, deadline=deadline)
        if not res.ok:
            raise RuntimeError(f"ocr {res.status}: {res.error}")
        from .vlm_contract import ocr_output
        text = ocr_output(res.output)
        return [TextRead(text=re.sub(r"\s+", " ", text).strip())] if text.strip() else []


def default() -> Analyzers:
    """Gateway-backed analyzers when the current thread can reach a run gateway; otherwise none."""
    from .providers import SyncGateway, remote_evaluation_available
    if not remote_evaluation_available():
        return Analyzers()
    from .final_cut import price                    # admitted final-cut prices during that stage (CR-031), else None
    vlm = GatewayVLM(SyncGateway.current(), cost_estimate_usd=price(VLM_ENDPOINT),
                     ocr_cost_estimate_usd=price(OCR_ENDPOINT))
    return Analyzers(ocr=vlm.ocr, inspect_image=vlm.inspect_image, inspect_frames=vlm.inspect_frames,
                     identity=vlm.identity)


def default_evaluate(*, candidate, plan, brief, visual, semantic, workdir: Path, deadline=None, analyzers=None,
                     **_):
    """Pipeline default: OCR reads for overlays, clip reports for local motion assets, then the complete
    advertisement evaluation. Runs on a worker thread."""
    from . import evaluation
    analyzers = analyzers or default()
    text_reads, text_error = [], None
    from .requirements import GENERATIVE, overlays, surface_text
    if overlays(plan) or any(surface_text(plan)) or any(shot.modality in GENERATIVE for shot in plan.shots):
        try:
            import textcheck
            text_reads, text_error = textcheck.read_text(candidate=candidate, plan=plan, workdir=workdir,
                                                         deadline=deadline)
        except ImportError:
            text_reads, text_error = None, "textcheck not installed"
    shots = {s.shot_id: s for s in plan.shots}
    # A2: one validity predicate (bound to shot, media bytes, plan, evaluator and references) decides which stored
    # clip reports count; core.final_cut._clip_items quotes exactly the re-evaluations this loop may run.
    reports, missing, _ = evaluation.clip_report_plan(candidate, plan)
    for a in missing:
        if deadline is not None and deadline.remaining() < 5:
            break
        if not Path(a.uri).exists() or evaluation.sha256_file(a.uri) != a.sha256:
            continue                                  # integrity fault, not missing evidence: never re-measured
        shot = shots[a.shot_id]
        try:
            anchor = evaluation.resolve_motion_anchor(candidate, a, shot, plan)
        except (ValueError, OSError):
            continue
        measured = evaluation.evaluate_clip(video_uri=a.uri, shot=shot, plan=plan, keyframe_uri=anchor,
                                           workdir=workdir, deadline=deadline, analyzers=analyzers,
                                           candidate_id=candidate.candidate_id)
        fresh, _ = evaluation.bound_clip_report(measured, asset=a, shot=shot, plan=plan)
        if fresh is not None:
            previous = next((report for report in reports if report.subject_sha256 == a.sha256
                             and report.shot_ids == [shot.shot_id]), None)
            if previous is not None:
                reports.remove(previous)
            reports.append(evaluation.merge_clip_measurements(previous, fresh))
    report = evaluation.evaluate_advertisement(candidate=candidate, plan=plan, brief=brief, workdir=workdir,
                                               visual=visual, semantic=semantic, text_reads=text_reads,
                                               text_error=text_error, deadline=deadline, analyzers=analyzers,
                                               shot_reports=reports)
    try:                                              # scoreless measured craft notes; never affect the verdict
        from .artistic import heuristic_observations
        if deadline is None or deadline.remaining() > 10:
            report = report.model_copy(update={"artistic": heuristic_observations(candidate.asset_uri, plan)})
    except Exception:                                 # noqa: BLE001
        pass
    return _artistic_review(report, plan, workdir, deadline)


def _artistic_review(report, plan, workdir: Path, deadline):
    """Advisory artistic VLM rubric on the exact evaluated bytes (core.artistic.review_final_cut), AFTER every
    mandatory check. It only orders eligible candidates (compare_candidates) and never changes the verdict; on
    any refusal or failure the mandatory report is returned unchanged and the reason is logged."""
    from .final_cut import artistic_review_enabled, price
    from .providers import SyncGateway, remote_evaluation_available
    if not artistic_review_enabled() or not remote_evaluation_available():
        return report
    try:
        from .artistic import review_final_cut
        vlm = GatewayVLM(SyncGateway.current(), cost_estimate_usd=price(VLM_ENDPOINT))
        reviewed = review_final_cut(report, plan, vlm, workdir=Path(workdir) / "artistic", deadline=deadline)
    except Exception as e:                            # noqa: BLE001 - advisory: keep the mandatory report
        log.warning("artistic review skipped: %s: %s", type(e).__name__, e)
        return report
    if reviewed.verdict != report.verdict or reviewed.checks != report.checks:
        raise AssertionError("artistic review must not change mandatory evidence")
    return reviewed
