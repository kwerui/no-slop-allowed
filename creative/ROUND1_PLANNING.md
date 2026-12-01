# UNFLAT 2.0 — Round 1 / Agent B

**PASS for the requested planning/previsualization round. Not production-generation readiness.**

Branch: `codex/unflat-v2-production`. Started from production baseline `8af2b9faed9efc7d3626ee6f505db953b5022a79` in an isolated worktree. No main merge, force-push, paid API request or live media generation. No renderer redesign or edits to Agent A's owned code.

## Evidence used

The implementation uses the completed recovery reports rather than repeating their investigations:

| Area | Exact audit commit | Requirements carried into this round |
|---|---|---|
| Generation | `0bef5bed45f0aa8cbe72067583ddd79fe9a1ebf7` | Ground facts; check rewrites; remove conflicting photographic guard; declare references/modalities |
| Video forensics | `782fb6151d9603b0606d8c680ce17e669f4efbf1` | Preserve exact $4,000; do not confuse planned action with a held image; make category/identity explicit |
| Post-production | `2c684a49609badaa621594473afe0d968e993c8e` | Carry explicit storyboard/overlay/audio intent; use existing renderer for preview; do not claim unsupported motion/transitions |
| Quality/repair | `524d8826639aae23edad8d58dde73f73a1f55071` | Unknown references/capabilities remain unverified; no false creative certification from scalar ratings |
| Execution | `28dd3ed80a6225afc92bfa4af43b9d20bfdc8844` | Bounded request count; no key-triggered provider calls; consume Agent A's deadline |

The later explicit task permits deliberate photography and graphics. Accordingly this implementation does not adopt a blanket “every shot must move” rule, nor infer a verified historical provider failure merely from missing I2V records.

## Implemented

- `agent/planner.py`: existing `read_brief`, `template_plan`, `plan` entry points retained. UTF-8 input, source-bound fallback, up to three concepts from **one** injected structured request, at most one optional critique, no internal retries or interacting creative agents. Invalid proposals fall back to explicitly labelled factual cards; invalid rewrites retain the valid draft.
- `creative/planning.py`: pure brief grounding, bounded proposal validation/selection, art-direction/shot instruction compilation, reference hashing/use permissions, and mapping into Agent A's shared contracts. Private proposal dictionaries are not parallel Core classes.
- Grounding separates supplied facts from inferred objectives/audiences and creative emotion assumptions. Explicit `Objective:`, `Audience:`, `Message:` and `Emotion:` fields are retained as supplied. Every fact carries exact source offsets; required brand/monetary copy is canonical. A URL is not treated as a fetched factual/visual source.
- Concepts carry narrative idea/device, story logic, message, emotion, supplied fact links, art direction, reference needs and production complexity. Hard constraints/readiness precede a balanced brand/clarity/feasibility ranking. Originality is only a tie-breaker. Ratings are advisory model/fixture data, **not calibrated creative or audience scores**.
- Art direction declares identity, palette, materials, light, composition, camera language, type, continuity and atmosphere. Shot intent declares purpose, subject identity, modality, one subject action, camera movement, composition/light, references, timing, observable end state, exact overlays, audio intent and fallback policy.
- Rejects unsupported explicit claims/currency, wrong entity, duplicated central ideas, obvious interchangeable stock ideas, excessive/multi-event actions, generated readable interfaces, inconsistent durations, missing mandatory copy, action/modality conflicts and illegal still fallbacks. Missing references or capability evidence remains `NOT_VERIFIED`.
- Keyframe, motion and deterministic overlay instructions are separate. `creative/__init__.py` received only the planning boundary/prompt changes: universal 35mm/skin/soft-light/no-logo guard removed; motion fixes reach the motion prompt; new-plan execution is blocked before provider work until a modality-aware admitted executor exists. Legacy plans remain readable and retain their existing execution behavior; that is not certification of legacy fallback safety.

No claim is made that lexical risk checks solve arbitrary natural-language entailment. Explicit claim spans are checked exactly; free-form creative prose is screened for common high-risk assertions and needs independent review for novel cases. Structural grounding and advisory model ratings do not prove originality, coherent commercial persuasion, identity preservation or real model feasibility.

## Shared contract checkpoint consumed

**`72f719387a1c11500ad3f309f20ae7c2a76c2232` — Agent A checkpoint A1.1.**

Agent A's branch was initially absent. Independent work was committed as `fea7da3` before integration. Once A1.1 appeared, its exact schema/deadline changes and `docs/recovery/SHARED_CONTRACTS.md` were read and merged without conflicts; no Core file was independently modified.

Planner output now populates `BriefFact`, `ReferenceAsset`, `OverlaySpec`, `Plan.objective/objective_inferred/audience_inferred/planner`, and `Shot.purpose/modality/motion_requirement/action/end_state/reference_ids/identity_ids/overlays/allowed_fallbacks`.

Source facts are literal `BriefFact.value` with source character ranges. Exact monetary overlays retain symbols. Reference approval is use-scoped: the preview fixture is **not production-approved**, even though its bytes are available. Failed required motion has no alternate still modality in `allowed_fallbacks`. Deliberate held photography has `motion_requirement=none`; motion/graphic intent is not inferred as satisfied by default.

The planner receives Agent A's `Deadline` and passes it to injected callbacks. Expired stages submit nothing, and an expired post-concept deadline skips critique. The caller/admitted request adapter owns actual cancellation and wall-time enforcement; no scheduler/provider gateway was invented here. No live gateway binding is shipped or claimed. The default without an admitted callback is the grounded fallback, even if `FAL_KEY` happens to exist.

`validation.state=PASS` means the implemented pre-production checks passed. It is separated from `generation_ready=false`: Round 2 still needs a route-aware executor, provider admission and real capability/reference validation. A new directed plan cannot silently enter the legacy image-to-video path; unsupported modalities are rejected rather than generated incorrectly.

## Before/after example: No Slop Allowed

**Before**, committed event #2 plan: terminal/DevTools/IDE sequences demanding readable generated code, typing, progress and playback. Final planned prize copy changed the supplied dollar amount to pounds. The critic could rewrite into those problems with no deterministic fact/feasibility check.

**After**, the authored mock competition in [planning_event_response.json](fixtures/planning_event_response.json) proposes three different narrative ideas:

| Direction | Assessment / selection |
|---|---|
| **The brief is the stage** | Selected: one page-shaped graphic field becomes a stage for decisions; exact event facts stay in deterministic overlays. Low local complexity, no unavailable footage, no generated UI lettering |
| Decisions around one table | Different observational/source story. Marked NOT_VERIFIED: genuine cleared event footage and a verified edit capability are absent |
| A machine builds the room | High-novelty mechanical transformation. Rejected: multi-event action and declared complexity exceed the restrained Round 1 plan |

Selected 12-second plan ([planning_event_plan.json](fixtures/planning_event_plan.json)):

| Time | Narrative purpose / visual treatment | Exact deterministic copy |
|---|---|---|
| 0–3 s | A small blank page-shaped field establishes creative possibility | No Slop Allowed |
| 3–6 s | Three abstract marks make choosing an idea tangible; no simulated code | 36 Labs and fal |
| 6–9 s | One accent field makes the stakes immediately legible | **$4,000** |
| 9–12 s | Return to the page silhouette with room for complete identity | No Slop Allowed |

These are intentionally held graphic compositions and motivated hard cuts, not failed motion hidden as stills. No forced CTA is imposed; other concepts can use different structures/shot counts. The wrong-currency critic fixture is rejected while the valid draft survives. This is an authored deterministic fixture, not a result of paid LLM inference, human preference testing or proof of artistic superiority.

## Offline animatic

**Concept: “One form, three scales.”** One consistent yellow synthetic object is examined as a detail, a whole, a small form in negative space, and an identity signature. Timing: **3 + 4 + 4 + 3 = 14 seconds**.

There was no approved Louis Vuitton photograph/SKU/reference. Rather than promote generic stock as LV, the animatic substitutes the repository's clearly synthetic colored rectangle from `semantic/demo.py` / `outputs/semantic-demo/original.mp4`. Source hash: `ffb87f1d06abb0be8b98bc819322f634ff88d6561ff711d78d99ecd25ee0ca6e`. A new fictional fixture brief is explicitly labelled [planning_product.md](fixtures/planning_product.md).

Built through the unchanged `rendering.render_storyboard` public API. Layout images are deterministic local composites of the same source frame; aspect ratio is preserved. Text hierarchy and camera/action annotations are explicit. The existing `tone.wav` is a very quiet timing placeholder, not a soundtrack or sound-design achievement. No camera animation, new transitions, alpha renderer, grading engine or editing system was added.

Deliverables in the chat's `outputs/agent-b-round1/`:

- `agent-b-round1-animatic.mp4` — 267,995 bytes; 14.00 s, 640×360, H.264, 24 fps, 336 frames, AAC audio.
- `agent-b-round1-contact.jpg` — actual post-render frame samples at 1.5, 5, 9, 12.5 s.
- `agent-b-round1-plan.json` — shared-schema Plan and private pre-production detail.
- `agent-b-round1-verification.json` — renderer result/source binding; machine metadata also summarized in [round1_animatic_verification.json](fixtures/round1_animatic_verification.json).

Small committed preview: [contact sheet](fixtures/round1_animatic_contact.jpg). Source hash remained unchanged. Renderer technical QC **passed** with no failed checks; this is not Core creative acceptance. The quiet tone measures about -50 LUFS with no target configured; no claim of final advertising mix quality or listening-based assessment. Typography/layout and non-distorted source framing were inspected in the rendered contact sheet. No real-brand identity quality was demonstrated.

Reproduce locally (choose writable paths):

```text
python -m creative.animatic --out <deliverables-directory> --work <scratch-directory>
```

The script needs an already-installed Arial or DejaVu font, OpenCV/Pillow and the existing FFmpeg renderer. It performs bounded local rendering with a 120-second renderer timeout. No new dependencies or global installs were used. The MP4 is delivered locally rather than committed; the script/brief/contact/QC evidence is sufficient to review and reproduce it.

## First generation pilot — specified, not executed

[round1_generation_pilot.json](experiments/round1_generation_pilot.json) includes the exact fictional brief and hash, approved-for-preview source hash, frame index, two shots, keyframes, motion/end states, candidate routes, control limits and failure criteria.

Recurring product: the same synthetic yellow rectangular form. Shot 1 requests one slow push in, shot 2 one slow pull out; shape/color/orientation stay fixed. Three-second display windows per shot. Native generated duration must be verified before execution; it is currently unknown. No text is requested from a model.

Candidate historical routes: LTX distilled and Hailuo-02 standard I2V. Neither is declared superior or currently capability-verified. Maximum **four video attempts** (two shots × two routes), zero image/audio calls, no automatic retry or fallback. Cost is explicitly **unknown**. Provider-upload approval, paid budget/admission, exact API controls and output/identity/motion evaluation are prerequisites. Same seed is not assumed to imply equal latent noise across models.

The 96×64 geometric fixture only tests a small camera-motion/identity contract, not photorealistic product advertising. Its current approval is offline-only; it is not automatically approved for external upload. A real LV pilot additionally requires a cleared high-resolution reference, identified actual product and supplied facts. Live comparison and independent before/after review belong to subsequent rounds with user authorization.

## Regression results

Final focused commands:

```text
python -m pytest tests/test_creative_planning.py tests/test_contracts.py -q
python -m pytest tests/test_core.py -q -k 'accept_when_everything_good or geometric_score or hard_gates or reject_when_no_revision or report_for_other or small_visual_issue or coverage_gate'
```

- Planning + Agent A shared-contract tests: **61 passed** (includes 44 planning test cases, 17 shared-contract cases).
- Existing pure policy/legacy planner consumers: **9 passed, 8 deselected**.
- One installed pytest-plugin deprecation warning per invocation; no failures in final runs.
- Animatic public-renderer integration and independent FFprobe inspection: **14.00 s, 336 frames; technical_pass=true**.

Tests cover wrong currency/amount, unsupported claims, critic mutation, duplicate palette variants, generic stock ideas, impossible/multi-event proposals, unknown capabilities, modality/fallback mistakes, missing reference/permission/hash, exact overlays, duration/entity mismatch, non-photographic direction, request bounds/deadline, explicit supplied versus inferred intent, shared-schema serialization, all seven existing briefs, and preview-only execution guards.

No paid model calls, professional reviewer ratings or real generation experiment were run. Mocked tests establish implemented guard/contract behavior, not artistic originality, reference conditioning quality or commercial effectiveness. Full unrelated vision/semantic/browser suites were not rerun; no changes were made to their code.

## Audit IDs addressed and honest boundaries

| Audit IDs | Round 1 result | Deferred work |
|---|---|---|
| GEN-001, GEN-002; VID-005 | Fact ledger, exact monetary copy, validated concept/rewrite selection and structured feasibility | Free-form semantic entailment and live creative validation |
| GEN-003 | Universal contradictory prompt guard removed; selected style preserved | Real model adherence to the prompts |
| GEN-004; VID-003 | Reference identity/use/hash requirements and shared reference IDs | Actual multi-shot image conditioning and identity measurement |
| GEN-006; VID-001; QUA-003 | Explicit modality/motion/fallback intent; new plans cannot silently run in legacy I2V | Runtime fallback semantics/media validation in the Round 2 executor |
| GEN-008 (prompt portion) | Motion feedback reaches motion instructions; image/motion/overlays separated | Stage-specific asset regeneration and verified reuse |
| VID-002, VID-004; QUA-004 planning portion | No generated readable interfaces; entity/factual overlay constraints | Core OCR corrections and independent visual fact/identity checks remain Agent A scope |
| REN-004 planning boundary | Storyboard purpose/timing/type/audio intent carried; real offline renderer preview | Production edit compilation, transitions, audio layers, grading and renderer roadmap |
| EXE-001 planning boundary | No direct planner provider call; bounded injected request count and shared Deadline | Gateway integration/global enforcement owned by A; live planner binding deferred |

## Round 2 readiness

Ready: source-bound shared Plan packets, replayable authored competition fixtures, tests, exact-copy/reference/modality constraints, preview builder and controlled pilot specification.

Not ready: automatic execution of the directed plans, live model selection, brand-approved LV assets, factual entailment proof for arbitrary creative prose, provider-upload/spending approval, keyframe quality gates, identity-conditioned generation or completed production ads. Defaults are deliberately honest: a plan can pass structural pre-production while remaining `generation_ready=false`. Tests run from the source checkout; the baseline setuptools package list omits `creative/`, so Agent A/integration must include these helpers before a wheel installed outside the checkout is supported. Packaging configuration was not changed independently.

Agent A's A1.1 files remain unchanged after merge. Agent B modified only its planner/helpers/tests/reference fixtures/experiment specification plus the small existing Creative prompt/preflight boundary. Existing user/team work was preserved in separate worktrees. Stop after Round 1; no live pilot or full production-engine implementation starts automatically.
