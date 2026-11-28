# Spec Delta: Shot-aware creative quality evaluation

Status: implemented

## Objective

Extend `semantic.measure` with evidence-bound, shot-level creative-quality findings for an already rendered local candidate. The evaluator must identify commercially unconvincing creative choices without duplicating vision's physical/geometry checks or textcheck's OCR ownership. Findings must be actionable by `shot_id` so a renderer can regenerate only affected shots.

## Current behavior

`semantic.multimodal.analyze_video` uploads one six-frame uniformly sampled contact sheet and returns brief coverage, engagement, free-form evidence, and frame labels. `semantic.measure` places those into `SemanticReport`; it verifies protected pixels only when aligned masks and a local parent exist. Core currently routes semantic weaknesses to creative but does not interpret structured per-shot findings.

## New behavior

One existing VLM call per candidate remains the default. It receives a shot-aware contact sheet built from every planned shot: an early, midpoint, and late frame per shot, labelled with `shot_id`, frame index, and timestamp. The returned analysis may include `creative_findings`, each with:

```json
{
  "shot_id": "s2",
  "timestamp_seconds": 4.1,
  "category": "product_identity|brand_consistency|visual_continuity|narrative_coherence|originality|commercial_authenticity|commercial_appeal|creative_appeal|generic_ai_cliche|generic_stock_imagery|excessive_visual_effects|repetition|repetitive_composition|unnecessary_visual_complexity|unnecessary_spectacle",
  "severity": "info|warn|fail",
  "confidence": 0.0,
  "evidence": "observable statement tied to the sampled shot",
  "suggested_correction": "specific local correction",
  "must_remain_unchanged": ["product bottle", "warm amber palette"]
}
```

The evaluator must distinguish intentional stylisation from a weakness and must not produce findings for anatomy, geometry, lighting physics, temporal physical corruption, or spelling/on-screen-text correctness. Those remain vision and textcheck responsibilities. It must never treat captions as proof of product identity. Findings are emitted under the backward-compatible `creative_findings` extra field on `SemanticReport`, and a `semantic.creative_quality` `ToolCall` records the sampled frame metadata and finding count.

## Commands

```bash
.venv/bin/python -m pytest tests/test_semantic_core_integration.py tests/test_semantic_editing.py -q
env PATH="/Users/kr/no-slop-integration/.integration-tools/bin:$PATH" .venv/bin/python -m pytest -q
```

## Project structure

- `semantic/multimodal.py` — shot-aware contact-sheet construction and VLM request contract.
- `semantic/core_adapter.py` — validates and attaches the optional structured findings.
- `tests/test_semantic_core_integration.py` — mocked VLM and report-contract tests.
- `semantic/INTERFACE.md` — hand-off contract for Nikolay and Damir.

## Code style

Use immutable, JSON-compatible dictionaries at the external boundary; validate third-party VLM output before it reaches a report. Preserve existing public fields and add optional data only.

```python
finding = {
    "shot_id": shot.shot_id,
    "timestamp_seconds": 4.0,
    "category": "generic_cliche",
    "severity": "warn",
    "confidence": 0.87,
    "evidence": "The generic neon particle overlay obscures the product silhouette.",
    "suggested_correction": "Use the established clean studio backdrop instead.",
    "must_remain_unchanged": ["product silhouette"],
}
```

## Testing strategy

1. Start with failing mocked-model tests for shot labels, accepted valid findings, and rejected malformed/cross-owner findings.
2. Verify the single-call VLM request includes shot-aware sampling metadata rather than one six-frame uniform-only list.
3. Verify `SemanticReport` preserves findings and the tool trace while existing tests and schemas remain compatible.
4. After Nikolay provides the real run video and traces, run a no-new-call evaluation against supplied analysis or a coordinated single existing allowance; compare findings with the recorded cut.

## Boundaries

- Always: use one existing VLM call per candidate; bind evidence to exact frames; target specific shot IDs; preserve source media.
- Ask first: changing core policy/routing, adding an API call, changing the VLM model, or allowing a finding to hard-fail acceptance.
- Never: make a paid request without coordination; classify physics/OCR defects; fabricate findings without frame evidence; overwrite original assets.

## Success criteria

- A mocked response yields validated, per-shot creative findings with all required fields.
- A single VLM call samples every planned shot and records frame/shot metadata.
- Invalid categories, missing `shot_id`s, unaligned timestamps, and non-creative owner categories are discarded or rejected with evidence.
- Existing semantic tests remain green.
- Damir can consume finding `shot_id`s as targeted regeneration feedback; Nikolay can decide whether to promote them into core routing.

## Out of scope

- Physical/geometry evaluation, OCR and caption validation.
- Video generation, remote mask acquisition, or automated core repair dispatch.
- A score or hard policy gate for creative appeal until calibrated on real footage.

## Open questions

- Nikolay/Damir must provide the second/third-run video, `traces.json`, and semantic report for calibration.
- Nikolay must decide how `creative_findings` map to `NextAction.targets` and whether a semantic route should call `semantic.apply` when a local background repair is viable.
- Damir must specify reusable product reference, palette, lighting, and art-direction fields available per shot.
