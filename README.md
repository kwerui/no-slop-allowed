# UNFLAT

**From a creative brief to a finished video — with evidence-driven repair and editable source assets.**

UNFLAT is the product built by AI Slon. It combines an autonomous video-production harness, a deterministic timeline renderer and a layer-based editing workflow. Rather than treating a generated MP4 as the only output, UNFLAT retains the plan, source media, editing instructions, measured evidence and version history wherever the production path supports them.

> **Development status:** integrated production prototype. This README describes the published production-integration snapshot at [`efd25db`](https://github.com/kwerui/no-slop-allowed/commit/efd25db30061c4af1b688d4c46f6358bd14ade3c). The next reliability checkpoint is under development. Controlled offline recovery has been demonstrated; a fully successful live run with the current high-quality model configuration is not yet established.

![UNFLAT editor interface](frontend/docs/screenshots/editor-desktop.png)
<sub>Editor development screenshot; not evidence of a successful autonomous live generation.</sub>

## What UNFLAT does

- **Creative direction:** ground a brief in supplied facts and approved references, compare concepts and compile a structured shot plan with camera, action, copy and audio intent.
- **HAPE prompt orchestration:** compile model-specific prompts from structured intent; retain prompt versions, protected components, repair targets and provenance.
- **Multimodal generation:** select admitted image and video routes, generate and evaluate keyframes before animating them, and reuse verified assets.
- **Evidence-driven recovery:** distinguish measured defects from missing evidence, apply bounded prompt corrections or fresh samples, and preserve unrelated accepted material.
- **Deterministic finishing:** compile and render a timeline with controlled cuts, trims, graphics, typography, audio and technical QC using FFmpeg.
- **Final evaluation:** combine mandatory checks, visual and semantic measurements, exact-copy checks and a separate artistic review. Core alone determines machine acceptance.
- **Editing and integration:** import source-bound timelines and media, edit independent layers and audio tracks, save versions and export through the renderer. Project/job APIs are available with explicit feature and spending controls.

## Architecture

```mermaid
flowchart TD
    B[Brief + approved references] --> P[Planner: grounded concept and shot plan]
    P --> A[Admission: routes, prices, requests, deadlines]
    A --> H[HAPE: structured prompt compilation]
    H --> K[Keyframe generation]
    K --> E{Asset evaluation}
    E -->|Verified keyframe| M[Motion generation]
    M --> F{Clip evaluation and usable interval}
    E -->|Recoverable defect| R[Bounded targeted recovery]
    F -->|Recoverable defect| R
    R --> H
    F -->|Verified assets| T[Timeline, typography, audio and rendering]
    T --> Q[Final-cut visual, semantic, OCR and technical checks]
    Q --> D{Core decision}
    D -->|Admitted scoped revision| R
    D -->|Missing evidence, remeasurement available| Q
    D -->|Accepted| O[MP4 + traces + production artifacts]
    D -->|Exhausted or terminal| X[Uncertified best available cut or explicit failure]
    T --> L[Editable timeline and source media]
    L --> UI[Frontend editor / project API]
    UI -->|Supported edit and export| T
    G[Shared provider gateway: authorization, journal, budget] -.-> P
    G -.-> K
    G -.-> M
    G -.-> Q
```

### Production contracts

| Stage | Entry points | Responsibility |
|---|---|---|
| Run setup | [`agent/cli.py`](agent/cli.py), [`core/entry.py`](core/entry.py) | Resolve one execution configuration, load modules, bind the planner and shared gateway. |
| Planning | [`agent/planner.py`](agent/planner.py), [`creative/planning.py`](creative/planning.py) | Ground facts, validate concepts, camera/action capabilities and delivery intent. |
| Admission | [`core/admission.py`](core/admission.py), [`creative/route_selection.py`](creative/route_selection.py), [`core/final_cut.py`](core/final_cut.py) | Match approved route arguments, capability records and evaluator-bound prices; quote generation and evaluation exposure. |
| Prompt compilation | [`creative/prompt_engine/`](creative/prompt_engine/) | Structured HAPE prompts, versioning, bounded repair and protected intent. |
| Asset production | [`creative/production.py`](creative/production.py) | Generate, validate, recover, cache and assemble shot assets. Independent work can overlap. |
| Measurement | [`core/evaluation.py`](core/evaluation.py), [`core/requirements.py`](core/requirements.py), [`core/clip_checks.py`](core/clip_checks.py) | Mandatory inventories, provenance, composition, motion/action, identity, text and delivered-cut requirements. |
| Finishing | [`rendering/`](rendering/), [`creative/foreground_audio.py`](creative/foreground_audio.py), [`creative/surface_direction.py`](creative/surface_direction.py) | Frame-clock timeline, audio mixing/listening, environmental lettering, final encode and QC. |
| Decision and delivery | [`core/policy.py`](core/policy.py), [`core/pipeline.py`](core/pipeline.py) | Select corrections, compare candidates, preserve lineage and publish the result. |

Provider operations share [`core/providers.py`](core/providers.py), which records logical request identities and durable attempts. Paid runs require explicit authorization, a bounded request/spend envelope and a journal. An unresolved submission is not silently submitted again. Estimated spend is not a guarantee of the provider's actual invoice.

### Models and rendering

The production configuration builder currently defines the following routes. These are **configuration-specific**, not a guarantee of access, quality, availability or current provider prices.

| Function | Configured model / implementation |
|---|---|
| Creative planning | `anthropic/claude-sonnet-5.5` via the authorized planning route |
| Keyframes | `blackforestlabs/flux-3.1/text-to-image` and `/edit-image` |
| Motion | `fal-ai/veo3.1/image-to-video` (4, 6 or 8 second routes) |
| Visual evidence | Gateway VLM inspection plus local OpenCV/FFmpeg measurements |
| OCR | Florence-2 OCR, with additional image corroboration for inconclusive unexpected-text evidence |
| Foreground audio | Audio-enabled Veo route, listening via `google/gemini-3.8-flash`, optional SAM Audio separation |
| Surface localization | `fal-ai/sam-3/video-rle` and source-bound geometry |
| Final rendering | FFmpeg/ffprobe, rational frame timing, deterministic graphics and text |

The current production profile targets **16:9, 1920 × 1080 at 30 fps**. Other aspects in schemas or experimental routes do not establish end-to-end support. The configuration builder uses an explicitly recorded operator qualification waiver; it is not a substitute for measured live capability qualification. See [`production_config.py`](creative/experiments/production_config.py) and [`PILOT_LAUNCH.md`](docs/recovery/PILOT_LAUNCH.md).

### Recovery and quality

An asset must pass its required evidence checks before it can be used. A failed generated asset can receive a same-stage HAPE prompt patch and, where admitted, a fresh sample using unchanged protected intent. The published checkpoint bounds recovery to two additional generations per eligible stage. A failed or unavailable measurement is not automatically evidence that generation failed; recovery remains limited by the evidence and admission contract.

Accepted media are retained by hash. Exhausted or terminal shot failures stop new work that cannot lead to a valid delivery. Healthy in-flight work and rejected evidence are retained. An operator can inspect why a result was rejected instead of mistaking a partial or fallback cut for a certified advertisement.

Core combines legacy quality dimensions with mandatory evaluation. Artistic review is separate from machine acceptance; a technical PASS or successful export is not proof of commercial effectiveness. See [`core/policy.py`](core/policy.py), [`core/artistic.py`](core/artistic.py) and the [reliability report](docs/recovery/PRODUCTION_RELIABILITY_BUG01-04.md).

## Quick start — local, no paid inference

Requirements: Python 3.11+, FFmpeg and ffprobe (including needed filters), and Node.js for the editor. Use an isolated Python environment.

```bash
python -m venv .venv
# Activate .venv (Windows: .venv\Scripts\Activate.ps1; POSIX: source .venv/bin/activate)
python -m pip install -e ".[dev]"
python -m rendering check
python -m agent run --help
python -m creative.experiments.hape_offline_e2e --with-soundtrack --out outputs/hape-offline-demo
```

The last command is a controlled fixture-based production and recovery demo, not a live generation benchmark. Use a fresh output directory. For a filmed-media local edit, see [`VIDEO_CLI.md`](docs/recovery/VIDEO_CLI.md).

### Authorized live production

Live production is conditional, not a one-command default. Use the exact approved checkout, a current route/price configuration, approved local reference manifest (an empty array is appropriate only when no references are required), and operator-approved limits. Keep credentials and private media outside Git. Rebuild/review the configuration if the evaluator fingerprint changes.

Example for an already-admitted run (PowerShell; all environment variables and paths must be supplied by the operator):

```powershell
$env:SLON_CREATIVE_CONFIG = (Resolve-Path .\private\creative-production.json).Path
python -m agent run .\brief.md --references .\private\references.json --hape --out .\outputs\new-run `
  --duration 18 --planning-model $env:SLON_PLANNING_MODEL --max-rounds 2 --budget-min 90 `
  --authorize-paid --authorize-uploads --max-spend-usd $env:UNFLAT_APPROVED_USD `
  --max-call-usd $env:UNFLAT_APPROVED_CALL_USD --max-requests $env:UNFLAT_APPROVED_REQUESTS
```

Do not execute this example without valid credentials, reviewed capabilities and account-verified bounds. The example round count is not a universal admission guarantee. The [production configuration tool](creative/experiments/production_config.py) and [launch documentation](docs/recovery/VIDEO_CLI.md) explain configuration and evidence requirements. Never enable diagnostic/unpriced settings to get around production refusal.

Resume only the original single-brief workspace with its journal and matching immutable inputs/configuration, using `--resume` as documented. Do not overwrite an old configuration or journal to force a resume across incompatible checkpoints.

### Outputs and exit status

| Artifact | Purpose |
|---|---|
| `final.mp4` | Selected rendered video, if a deliverable candidate exists. |
| `traces.json` | Plan, decisions, lineage, checks, provider attempts, costs and run state. |
| `.provider-journal.jsonl` | Paid workspace request ledger for reconciliation and safe replay. |
| `work/` | Per-run media, rejected evidence, recovery receipts, render artifacts and cached stages. |
| `timeline.json`, `assets.json`, `qc_report.json` | Renderer artifacts for reproducible composition, source verification and technical QC. |

CLI exit codes: **0** = accepted; **2** = delivered but not all certified; **1** = failed or no final video. Inspect the actual trace state and commercial-quality status rather than treating the presence of an MP4 as success.

## Editor and backend

```bash
cd frontend
npm ci
npm start
```

The local editor serves at `http://127.0.0.1:4173`. It imports saved projects or a renderer timeline with its matching source media. Text, cuts, transforms and supplied audio can remain independently editable; a flattened MP4 is not automatically decomposed into its original layers.

From the repository root, the project service can be started separately:

```bash
python -m backend --root backend/.state/projects --settings backend/settings.example.json --port 8080
```

The example configuration disables paid generation. The backend owns immutable assets, SQLite project versions, supervised jobs and progress; actual media work is delegated to owner modules. Semantic object editing requires valid source-bound masks and a usable replacement background. Automatic decomposition, arbitrary-object reconstruction, generative expand/outpainting and complete hosted editor-to-live-generation workflows are not claimed as validated integrations of this snapshot.

See [editor documentation](frontend/README.md), [backend API](backend/API.md) and [native renderer adapter](rendering/editor_adapter.py).

## Repository map

| Directory | Responsibility |
|---|---|
| [`agent/`](agent/) | CLI, brief processing, creative planner and HAPE setup. |
| [`core/`](core/) | Typed contracts, execution, admission, evaluation, policy, provider gateway and trace/lineage. |
| [`creative/`](creative/) | Route selection, production, shot scheduling, continuity, audio, surface direction and HAPE. |
| [`rendering/`](rendering/) | Asset validation, timeline compilation, rhythm, typography, editor export, FFmpeg and QC. |
| [`vision/`](vision/) | Visual measurement, composition, camera/physics analysis and deterministic corrections. |
| [`semantic/`](semantic/) | Multimodal brief/identity analysis, source-bound masks, segmentation and supported compositing/repair. |
| [`textcheck/`](textcheck/) | OCR and surface-text measurement. |
| [`frontend/`](frontend/) | Browser studio, preview, timeline, project state and local editor server. |
| [`backend/`](backend/) | REST API, durable project/asset storage, jobs and integration adapters. |
| [`tests/`](tests/), [`rendering/tests/`](rendering/tests/) | Python production, recovery and render regression coverage. |
| [`fixtures/`](fixtures/), [`creative/experiments/`](creative/experiments/) | Contract examples, controlled rehearsals, operator tools and benchmarks. |
| [`briefs/`](briefs/), [`outputs/`](outputs/), [`logs/`](logs/) | Starter and hidden briefs, retained submission evidence and historical artifacts. |
| [`docs/`](docs/), [`tasks/`](tasks/) | Architecture, challenge, recovery, research and engineering handoffs. |

## Verification and evidence

```bash
python -m pytest tests rendering/tests
python -m unittest discover -s backend/tests -t .
# In frontend/: npm test && npm run build
# Browser suite: npm run test:browser (requires configured Playwright/browser)
```

These suites cover different contracts. Run targeted tests during development and a complete relevant regression before release; do not invoke paid pilots as part of an offline suite.

| Evidence | What it establishes |
|---|---|
| Original hackathon submission | Historical generated videos, scores and costs; see [SUBMISSION.md](SUBMISSION.md). |
| Louis Vuitton controlled recovery replay | Recovered three shots, rendered a complete 18-second candidate, preserved original workspace and reproduced hashes on restart. Controlled evaluator answers and substitute media mean it proves recovery mechanics, not live creative quality. |
| `efd25db` verification | Implementer reported 1,353 passed / 10 skipped for Python core + renderer before the final audio-retry edit; 26 and 54 focused tests passed after that edit. These are reported results, not a new CI run. |
| Next P0 reliability checkpoint | In progress at the time of this README; do not infer final verification or live readiness from unpublished changes. |

The [production reliability report](docs/recovery/PRODUCTION_RELIABILITY_BUG01-04.md) records the actual live failure evidence, corrected OCR interpretation, controlled replay and remaining limits. In particular, the revised NORTH PIER three-round proxy exceeded its former approved envelope; a two-round proxy fit that envelope. The real run still needs fresh admission.

## Project history and contributors

Built by **AI Slon** for No Slop Allowed, 36 Labs × fal, London (28 November 2026), then extended into the UNFLAT production and editing prototype.

- Original challenge: [`docs/CHALLENGE.md`](docs/CHALLENGE.md).
- Original submission and historical results: [`SUBMISSION.md`](SUBMISSION.md).
- Production reliability: [`docs/recovery/PRODUCTION_RELIABILITY_BUG01-04.md`](docs/recovery/PRODUCTION_RELIABILITY_BUG01-04.md).
- HAPE contract and engineering handoff: [`docs/research/hape/CONTRACT.md`](docs/research/hape/CONTRACT.md), [`HANDOFF.md`](docs/research/hape/HANDOFF.md).
- Third-party components and attribution: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Team: Nikolay (planning/Core), Kirill (vision), Kristina (semantic), Damir (Creative/HAPE, rendering, editor and integration work). The team used AI coding agents and [nostr-a2a](https://github.com/cprite/nostr-a2a) during development. Module ownership and implementation have evolved; the repository map describes responsibilities rather than exclusive authorship.
