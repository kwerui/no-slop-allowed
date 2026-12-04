# Third-party extracts in this directory

The pinned MIT creative strategy, Camera DSL and Shot Director adoption has a separate [provenance ledger](UPSTREAM.md) and retains its own licenses and notices.

Licensed under the Apache License, Version 2.0. The license text is in `LICENSE-APACHE-2.0.txt`.

The two upstream repositories have identical license bytes (sha256 `c71d239d…`). Neither has a NOTICE file at its pinned revision.

## Files

| File | Upstream source | Copyright | Status |
|---|---|---|---|
| `wan_system_prompt.py` | Wan-Video/Wan2.2 @ `1ea34ff4…`, `wan/utils/system_prompt.py`, lines 32–60 and 85–106 | 2024–2025 The Alibaba Wan Team Authors | Verbatim; only an attribution header was added. |
| `ltx_prompt_enhance.py` | Lightricks/LTX-Video @ `50f0aef1…`, `ltx_video/utils/prompt_enhance_utils.py`, lines 9–44 | Lightricks (repository license holder) | Verbatim; only an attribution header was added. |

## Modifications made by UNFLAT (in `creative/prompt_engine/templates.py`, not in these files)

**Selection**
- Sentences are taken by exact match, so the code fails if the vendored text changes.
- The adapted text is prefixed with UNFLAT's preservation rules and asks for JSON components instead of a prose paragraph.

**Wan T2V**
- The English cinematic vocabulary lists are reused as published.
- Rules 1–3 and 5 are translated from Chinese and adapted:
  - at most four settings;
  - no added subjects;
  - no atmosphere prose;
  - style handling;
  - no camera angle when the plan already has camera movement.
- Removed:
  - the "Day time" default (it would invent a fact);
  - rule 6 (force a blue sky);
  - rules 8–10 (silently replace user content);
  - the example prompts.

**Wan I2V**
- Kept: "focus on dynamic content", "remove static descriptions visible in the image", "retain camera movement" and the 100-word bound (now enforced in `expand.parse_expansion`).
- Removed: "add details based on the image content" (UNFLAT does not describe an image it has not inspected) and the example prompts.

**LTX T2V/I2V**
- Kept: the chronological, action-first structure lines and the 150-word bound (enforced).
- Removed:
  - "Image description should be in first priority!";
  - "Align to the image caption if it contradicts the user text input." (an image never overrides user intent; a conflict is reported);
  - the single-paragraph output format.

**Hashes:** `templates.TEMPLATE_PROVENANCE` records the sha256 of every original constant and of each adapted instruction.

**VPO** (thu-coai/VPO @ `a2ffbe05…`, Apache-2.0, `src/process_data.py`, lines 79–91, `compare_fn_strict`)
- No file is vendored. The strict comparison logic is re-expressed in `creative/prompt_engine/preferences.py::dominance` over Core check states.
- VPO's score weights and 0.5 margin are not used.
