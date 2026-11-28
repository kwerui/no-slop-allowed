# Creative generation — P0

Scope: brief → storyboard → local image/video/audio baselines → `assets.json`.
The core adapter delegates final assembly to the separate renderer; core alone decides acceptance.
Python 3.11+ is required. Standalone offline generation has no external dependencies or API calls.

## Core integration (implemented)

`from creative import render` exports the async core entry point:

```python
candidate = await render(plan=plan, brief=brief, feedback=feedback, parent=parent, workdir=workdir)
```

It returns the installed `core.schemas.Candidate`, not a duplicate schema. Shared contracts were
checked against integration `d5626a7ccc49744140aa979530de5874c765f208` (including Nikolay's
temporary Creative adapter `04db5634` and fix `53c2c50`). See `INTEGRATION.md` for replacement and tests.
Core/Pydantic and rendering must be installed or on PYTHONPATH
for this API; standalone mock generation below remains stdlib-only. The supplied Plan is authoritative:
no concept selection, brand scraping or fallback replanning occurs in this adapter.

See `HANDOFF.md` for the complete invocation/configuration, revision and audio/text contract.
`python -m creative.demo_core --workdir .venv/core-demo` exercises the offline integration.
Use `--font-file <explicit-font.ttf>` or `SLON_FONT` for an explicit font. Without either, the public
renderer integration discovers an installed system font, following Nikolay's adapter. Planned text
without an available font fails explicitly before generation rather than silently losing captions.
Run `python -m unittest discover -s creative/tests -v` with core/rendering available to include
the contract and FFmpeg integration tests; optional integration/SDK tests skip when dependencies
are absent. Generated fixtures remain test cards, animation and audio tones, not finished AI media.

Current live integration blocker: core Candidate.cost_usd is a non-nullable float, while actual fal
cost may be unknown. The adapter refuses live generation with `cost_contract` rather than inventing
zero cost or modifying core's schema. Mock inference costs exactly 0.0. Profiles checked against
official API schemas are provided in `profiles/fal_verified.json`; no paid inference was made.
LTX is the primary video profile; select `profiles/fal_wan.json` to retain Wan explicitly.
The complete unattended template is `config/live.json`, with spending disabled until approval.
`python -m creative.preflight --config creative/config/live.json` reports remaining blockers without
network/provider calls. See INTEGRATION.md for activation requirements and full regression results.

## Run without a key or network

For the four starter handoff packets and explicit runtime configuration, see `PREPARATION.md`.
Use `python -m creative prepare --config creative/fixtures/starter-preview.json --out creative/.work/starter-handoff`.
This prepares inputs only; agent 2 owns the batch renderer. No paid call or extra creative planner is used.

From the repository root (replace `python` with the path to your Python 3.11 interpreter):

```powershell
python -m creative --brief creative/fixtures/brief.json --output "outputs/creative fixture" --kinds image video audio
python -m creative --brief briefs/01-ep-133.md --output outputs/creative-ep133
python -m unittest discover -s creative/tests -v
```

The first command produces three PNG test cards, three small animated uncompressed AVI files,
and three silent PCM WAV files. These are clearly synthetic fixtures, not finished promotional
assets. The default kinds are `image audio`. Offline video fixtures are 32×32 at 2 fps;
PNG dimensions follow the brief's aspect ratio. They are intended to exercise downstream decoding.

Structured briefs use `brief_id`, `product`, `objective`, `aspect` (`16:9`, `9:16`, `1:1`),
and positive `duration_s` (≤300). Optional fields: description, audience, tone, must_include,
must_avoid, and explicit shots. Explicit shots require shot_id, duration_s and description;
prompt, camera, audio_cue, protect_hints and inputs are optional. IDs cannot contain paths.
Shot durations must sum to the brief duration. JSON examples are in `fixtures/brief.json`.
The planner is a deterministic three-beat P0 template, not an LLM creative reasoning engine.
An explicit storyboard supplied in the brief takes precedence. It preserves supplied facts
and includes constraints in prompts, but makes no claim to visually enforce them.

Starter Markdown briefs are accepted without interactive questions. Import defaults are
12 seconds, 16:9 and three shots; these are recorded in `brief.normalized.json`.
Product URLs are not fetched and no additional product claims are inferred.

## Handoff to rendering

`storyboard.json`:

```json
{
  "schema_version": "0.1",
  "brief_id": "fixture-sampler",
  "aspect": "16:9",
  "duration_s": 6.0,
  "planner": "deterministic-p0-v1",
  "shots": [{
    "shot_id": "hook", "duration_s": 2.0,
    "description": "Introduce the product", "prompt": "...",
    "camera": "wide, static", "audio_cue": "Optional instrumental underscore",
    "protect_hints": ["product identity"]
  }]
}
```

`assets.json` uses exactly the proposed P0 handoff fields:

```json
{
  "schema_version": "0.1",
  "brief_id": "fixture-sampler",
  "assets": [{
    "asset_id": "hook-image-0-<digest-prefix>",
    "shot_id": "hook",
    "kind": "image",
    "uri": "media/<asset-id>.png",
    "sha256": "<full-SHA-256>",
    "width": 320, "height": 180, "fps": null, "duration_s": null,
    "model": "mock/image-fixture-v1", "seed": 0, "fal_request_id": null
  }]
}
```

URIs are relative to the directory containing assets.json, never to the current working directory.
Assets are local files; no provider URLs or media bytes appear in the manifest.
Missing or unobserved metadata is null. PNG/WAV/fixture AVI metadata is read directly;
other formats use ffprobe if available. No inference duration is substituted for actual duration.
Renderers choose the visual kind they support (prefer video, otherwise image) per shot_id,
and use storyboard duration for stills. Audio is per-shot, not a global music track.
Consumers need only JSON and media, without importing `creative`.
Storyboard also includes an `output` preview profile matching the brief aspect (320×180,
180×320 or 256×256, 30/1 fps, contain). This prevents the renderer's independent portrait
default from silently overriding a landscape brief. These are P0 preview defaults, not an
agreed final delivery specification. Rendering CLI overrides can select final dimensions/FPS.
Per-shot audio assets are available in assets.json but are not automatically assigned to the
renderer-owned music/voiceover tracks; that semantic assignment remains an integration decision.

`assets.json` is written only after every requested generation and file-integrity check succeeds.
Failure removes the old success manifest; successful earlier jobs remain cached for a rerun.
`traces.json` follows the repository's step structure, with output_video=null until rendering.
It describes this stage only; core/rendering must combine stage traces for the final submission.
Additional outputs: brief.normalized.json and .creative-cache/requests.jsonl.
Keep cache/checkpoint directories private: they can contain signed media URLs. Do not commit run outputs.

## Live fal adapter (not exercised with paid requests)

```powershell
python -m pip install -r creative/requirements-live.txt
# Set FAL_KEY in the environment through your normal secret-management mechanism.
python -m creative --brief creative/fixtures/brief.json --output outputs/live-baseline --provider fal --profiles path/to/verified-endpoints.json --allow-paid --kinds image video audio
```

Both `--allow-paid` and FAL_KEY are required. The constructor passes that environment key explicitly
to the queue POST and fal_client.AsyncClient helpers; no hard-coded key, .env loading or alternate auth is used.
Do not enable live calls until model access and budget are agreed.

No default paid model is selected. Every profile must be filled from the chosen endpoint's official
API page. Profile format (placeholders are deliberately not real model IDs):

```json
{
  "image": {
    "model": "REPLACE_WITH_VERIFIED_ENDPOINT",
    "input_fields": {"prompt": "prompt"},
    "parameter_fields": {"seed": "seed", "width": "image_size.width", "height": "image_size.height"},
    "params": {}, "output_path": "images"
  }
}
```

`input_fields` maps prompt and optional image_uri/mask_uri/video_uri/audio_uri to exact API fields.
Local input files are uploaded with the SDK; HTTPS inputs are passed through.
`parameter_fields` maps dynamic seed/duration_s/width/height to exact API fields, including nested
dot paths. Include only fields supported by that endpoint. `params` holds additional fixed parameters.
For example, a verified video endpoint may map duration_s to duration; another may require a string
enum and should instead use a fixed compatible `params` value. The caller must choose shot durations
compatible with its endpoint. The P0 module does not claim to normalise every model's schema.
`output_path` is the dot path to the output descriptor/list (e.g. images, video, audio or audio.url),
whose descriptors contain url. Define separate profiles for image/video/audio and edit/inpaint.
For I2V, a video input mapping containing image_uri uses the generated still for that shot, unless
the brief supplies an explicit reference. Edit/inpaint are exposed through the service API and
require image_uri and mask_uri; the P0 CLI generates baselines only.

Python service usage:

```python
service = GenerationService(provider, cache_dir, concurrency=2, timeout_s=180, retries=2)
result = await service.generate(GenerationRequest(
    task="inpaint", model=verified_model, prompt="targeted change",
    inputs={"image_uri": image_path, "mask_uri": mask_path}, params={"seed": 0}))
```

Results contain job_id, status, outputs (local path, kind, sha256 and observed metadata),
fal_request_id, model, seed, latency_ms, cost_usd (null unless known), cached and fixture.
Failures raise GenerationError with a stable code/request_id; CLI failures are JSON on stderr.

Concurrency and timeout are bounded (`--concurrency`, `--timeout`, `--retries`). The timeout applies
after acquiring capacity; no repeated paid POST is performed on ambiguous submission failure.
Known request IDs are checkpointed before waiting, so polling/download retries and reruns reuse them.
The submission uses a single HTTP POST directly to the documented fal queue endpoint. The SDK's
submit helper is intentionally bypassed: fal-client 0.14.1 retries transport errors internally,
which cannot prove whether a lost response corresponds to an already accepted billable request.
SDK handles are used for polling existing IDs; both synchronous and awaitable get_handle variants
are supported. SDK-internal GET retries are additionally bounded by the overall generation timeout.
Only explicit transient provider failures are retried with capped exponential backoff. Unknown POST
outcomes fail closed with submission_unknown on rerun; reconcile that cache entry with fal before
starting another billable job. A local timeout does not guarantee remote cancellation; retain the
checkpoint and inspect the request on fal. Remote cancellation is a future controller responsibility.

Cache keys include provider/profile identity, request semantics and local input content hashes.
Remote URI inputs have a finite success-cache TTL (default 24h) because their content may change.
Expired/corrupt fal results reuse the checkpointed job and re-download; they do not imply fresh generation.
Use a new seed/idempotency_key to request a distinct generation intentionally. Same-key calls coalesce
within one process; a per-key file lock prevents concurrent cross-process submission. Run only one
pipeline writer per output directory; separate jobs should use separate directories.

## Sources and design boundaries

Research consulted: creative-intelligence-auto-vid-ged.md (constraints, storyboard, identity),
modul-architecture-for-auto-layered.md (provider boundary, immutable outputs, caching, tracing),
Unflat-competitive-and-customer-anal.md (avoid wasteful regeneration and preserve supplied facts).
These reports contain unverified model names and opaque conversation citations. No model/pricing
claims from them are embedded in code.

Official API references checked during implementation:
- https://fal-ai.github.io/fal/client/fal_client.html (AsyncClient, submit, get_handle, handle.get, upload_file)
- https://fal.ai/docs/api-reference/inference-api/queue/submit-path (queued request IDs)
- https://fal.ai/docs/api-reference/inference-api/queue/status (completed state can include errors)
- https://fal.ai/docs/api-reference/inference-api/queue/cancel (cancellation is a request, not a guarantee)

Existing repository contracts checked: README.md and traces.example.json on main f7916a1.
No AGENTS.md or shared domain schemas existed at implementation start. The manifests above are
module-local P0 interfaces for review; they do not establish core-owned shared schemas.

Remaining integration work: agree endpoint profiles/budget and final render spec with the team;
adapt module-local handoff if core publishes a canonical schema; add a richer creative planner,
reference grounding, provider-native metadata inspection and live end-to-end verification.
