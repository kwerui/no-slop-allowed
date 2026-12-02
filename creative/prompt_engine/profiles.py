"""Versioned capability profiles attached to existing routes (HAPE-009). Not a second provider registry.

Each profile states only what the pinned schema snapshot (creative/fixtures/provider-schema-snapshot.json) shows:
the prompt field and its documented maxLength, fixed parameters UNFLAT sends, the native-expander switch and
duration encoding. A field present in a schema is not proof of a capability: seed/CFG/negative prompt are never
emitted until separately verified (`verified_controls`), and temporal/spatial control is prose ('soft') only.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from core.lineage import canonical_hash

from creative.provider_schema import snapshot


@dataclass(frozen=True)
class ModelProfile:
    profile_id: str
    endpoint: str
    stage: str                                   # keyframe | motion
    conditioning: str                            # text | image
    max_prompt_chars: int | None                 # documented maxLength; None = unverified limit
    durations: tuple = ()                        # allowed duration values as the schema encodes them
    duration_type: str = ""                      # "string" | "number" | ""
    duration_range: tuple[float, float] | None = None
    fixed: dict = field(default_factory=dict)    # parameters UNFLAT always sends
    expansion_off: dict = field(default_factory=dict)   # native expander disabled, only when schema-documented
    verified_controls: frozenset = frozenset()   # seed/cfg/negative_prompt only after separate verification
    limitations: tuple = ()
    version: str = "1"

    def sha256(self) -> str:
        d = asdict(self)
        d["verified_controls"] = sorted(self.verified_controls)
        return canonical_hash(d)

    def schema_sha256(self) -> str | None:
        rec = snapshot(self.endpoint)
        return rec["source_sha256"] if rec else None


PROFILES: dict[str, ModelProfile] = {p.profile_id: p for p in (
    ModelProfile("flux2-edit/1", "fal-ai/flux-2/edit", "keyframe", "image", None,
                 fixed={"num_images": 1, "output_format": "png"},
                 expansion_off={"enable_prompt_expansion": False},
                 limitations=("prompt maxLength not documented in schema; length unverified",
                              "seed present in schema but determinism unverified; not sent")),
    ModelProfile("kling25-i2v/1", "fal-ai/kling-video/v2.5-turbo/pro/image-to-video", "motion", "image", 2500,
                 durations=("5", "10"), duration_type="string",
                 limitations=("no documented native prompt expander switch",
                              "negative_prompt/cfg_scale present in schema but effect unverified; not sent")),
    ModelProfile("h3max-i2v/1", "minimax/h3-max/image-to-video", "motion", "image", 50000,
                 duration_type="number", duration_range=(0.92, 15.0), fixed={"resolution": "768P"},
                 expansion_off={"prompt_expansion_mode": "disabled"},
                 limitations=("prompt_expansion_mode enum is not in the schema snapshot; 'disabled' is the route's "
                              "current value, unverified - recorded as a confounder",
                              "seed present in schema but determinism unverified; not sent")),
)}


def profile_for(endpoint: str, stage: str) -> ModelProfile:
    hits = [p for p in PROFILES.values() if p.endpoint == endpoint and p.stage == stage]
    if len(hits) != 1:
        raise ValueError(f"no single verified profile for {endpoint} at stage {stage}")
    return hits[0]
