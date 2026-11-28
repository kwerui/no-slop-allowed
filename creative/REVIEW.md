# Creative P0 review — 2026-11-28

## Latest P0 integration checkpoint

Rebased onto integration d5626a7ccc49744140aa979530de5874c765f208; resolved the temporary
Creative export conflict. Only Creative differs from that base. Primary video profile is LTX,
with the previous verified Wan profile retained as an explicit alternative. Added a complete
disabled-until-approved live config and request-free preflight. Unknown costs and lack of spending
approval still block live execution. Output sizes follow Plan.aspect_ratio.

61 Creative tests pass; 73 Rendering tests pass; results are recorded in compatibility/regression.json.
Core/textcheck: 15 passed, 2 live OCR skipped, 7 failures in the unchanged Windows core stub
renderer's fontless FFmpeg drawtext call.
The actual agent CLI on Nike with offline planner/mock media/stub evaluators produced final.mp4
and traces.json; real Creative font handling, audio and technical QC passed. No paid call or merge
into integration. See INTEGRATION.md for commands, evidence and precise remaining blockers.

Earlier personal-approval attribution is corrected: Damir authorized the work; A2A messages
from Nikolay's agent are not evidence of Nikolay's personal approval.

## Current integration replacement

Reviewed and tested integration `53c2c5074170db979775a8e93542bc22ed6b9ad1`, including temporary
adapter `04db5634e0ff176dd26a6b4a3db3da697da5baef`. **55 tests pass**, no skips in the configured
environment. The new end-to-end regression uses the real current core, creative and renderer,
with explicitly labelled mock generation/fixture evaluation and OCR/network disabled. It performs
a policy-driven text:s2 revision, preserves s1 assets, encodes audio/text, records lineage/tool
calls and packages final.mp4/traces.json. An unchanged revision is then served from cache.

Reused the temporary adapter's installed-font discovery and exact OCR target convention; retained
our existing keyframe-to-video sequence rather than adding a second implementation. Added the
agreed params.render metadata mapping. Queue request-ID checkpoints, bounded retries/concurrency,
cache integrity, provenance and explicit budget guards are preserved. Ambiguous targets, unknown
costs and legacy/external parents without valid mapping remain explicit blockers.

Creative ownership/replacement was confirmed by Nikolay via A2A (t-ed0d7f). The authorized Codex
checkout and publication were clarified in t-b0d2c2 after another local agent reported stale status.
User constraints retain precedence over peer requests for automatic spending, estimated costs or
full rerolls. No paid calls or integration merge. See INTEGRATION.md for exact remaining blockers.
The earlier checkpoint reports below are historical; their no-publication statements apply only
to those checkpoints. Generated starter packets were not refreshed during this integration task.

## Four-starter preparation update

Current compatibility review is pinned to core-agent
`1f920da8d6c013dd26bd049bd539a4aa70e1dc69`, used as a separate test dependency.
The earlier integration report below describes the previous checkpoint.
See PREPARATION.md for the reproducible commands, configuration, exact handoff and owner blockers.

Added explicit mock-default configuration and preparation CLI, upstream compatibility auditing,
four starter packages, explicit audio-role overrides and a creative-owned handoff index.
Preparation uses the team's supplied Plans or the existing upstream planner in offline mode.
It never calls a renderer or a paid provider. All mock media and template planning are labelled.
The actual four packages contain 40 local assets with verified SHA-256; repeated preparation
reports cached=true for all four. Shot IDs and on-screen text match the effective Plans.
Inputs are ready for rendering; they have not passed final creative quality evaluation.

The regression suite has 52 tests, preserving the original 42. Coverage includes current-core
policy targets, all four briefs without network/renderer access, supplied Plan precedence,
repeat-cache reuse, explicit audio/configuration, secret rejection and live preparation guards.
Verified fal profiles separately record schema_verified=true, live_tested=false and
pricing_verified=false. No paid calls were made; Candidate.cost_usd remains a live blocker.

Generated inputs: `creative/.work/starter-handoff/handoff-index.json` (ignored local output).
Agent 2's newly available batch interface is supported by a data-only renderer-jobs.json projection;
all four jobs pass its real input checks up to an injected fixture encoding boundary. This is not
a second batch renderer. No shared source was changed, committed, pushed or merged.

## Core integration update

Implemented `creative.render(*, plan, brief, feedback=None, parent=None, workdir, **kw)` returning
the actual Pydantic core.schemas.Candidate. Core module loading discovers it without a stub.
The adapter consumes the supplied Plan without duplicating Nikolay's planner, keeps stable shot
IDs/constraints/camera/audio/text and delegates assembly to agent 2's public
`rendering.render_storyboard(...) -> RenderArtifact` (local renderer version 0.2.0).

New files: integration.py, plan_adapter.py, renderer_bridge.py, profiles.py,
profiles/fal_verified.json, fixtures/core_plan.json, demo_core.py, tests/test_core_integration.py,
and HANDOFF.md. Existing __init__.py exports render; media/provider add optional deterministic
audio-tone fixtures and content-derived mock input identity. Existing standalone CLI is retained.

Selective revisions require explicit shot IDs and a valid parent manifest. Unchanged shots/audio
are hash-checked and reused, even across multiple revisions. Unknown targets, corrupt assets,
untargeted plan changes and external parents lacking shot manifests fail explicitly. A repeated
complete render reuses the encoded artifact. Provider failures and failed renderer jobs can resume
from cached assets. Candidate records lineage, request IDs and actual renderer tool calls.

Official endpoint schemas were checked for FLUX schnell, Wan 2.2 5B I2V, Stable Audio and Kokoro;
profiles include source links and bounded field mappings. No paid model calls were made.
Mock cost is accurately zero. Live core integration is blocked by core-agent 95a96de's non-nullable
Candidate.cost_usd: unknown actual cost must not be represented as an invented zero. No core schema
was changed. The adapter rejects live mode before provider calls until that contract is agreed.

Validation uses the original core-agent 95a96de source as an isolated test dependency, plus the
other agent's local renderer. A real encoded fixture with test audio tones and an explicit Arial
font produced 4 seconds of H.264/AAC at 320×180 / 30 fps, with typography and technical QC passing.
This is an offline routing/contract demonstration, not real generated music, speech or promotional media.
Final regression result: **42 tests passed** (including all original 22), no skips in the configured
environment. Core module discovery and its real orchestration loop were exercised; evaluators in
the loop test were labelled fixtures. Renderer integration used real FFmpeg/ffprobe. Branch diff
passed `git diff --check`. No other module's source was modified.
See HANDOFF.md for exact audio roles, invocation, current constraints and reproducible commands.

The earlier standalone-stage results below are retained as historical P0 evidence.

Branch: `damir/creative-generation`. Base: `f7916a1`.
Isolated worktree: `K:/Nostr-a2a/.venv/no-slop-creative`.
The other agent's `K:/no-slop-allowed` checkout remains on `damir/timeline-rendering`.
Only `creative/` is changed here. No merge, remote writes, team messages or billable inference calls.

## Implemented files

- `planning.py`: structured JSON brief validation, explicit-shot support, deterministic three-beat
  planning and starter Markdown import with recorded defaults.
- `provider.py`: generic image/video/audio/edit/inpaint interface, mock fixtures, explicit-profile fal
  adapter, one queue submission POST, durable request-ID checkpoints, bounded retries/timeout/concurrency,
  SHA-256 cache validation, per-key locks and request journal.
- `media.py`: standalone PNG/WAV/AVI fixtures, hashing and conservative metadata probing.
- `pipeline.py`: materializes local media, publishes success manifest atomically, emits stage traces.
- `__main__.py`, `__init__.py`: CLI and module entry point.
- `fixtures/brief.json`, `tests/test_creative.py`, `requirements-live.txt`, `README.md`: fixture,
  regression/contract tests, optional live dependencies and complete handoff documentation.

## Validation

- 22 tests passed, using Python 3.11.15 and isolated fal-client 0.14.1/httpx 0.29.0 for SDK checks.
  SDK tests use mocked transport; no real inference is submitted.
- Offline run with image/video/audio emitted nine local files; rerun reused the cache and produced
  identical assets.json. Tests verify all SHA-256 hashes, path handling, corrupted-cache recovery,
  bounded concurrency/retry/timeout, no resubmission after lost POST and known-ID resume.
- Rendering integration used the other agent's renderer read-only via PYTHONPATH. Its asset validation
  reported `ok: true`, with zero issues, for all nine files. Full decode was exercised by that validator.
- Renderer produced a 6-second 320×180 H.264 MP4 at 30 fps, technical_pass=true, no QC warnings.
  This integration is video-only: generated per-shot audio has no implicit renderer track assignment.
  The image cards/AVI animation/silent WAV are synthetic fixtures, not finished creative output.

Local artifacts (ignored by Git):

- `.venv/creative fixture/storyboard.json`
- `.venv/creative fixture/assets.json`
- `.venv/creative fixture/traces.json`
- `.venv/creative-render-integration/asset_report.json`
- `.venv/creative-render-integration/render.json`
- `.venv/creative-render-integration/final.mp4`

## Handoff and remaining decisions

Exact assets.json and storyboard contracts and CLI commands are in README.md. Renderer consumes
relative local URIs, hashes and shot IDs directly, without imports from creative.
Additional storyboard.output preview fields preserve aspect ratio for the existing renderer.

Live verification remains blocked on agreed endpoint profiles, access/budget and target model
capabilities. FAL_KEY must come from the environment. Final resolution, FPS and delivery profile
still need team agreement. Assign per-shot audio explicitly to renderer tracks before audio integration.
The creative planner is a deterministic P0 baseline; richer concept search and brand-reference
grounding are future work. Module-local schemas must be reconciled when core publishes shared ones.
