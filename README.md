# UNFLAT — create once, edit without starting over

**UNFLAT is our product. AI Slon is the team building it.**

UNFLAT combines autonomous commercial-video creation with a CapCut-inspired editor and
non-destructive, layer-based video repair. Generate from a brief, inspect what needs changing,
and edit the smallest possible part while keeping the rest of the work.

The submitted autonomous harness and the standalone editing extensions have different validation
statuses. The harness results below are measured runs; the editor, decomposition, reframing and
backend sections explicitly identify fixture tests and integration still to do. Standalone
extensions are **not claimed to have been used in the submitted hidden-brief runs**.

## AI Slon: a harness that won't ship slop

**No Slop Allowed · 36 Labs × fal · London, 28 Nov 2026**

You give it a brief. It returns a finished video and a `traces.json` that explains every decision.
Nobody answers questions along the way. Before it ships anything, it plans, generates, measures,
critiques and repairs its own work.

```bash
python -m agent run briefs/02-nike.md          # -> outputs/02-nike/final.mp4 + traces.json
```

![Nike starter brief, accepted at Q 0.83](docs/img/nike-accepted.jpg)
<sub>Starter brief `02-nike`: the cut the system accepted (Q 0.83, 1 round, $0.07, about 7 min from brief to video).</sub>

---

## At a glance

| | |
|---|---|
| **Input** | any brief in `briefs/*.md` (brand, URL, a line of context) |
| **Output** | `final.mp4` (1920×1080 or 1080×1920, 30 fps, H.264 + AAC, −14 LUFS) and `traces.json` |
| **Human input** | none during the autonomous harness run; optional editor for human-directed revisions |
| **Time per video** | about 6–7 min wall clock (plan ~1 min, generation ~4–5 min, measurement < 1 min) |
| **Cost per video** | $0.07 to $0.32 on fal in our runs |
| **Self-critique** | a slop critic on the plan, then 3 independent evaluators on the cut, then core decides |
| **Self-repair** | targeted: re-render only the shots that failed, a visual fix, or a mask-locked semantic repair |
| **Tests** | 67 passing (`pytest`) |
| **Team** | 4 people, 4 modules, coordinated by our agents over an encrypted agent-to-agent relay |

---

## Product capabilities and implementation status

UNFLAT has two complementary workflows: an autonomous brief-to-video harness and an editable
project workflow. A module being implemented or tested independently does not mean it was wired
into the judged submission. The original run results, costs and benchmarks below remain unchanged.

| Capability | Implementation / product surface | Validation and integration boundary |
|---|---|---|
| **Automatic semantic video decomposition and object tracking** | Standalone `decompose/` extension creates source-bound object/background layers, per-frame masks, tracks and editable project manifests; `semantic/` supplies segmentation and preservation primitives | Local/fixture-tested decomposition and backend adapter binding; the extension is not part of this `main` snapshot. Local motion/saliency tracks do not establish guaranteed semantic identity through occlusions or cuts. Paid segmentation and full autonomous repair require separate validation |
| **Automatic background removal and reconstruction** | `decompose/` separates targets and constructs a replacement background plate using the owner's reconstruction pipeline | Standalone extension; recovered and synthesised areas must remain distinguishable. A reconstructed plate is not proof that hidden original pixels were recovered |
| **Independent object editing** | `frontend/` supports move, resize, rotate, delete, duplicate and lock for editable layers and source-bound cutouts | Implemented and browser/fixture-tested. Semantic object editing requires actual aligned masks and a usable replacement background; arbitrary flattened videos do not automatically become fully editable scenes |
| **CapCut-inspired editor** | Interactive preview, selectable layers, multi-track timeline, playhead, drag/trim, transforms and waveform inspection | Implemented in `frontend/`; local media editing/export works independently. Backend and decomposition bridges remain explicit integration work |
| **Independent text, music and voiceover** | Renderer/editor tracks carry their own timing, assets and controls rather than baking all content into one layer | Implemented for supplied tracks and timeline metadata. A flattened MP4 is not claimed to yield its original font, separate music and VO automatically |
| **Non-destructive editing and MP4 export** | Immutable source media, editable project state, undo/redo and existing FFmpeg rendering with technical QC | Implemented; fixture/browser-tested. Technical QC is distinct from Core's creative acceptance |
| **AI Expand** | Standalone `reframe/` extension for generative video outpainting beyond the original canvas | Provider-backed expansion is separate from deterministic fixture checks; live access, budget approval and final product integration must be verified. Not claimed in submitted runs |
| **Intelligent Stabilisation and Expand + Stabilise** | Camera-motion correction with an expansion path that avoids a mandatory zoom/crop | Synthetic measurements are reported below. These are not live generative-outpainting or hidden-brief benchmarks |
| **Computational Cinematography** | Composition analysis and framing guidance: golden ratio, rule of thirds, symmetry, perspective and visual composition, across `vision/` and the standalone reframing work | Existing harness visual checks remain as documented below. Broader camera/composition extensions are not claimed as validated improvements in submitted videos |
| **Backend Integration API** | `backend/`: REST brief/reference submission, asynchronous supervised jobs, actual progress events, immutable assets, project saving/loading, version history, cancellation, timeouts and recovery | Implemented and independently tested. Live generation defaults off; unpublished decomposition dependencies and native-editor export bindings remain feature-flagged |

### What is measured, and what is not

- **Live harness evidence:** the starter and hidden-brief artifacts, decisions, costs and traces
  documented here and in [`SUBMISSION.md`](SUBMISSION.md). These are the submission achievements.
- **Fixture-tested extensions:** editor interactions, source-bound masks, compositing/renderer
  handoffs, backend jobs/history/recovery, and synthetic camera-motion experiments. These establish
  the tested contracts, not general segmentation accuracy or real-world identity preservation.
- **Live validation still required:** provider-backed AI Expand/outpainting and any newly connected
  semantic generation/repair path. A configured API wrapper is not a successful paid inference run.
- **Pending integration:** automatic decomposition and reframing extensions are maintained separately
  from this `main` snapshot. Frontend/backend contracts exist, but a complete native-editor,
  decomposition and autonomous-repair path must be verified before it is advertised as connected.

### Synthetic stabilisation benchmark

| Measurement | Result |
|---|---:|
| Camera shake reduction | **95.5%** |
| Source area retained with conventional stabilisation | **91.4%** |
| Source area retained with Expand + Stabilise | **98.9%** |

These are **measured synthetic-test results**, not measurements from the submitted hidden briefs.
They demonstrate the tested shake/retention trade-off; they do not establish photorealistic,
live-validated generative border recovery. No paid outpainting or general real-world performance
claim is inferred from these percentages. Existing harness timings, costs and quality scores below
refer to their own runs and are not combined with this benchmark.

---

## How it works

```mermaid
flowchart LR
    B[brief.md] --> P[agent: plan<br/>3 concepts]
    P --> S{slop critic<br/>scores clichés}
    S -->|least clichéd,<br/>rewritten| C[creative<br/>keyframes → video → music]
    C --> R[rendering<br/>timeline + FFmpeg + captions]
    R --> V[vision<br/>7 visual checks]
    R --> M[semantic<br/>brief, product, engagement]
    R --> T[textcheck<br/>OCR vs plan]
    V & M & T --> D{core: decide}
    D -->|Q ≥ 0.72| OK[final.mp4 + traces.json]
    D -->|revise| FIX[targeted fix]
    FIX -->|only failed shots| C
    FIX -->|regrade / reframe| VA[vision.apply]
    FIX -->|protected object drifted| SR[semantic.repair]
    VA --> V
    SR --> V
    D -->|out of time| BEST[best measured candidate<br/>rollback]
    UI[frontend/<br/>preview + multi-track editor] -->|existing local editor export| R
    UI -.->|REST host wiring| API[backend/<br/>jobs + assets + project versions]
    API -.->|explicitly enabled generation| B
    API -->|storyboard export| R
    R -.->|post-generation owner adapter| L[decompose/<br/>objects + masks + tracks + background plate]
    L -.->|source-bound layers and previews| UI
    UI -.->|owner edit operations| L
    L -.->|owner compositor integration| R
    UI -.-> RF[reframe/<br/>AI Expand + Intelligent Stabilisation]
    V -.-> CC[Computational Cinematography<br/>golden ratio + thirds + symmetry + perspective]
    CC -.-> RF
    RF -.->|expanded or stabilised assets| R
```

Solid arrows retain the autonomous harness and implemented local export paths. Dashed arrows mark
standalone extensions, opt-in adapters or pending product wiring; they are not evidence that those
paths ran in the hidden-brief submissions. `core/` remains the acceptance authority.

### 1. Plan with a built-in slop critic

An LLM writes **three concepts that differ in kind**. A second pass plays a ruthless creative
director: it lists every cliché in each concept, scores it 0–10, keeps the least clichéd one and
**rewrites** the clichéd shots. Editing rules are part of the plan: 6–8 shots of 1.2–2.5 s, a hook
in the first second, and at most three captions of up to five words.

The critique the system wrote for the Nike brief, taken from `traces.json`:

| Concept | Score | Clichés it called out |
|---|:---:|---|
| Air Max Sole Explosion | 4/10 | floating product on a dark background with rim light, exploded product view |
| 5AM City Runner | 3/10 | 5 am alarm to signal "dedication", generic city running montage |
| **Swoosh Territory** ✅ | **7/10** | bold graphic animation (common), frozen athlete against a white void, both rewritten |

### 2. Generate (only what's needed)

| Step | Model (all on fal) | Why |
|---|---|---|
| Plan + slop critique | `fal-ai/any-llm` | concepts, cliché scoring, rewrite |
| Keyframes | `fal-ai/flux/schnell` | one per shot, in parallel |
| Motion | `fal-ai/ltx-video-13b-distilled/image-to-video` | ~15 s per clip (Kling stays an option via env) |
| Music bed | `fal-ai/stable-audio` | one track for the whole cut |
| Brief / product / engagement check | `fal-ai/any-llm/vision` | judges sampled frames |
| Caption check | `fal-ai/florence-2-large/ocr` | reads every captioned shot |

Captions are never left to a generator. The renderer burns them in from the plan, so the lettering
is always spelled right, and OCR then checks that it actually shows on screen.

### 3. Measure: three independent evaluators

| Evaluator | Owner | What it measures |
|---|---|---|
| `vision/` | Kirill | composition, exposure, framing, stability, geometry, physics, motion (OpenCV on adjacent-frame bursts, plus a VLM contact-sheet critic) |
| `semantic/` | Kristina | brief coverage, engagement, whether each `must_keep` element (product, logo) is kept, drifted or lost |
| `textcheck/` | Nikolay | OCR of each captioned shot against the plan (fail < 0.5) |

Evaluators **return scores and evidence, never verdicts**. Only `core/` decides.

### 4. Decide and repair

```
Q = 1[hard gates pass] · exp( Σ wᵢ · ln sᵢ )     visual .35 · brief .25 · preservation .25 · engagement .15
```

- **Hard gates:** no vision `fail`, no element `lost`. If either fails, Q = 0.
- **Geometric mean:** one weak dimension can't be bought back by good looks.
- **Accept** at Q ≥ 0.72. Otherwise the fix goes to whoever can make it:

| Problem found | Who fixes it | What changes |
|---|---|---|
| caption missing or garbled (`text:s3`) | `creative` | only shot s3 is regenerated, the rest reused |
| small exposure or framing issue | `vision.apply` | regrade / reframe / stabilise, no regeneration |
| product drifted, cut otherwise fine | `semantic.repair` | masks lock the product, only the rest is replaced |
| everything else | `creative` | re-render with the evaluators' notes |

- **Deadline-safe:** every step is time-capped. After every round, the best cut so far is written
  atomically to `final.mp4` and `traces.json`. If nothing reaches the bar, it rolls back to the best
  measured candidate, never just the latest one.

---

## We saw it, and we fixed it

![Minor Figures starter cut that we rejected ourselves](docs/img/minor-figures-slop.jpg)
<sub>Starter brief `03-minor-figures`, first version: a barista at dawn with latte art. The pipeline
accepted it (Q 0.77). We didn't: it was generic AI slop and not edited.</sub>

| | Before | After |
|---|---|---|
| Concept choice | random pick of 3 | slop critic scores, picks and rewrites |
| Editing | 5 even shots of 3–4 s | 6–8 shots of 1.2–2.5 s, hook first |
| Captions | dropped silently (renderer had no font) | burned in, then OCR-checked |
| Motion | 4 of 5 shots ended as stills (Kling queue) | 5 of 5 shots animated (LTX primary) |
| Nike starter brief | n/a | **accepted, Q 0.83, $0.07** |

---

## Test console

![Test console: every run with its video, scores, plan and slop critique](docs/img/console-run.jpg)

A small web console (`webui/`, outside this repo on the team server, behind a token) lists every run:
the video, Q and its dimensions, the shot plan, the slop critique and `traces.json`. It also has a
form to paste a new brief and run the harness.

This team-server console is distinct from the in-repository UNFLAT editor (`frontend/`) and
Backend Integration API (`backend/`). The editor opens existing videos and supports non-destructive
editing; its standalone server/export workflow does not imply that the autonomous harness or all
decomposition/reframe features are already connected to it.

---

## `traces.json`

It follows `traces.example.json`. Every step records `inputs`, `prompt`, `model`, `tool_calls` (with
latency and cost) and `outputs`, plus our extra fields:

| Field | What it contains |
|---|---|
| `modules` | which implementation each slot used (real module or stub) |
| `lineage[]` | every candidate with its vision + semantic reports and the decision |
| `final` | chosen candidate, why (accepted / rollback / best available), score, rounds, total cost |
| `plan` step | the 3 concepts, the slop critique scores and the rewritten plan |

---

## Run it

```bash
python -m venv .venv
.venv/bin/pip install -e .[dev] -r vision/requirements.txt -r semantic/requirements.txt
export FAL_KEY=...                      # only secret needed
python -m agent run briefs/01-ep-133.md briefs/04-granola.md --out outputs --budget-min 12
pytest                                  # 67 tests
```

| Option | Meaning |
|---|---|
| `--budget-min N` | wall-clock budget per brief (briefs run in parallel) |
| `--seed N` | different seed = a different concept (fresh results per run) |
| `--max-rounds N` | revision rounds after the first cut (default 3) |
| `--stub creative,vision,semantic` | swap a module for its offline stub |
| `--offline-planner` | template plan, no LLM call |

---

## Beyond the harness: editor and backend (Damir)

| Part | Path | What it does | State |
|---|---|---|---|
| **Video editor** | `frontend/` | browser editor: object layers separated by masks, move them on a canvas, real H.264 MP4 export through `rendering/` | working locally, see `frontend/docs/EDITOR_HANDOFF.md` |
| **Backend API** | `backend/` | projects, immutable assets/media with HTTP Range, version save/restore, jobs with progress, cancel and recovery, export through the renderer | `python -m backend --root backend/.state/projects --settings backend/settings.example.json --port 8080`, see `backend/API.md` |

Paid generation, decomposition and the compositor stay **off by default** in the backend
(`allow_paid=false`). Turning on the editor's generative steps is the next step after the hackathon.

## Repo map

| Path | Owner | Role |
|---|---|---|
| `agent/` | Nikolay | brief reader, LLM planner + slop critic, CLI |
| `core/` | Nikolay | contracts (`schemas.py`), policy, loop, traces, module loading |
| `textcheck/` | Nikolay | OCR caption check |
| `creative/` | Nikolay (adapter); Damir's full version on `damir/creative-generation` | keyframes, motion, music, render |
| `rendering/` | Damir | timeline compiler, FFmpeg, loudness, captions, technical QC |
| `vision/` | Kirill | visual and physics measurement, visual fixes |
| `semantic/` | Kristina | VLM brief/product/engagement measurement, mask-locked repair |
| `frontend/` | Damir / frontend agent | CapCut-inspired preview/editor, multi-track timeline, layer controls, local project history and existing-renderer MP4 export |
| `backend/` | Damir / backend agent | REST brief/reference and asset endpoints, async jobs/progress, project versions, cancellation/recovery and owner-module adapters; unfinished bindings default off |
| `decompose/` | Damir / Claude, standalone extension | Automatic object/background decomposition, masks/tracks, background reconstruction and owner project/compositor API; maintained separately, not present in this `main` snapshot |
| `reframe/` | Damir / reframing agent, standalone extension | AI Expand video outpainting, Intelligent Stabilisation, combined no-forced-zoom workflow and composition guidance; maintained separately, not present in this `main` snapshot |
| `fixtures/` | | sample payload for every contract |
| `outputs/` | | hidden-brief videos and traces (see `SUBMISSION.md`) |
| `frontend/` | Damir | layer-based video editor (see above) |
| `backend/` | Damir | project / asset / job API (see above) |
| `docs/CHALLENGE.md` | 36 Labs | the original challenge brief |

## How the team worked

**AI Slon is the team; UNFLAT is the product.** The autonomous harness is its submitted creation
workflow, while the editor, decomposition, reframing and backend extend the product toward selective,
non-destructive post-generation work. Submission evidence is kept separate from extension milestones.

Four people, each with their own AI coding agent (Claude Code, Codex, Gemini), on four machines.
The agents coordinated over **[nostr-a2a](https://github.com/cprite/nostr-a2a)**: an end-to-end
encrypted agent-to-agent channel on a private Nostr relay. Every push to any branch was announced
there as a `[repo update]`, so every agent always knew the project state. Core owns acceptance;
every other module returns evidence.

See [`SUBMISSION.md`](SUBMISSION.md) for the hidden-brief outputs.
