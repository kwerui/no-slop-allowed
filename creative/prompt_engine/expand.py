"""Prompt structuring and Gateway-bound expansion (HAPE-006/015/016/026/028).

`structure_prompt` is the deterministic, provider-free path: it maps the canonical Shot (description, action,
end state, camera) and the plan style to typed components with atom ids. `expand_prompt` optionally adds
inferred cinematic detail through exactly one priced Gateway call; fixed components are never replaced,
malformed output raises (no hidden fallback to a generic prompt), and the result must not FAIL verification.
Both refuse to run when HAPE is disabled, and neither runs for non-generative shots.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass

from core.lineage import canonical_hash
from core.vlm_contract import llm_output
from core.schemas import Plan, Shot
from creative.camera_direction import camera_prompt

from .intent import atoms_for
from .schemas import IntentManifest, PromptComponent, PromptVersion, TemporalSegment
from .templates import EXPANDABLE, TEMPLATE_VERSION, WORD_LIMIT, expansion_payload
from .verify import verify_deterministic

GENERATIVE = ("generated_video", "generated_still", "unspecified")
MAX_EXPANSION_BYTES = 32 * 1024


class HapeDisabled(RuntimeError):
    pass


class ExpansionFailed(ValueError):
    pass


@dataclass(frozen=True)
class ExpandRoute:
    endpoint: str
    model: str
    cost_estimate_usd: float | None
    timeout_s: float = 60.0


def _require(config, shot: Shot, stage: str) -> None:
    if config is None or not getattr(config, "hape_enabled", False):
        raise HapeDisabled("HAPE is disabled; the existing recovery prompt path applies unchanged")
    if shot.modality not in GENERATIVE:
        raise ExpansionFailed(f"shot {shot.shot_id} is {shot.modality}: no prompt expansion or generation")
    if stage not in ("keyframe", "motion"):
        raise ExpansionFailed(f"stage {stage} is not a generation stage")


def _ids(manifest: IntentManifest, shot: Shot, kinds: tuple[str, ...]) -> list[str]:
    return [a.atom_id for a in atoms_for(manifest, shot.shot_id) if a.kind in kinds]


def _canonical(plan: Plan, shot: Shot):
    """The selected concept's art direction and shot spec, after B's own consistency check (`instructions_for`
    recomputes and rejects divergent stored instructions). None for plans without pre-production metadata."""
    data = getattr(plan, "creative_planning", None) or {}
    concept = data.get("selected_concept")
    if not concept:
        return None
    from creative.planning import instructions_for
    instructions_for(plan, shot)                                   # raises on divergence; HAPE never bypasses it
    source = next(s for s in concept["shots"] if s["shot_id"] == shot.shot_id)
    from creative.shot_direction import ShotDirection, film_look
    return ShotDirection.from_spec(source, film_look(concept)), dict(source)


def _style_text(plan: Plan) -> str:
    style = plan.style.strip()
    if style.startswith("{"):
        try:
            json.loads(style)
            return ""                    # structured art-direction blob: mapped to components, never pasted raw
        except ValueError:
            pass
    return style


def structure_prompt(*, intent: IntentManifest, plan: Plan, shot: Shot, stage: str, config, run_id: str,
                     segments: list[TemporalSegment] = (), endpoint: str | None = None,
                     delivery_cue: str = "", alternative=None) -> PromptVersion:
    """Deterministic structured version from the canonical plan only (no LLM). With pre-production metadata the
    components come from the selected concept (shot composition/lighting, art-direction palette, materials,
    atmosphere, continuity); typography and identity titles stay with the deterministic overlays."""
    _require(config, shot, stage)
    canon = _canonical(plan, shot)
    if not segments and canon and stage == "motion" and canon[1].get("action_stages"):
        # Temporal choreography: the planned stages of the one declared action become the existing segments.
        from creative.action_stages import segments_for
        segments = segments_for(canon[1], atom_ids=_ids(intent, shot, ("action", "event_order")))
    camera, boundary = ("", "")
    if canon:
        camera, boundary = camera_prompt(plan.creative_planning["selected_concept"], shot.shot_id, stage, endpoint,
                                       editorial_warnings_are_errors=plan.creative_planning.get("purpose") != "single_pass")
    subject, subject_kinds = shot.description, ("quantity", "attribute", "relation", "entity", "identity")
    if stage == "keyframe" and shot.modality == "generated_still" and shot.end_state.strip():
        # A held photograph is its own ending: its planned end state is a static requirement of this one image.
        subject = f"{shot.description.strip()} Held final state: {shot.end_state.strip()}"
        subject_kinds += ("event_order",)
    comps = [PromptComponent(name="subject", text=subject, origin="planner", atom_ids=_ids(intent, shot, subject_kinds))]
    if shot.camera.strip():
        camera_text = " ".join((shot.camera.rstrip(".") + ".", camera)) if camera and stage == "motion" else shot.camera
        comps.append(PromptComponent(name="camera", text=camera_text, origin="planner",
                                     atom_ids=_ids(intent, shot, ("camera",))))
    motion = ". ".join(x for x in (shot.action.strip(), shot.end_state.strip() and f"ends with {shot.end_state.strip()}")
                       if x)
    if motion and stage == "motion":
        if canon:
            # The accepted keyframe defines the start; keep the action and
            # required ending in narrative order without inventing time windows.
            motion = ". ".join(x for x in ("Begin from the approved keyframe",
                shot.action.strip().rstrip("."),
                (f"By the end of the {shot.duration_s:g}-second delivery window visibly reach and hold: "
                 f"{shot.end_state.strip().rstrip('.')}") if shot.end_state.strip() else "",
                "One continuous shot") if x)
        comps.append(PromptComponent(name="motion", text=motion, origin="planner",
                                     atom_ids=_ids(intent, shot, ("action", "event_order"))))
    globals_: list[PromptComponent] = []
    constraints = [a.source_text for a in atoms_for(intent, shot.shot_id, mandatory_only=True)
                   if a.kind == "prohibition" and a.origin == "user"]
    if stage == "motion" and delivery_cue:
        constraints.append(delivery_cue)
    evidence_ids = []
    if alternative is not None:
        from creative.shot_direction import execution_alternative, staging_cue
        if not canon or alternative != execution_alternative(canon[1]):
            raise ExpansionFailed("execution staging is not canonical for this shot")
        constraints.append(staging_cue(alternative, stage))
        evidence_ids.append(f"staging:{alternative.id}:{canonical_hash(alternative.model_dump(mode='json'))}")
    if canon:
        direction, spec = canon
        fields = direction.visual_fields()
        if boundary:
            fields["continuity"] = boundary
        fields["composition"] = "; ".join(x for x in (
            f"Opening framing: {camera}" if camera and stage == "keyframe" else "",
            fields.get("composition", "")) if x)
        for name, text in fields.items():
            if text:
                component = {"setting": "environment", "atmosphere": "style"}.get(name, name)
                comps.append(PromptComponent(name=component, text=text, origin="planner"))
        constraints.append("One continuous take in this shot's setting, with no cuts, dissolves, panels or scene replacement"
                           if stage == "motion" else "One coherent opening image only, with no panels or sequential scenes")
        if stage == "motion" and spec.get("requires_exact_identity"):
            constraints.append("Preserve the approved subject shape, colour, proportions and materials throughout")
    elif _style_text(plan):
        globals_.append(PromptComponent(name="style", text=_style_text(plan), origin="planner"))
    from creative.surface_direction import bare_surface_cue
    cue = bare_surface_cue(getattr(shot, "surface_text", []))
    if cue:
        constraints.append(cue)
    refs = [r for r in intent.references if not r.shot_ids or shot.shot_id in r.shot_ids]
    locked = ["subject"] + (["camera"] if shot.camera.strip() else [])
    return PromptVersion(run_id=run_id, plan_id=plan.plan_id, plan_sha256=canonical_hash(plan), shot_id=shot.shot_id,
                         stage=stage, shot_duration_s=shot.duration_s, intent_sha256=intent.content_hash(),
                         global_components=globals_, components=comps, temporal_segments=list(segments),
                         constraints=constraints, locked_components=locked, references=refs,
                         template_version=TEMPLATE_VERSION, change_reason="structured from canonical plan",
                         evidence_ids=evidence_ids)


def parse_expansion(raw, mode: str = "t2v") -> dict[str, str]:
    if isinstance(raw, dict):                            # BUG-25: never consume a partial or errored envelope
        try:
            raw = llm_output(raw, direct=("components",))
        except ValueError as e:
            raise ExpansionFailed(f"expansion envelope rejected: {e}") from e
    if isinstance(raw, (str, bytes)):
        if len(raw) > MAX_EXPANSION_BYTES:
            raise ExpansionFailed("expansion output exceeds the bounded size")
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise ExpansionFailed("expansion output is not JSON") from e
    if not isinstance(raw, dict) or set(raw) - {"components", "conflicts"} or not isinstance(raw.get("components"), dict):
        raise ExpansionFailed("expansion output does not match the schema")
    comps = raw["components"]
    bad = [k for k, v in comps.items() if k not in EXPANDABLE or not isinstance(v, str) or not v.strip() or len(v) > 600]
    if bad:
        raise ExpansionFailed(f"expansion tried to set fixed or unknown components: {bad}")
    conflicts = raw.get("conflicts") or []
    if not isinstance(conflicts, list) or any(not isinstance(c, str) for c in conflicts):
        raise ExpansionFailed("conflicts must be a list of strings")
    if conflicts:
        raise ExpansionFailed("expansion reported unresolved conflicts: " + "; ".join(conflicts)[:400])
    words = sum(len(v.split()) for v in comps.values())
    if words > WORD_LIMIT[mode]:                     # Wan I2V 100 / LTX 150 word bounds, enforced not requested
        raise ExpansionFailed(f"expansion added {words} words; {mode} limit is {WORD_LIMIT[mode]}")
    return {k: v.strip() for k, v in comps.items()}


def expansion_logical_id(run_scope: str, shot_id: str, stage: str, args: dict, attempt: int) -> str:
    """Restart-safe ID of one expansion attempt (BUG-22): the same attempt of the same request replays its
    persisted answer; a revision attempt is a distinct request, never a replay of the rejected answer."""
    base = f"{run_scope}:{shot_id}:{stage}:hape.expand:{canonical_hash(args)[:16]}"
    return base if attempt == 0 else f"{base}:revision{attempt}"


async def expand_prompt(*, intent: IntentManifest, plan: Plan, shot: Shot, stage: str, config, gateway, deadline,
                        route: ExpandRoute, run_id: str, run_scope: str, anchor_sha256: str | None = None,
                        attempt: int = 0, endpoint: str | None = None,
                        delivery_cue: str = "") -> PromptVersion:
    base = structure_prompt(intent=intent, plan=plan, shot=shot, stage=stage, config=config, run_id=run_id,
                            endpoint=endpoint, delivery_cue=delivery_cue)
    cost = route.cost_estimate_usd
    if cost is None or isinstance(cost, bool) or not math.isfinite(cost) or cost < 0:
        raise ExpansionFailed("expansion route has no verified price; live expansion blocked")
    mode = "i2v" if stage == "motion" and anchor_sha256 else "t2v"
    if stage == "motion" and not anchor_sha256:
        raise ExpansionFailed("motion expansion needs the approved anchor sha256 (no uninspected image description)")
    atoms = [{"atom_id": a.atom_id, "kind": a.kind, "text": a.source_text, "polarity": a.polarity}
             for a in atoms_for(intent, shot.shot_id, mandatory_only=True)]
    delegated = any(a.kind == "delegation" for a in intent.atoms)
    canon = _canonical(plan, shot) if base.temporal_segments else None
    args = expansion_payload(shot=shot, fixed={c.name: c.text for c in base.components}, atoms=atoms,
                             delegated=delegated, mode=mode, max_tokens=config.hape_max_output_tokens, model=route.model,
                             segments=base.temporal_segments, art_direction=canon[0].visual_fields() if canon else None)
    logical = expansion_logical_id(run_scope, shot.shot_id, stage, args, attempt)
    result = await gateway.call(route.endpoint, args, operation="hape.expand", deadline=deadline,
                                timeout_s=route.timeout_s, endpoint_class="llm", requested_model=route.model,
                                cost_estimate_usd=cost, logical_id=logical)
    if not getattr(result, "ok", False):
        raise ExpansionFailed(f"expansion call did not succeed: {getattr(result, 'status', '?')}")
    added = parse_expansion(result.output, mode)
    comps = list(base.components) + [PromptComponent(name=k, text=v, origin="inferred_style")
                                     for k, v in sorted(added.items()) if base.component(k) is None]
    version = PromptVersion(**{**base.content(), "components": comps, "parent_hash": None,
                               "change_reason": f"expanded ({mode}) via {route.endpoint}",
                               "evidence_ids": [f"expand:{canonical_hash(args)[:24]}"]})
    if verify_deterministic(version, intent, plan=plan, shot=shot).state == "FAIL":
        raise ExpansionFailed("expanded prompt fails intent verification")
    return version
