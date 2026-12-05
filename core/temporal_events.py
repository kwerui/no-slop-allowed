"""Stage-event verification for a clip: did each planned action stage happen, and in the right order?

This module adds no new provider request. Each stage becomes one ``event:{shot}:{stage}`` question inside the
existing bounded ``inspect_frames`` request that clip_checks.temporal_checks already makes: the same 6 sampled
frames, the same call. Its wording follows TempAct's clipwise and framewise evidence rules, adapted in
creative/prompt_engine/temporal_templates.py. GatewayVLM.inspect_frames turns a positive answer into an observed
interval, ``time_s``, using the frame indices the model returns. Missing or ambiguous evidence gives
NOT_VERIFIED.

Every declared stage is a required part of the shot. Source reports measure events,
dependencies and chronology. The same verified intervals are projected onto the cut
before final acceptance and then reused by the visual progression evaluator.
"""
from __future__ import annotations

from fractions import Fraction
import math

from .schemas import CheckResult, CorrectionSuggestion, RepairTarget
from .temporal_dependency import FAIL, NOT_VERIFIED, PASS, DependencyError, evaluate_predictions


def stage_specs(plan, shot_id: str) -> list[dict]:
    """The planned action stages of a shot (creative_planning, the original plan), [] when none."""
    data = getattr(plan, "creative_planning", None) or {}
    for spec in data.get("shots") or ():
        if spec.get("shot_id") == shot_id:
            return [dict(s) for s in spec.get("action_stages") or ()]
    return []


def event_question_id(sid: str, stage_id: str) -> str:
    return f"event:{sid}:{stage_id}"


def required_ids(plan, shot_id: str) -> list[str]:
    stages = stage_specs(plan, shot_id)
    if not stages:
        return []
    return [*(event_question_id(shot_id, st["stage_id"]) for st in stages),
            *([f"temporal:dependency@{shot_id}"] if any(st.get("depends_on") for st in stages) else []),
            f"temporal:order@{shot_id}"]


def is_stage_check(check_id: str) -> bool:
    return check_id.startswith(("event:", "temporal:dependency@", "temporal:order@"))


def event_prompt(stage: dict) -> str:
    from creative.prompt_engine.temporal_templates import EVENT_ANSWER_RULE, EVENT_EVIDENCE_RULES
    states = " ".join(x for x in (stage.get("start_state") and f"It starts from: {stage['start_state']}.",
                                  stage.get("end_state") and f"It ends with: {stage['end_state']}.") if x)
    return (f"Planned stage '{stage['stage_id']}' of this shot is visibly happening in some of these frames: "
            f"{stage['event'].rstrip('.')}. {states} ".strip() + " Rules: " + " ".join(EVENT_EVIDENCE_RULES) +
            " Confirm the declared states when specified. Background or unrelated movement cannot substitute for the "
            "event. An unsampled interval is unknown. Note any motion inconsistency or identity change. " + EVENT_ANSWER_RULE)


def event_questions(plan, shot) -> list:
    from .evaluation import Question
    return [Question(event_question_id(shot.shot_id, st["stage_id"]), "action", event_prompt(st), shot.shot_id,
                     mandatory=True) for st in stage_specs(plan, shot.shot_id)]


def _regen(sid: str, why: str) -> CorrectionSuggestion:
    return CorrectionSuggestion(operation="regenerate_motion", instructions=why,
                                target=RepairTarget(shot_ids=[sid], stage="motion"),
                                must_remain_unchanged=["keyframe", "other shots"])


def stage_checks(plan, shot, event_results: list[CheckResult], *, duration=None) -> list[CheckResult]:
    """Normalize per-event checks (an event PASS without an interval is NOT_VERIFIED) and add the dependency and
    chronological-order checks. Returns [] when the shot has no planned stages."""
    sid = shot.shot_id
    stages = stage_specs(plan, sid)
    if not stages:
        return []
    from collections import Counter
    counts = Counter(c.check_id for c in event_results)
    by_id = {c.check_id: c for c in event_results if counts[c.check_id] == 1 and c.shot_ids == [sid]}
    events: list[CheckResult] = []
    observed: dict[str, str] = {}
    interval: dict[str, tuple[float, float]] = {}
    for st in stages:
        cid = event_question_id(sid, st["stage_id"])
        c = by_id.get(cid) or CheckResult(check_id=cid, family="action", mandatory=False, state=NOT_VERIFIED,
                                          shot_ids=[sid], reason="no event answer",
                                          suggestion=CorrectionSuggestion(operation="remeasure"))
        span = c.time_s
        if (c.state not in (PASS, FAIL, NOT_VERIFIED) or c.state in (PASS, FAIL) and not c.evidence
                or c.state == PASS and (not valid_interval(span) or (duration is not None and span[1] >= duration))):
            c = c.model_copy(update={"state": NOT_VERIFIED, "reason": "event lacks valid localized source evidence",
                                     "suggestion": CorrectionSuggestion(operation="remeasure")})
        if c.state == FAIL and c.suggestion is None:
            suggestion = (_regen(sid, "Restore the required stage from the canonical prompt.")
                          if shot.modality == "generated_video" else CorrectionSuggestion(operation="none"))
            c = c.model_copy(update={"suggestion": suggestion})
        planned = [st["start_s"], st["end_s"]]
        c = c.model_copy(update={"mandatory": True, "requirement_ids": [st["stage_id"]],
                                 "expected": {**c.expected, "stage_id": st["stage_id"], "event": st["event"],
                                              "planned_interval_s": planned},
                                 "observed": {**c.observed, "observed_interval_s": list(c.time_s) if c.time_s else None}})
        events.append(c)
        observed[st["stage_id"]] = c.state if c.state in (PASS, FAIL) else NOT_VERIFIED
        if c.state == PASS:
            interval[st["stage_id"]] = c.time_s
    out = list(events)
    try:
        rows = evaluate_predictions(stages, observed, id_key="stage_id", dep_key="depends_on")
    except DependencyError as e:            # planning validation rejects these; never certify a malformed graph
        out.append(CheckResult(check_id=f"temporal:dependency@{sid}", family="temporal", mandatory=True,
                               state=NOT_VERIFIED, shot_ids=[sid], reason=f"invalid stage dependencies: {e}",
                               suggestion=CorrectionSuggestion(operation="none")))
        rows = None
    if rows is not None:
        gated = [r for r in rows if r["dependency_ids"]]
        if not gated:
            dep_state, why = "NOT_APPLICABLE", "no stage declares depends_on"
        else:
            states = [r["state"] for r in gated]
            dep_state = FAIL if FAIL in states else PASS if all(s == PASS for s in states) else NOT_VERIFIED
            why = "" if dep_state == PASS else "; ".join(
                f"{r['id']}: {r['state']} (own {r['observed']}, dependencies {r['dependency_state']})"
                for r in gated if r["state"] != PASS)
        out.append(CheckResult(
            check_id=f"temporal:dependency@{sid}", family="temporal", mandatory=bool(gated), state=dep_state,
            shot_ids=[sid], method="vgif-dependency(adapted, three-valued)", reason=why,
            observed={"rows": [{k: r[k] for k in ("id", "dependency", "observed", "dependency_state", "state",
                                                    "dependency_failed_ids", "dependency_unverified_ids")}
                               for r in rows]},
            evidence=["dependency evaluation does not establish chronological order; see temporal:order"],
            defects=[f"{r['id']} blocked by {r['dependency_failed_ids'] or r['id']}" for r in gated
                     if r["state"] == FAIL],
            suggestion=(_regen(sid, "Restore the ordered prerequisite stages.")
                        if shot.modality == "generated_video" and not any(c.state == FAIL for c in events)
                        else CorrectionSuggestion(operation="none")) if dep_state == FAIL else
            (CorrectionSuggestion(operation="remeasure") if dep_state == NOT_VERIFIED else None)))
    out.append(order_check(sid, stages, interval, observed,
                           repairable=shot.modality == "generated_video"))
    return out


def order_check(sid: str, stages: list[dict], interval: dict[str, tuple[float, float]],
                observed: dict[str, str], *, repairable=True) -> CheckResult:
    """Chronology from observed start times only: required pairs are dependency edges plus consecutive stages."""
    from .temporal_dependency import extract_dependency_ids
    pairs = [(d, st["stage_id"], "dependency") for st in stages for d in extract_dependency_ids(st.get("depends_on"))]
    pairs += [(a["stage_id"], b["stage_id"], "sequence") for a, b in zip(stages, stages[1:])]
    pairs = list(dict.fromkeys(pairs))
    wrong, tied, unknown, right = [], [], [], []
    for a, b, kind in pairs:
        if a not in interval or b not in interval:
            unknown.append(f"{a}->{b} ({kind}): " + ", ".join(f"{x} {observed.get(x, NOT_VERIFIED)}"
                                                             for x in (a, b) if x not in interval))
            continue
        ta, tb = interval[a][0], interval[b][0]
        (wrong if ta > tb else tied if ta == tb else right).append(f"{a}@{ta:.2f}s -> {b}@{tb:.2f}s ({kind})")
    state = FAIL if wrong else PASS if not (tied or unknown) else NOT_VERIFIED
    reason = "" if state == PASS else "; ".join(
        ([f"reversed: {', '.join(wrong)}"] if wrong else []) +
        ([f"same sampled start frame (order not resolvable): {', '.join(tied)}"] if tied else []) +
        ([f"no observed interval: {', '.join(unknown)}"] if unknown else []))
    return CheckResult(
        check_id=f"temporal:order@{sid}", family="temporal", mandatory=True, state=state, shot_ids=[sid],
        method="observed event start times from sampled frames", reason=reason,
        observed={"observed_intervals_s": {k: list(v) for k, v in interval.items()}, "in_order": right,
                          "failed_events": [event_question_id(sid, stage) for stage, state in observed.items()
                                            if state == FAIL]},
        expected={"order": [s["stage_id"] for s in stages]},
        defects=[f"events out of order: {w}" for w in wrong],
        suggestion=(_regen(sid, "Restore the canonical stage sequence.")
                    if repairable else CorrectionSuggestion(operation="none")) if state == FAIL else
        (CorrectionSuggestion(operation="remeasure") if state == NOT_VERIFIED else None))


def valid_interval(span):
    return (isinstance(span, (tuple,list)) and len(span)==2
            and all(type(v) in (float,int) and math.isfinite(v) for v in span)
            and 0 <= span[0] <= span[1])


def _clear_ticks(clip):
    incoming=clip["transition_in"]
    start=incoming["duration_ticks"] if isinstance(incoming,dict) else 0
    return start, clip["duration_ticks"]-clip.get("transition_handle_ticks",0)


def event_intervals(timeline, reports):
    """Project source-bound evidence into the unblended edited output.

    Source intervals are inclusive sampled observations. Output indices are
    half-open. Trim and dissolve boundaries that remove an observation cannot
    certify its presence. Source time belongs to the actual retimed input bytes.
    """
    fps=Fraction(timeline["fps"])
    by_shot={clip["shot_id"]:clip for clip in timeline["video_track"]}
    rows=[]
    for report in reports:
        report_id=report.get("report_id")
        ids=report.get("shot_ids") or []
        if len(ids)!=1 or ids[0] not in by_shot or not report_id:
            continue
        sid=ids[0]
        clip=by_shot[sid]
        if clip["kind"]!="video" or report.get("subject_sha256")!=clip["asset"]["sha256"]:
            continue
        source=clip["source_in_ticks"]
        clear_start,clear_end=_clear_ticks(clip)
        for check in report.get("checks",[]):
            check_id=check.get("check_id","")
            times=check.get("time_s")
            if (not check_id.startswith(f"event:{sid}:") or check.get("state")!=PASS
                    or not check.get("evidence") or not valid_interval(times)):
                continue
            first=Fraction(str(times[0]))*fps-source
            last=Fraction(str(times[1]))*fps-source
            # Report seconds retain a rational frame timestamp up to float precision.
            precision=Fraction(1,10**7)
            a,b=math.ceil(first-precision),math.floor(last+precision)+1
            if clear_start<=a<b<=clear_end and first+precision>=clear_start and last<clear_end:
                rows.append({"reference":f"{report_id}#{check_id}","check_id":check_id,"shot_id":sid,
                             "source_sha256":clip["asset"]["sha256"],"source_time_s":list(times),
                             "start_frame":clip["timeline_in"]+a,"end_frame":clip["timeline_in"]+b})
    return rows


def delivered_timeline(candidate, digest):
    """Only use the canonical timeline published for these delivered bytes."""
    from rendering.timeline import timeline_id
    params = candidate.params or {}
    board = params.get("storyboard_snapshot") or {}
    render = params.get("render") or {}
    timeline = board.get("production_timeline")
    if (not digest or digest != candidate.sha256 or not isinstance(timeline, dict)
            or board.get("render_sha256") != digest or render.get("sha256") != digest
            or render.get("timeline_id") != timeline.get("timeline_id")
            or timeline.get("timeline_id") != timeline_id(timeline)):
        return None
    return timeline


def delivered_checks(plan, shot, report, timeline):
    """Recompute the required stage gates in delivery order, on delivered frame times."""
    sid = shot.shot_id
    if not required_ids(plan, sid):
        return []
    if timeline is None or report is None:
        return stage_checks(plan, shot, [])
    clips = [clip for clip in timeline.get("video_track", []) if clip.get("shot_id") == sid
             and clip.get("kind") == "video" and clip["asset"]["sha256"] == report.subject_sha256]
    if len(clips) != 1:
        return stage_checks(plan, shot, [])
    fps = Fraction(timeline["fps"])
    source = {c.check_id: c for c in stage_checks(plan, shot, report.checks)
              if c.check_id.startswith("event:")}
    rows = {row["check_id"]: row for row in event_intervals(timeline, [report.model_dump(mode="json")])}
    mapped = []
    for check_id, check in source.items():
        if check.state != PASS:
            mapped.append(check)
            continue
        row = rows.get(check_id)
        if row is None:
            clip = clips[0]
            clear_start,clear_end=_clear_ticks(clip)
            source = clip["source_in_ticks"]
            start,end = check.time_s
            inside = float((source+clear_start)/fps) <= start <= end < float((source+clear_end)/fps)
            if inside:
                mapped.append(check.model_copy(update={"state":NOT_VERIFIED,"time_s":None,
                    "reason":"No delivery tick represents this sampled source interval",
                    "suggestion":CorrectionSuggestion(operation="remeasure")}))
            else:
                reason = "The verified source interval is outside the unblended delivery window."
                mapped.append(check.model_copy(update={
                    "state": FAIL, "reason": reason, "defects": [reason], "time_s": None,
                    "suggestion": CorrectionSuggestion(operation="trim", instructions=reason,
                        target=RepairTarget(shot_ids=[sid], stage="edit", instructions=reason),
                        must_remain_unchanged=["source footage", "other shots", "exact copy", "soundtrack"]),
                }))
            continue
        mapped.append(check.model_copy(update={
            "time_s": (float(row["start_frame"]/fps), float((row["end_frame"]-1)/fps)),
            "observed": {**check.observed, "source_interval_s":row["source_time_s"],
                         "output_frame_interval":[row["start_frame"],row["end_frame"]]},
            "evidence": [*check.evidence,row["reference"]],
        }))
    return stage_checks(plan, shot, mapped)
