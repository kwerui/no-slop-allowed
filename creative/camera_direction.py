"""Connect selected-concept annotations to the vendored Camera DSL and HAPE."""

import re

from creative.prompt_engine.vendor.camera_dsl.scripts import adapters, camera_dsl


# Exact bridge to existing UNFLAT capability strings. Other movements stay in the existing planner path.
_MOVES = {
    "slow push in": ("DOLLYIN", None, "SLOW"), "pull out": ("DOLLYOUT", None, None),
    "pan left": ("PAN", "L", None), "pan right": ("PAN", "R", None),
    "tilt up": ("TILT", "UP", None), "tilt down": ("TILT", "DOWN", None),
    "static": ("STATIC", None, None), "hold": ("STATIC", None, None),
}
_FLUX = {"fal-ai/flux-2/edit", "blackforestlabs/flux-3.1/edit-image", "blackforestlabs/flux-3.1/text-to-image"}
_VEO = "fal-ai/veo3.1/image-to-video"
_BOUNDARY = {"MATCHCUT", "MATCHACTION"}


def camera_sequence(shots, *, editorial_warnings_are_errors=True):
    """Preserve upstream shot order and diagnostics without changing approved motion."""
    annotations = [s.get("camera_dsl", "") for s in shots]
    if annotations == [""] * len(shots):
        return []
    if any(not isinstance(cmd, str) or len(cmd) > 320 or len(cmd.splitlines()) > 1 for cmd in annotations):
        raise ValueError("camera_dsl must be a single command line of at most 320 characters")
    result = camera_dsl.analyze("\n".join(f"S{i}: {cmd}" for i, cmd in enumerate(annotations, 1)))
    parsed = result["shots"]
    if len(parsed) != len(shots):
        raise ValueError("camera_dsl must describe exactly one shot per line; cuts belong between shots")
    for spec, command, row in zip(shots, annotations, parsed):
        state = row["state"]
        for diag in row["diagnostics"]:
            if camera_dsl.SEVERITY.get(diag["type"], "WARN") in {"WARN", "ERROR"}:
                raise ValueError(f'{spec["shot_id"]} camera_dsl [{diag["rule"]}]: {diag["message"]}')
        if row["free_text"] or (command and not any(s["commands"] for s in row["segments"])):
            raise ValueError(f'{spec["shot_id"]} camera_dsl contains text outside recognized commands')
        approved = _MOVES.get(spec.get("camera_movement"))
        moves = state["movement"]
        if (
            state["focus"]["transition"]
            or (state["rig"]["locked"] and approved != _MOVES["hold"])
            or len(moves) > 1
            or any((m["canonical"], m["direction"], m["speed"]) != approved
                   or (m["time"] and not 0 <= m["time"][0] < m["time"][1] <= spec["duration_s"])
                   for m in moves)
        ):
            raise ValueError(f'{spec["shot_id"]} camera_dsl exceeds the approved movement or shot duration')
        relations = {r["type"] for r in state["continuity"]["relation_to_previous_shot"]} & _BOUNDARY
        intent = spec.get("continuity_from_previous") or {}
        if relations and (row is parsed[0] or not str(intent.get("expectation") or "").strip()
                          or ("MATCHACTION" in relations and intent.get("mode") != "continuous_action")):
            raise ValueError(f'{spec["shot_id"]} camera_dsl match needs an incoming visible continuity expectation')
    for diag in result["diagnostics"]:
        if camera_dsl.SEVERITY.get(diag["type"], "WARN") in ({"WARN", "ERROR"} if editorial_warnings_are_errors else {"ERROR"}):
            raise ValueError(f'camera_dsl sequence [{diag["rule"]}]: {diag["message"]}')
    return parsed


def continuity_cues(shots, parsed, index, stage):
    state = parsed[index]["state"]["continuity"]
    cues = [f"Maintain this shot's {key.replace('_', ' ')}: {state[key]}"
            for key in ("axis", "screen_direction") if state[key]]
    return " ".join(cues)


# The vendored DSL phrase tables frame a person (face, waist, head to toe). For an object or place subject the
# same shot sizes are restated without anatomy; the vendored files stay unchanged.
_OBJECT_PHRASES = (
    (re.compile(r"\{SUBJECT\}'s face, head and shoulders"), "{SUBJECT}, filling most of the frame"),
    (re.compile(r"is seen full-body with plenty of surroundings"), "is seen whole with plenty of surroundings"),
    (re.compile(r"full-body with plenty of surroundings"), "whole, with plenty of surroundings"),
    (re.compile(r"from head to toe"), "in its entirety"),
    (re.compile(r"from the knees up|from mid-thigh up"), "with a little surrounding space"),
    (re.compile(r"from the waist up|from the chest up"), "closely, with some context"),
    (re.compile(r"head and shoulders"), "filling most of the frame"),
    (re.compile(r"(?:whole body, feet included,|whole upper body|body from the knees up|body from mid-thigh up|"
                r"head and chest|whole body)"), "whole form"),
    (re.compile(r"\{SUBJECT\}'s reacting face"), "{SUBJECT}"),
    (re.compile(r"room above \{SUBJECT\}'s head"), "room above {SUBJECT}"),
    (re.compile(r"in front of \{SUBJECT\}'s face"), "ahead of {SUBJECT}"),
    (re.compile(r"\{SUBJECT\} faces the camera square-on"), "{SUBJECT} is seen square-on"),
)


def objectify(text):
    for pattern, replacement in _OBJECT_PHRASES:
        text = pattern.sub(replacement, text)
    return re.sub(r"[Kk]eep (?:the|its) face in (?:the )?frame", "Keep it in frame", text)


def camera_prompt(concept, shot_id, stage, endpoint, *, editorial_warnings_are_errors=True):
    """Return camera text and boundary cues. Motion adapters never control the provider request."""
    shots = concept["shots"]
    parsed = camera_sequence(shots, editorial_warnings_are_errors=editorial_warnings_are_errors)
    if not parsed:
        return "", ""
    index = next(i for i, spec in enumerate(shots) if spec["shot_id"] == shot_id)
    spec = shots[index]
    notes = continuity_cues(shots, parsed, index, stage)
    if not spec.get("camera_dsl"):
        return "", notes
    if stage == "keyframe" and endpoint in _FLUX:
        model = "flux"
    elif stage == "motion" and endpoint == _VEO:
        model = "veo"
    else:
        raise ValueError(f"camera_dsl adapter unavailable for {stage} on {endpoint}")
    row = parsed[index]
    state = row["state"]
    # Preserve the opening state. The upstream image adapter renders movement at its destination.
    if stage == "keyframe":
        state["movement"] = []
    # Use the explicit storyboard boundary on both sides; opaque DSL actor labels are editorial only.
    continuity = state["continuity"]
    continuity.update(axis=None, screen_direction=None, eyeline=[], relation_to_previous_shot=[],
                      cross_axis=None, continuous=False)
    translated = adapters.render({"shots": [row], "diagnostics": [], "status": row["status"]}, model=model)
    if translated["warnings"]:
        raise ValueError("camera_dsl translation unavailable: " + "; ".join(translated["warnings"]))
    text = translated["text"]
    if spec.get("subject_kind", "person") != "person":
        text = objectify(text)
    text = text.replace("{SUBJECT}", spec["subject"])
    names = spec.get("camera_subjects", {})
    if not isinstance(names, dict) or any(not isinstance(key, str) or not isinstance(name, str)
            or not name.strip() or len(name) > 120 or "{" in name or "}" in name for key, name in names.items()):
        raise ValueError("camera_subjects requires explicit named people or objects")
    for key, name in {"VIEWER": "the viewer", **names}.items():
        text = text.replace("{" + key + "}", name)
    if "{" in text or "}" in text:
        raise ValueError("camera_dsl model text needs named subjects from the storyboard")
    return text, notes
