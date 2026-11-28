# Implementation Plan: Shot-aware creative quality evaluation

Source spec: `semantic/SPEC-creative-quality-evaluation.md`

## Overview

Add compact shot-aware creative-quality evidence to semantic evaluation without changing acceptance policy, adding VLM calls, or taking responsibility for physics and OCR.

## Architecture decisions

- Keep `SemanticReport` schema-compatible by using its supported extra fields for `creative_findings`.
- Make the VLM contact sheet shot-aware and compact; one candidate still produces one upload and one VLM call.
- Validate all third-party findings against planned shot IDs and sampled timestamps before they can influence downstream feedback.

## Task list

### Phase 1: Contract tests

- [x] Task 1: Add mocked VLM tests for accepted shot-level findings and discarded malformed/cross-owner findings.
  - Acceptance: Findings retain exact planned shot IDs and evidence; invalid findings do not appear in the report.
  - Verify: `.venv/bin/python -m pytest tests/test_semantic_core_integration.py -q`
  - Files: `tests/test_semantic_core_integration.py`

### Phase 2: Semantic evaluator

- [x] Task 2: Create compact shot-aware frame sampling and add the creative-quality VLM contract.
  - Acceptance: One VLM call receives shot/timestamp-labelled samples covering every planned shot.
  - Verify: focused semantic tests.
  - Files: `semantic/multimodal.py`

- [x] Task 3: Validate and attach creative findings plus trace metadata without changing policy behavior.
  - Acceptance: Missing evidence yields no creative findings and no regeneration instruction.
  - Verify: focused semantic tests.
  - Files: `semantic/core_adapter.py`

### Phase 3: Handoff and verification

- [x] Task 4: Document shot-targeted feedback and repair limits for core and creative owners.
  - Acceptance: Interface names the findings field and explains when `semantic.apply` is applicable.
  - Verify: documentation review and full test suite.
  - Files: `semantic/INTERFACE.md`

### Checkpoint: Verification complete

- [x] Focused and full regression suites pass with bundled FFmpeg.
- [x] No VLM/FAL request is made by tests.
- [ ] Commit and push only the semantic-owned change.

## Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| VLM returns invented or generic criticism | High | Require sampled timestamp, exact shot ID, confidence, evidence, and concrete correction. |
| Sampling cost/latency grows by shot count | Medium | Use a single compact contact sheet and one VLM call. |
| Semantic overlaps vision or textcheck | High | Reject categories owned by those modules and state the boundary in the prompt. |
| Real-cut calibration is unavailable | Medium | Mark creative calibration unverified and rely only on mocked contract tests. |
