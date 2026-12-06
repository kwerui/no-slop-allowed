"""Action stages: one declared action described as evolving stages inside a shot (temporal choreography).

This module adds no new planner. A concept shot may carry an optional ``action_stages`` list, and the existing
pre-production validator (planning.validate_concept) checks it. ``to_plan`` copies it unchanged into
``creative_planning['shots']``, and HAPE ``structure_prompt`` turns it into the existing ``TemporalSegment``
records for the motion stage.

Each stage has these fields:
    stage_id     unique ID, [A-Za-z][A-Za-z0-9_-]*
    start_s      shot-relative seconds (planned, advisory)
    end_s        shot-relative seconds (planned, advisory)
    event        visible change during the stage
    start_state  optional
    end_state    optional
    subject_ids  optional
    depends_on   optional VGIF-style expression over earlier stage_ids, e.g. "approach AND open"
    hold_reason  optional; marks a deliberate cinematic hold, which may exceed the no-progression limit

The stages split ONE action, or one camera reveal, into motivated parts. They never add an action. The existing
rules stay in force: at most one ``subject_actions`` item, the multi-event wording check, complexity 1..2 and
capability qualification. The same multi-event wording check runs on every stage event. The timing is advisory:
hosted models receive it as ordered prose, not as frame-level control (compiler: temporal_mode "soft").
"""
from __future__ import annotations

import math
import re

from core.temporal_dependency import DependencyError, extract_dependency_ids, valid_id, validate_graph

MAX_STAGES = 3
MAX_STATIC_S = 1.5                 # default longest interval without meaningful progression (progression rule)
STAGE_KEYS = {"stage_id", "start_s", "end_s", "event", "start_state", "end_state", "subject_ids", "depends_on",
              "hold_reason"}
MULTI_EVENT = re.compile(r"\b(?:while|simultaneously|then|transforms? into)\b", re.I)
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "and", "to", "in", "on", "its", "it", "is", "with", "as", "at", "into", "from"}
MIN_EVENT_WORDS = 4                # shorter reads as a symbolic label (TempAct judge v3 bad pattern)
NEAR_IDENTICAL = 0.8               # content-word Jaccard between adjacent stages


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def validate_stages(shot: dict, *, max_static_s: float = MAX_STATIC_S) -> list[tuple[str, str, str]]:
    """Issues as (code, message, state). [] when the shot has no stages or they are valid."""
    stages = shot.get("action_stages")
    if stages is None:
        return []
    out: list[tuple[str, str, str]] = []

    def add(code, msg, state="FAIL"):
        out.append((code, msg, state))

    if not isinstance(stages, list) or not 2 <= len(stages) <= MAX_STAGES:
        return [("ACTION_STAGES", f"action_stages must list 2..{MAX_STAGES} stages of the one declared action", "FAIL")]
    if (shot.get("modality") not in {"generative_motion", "source_footage"}
            or not (shot.get("subject_actions") or shot.get("camera_movement") not in (None, "", "hold"))):
        add("ACTION_STAGES", "Stages need a declared subject action or camera movement in video")
    dur = shot.get("duration_s")
    for st in stages:
        if not isinstance(st, dict) or set(st) - STAGE_KEYS:
            return out + [("ACTION_STAGES", "Each stage is an object with only the published stage keys", "FAIL")]
        sid = st.get("stage_id")
        if not valid_id(sid):
            add("ACTION_STAGES", f"Invalid stage_id {sid!r}")
        if not (_num(st.get("start_s")) and _num(st.get("end_s")) and 0 <= st["start_s"] < st["end_s"]):
            add("ACTION_STAGES", f"Stage {sid}: needs 0 <= start_s < end_s")
        elif _num(dur) and st["end_s"] > dur + 1e-9:
            add("ACTION_STAGES", f"Stage {sid} ends after the shot")
        event = st.get("event")
        if not isinstance(event, str) or not event.strip() or len(event) > 300:
            add("ACTION_STAGES", f"Stage {sid}: event must be bounded nonempty text")
            continue
        if MULTI_EVENT.search(event):
            add("COMPLEXITY", f"Stage {sid} describes several events; split them into motivated shots")
        if len(_WORD.findall(event)) < MIN_EVENT_WORDS:
            add("STAGE_PROGRESSION", f"Stage {sid} reads like a label; describe the visible change")
        for key in ("start_state", "end_state", "hold_reason", "depends_on"):
            if key in st and (not isinstance(st[key], str) or len(st[key]) > 300):
                add("ACTION_STAGES", f"Stage {sid}: {key} must be bounded text")
        if "subject_ids" in st and (not isinstance(st["subject_ids"], list)
                                    or not all(isinstance(x, str) and x for x in st["subject_ids"])):
            add("ACTION_STAGES", f"Stage {sid}: subject_ids must be a list of IDs")
    if out:
        return out
    try:
        deps = validate_graph(stages, id_key="stage_id", dep_key="depends_on")
    except DependencyError as e:
        return [("STAGE_DEPENDENCY", str(e), "FAIL")]
    ordered = sorted(stages, key=lambda s: s["start_s"])
    if [s["stage_id"] for s in ordered] != [s["stage_id"] for s in stages]:
        add("STAGE_ORDER", "List stages in chronological order")
    start = {s["stage_id"]: s["start_s"] for s in stages}
    for sid, refs in deps.items():
        late = [r for r in refs if start[r] >= start[sid]]
        if late:
            add("STAGE_DEPENDENCY", f"Stage {sid} depends on {late}, which do not start earlier")
    for a, b in zip(ordered, ordered[1:]):
        if b["start_s"] < a["end_s"] - 1e-9:
            add("STAGE_ORDER", f"Stages {a['stage_id']}/{b['stage_id']} overlap")
        wa, wb = _words(a["event"]), _words(b["event"])
        if wa and wb and len(wa & wb) / len(wa | wb) >= NEAR_IDENTICAL:
            add("STAGE_PROGRESSION", f"Stages {a['stage_id']}/{b['stage_id']} repeat nearly identical wording; "
                                     "each stage must be a distinct motion stage")
    from core.temporal_dependency import PASS, evaluate_predictions
    if any(row["state"] != PASS for row in evaluate_predictions(
            stages, {sid: PASS for sid in start}, id_key="stage_id", dep_key="depends_on")):
        add("STAGE_DEPENDENCY", "Dependencies must be satisfiable with every declared stage present")
    if _num(dur):
        # Every interval not covered by a stage is static by plan; a hold must be an explicit stage.
        edges = [0.0] + [x for s in ordered for x in (s["start_s"], s["end_s"])] + [float(dur)]
        for i in range(0, len(edges), 2):
            if edges[i + 1] - edges[i] > max_static_s + 1e-9:
                add("STAGE_PROGRESSION", f"{edges[i]:g}-{edges[i + 1]:g}s has no planned progression; add a stage "
                                         f"or an explicit hold stage with hold_reason (limit {max_static_s:g}s)")
    return out


def stage_text(shot: dict) -> str:
    """Ordered prose for B's compiled motion instruction (advisory timing, same convention as the HAPE compiler)."""
    parts = []
    for st in shot.get("action_stages") or ():
        ending = f", ending with {st['end_state']}" if st.get("end_state") else ""
        hold = f" (deliberate hold: {st['hold_reason']})" if st.get("hold_reason") else ""
        parts.append(f"{st['start_s']:g}-{st['end_s']:g}s: {st['event'].rstrip('.')}{ending}{hold}")
    return ("Action stages of the one declared action, in order (advisory timing): " + "; ".join(parts) + ".") if parts else ""


def segments_for(spec: dict, *, atom_ids: list[str] = ()) -> list:
    """The existing HAPE TemporalSegment records for a concept shot's stages (empty when it has none)."""
    from creative.prompt_engine.schemas import TemporalSegment
    return [TemporalSegment(segment_id=st["stage_id"], start_s=st["start_s"], end_s=st["end_s"], event=st["event"],
                            subject_ids=list(st.get("subject_ids") or ()), atom_ids=list(atom_ids),
                            start_state=st.get("start_state") or "", end_state=st.get("end_state") or "",
                            depends_on=st.get("depends_on") or "", hold_reason=st.get("hold_reason") or "")
            for st in spec.get("action_stages") or ()]


def stage_dependency_ids(stage: dict) -> list[str]:
    return extract_dependency_ids(stage.get("depends_on"))
