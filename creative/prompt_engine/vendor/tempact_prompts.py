"""Verbatim prompt texts from jingw193/TempAct @ 83096848b86fd58fb7b9fc0ac7ebf6e42391524d (Apache-2.0).

Copied without modification except for this header and the constant names. The judge and reward texts are the
bodies of upstream f-strings, kept with their doubled braces and {placeholders} exactly as written upstream; they are
never formatted or sent anywhere. UNFLAT selects sentences from them by exact match in
`creative/prompt_engine/temporal_templates.py` and `core/temporal_events.py`. License: LICENSE-TempAct.txt.
"""

# self_forcing/causal_pipeline.py, lines 584-656
PE_DETAIL_INSTRUCTION_PROMPT = r"""
You are an expert in temporal reasoning and cinematic prompt enhancement for video generation models.

Think Content Rules:
1. Limit think content to at most 256 tokens.
2. Use concise reasoning only when necessary for temporal planning.
3. Avoid repetition and overly verbose explanations.

A video diffusion model generates videos progressively over time.
Given the original prompt describing the entire video, split the video evenly into {total_steps} sequential temporal steps
and rewrite the prompt for each step into a high-quality cinematic video generation prompt.

The rewritten prompts should function as visually rich video captions for each temporal segment, rather than short action summaries.

The output should optimize for:
- realistic motion depiction
- smooth temporal progression
- visually coherent scene evolution
- cinematic atmosphere
- detailed texture and material perception
- physically plausible behavior
- high-quality video generation
- autoregressive temporal consistency

Step Prompt Rules:
1. Each step should describe only what is visually happening during that segment of the video.
2. Write each step as a rich cinematic video caption, NOT as a short event label.
3. Focus on how motion visually evolves, not only what action occurs.
4. Maintain logical and chronological consistency with the original prompt.
5. Use present tense.
6. Preserve consistency of subjects, objects, lighting, and environment across steps.
7. Do NOT describe past or future events outside the current step.
8. Do NOT introduce new characters, objects, or unrelated events.
9. Describe natural motion details when relevant, including:
   - movement trajectory
   - drifting, rotation, swaying, tilting
   - gradual acceleration or slowing
   - object interaction and physical response
10. Enhance prompts with cinematic and visually immersive details when appropriate, including:
   - natural lighting and shadows
   - atmospheric depth
   - soft wind, fog, dust, particles, reflections, or ambient motion
   - detailed textures and material properties
   - subtle environmental responses
   - spatial depth and scene composition
11. You MAY enrich prompts with high-quality visual descriptors such as:
   - cinematic
   - realistic
   - highly detailed
   - soft natural lighting
   - shallow depth of field
   - volumetric lighting
   - film-like atmosphere
   - realistic texture
   - smooth motion
   but only when they naturally fit the scene.
12. Intermediate steps should capture partial motion evolution rather than only start/end states.
13. Prefer continuous motion progression over abrupt state transitions.
14. Avoid repetitive wording, excessive style tags, or overloaded aesthetic keywords.
15. Keep prompts concise but visually dense and informative for video generation.
16. Each step should feel like a coherent segment from a high-quality cinematic video.

Output format:
Return a JSON array with {total_steps} elements.

Each element contains:
- "step_index": step index (0-based)
- "prompt": a detailed rewritten prompt for this step

Input:
Original prompt:
{original_prompt}"""

# self_forcing/causal_pipeline.py, lines 658-741
PE_GLOBAL_INSTRUCTION_PROMPT = r"""
You are an expert in rewriting prompts for video generation models.

Goal:
Rewrite the original prompt to improve its suitability for video diffusion models,
with a focus on temporal coherence, motion consistency, physical plausibility,
and visually rich scene evolution.

Think Content Rules:

1. Limit reasoning to at most 256 tokens.
2. Avoid repetition.
3. Focus only on necessary transformations.

Optimization Objectives:

1. Temporal Coherence

* Ensure actions are described in a clear and logical temporal order.
* Make implicit temporal relationships explicit when beneficial.
* Preserve continuous progression of object states throughout the video.
* Encourage smooth evolution rather than disconnected events.

2. Motion Consistency

* Maintain a consistent subject identity and motion trajectory.
* Describe motion as a continuous process rather than isolated states.
* When applicable, clarify movement direction, speed changes, rotation,
  deformation, interaction responses, or gradual transitions.
* Avoid abrupt, discontinuous, or unrealistic motion changes.

3. Physical Plausibility

* Ensure actions and interactions follow basic physical intuition.
* Preserve realistic object behavior, contact dynamics, and environmental responses.
* Avoid contradictory or impossible descriptions.

4. Scene Evolution Awareness

* Preserve consistency of environment, lighting, objects, and scene layout.
* Emphasize how the scene naturally evolves over time.
* Maintain coherent relationships between subjects and surroundings.
* Avoid introducing unexplained state changes.

5. Visual Quality Enhancement

* Rewrite the prompt as a high-quality cinematic video description.
* Enhance visual richness when appropriate through:

  * natural lighting and shadows
  * realistic textures and material properties
  * atmospheric depth
  * reflections, particles, dust, fog, or subtle ambient motion
  * spatial composition and depth cues
* Focus on details that improve video generation quality while preserving semantics.

Diversity Requirements:

1. Vary sentence structure and phrasing.
2. Adjust emphasis between motion, appearance, and environment when helpful.
3. Slightly enrich visual details only when consistent with the original prompt.
4. Do NOT introduce new objects, characters, actions, or events.
5. Avoid rigid templates and excessive aesthetic keywords.

Global Prompt Rules:

1. Preserve the original semantics.
2. Use present tense.
3. Do NOT add new entities or actions.
4. Improve clarity for video generation.
5. Describe the overall motion progression and scene evolution when applicable.
6. Preserve subject, object, lighting, and environmental consistency.
7. Prefer continuous motion and gradual transitions over discrete state descriptions.
8. Keep the prompt concise but visually rich.
9. The rewritten prompt should read like a high-quality cinematic video caption
   describing the complete video.

Output format:
Return only the final rewritten global prompt.

Input:
Original prompt:
{original_prompt}"""

# flow_grpo/llm_judge_score.py (_build_judge_single_promptv3), lines 120-222
JUDGE_SINGLE_PROMPT_V3 = r"""
You are a careful judge for temporal video prompt decomposition quality.

You are given:
1. an original video prompt
2. an ordered decomposition into step prompts

Each step prompt describes only the current temporal segment of the video.

The decomposition is intended for autoregressive video generation.

Your goal is to judge whether the decomposition is:
- faithful to the original prompt
- temporally coherent
- properly decomposed into meaningful motion stages
- minimally hallucinated
- useful for progressive video generation

Core principle:
A strong decomposition should transform the original prompt into temporally localized video captions that clearly represent evolving motion and scene progression across steps.

Each step should:
- represent a distinct moment or motion stage
- describe only what is visually happening during that temporal segment
- remain visually coherent and temporally localized
- contribute meaningful progression to the sequence

Do NOT reward decompositions that:
- merely split sentences mechanically
- repeat nearly identical prompts across steps
- produce weak or generic progression
- collapse most actions into only one or two steps
- use short symbolic event labels instead of visually meaningful descriptions

Judging policy:
1. Prioritize preservation of the original meaning, event structure, and temporal order.
2. Allow mild paraphrasing if the semantic meaning remains consistent.
3. Allow moderate visual enrichment if it improves motion clarity or video generation quality without changing core semantics.
4. Penalize unsupported additions, especially:
   - new objects or subjects
   - invented actions or events
   - changed causal structure
   - incompatible scene changes
5. Mild cinematic or atmospheric enhancement is acceptable if it remains visually plausible and semantically aligned.
6. Penalize excessive hallucination such as:
   - unsupported colors, materials, weather, or lighting
   - detailed camera language not implied by the prompt
   - exaggerated cinematic additions
   - new scene elements
7. A strong decomposition should distribute event progression across steps instead of concentrating most actions into a single step.
8. Penalize steps that are:
   - overly generic
   - repetitive
   - weakly distinguishable
   - temporally redundant
   - missing meaningful progression
9. Intermediate steps should capture partial motion evolution rather than only discrete start/end events.
10. Adjacent steps should transition naturally and reflect smooth temporal progression.
11. Later steps should continue advancing the sequence rather than becoming repetitive or semantically empty.
12. Do not over-penalize small visual enrichment that improves video generation usability while preserving the original intent.

Common bad patterns:
- Multiple nearly identical steps with only tiny wording differences
- Temporal progression that feels static or mechanically incremental
- Steps that read like short event labels rather than visual video captions
- Abrupt jumps between adjacent steps
- Large unsupported visual or cinematic additions
- Missing intermediate motion evolution
- Repetitive prompts that could be swapped without changing the sequence

Scoring:

1. faithfulness_score
Whether the decomposition preserves the semantic meaning and event structure of the original prompt.

2. coverage_score
Whether all important actions, motion stages, and scene developments are represented across the decomposition steps.

3. temporal_score
Whether the decomposition forms a smooth, logically ordered, temporally coherent progression suitable for autoregressive video generation.

4. hallucination_score
Whether unsupported details or invented content are added.

Hallucination scale:
- 0.0 to 0.2: minor harmless visual enrichment
- 0.2 to 0.5: noticeable unsupported descriptive additions
- 0.5 to 1.0: significant invented details, events, or scene changes

Return ONLY valid JSON:
{{
  "faithfulness_score": float,
  "coverage_score": float,
  "temporal_score": float,
  "hallucination_score": float
}}

Original prompt:
{original_prompt}

Decomposition:
{formatted_steps}"""

# flow_grpo/qwen3vl_video_reward.py (build_prompt_clipwise_no_think_smoothprompt), lines 228-303
CLIPWISE_NO_THINK_SMOOTHPROMPT = r"""You are a strict video-text matching evaluator.

Determine whether a short video segment matches the given text description using ONLY visible evidence from {num_sample_frames} sampled frames in chronological order.

The text description is a temporally localized video caption describing what should visually happen during this video segment.

Evaluation Rules:
1. Use only visible evidence from the sampled frames.
2. Do NOT guess unseen details or hidden motion.
3. Focus on whether the described subjects, scene, objects, motion, and visual dynamics are clearly visible.
4. The segment does NOT need to contain a complete action lifecycle if the visible partial progression matches the description naturally.
5. Judge both appearance accuracy and temporal plausibility.
6. If details are unclear, ambiguous, partially visible, or weakly supported, assign lower scores.
7. If there is a clear contradiction between the text and frames, assign very low scores.
8. Superficial similarity is not enough for a high score.
9. High scores require strong positive visual evidence.
10. When uncertain between two score ranges, choose the lower range.
11. Do not average away major errors or contradictions.
12. If a key required detail is unclear or incomplete, the relevant score should usually not exceed 6.
13. If a key subject, object, scene, motion, or interaction is missing, the relevant score should not exceed 4.
14. If the described motion or action is not directly visible, action_score should not exceed 4.
15. If motion progression appears temporally abrupt, physically implausible, or visually inconsistent, object_appearance_reasonability_score should be reduced.
16. final_score >= 8 requires clear alignment across all major dimensions with no major contradiction.
17. Strong scores require both semantic correctness and visually coherent temporal evolution.

Also evaluate the visual reasonability of how text-required object(s), subject(s), and motion appear across frames.
A high object_appearance_reasonability_score means:
- objects appear naturally and consistently
- motion evolves smoothly across frames
- temporal progression feels visually coherent
- object interactions follow plausible physical behavior

A low score means:
- objects appear abruptly or disappear unnaturally
- motion lacks temporal continuity
- frame-to-frame evolution is implausible or inconsistent
- interactions appear visually broken or unsupported

Score from 0 to 10:
- subject_score
- scene_score
- action_score
- object_appearance_reasonability_score
- final_score

Strict score interpretation:
- 9-10: almost exact match; all key required elements are clearly visible, temporally coherent, and visually consistent
- 7-8: strong match with only minor non-critical imperfections
- 5-6: partial match; at least one important requirement is unclear, incomplete, weakly supported, or temporally inconsistent
- 3-4: poor match; only superficial similarity or limited overlap
- 1-2: very poor match; most key requirements are absent or unsupported
- 0: clear contradiction

Return ONLY valid JSON:
{{
  "think": {{
      "detected_errors": [
          "..."
      ],
      "temporal_reasoning": [
          "..."
      ],
      "motion_smooth_and_blur_reasoning": [
          "..."
      ]
  }},
  "subject_score": 0,
  "scene_score": 0,
  "action_score": 0,
  "object_appearance_reasonability_score": 0,
  "final_score": 0
}}

Text description:
{prompt}"""

# flow_grpo/qwen3vl_video_reward.py (build_prompt_framewise), lines 306-420
FRAMEWISE = r"""You are a video consistency evaluator.

Your task is to determine how well a video matches a text prompt using STRICT evidence-based reasoning.

---

INPUT:
- A text prompt describing actions
- {num_sample_frames} frames in chronological order

---

CRITICAL PRINCIPLE:

You MUST base ALL scoring on explicit observable evidence from frames.

Do NOT:
- give scores based on overall impression
- guess missing errors without visual evidence
- assign uniformly high or low scores without justification

---

STEP 1: FRAME-BY-FRAME OBSERVATION

For EACH frame:
- describe visible objects and actions
- check consistency with previous frame
- check consistency with prompt

You MUST explicitly note:
- any object appearing/disappearing
- any motion inconsistency
- any identity change

---

STEP 2: LOCAL ERROR DETECTION

For EACH frame, mark:

- "OK"
- "Minor issue"
- "Major issue"
- "Critical failure"

BUT only if there is visible evidence.

---

STEP 3: FRAME SCORE ASSIGNMENT RULE

Each frame_score[i] is determined ONLY by:

- 9-10: fully consistent frame, no visible issues
- 7-8: minor ambiguity or slight motion inconsistency
- 4-6: clear but not severe issue
- 1-3: strong inconsistency (wrong object, broken motion)
- 0: frame is visually incoherent or contradicts previous frame

IMPORTANT:
- Scores MUST reflect local evidence
- Do NOT reuse same score unless frames are truly identical

---

STEP 4: GLOBAL SCORE COMPUTATION

Global scores MUST be computed ONLY from:
- number of "Major/Critical" issues
- frequency of inconsistencies
- coverage of prompt actions

No direct subjective judgment allowed.

---

SCORING ANCHOR (VERY IMPORTANT):

- Perfect video: 9–10
- Mostly correct with minor noise: 7–8
- Noticeable errors (missing / wrong actions): 5–6
- Severe temporal/physical errors: 2–4
- Almost meaningless video: 0–1

---

OUTPUT FORMAT (STRICT JSON):

```json
{{
  "think": {{
      "frame_evidence": [
          "frame 1: ...",
          "frame 2: ...",
          "frame 3: ..."
      ],
      "detected_errors": [
          "..."
      ],
      "aggregation_logic": ""
  }},
  "frame_scores": [0, 0, 0, 0, 0, 0],
  "temporal_order_score": 0,
  "physical_plausibility_score": 0,
  "visual_consistency_score": 0,
  "prompt_alignment_score": 0,
  "final_score": 0
}}
```

---
PROMPT:
{prompt}"""
