"""Deterministic provider-specific compiler (HAPE-008/009/010). No network, no paid work, no truncation.

Order (spec §8): validate version + verification binding, resolve profile, select components, build text in a
documented order, choose control modes and permitted parameters, check length, validate the final argument shape
with the pinned schema (creative.provider_schema.validate_arguments), check no preserved atom was lost, fingerprint.
Reference/anchor URLs are added later by production after transfer authorization; they never enter this record.
"""
from __future__ import annotations

import math

from core.lineage import canonical_hash
from core.schemas import Plan, Shot

from creative.provider_schema import validate_arguments

from .profiles import ModelProfile
from .schemas import CompiledPrompt, IntentVerification, PromptVersion

COMPILER_VERSION = "hape-compile/4"
T2V_ORDER = ("subject", "materials", "environment", "composition", "lighting", "camera", "motion", "style", "palette",
             "continuity")
I2V_ORDER = ("motion", "camera", "continuity", "subject", "lighting", "environment", "style", "palette", "composition", "materials")
ANCHOR_PLACEHOLDER = "https://anchor.invalid/placeholder.png"     # schema-shape check only; never stored


class CompileBlocked(ValueError):
    pass


def cinematic_instruction(key, value):
    return f"{key.replace('_', ' ').capitalize()}: {value.strip().rstrip('.')}"


def _sentences(version: PromptVersion, order: tuple[str, ...]) -> list[str]:
    out = []
    comps = {c.name: c for c in version.global_components}
    comps.update({c.name: c for c in version.components})          # local overrides global of same name
    for name in order:
        c = comps.get(name)
        if c is not None:
            text = c.text.strip().rstrip(".")
            if name == "camera" and version.stage == "motion" and text and not text.lower().startswith("camera"):
                # LV run4: a bare planner fragment ("slow push in") between the action and the scene reads as
                # description, and Veo held the camera static in all three samples. Same locked words, labelled.
                text = f"Camera movement: {text}"
            out.append(text)
        if name == "motion" and version.stage == "motion":
            # Declared segments remain part of the prompt even when a general
            # motion component is absent. Timing is advisory, not a native control.
            for seg in sorted(version.temporal_segments, key=lambda s: (s.start_s, s.end_s)):
                if seg.start_state.strip():
                    out.append(f"Start this event with {seg.start_state.strip().rstrip('.')}")
                out.append(f"Intended shot interval {seg.start_s:g} to {seg.end_s:g} seconds: "
                           + seg.event.strip().rstrip(".")
                           + (f", ending with {seg.end_state.strip()}" if seg.end_state else ""))
    out.extend(cinematic_instruction(key,value)
               for key,value in (getattr(version, 'cinematic_components', None) or {}).items())
    out += [s.relation.strip().rstrip(".") for s in version.spatial_constraints]
    out += [c.strip().rstrip(".") for c in version.constraints]
    seen, uniq = set(), []
    for s in out:
        if s and s.lower() not in seen:
            seen.add(s.lower())
            uniq.append(s)
    return uniq


def _duration(profile: ModelProfile, shot: Shot, requested: float | None = None) -> dict:
    """Generation duration: the route's requested clip length (production trims to the shot after measuring the
    complete action interval), else the shot length. Never shorter than the shot: freezing is prohibited."""
    if profile.stage != "motion" or not profile.duration_type:
        return {}
    want = shot.duration_s if requested is None else requested
    if isinstance(want, bool) or not isinstance(want, (int, float)) or not math.isfinite(want) or want < shot.duration_s:
        raise CompileBlocked(f"generation duration {want!r} is shorter than the {shot.duration_s}s shot")
    if profile.duration_type == "string":
        value = f"{want:g}{profile.duration_suffix}"
        if value not in profile.durations:
            raise CompileBlocked(f"generation duration {value}s is not a supported value {profile.durations}; "
                                 "changing shot structure needs planning authorization")
        return {"duration": value}
    lo, hi = profile.duration_range
    if not lo <= want <= hi:
        raise CompileBlocked(f"generation duration {want}s outside the documented range {lo}..{hi}")
    if profile.duration_type == "integer":
        if want != int(want):
            raise CompileBlocked(f"generation duration {want}s is not a whole number of seconds")
        return {"duration": int(want)}
    return {"duration": float(want)}


def request_parameters(profile: ModelProfile, shot: Shot, generation_duration_s: float | None = None) -> dict:
    """The profile's pinned control parameters for this shot (raises CompileBlocked)."""
    from creative.audio import VEO_AUDIO_ENDPOINT, foreground_cue
    params = {**profile.fixed, **profile.expansion_off, **_duration(profile, shot, generation_duration_s)}
    if profile.stage == "motion" and profile.endpoint == VEO_AUDIO_ENDPOINT:
        params["generate_audio"] = foreground_cue(shot) is not None
    return params


def _prompt_text(version, order, shot):
    from creative.audio import foreground_prompt
    sentences = _sentences(version, order)
    if version.stage == "motion" and (audio := foreground_prompt(shot)):
        sentences.append(audio.rstrip("."))
    return ". ".join(sentences) + "."


def _schema_probe(profile: ModelProfile, params: dict, text: str) -> None:
    probe = {**params, "prompt": text}
    if profile.conditioning == "image":
        field_ = profile.anchor_field()
        probe[field_] = [ANCHOR_PLACEHOLDER] if field_.endswith("s") else ANCHOR_PLACEHOLDER
    try:
        validate_arguments(profile.endpoint, probe)
    except (ValueError, KeyError, TypeError) as e:
        raise CompileBlocked(f"compiled request does not match the pinned schema: {e}") from e


def preflight_request(*, version: PromptVersion, shot: Shot, stage: str, profile: ModelProfile,
                      generation_duration_s: float | None = None) -> dict:
    """BUG-27: every compile requirement that does not depend on a provider answer or a generated anchor, checked
    on the deterministic structured version before any spend: profile/stage match, pinned schema, generation
    duration, length of the structured floor (expansion only adds), and the schema shape of the request."""
    if not (version.stage == stage == profile.stage) or version.shot_id != shot.shot_id:
        raise CompileBlocked("version, stage, profile and shot do not match")
    if profile.schema_sha256() is None:
        raise CompileBlocked(f"no pinned schema for {profile.endpoint}")
    order = I2V_ORDER if (profile.conditioning == "image" and stage == "motion") else T2V_ORDER
    text = _prompt_text(version, order, shot)
    if profile.max_prompt_chars is not None and len(text) > profile.max_prompt_chars:
        raise CompileBlocked(f"structured prompt {len(text)} chars already exceeds documented limit "
                             f"{profile.max_prompt_chars}")
    params = request_parameters(profile, shot, generation_duration_s)
    _schema_probe(profile, params, text)
    return params


def compile_prompt(*, version: PromptVersion, verification: IntentVerification | None, plan: Plan, shot: Shot, stage: str,
                   profile: ModelProfile, anchor_sha256: str | None = None,
                   generation_duration_s: float | None = None) -> CompiledPrompt:
    if verification is not None and (verification.prompt_hash != version.content_hash() or verification.intent_sha256 != version.intent_sha256):
        raise CompileBlocked("verification is not bound to this prompt version")
    if verification is not None and verification.state != "PASS":
        raise CompileBlocked(f"intent verification is {verification.state}; mandatory requirements not established")
    if not (version.stage == stage == profile.stage) or version.shot_id != shot.shot_id or \
            version.plan_sha256 != canonical_hash(plan):
        raise CompileBlocked("version, stage, profile and shot do not match")
    schema_sha = profile.schema_sha256()
    if schema_sha is None:
        raise CompileBlocked(f"no pinned schema for {profile.endpoint}")
    if profile.conditioning == "image" and not anchor_sha256 and stage == "motion":
        raise CompileBlocked("image-conditioned motion needs the approved anchor's sha256")
    order = I2V_ORDER if (profile.conditioning == "image" and stage == "motion") else T2V_ORDER
    text = _prompt_text(version, order, shot)
    if profile.max_prompt_chars is not None and len(text) > profile.max_prompt_chars:
        raise CompileBlocked(f"compiled prompt {len(text)} chars exceeds documented limit {profile.max_prompt_chars};"
                             " no silent truncation")
    # no preserved requirement may be lost by assembly (e.g. subject dropped for I2V)
    lost = [v.atom_id for v in (verification.verdicts if verification is not None else ()) if v.verdict == "PRESERVED" and v.mechanism == "prompt"
            and v.evidence and v.evidence.strip().rstrip(".") not in text]
    if lost:
        raise CompileBlocked(f"compilation would drop preserved requirements: {lost}")
    params = request_parameters(profile, shot, generation_duration_s)
    _schema_probe(profile, params, text)
    temporal = "soft" if version.temporal_segments else "unsupported"
    spatial = "soft" if version.spatial_constraints else "unsupported"
    limitations = list(profile.limitations)
    if version.temporal_segments:
        limitations.append("temporal segments compiled as ordered prose; no frame-level control")
    if version.spatial_constraints:
        limitations.append("spatial constraints compiled as prose; no mask/region control")
    compiled = CompiledPrompt(prompt_text=text, parameters=params, endpoint=profile.endpoint, profile_id=profile.profile_id,
                          profile_sha256=profile.sha256(), schema_sha256=schema_sha,
                          source_prompt_hash=version.content_hash(), verification_hash=verification.content_hash() if verification is not None else None,
                          stage=stage, temporal_mode=temporal, spatial_mode=spatial, limitations=limitations,
                          fingerprint='0'*64, anchor_sha256=anchor_sha256)
    return bind_compiled_anchor(compiled, anchor_sha256, generation_duration_s)


def bind_compiled_anchor(compiled, anchor_sha256, generation_duration_s):
    """Bind a saved compiled request to a generated keyframe without running the compiler."""
    body = {"endpoint":compiled.endpoint, "parameters":compiled.parameters, "prompt_text":compiled.prompt_text,
            "profile":compiled.profile_sha256, "schema":compiled.schema_sha256, "source":compiled.source_prompt_hash,
            "compiler":COMPILER_VERSION, "anchor":anchor_sha256, "generation_duration_s":generation_duration_s}
    return compiled.model_copy(update={"anchor_sha256":anchor_sha256,"fingerprint":canonical_hash(body)})
