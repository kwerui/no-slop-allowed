"""Stage-event verification for a clip: did each planned action stage happen, and in the right order?

This module adds no new provider request. Each stage becomes one ``event:{shot}:{stage}`` question inside the
existing bounded ``inspect_frames`` request that clip_checks.temporal_checks already makes: the same 6 sampled
frames, the same call. Its wording follows TempAct's clipwise and framewise evidence rules, adapted in
creative/prompt_engine/temporal_templates.py. GatewayVLM.inspect_frames turns a positive answer into an observed
interval, ``time_s``, using the frame indices the model returns. Missing or ambiguous evidence gives
NOT_VERIFIED.

Three checks come from the per-event results. All three are diagnostic (``mandatory=False``), so Agent A's
required-check inventory does not change:

* ``event:{sid}:{stage}``: one per stage. Gives the observed interval in clip seconds and the evidence.
* ``temporal:dependency@{sid}``: the stages' ``depends_on`` expressions evaluated with the VGIF-adapted
  three-valued logic (core/temporal_dependency.py).
* ``temporal:order@{sid}``: whether the observed start times follow the planned order. Every dependency edge must
  start earlier, and consecutive stages must not start in reverse. This is checked separately on purpose: a
  passing dependency shows only that the required events occurred, not that they happened in this order.
"""
from __future__ import annotations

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


def event_prompt(stage: dict) -> str:
    from creative.prompt_engine.temporal_templates import EVENT_ANSWER_RULE, EVENT_EVIDENCE_RULES
    states = " ".join(x for x in (stage.get("start_state") and f"It starts from: {stage['start_state']}.",
                                  stage.get("end_state") and f"It ends with: {stage['end_state']}.") if x)
    return (f"Planned stage '{stage['stage_id']}' of this shot is visibly happening in some of these frames: "
            f"{stage['event'].rstrip('.')}. {states} ".strip() + " Rules: " + " ".join(EVENT_EVIDENCE_RULES) +
            " Note any object appearing or disappearing, motion inconsistency or identity change. " + EVENT_ANSWER_RULE)


def event_questions(plan, shot) -> list:
    from .evaluation import Question
    return [Question(event_question_id(shot.shot_id, st["stage_id"]), "action", event_prompt(st), shot.shot_id,
                     mandatory=False) for st in stage_specs(plan, shot.shot_id)]


def _regen(sid: str, why: str) -> CorrectionSuggestion:
    return CorrectionSuggestion(operation="regenerate_motion", instructions=why,
                                target=RepairTarget(shot_ids=[sid], stage="motion"),
                                must_remain_unchanged=["keyframe", "other shots"])


def stage_checks(plan, shot, event_results: list[CheckResult]) -> list[CheckResult]:
    """Normalize per-event checks (an event PASS without an interval is NOT_VERIFIED) and add the dependency and
    chronological-order checks. Returns [] when the shot has no planned stages."""
    sid = shot.shot_id
    stages = stage_specs(plan, sid)
    if not stages:
        return []
    by_id = {c.check_id: c for c in event_results}
    events: list[CheckResult] = []
    observed: dict[str, str] = {}
    interval: dict[str, tuple[float, float]] = {}
    for st in stages:
        cid = event_question_id(sid, st["stage_id"])
        c = by_id.get(cid) or CheckResult(check_id=cid, family="action", mandatory=False, state=NOT_VERIFIED,
                                          shot_ids=[sid], reason="no event answer",
                                          suggestion=CorrectionSuggestion(operation="remeasure"))
        if c.state == PASS and c.time_s is None:
            c = c.model_copy(update={"state": NOT_VERIFIED, "reason": "event judged present but not located in time",
                                     "suggestion": CorrectionSuggestion(operation="remeasure")})
        if c.state == FAIL and c.suggestion is None:
            c = c.model_copy(update={"suggestion": _regen(sid, f"stage {st['stage_id']} missing: {st['event']}")})
        planned = [st["start_s"], st["end_s"]]
        c = c.model_copy(update={"mandatory": False, "requirement_ids": [st["stage_id"]],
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
        out.append(CheckResult(check_id=f"temporal:dependency@{sid}", family="temporal", mandatory=False,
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
            check_id=f"temporal:dependency@{sid}", family="temporal", mandatory=False, state=dep_state,
            shot_ids=[sid], method="vgif-dependency(adapted, three-valued)", reason=why,
            observed={"rows": [{k: r[k] for k in ("id", "dependency", "observed", "dependency_state", "state",
                                                    "dependency_failed_ids", "dependency_unverified_ids")}
                               for r in rows]},
            evidence=["dependency evaluation does not establish chronological order; see temporal:order"],
            defects=[f"{r['id']} blocked by {r['dependency_failed_ids'] or r['id']}" for r in gated
                     if r["state"] == FAIL],
            suggestion=_regen(sid, "planned stage dependencies not satisfied") if dep_state == FAIL else
            (CorrectionSuggestion(operation="remeasure") if dep_state == NOT_VERIFIED else None)))
    out.append(order_check(sid, stages, interval, observed))
    return out


def order_check(sid: str, stages: list[dict], interval: dict[str, tuple[float, float]],
                observed: dict[str, str]) -> CheckResult:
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
        (right if ta < tb else wrong if ta > tb else tied).append(f"{a}@{ta:.2f}s -> {b}@{tb:.2f}s ({kind})")
    state = FAIL if wrong else PASS if not (tied or unknown) else NOT_VERIFIED
    reason = "" if state == PASS else "; ".join(
        ([f"reversed: {', '.join(wrong)}"] if wrong else []) +
        ([f"same sampled start frame (order not resolvable): {', '.join(tied)}"] if tied else []) +
        ([f"no observed interval: {', '.join(unknown)}"] if unknown else []))
    return CheckResult(
        check_id=f"temporal:order@{sid}", family="temporal", mandatory=False, state=state, shot_ids=[sid],
        method="observed event start times from sampled frames", reason=reason,
        observed={"observed_intervals_s": {k: list(v) for k, v in interval.items()}, "in_order": right},
        expected={"order": [s["stage_id"] for s in stages]},
        defects=[f"events out of order: {w}" for w in wrong],
        suggestion=_regen(sid, "planned stages happen out of order") if state == FAIL else
        (CorrectionSuggestion(operation="remeasure") if state == NOT_VERIFIED else None))
