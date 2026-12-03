# Brief to watchable MP4

From the repository root with the existing Python environment and FFmpeg on the path:

```powershell
python -m creative.reference_edit --out outputs/flower-reference
python -m creative.experiments.hape_offline_e2e --with-soundtrack --out outputs/hape-comparison
```

- `outputs/flower-reference/flower-reference-edit.mp4` is the 14-second finished edit from filmed CC0 footage, local music and deterministic typography.
- `outputs/hape-comparison/comparison.json` points to each parent and child MP4 and the selected version. The inputs and replacement shots are local provider fixtures. Core runs its normal selection and repair orchestration using scripted evaluation evidence. Both comparison scenarios preserve all rendered candidates, including the rejected child.
- Use fresh output directories. Both commands refuse an existing comparison or edit directory.

## Authorized generation

Use one brief and a fresh output directory. The brief should give a 12–15-second duration, delivery aspect ratio, exact copy, a soundtrack brief, and permissive creative direction within the reviewed motion envelope.

```powershell
$env:SLON_CREATIVE_CONFIG = (Resolve-Path .\private\creative-production.json).Path
python -m agent run .\brief.md --references .\private\references.json --hape --candidates 3 --out .\outputs\first-live-film --planning-model $env:SLON_PLANNING_MODEL --max-rounds 5 --budget-min 150 --authorize-paid --authorize-uploads --max-spend-usd $env:UNFLAT_APPROVED_USD --max-call-usd $env:UNFLAT_APPROVED_CALL_USD --max-requests $env:UNFLAT_APPROVED_REQUESTS
```

The launch command requires explicit authorization covering the supplied references, the configured external services and the supplied budget and request caps. Set the provider credential locally. Keep the verified configuration and any private file paths outside Git.

`references.json` is an array of up to eight objects. Each has a unique `id`, local `path` relative to that file, `kind`, exact `sha256`, `approval: "approved"`, `allowed_uses: ["production"]`, and `provenance`. The production configuration holds reviewed `route_qualifications`, request prices and `approved_audio_sources`. The CLI reads the reviewed motion capabilities for planning, while the renderer independently rechecks the exact route, controlled arguments, and prices before spending. Structured HAPE shares the Core run context and adds no separate planning-provider requests.

Core writes `outputs/first-live-film/<brief-stem>/final.mp4` and `traces.json`. Keep the entire output directory, including the per-run work files. The trace lineage records each candidate's MP4 path and the selected candidate. Exit 2 means a diagnostic or best-available cut was delivered without certification.

The live command is still conditional. Stage 0 needs account-verified bounds and explicit authorization. Full production additionally needs reviewed keyframe and motion qualification for the actual action and delivery format, and reviewed pricing for Core's final-cut evaluators and critics. Use the existing pilot and pricing contracts in [PILOT_LAUNCH.md](PILOT_LAUNCH.md). The local film and rehearsal require none of these services.

## Agent A handoff

1. Reproduce Stage 0 failure handling with `python -m creative.experiments.quality_pilot stage0 --offline --out outputs/stage0-rehearsal`. The fixture rejects the negative control and fails `camera:s2`. Expect exit 2, retained media, and no qualification drafts in `outputs/stage0-rehearsal/stage0-report.json`. The 17 focused pilot and exposure tests passed.
2. Obtain account-verified route and upload bounds. Check them without inference using `python -m creative.experiments.quality_pilot manifest --prices private/pilot-prices.json`. Stage 0 has a 71-request upper bound. A positive upload price requires shared Gateway dollar accounting.
3. After explicit spend and transfer authorization, use `python -m creative.experiments.quality_pilot stage0 --prices private/pilot-prices.json --out outputs/stage0-live` with the authorized environment in the launch runbook. Review both files and all mandatory checks before approving any draft. Supply the approved latency bound, pricing key, and configuration SHA binding. A reviewed s2 clip does not qualify another action.
4. Quality-first (`d7ea85d`): `--candidates 3` compares fresh eligible full cuts using the artistic VLM review; see `docs/research/hape/HANDOFF.md` for the request bound. Final-cut Core evaluation and critics are now priced from the same VLM, OCR and upload entries (Agent A `64cfa30`, CR-031), so no extra price key is needed. Run the full brief command above. Keep paid Backend restart disabled until resumed attempts share a reconciled durable journal. Native compositor registration remains a separate Backend integration step and does not block the CLI.
