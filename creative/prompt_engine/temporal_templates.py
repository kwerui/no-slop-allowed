"""Temporal-choreography instructions adapted from TempAct (jingw193/TempAct @ 83096848, Apache-2.0).

The originals are vendored verbatim in vendor/tempact_prompts.py. As in templates.py, sentences are selected by
exact match, so a change to the vendored text fails loudly, and both the originals and the adaptations are hashed in
TEMPORAL_PROVENANCE.

Where each adapted text is used:
- STAGE_WRITING_RULES. Used by the creative planner (agent/planner.py) to write `action_stages`. Source: TempAct's
  PE_detail_instruction_prompt (step rules 1-8 and 12-15). UNFLAT has no separate rewriting model.
- STAGE_EXPANSION_RULES. Used by HAPE expansion (templates.expansion_payload) when a shot has temporal segments.
  The segments are fixed. Expansion may only add components that stay consistent across them. Source:
  PE_global_instruction_prompt.
- DECOMPOSITION_CRITERIA. Used by creative.action_stages.validate_stages, which checks the bad patterns it can
  verify deterministically: near-identical stages, label-like stages, and steps that collapse into a single stage.
  Source: _build_judge_single_promptv3. Its scores and score anchors are not copied.
- EVENT_EVIDENCE_RULES. Used by the per-stage event questions in the existing bounded inspect_frames request
  (core/temporal_events.py). Sources: build_prompt_clipwise_no_think_smoothprompt and build_prompt_framewise.
  Their 0-10 score scales, JSON score schema and per-frame score assignment are not copied.

Not adopted, with the reason:
- PE detail rules 10, 11 and 16, and PE global objective 5 ("cinematic", "realistic", "film-like" and similar
  descriptors). They would force a photographic look onto illustrated, animated or surreal advertisements. Stage
  wording follows the selected art direction instead; see style_clause().
- "split the video evenly into {total_steps} sequential temporal steps". Stage boundaries are the planner's
  motivated intervals, and even splitting is the mechanical splitting the judge penalises.
- The think-content token limits and the JSON-array and plain-prompt output formats. UNFLAT returns typed JSON.
- Reward scoring, API clients, frame padding, and the model loading and inference loops.
"""
from __future__ import annotations

import hashlib
import re

from .vendor import tempact_prompts as ta

TEMPORAL_TEMPLATE_VERSION = "temporal-choreography/1"


def _take(source: str, sentence: str) -> str:
    if sentence not in source:
        raise RuntimeError(f"vendored TempAct text changed; missing: {sentence[:60]!r}")
    return sentence


def _rule(source: str, sentence: str) -> str:
    """A numbered upstream rule, verified verbatim, returned without its list number."""
    return re.sub(r"^\d+\.\s*", "", _take(source, sentence))


_D = ta.PE_DETAIL_INSTRUCTION_PROMPT
STAGE_WRITING_RULES = tuple(_rule(_D, s) for s in (
    "1. Each step should describe only what is visually happening during that segment of the video.",
    "3. Focus on how motion visually evolves, not only what action occurs.",
    "4. Maintain logical and chronological consistency with the original prompt.",
    "5. Use present tense.",
    "6. Preserve consistency of subjects, objects, lighting, and environment across steps.",
    "7. Do NOT describe past or future events outside the current step.",
    "8. Do NOT introduce new characters, objects, or unrelated events.",
    "12. Intermediate steps should capture partial motion evolution rather than only start/end states.",
    "13. Prefer continuous motion progression over abrupt state transitions.",
    "14. Avoid repetitive wording, excessive style tags, or overloaded aesthetic keywords.",
)) + (
    # UNFLAT adaptation: a step is a stage of the ONE declared action, not a new action (capability qualification).
    "Each stage is a part of the shot's single declared action or camera reveal, never an additional action.",
    "Write each stage as a short visual description of visible change, not as an event label.",
)
STAGE_WRITING_EXCLUDED = tuple(_take(_D, s) for s in (
    "split the video evenly into {total_steps} sequential temporal steps",
    "10. Enhance prompts with cinematic and visually immersive details when appropriate, including:",
    "11. You MAY enrich prompts with high-quality visual descriptors such as:",
    "16. Each step should feel like a coherent segment from a high-quality cinematic video.",
))

_G = ta.PE_GLOBAL_INSTRUCTION_PROMPT
STAGE_EXPANSION_RULES = tuple(_take(_G, s) for s in (
    "* Preserve continuous progression of object states throughout the video.",
    "* Maintain a consistent subject identity and motion trajectory.",
    "* Avoid abrupt, discontinuous, or unrealistic motion changes.",
    "* Preserve consistency of environment, lighting, objects, and scene layout.",
    "* Avoid introducing unexplained state changes.",
    "4. Do NOT introduce new objects, characters, actions, or events.",
)) + (
    "The temporal stages are fixed; components you add must hold for every stage and must not reorder, merge or "
    "skip any stage.",
)
STAGE_EXPANSION_EXCLUDED = (_take(_G, "* Rewrite the prompt as a high-quality cinematic video description."),)

_J = ta.JUDGE_SINGLE_PROMPT_V3
DECOMPOSITION_CRITERIA = tuple(_take(_J, s) for s in (
    "- represent a distinct moment or motion stage",
    "- remain visually coherent and temporally localized",
    "- contribute meaningful progression to the sequence",
    "- repeat nearly identical prompts across steps",
    "- collapse most actions into only one or two steps",
    "- use short symbolic event labels instead of visually meaningful descriptions",
    "- Missing intermediate motion evolution",
))

_C, _F = ta.CLIPWISE_NO_THINK_SMOOTHPROMPT, ta.FRAMEWISE
EVENT_EVIDENCE_RULES = tuple(_rule(_C, s) for s in (
    "1. Use only visible evidence from the sampled frames.",
    "2. Do NOT guess unseen details or hidden motion.",
    "4. The segment does NOT need to contain a complete action lifecycle if the visible partial progression matches the description naturally.",
    "6. If details are unclear, ambiguous, partially visible, or weakly supported, assign lower scores.",
    "9. High scores require strong positive visual evidence.",
)) + (
    _take(_F, "- any object appearing/disappearing"),
    _take(_F, "- any motion inconsistency"),
    _take(_F, "- any identity change"),
)
# UNFLAT adaptation of the score rules above into Core states (no numeric scores):
EVENT_ANSWER_RULE = ("Answer holds=true only with strong positive visible evidence and give frame_range [first, last] "
                     "of the frames where the stage is visibly happening; holds=false only for a visible "
                     "contradiction or clear absence; otherwise holds=null (unclear, ambiguous or partially "
                     "visible). Never guess motion between frames.")

_PHOTO = re.compile(r"\b(?:photo(?:graph\w*|real\w*)?|realistic|live[- ]action|documentary|naturalistic|cinematic film)\b", re.I)
_NONPHOTO = re.compile(r"\b(?:illustrat\w*|animat\w*|cartoon|anime|surreal\w*|painted|painterly|watercolou?r|"
                       r"collage|stop[- ]motion|claymation|graphic|flat|vector|cel|sketch\w*|abstract|dreamlike|"
                       r"paper[- ]cut|3d render|stylised|stylized)\b", re.I)


def style_mode(art_direction: dict | None) -> str:
    """photographic / non_photographic / unspecified, read only from the selected art direction's own words."""
    text = " ".join(str((art_direction or {}).get(k) or "") for k in ("identity", "atmosphere", "materials",
                                                                       "camera_language", "lighting"))
    if _NONPHOTO.search(text):
        return "non_photographic"
    if _PHOTO.search(text):
        return "photographic"
    return "unspecified"


def style_clause(art_direction: dict | None) -> str:
    """Replaces TempAct's photorealistic descriptors (rules 10/11) with the selected style's own medium."""
    mode = style_mode(art_direction)
    identity = str((art_direction or {}).get("identity") or "").strip()
    if mode == "non_photographic":
        return (f"Describe every stage in the selected art direction's own medium ({identity}); keep its stylisation "
                "and never add photographic, realistic or live-action descriptors.")
    if mode == "photographic":
        return f"Keep the selected photographic art direction ({identity}); do not add stylisation it does not state."
    return "Do not add a visual style or realism descriptors the art direction does not state."


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


TEMPORAL_PROVENANCE = {
    "template_version": TEMPORAL_TEMPLATE_VERSION,
    "upstream": "jingw193/TempAct@83096848b86fd58fb7b9fc0ac7ebf6e42391524d",
    "originals": {name: _sha(getattr(ta, name)) for name in (
        "PE_DETAIL_INSTRUCTION_PROMPT", "PE_GLOBAL_INSTRUCTION_PROMPT", "JUDGE_SINGLE_PROMPT_V3",
        "CLIPWISE_NO_THINK_SMOOTHPROMPT", "FRAMEWISE")},
    "adapted": {"stage_writing": _sha("\n".join(STAGE_WRITING_RULES)),
                "stage_expansion": _sha("\n".join(STAGE_EXPANSION_RULES)),
                "decomposition_criteria": _sha("\n".join(DECOMPOSITION_CRITERIA)),
                "event_evidence": _sha("\n".join((*EVENT_EVIDENCE_RULES, EVENT_ANSWER_RULE)))},
}


def planner_contract(max_static_s: float = 1.5) -> str:
    """Shot-contract addition for the existing creative planner (agent/planner.py SYSTEM); no new planner."""
    return " ".join((
        "Optional shot.action_stages: 2..3 stages of the shot's ONE declared action or camera reveal, "
        "[{stage_id,start_s,end_s,event,start_state?,end_state?,depends_on?,hold_reason?}], in chronological order, "
        "shot-relative seconds, no overlap. Use them when the action visibly evolves (for example: the camera "
        "approaches a closed clasp; a hand opens the clasp; the bag opens and reveals its interior).",
        f"Leave no interval longer than {max_static_s:g}s without a stage; a deliberate cinematic hold is its own "
        "stage with hold_reason. depends_on is an expression over earlier stage_ids using AND, OR and parentheses.",
        "Stage timing is advisory for hosted models. Never add a second action through stages: split an action the "
        "capability cannot deliver into separate motivated shots instead.",
        *STAGE_WRITING_RULES,
        "Write stages in the concept's own art direction; never add photorealism to an illustrated, animated or "
        "surreal concept.",
    ))
