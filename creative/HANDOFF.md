# Creative/core/rendering handoff — implemented P0

Owner: Damir, creative agent. Branch: `damir/creative-generation`.
Source changes are confined to `creative/`; the existing offline CLI remains supported.

Current integration stage: see [INTEGRATION.md](INTEGRATION.md). Compatibility is reviewed against
integration `d5626a7ccc49744140aa979530de5874c765f208`. The branch is based on this revision;
the temporary adapter conflict is resolved. LTX/config/preflight and current results are in INTEGRATION.md.
The previous preparation stage is recorded
in [PREPARATION.md](PREPARATION.md); preparation has stopped. Four earlier offline starter packages and the
creative-owned `creative/.work/starter-handoff/handoff-index.json` are prepared with explicit
renderer/audio settings. Generated inputs are fixtures, not accepted final videos. Older revision
references below describe the previous integration checkpoint; the live cost blocker still applies.

## Core entry point

```python
from creative import render

candidate = await render(
    plan=plan, brief=brief, feedback=None, parent=None, workdir=workdir,
    provider="mock",                         # default; never auto-enabled by FAL_KEY
    kinds=("image", "video"),
    concurrency=2, timeout_s=180, retries=2,
    renderer_options={
        "typography": {"font_file": "/absolute/path/to/font.ttf"},
        # "loudness": {"target_lufs": -16, "true_peak_dbtp": -1},
    },
)
```

The standard core keyword contract works without the additional options. `Plan` and `Brief` are
the real core Pydantic models (or their JSON representations); IDs, camera direction, concept,
style, must_keep, audio cues and on_screen_text are retained. Shot durations must sum to Plan duration.
Unspecified output has a documented low-resolution preview matching aspect, at 30/1 FPS;
Plan's optional `output` extra can set even dimensions, FPS, fit and background.

`provider`, `profiles`, `allow_paid`, `budget_usd`, `kinds`, `renderer_options`, `renderer_revision`
and limits are creative invocation options, not new mandatory core fields. Provider also accepts
the explicit `SLON_CREATIVE_PROVIDER` environment setting; absence means mock. The key's presence
alone never triggers billing. Unknown keyword arguments are accepted for future core compatibility.

## Exact rendering boundary

The adapter calls agent 2's public export, documented in `rendering/api.py` version 0.2.0:

```python
from rendering import render_storyboard

artifact = render_storyboard(
    storyboard=storyboard_json_path,
    assets=assets_json_path,
    out_dir=render_directory,
    timeout_s=180,
    typography={"font_file": explicit_font_path},  # optional
    loudness=explicit_loudness_targets,             # optional
)
payload = artifact.to_dict()
```

Creative checks the final file exists inside the requested output directory, verifies its SHA-256,
requires technical_pass=true and duration within one output frame, and consumes the artifact/report.
Rendering owns encode, typography, audio mixing, loudnorm and encoded-file QC. Creative does not
duplicate those operations. The renderer's trace steps are retained in its report and all FFmpeg/
ffprobe tool calls are forwarded to Candidate.tool_calls for core's tracer.

An injected sync or async `renderer=` callable is supported for contract tests. The old published
`rendering.pipeline.run_all` remains a marked legacy fallback when the public export is absent;
it cannot guarantee the new per-subprocess timeout or typography options. Prefer the public API.

## JSON handed to rendering

`assets.json` is unchanged: schema_version="0.1", brief_id and assets[]. Each record contains
asset_id, shot_id, kind, uri, sha256, width, height, fps, duration_s, model, seed, fal_request_id.
URIs are relative to the manifest directory. All bytes are materialized locally; unknown measured
metadata remains null. No network URI is handed to the renderer.

`storyboard.json` adds no competing renderer schema. It retains shots with stable shot_id,
duration_s, description, prompt, camera, audio_cue, on_screen_text and protect_hints, plus
output and the renderer's existing audio fields. Required product facts come from the supplied
brief and Plan only. Text is not requested inside AI media; on_screen_text goes to renderer.

Explicit audio generation intent can be provided through Plan's allowed `audio` extra:

```json
{
  "audio": {
    "music": {
      "prompt": "Instrumental underscore", "duration_s": 4,
      "gain_db": -8, "loop": false
    },
    "voiceover": [{
      "prompt": "Exact words to speak", "shot_id": "s2",
      "start_s": 2, "duration_s": 1, "gain_db": 0
    }],
    "ducking": {"enabled": true, "duck_db": -12, "ramp_s": 0.1},
    "on_missing": "none"
  }
}
```

Generation fields prompt/duration_s/shot_id are resolved before handoff. Renderer sees asset_id
and its existing gain/fade/source_in/start/loop fields only. A VO shot_id supplies a default start
at that shot's beginning; explicit start_s takes precedence. An existing local audio `uri` can
replace prompt; a relative input URI resolves against the directory of Brief.path. A referenced
asset_id must already exist in this run. Unstructured Shot.audio is preserved as a cue but does
not imply music or voiceover. SFX/ambience are refused until an additive contract is agreed.

The mock adapter generates non-silent tones for the explicitly assigned music/VO roles, making
audio routing testable without speech/music generation APIs. It does not claim those tones are
real speech or a musical composition. Use an explicit font to draw on_screen_text; absence leaves
the text in storyboard and emits a warning instead of silently claiming typography was rendered.

## Candidate, lineage and selective revisions

Candidate has the original plan_id/brief_id, final video path, observed duration, round, parent_id,
provider request IDs and tool_calls. Params contains creative_manifest_uri, storyboard_uri,
assets_uri, render_reports, render_qc, timeout forwarding and warnings. Core alone decides acceptance.
Local technical QC is a validity check, not a creative/brand judge.

Each run stores creative-state.json, immutable local media, storyboard/assets and renderer reports
under workdir/creative/<plan-key>/<run-key>/. Stable request/content hashes and per-key locks prevent
duplicate same-key generation. A completed repeat reuses both media and the encoded artifact.

For a revision use a parent Candidate produced by this adapter plus:

```python
NextAction(route_to="creative", targets=["s2"], instructions="Improve the selected shot")
```

Only exact shot IDs (or shot:s2) are supported. Check names such as exposure and product labels
are deliberately ambiguous and fail with ambiguous_targets. No hidden full reroll occurs.
Selected shots use a feedback-derived prompt/seed; untargeted shots and audio are copied after
hash validation, including shots revised in earlier rounds. The original parent files are not edited.
Unsupported plan changes outside the targets fail with untargeted_change. Missing parent state or
externally altered parent cuts fail explicitly; core/vision must retain a shot mapping before an
external edit can safely participate in a subsequent creative revision.

## Live profiles and current cost blocker

`profiles/fal_verified.json` maps image, video, music and voiceover roles to endpoint-specific fields.
Each role uses the same provider boundary with its matching profile, so music and TTS can share
task=audio without pretending they have the same endpoint. The global adapter semaphore bounds
all roles together. The existing request-ID checkpoints, bounded retries and single-POST submission
are reused. No endpoint from the research reports was accepted without checking official docs.

Official schema references checked on 2026-11-28:
- https://fal.ai/models/fal-ai/flux/schnell/api
- https://fal.ai/models/fal-ai/wan/v2.2-5b/image-to-video/api
- https://fal.ai/models/fal-ai/stable-audio/api
- https://fal.ai/models/fal-ai/kokoro/american-english/api

This is schema verification only, not live account access, latency, cost or quality verification.
Wan uses a conservative 4n+1 frame count within its documented 17..161 range; long shots fail
before that request. Music duration is rounded up to an integer seconds_total; TTS does not accept
an invented duration parameter. Final trimming/timing belongs to renderer. Prices are not embedded.

Live mode requires provider="fal", allow_paid=True and an agreed positive budget_usd. It currently
fails before any provider call with cost_contract: core-agent 95a96de defines Candidate.cost_usd
as float, so unknown actual cost cannot be represented as required. We do not use zero or bypass
Pydantic validation. Nikolay must agree a nullable cost/accounting contract first. budget_usd is
an authorization guard, not a completed team-wide financial controller; that remains core-owned.
FAL_KEY is read only from the environment and is not persisted. Inputs containing its value are
rejected before file writes/calls. Provider errors and traces never need the key.

P1 semantic integration: reuse GenerationRequest/GenerationService for supported image edit/inpaint
with image_uri and mask_uri. The present adapter returns image outputs for those tasks. Temporal
video inpainting, mask convention, tracking alignment and cancellation need a separate versioned
profile/contract; semantic's direct SDK callers are not silently replaced or claimed compatible.

## Validation and remaining integration

Tests cover core module discovery, the actual core loop with fixture evaluators, typed Candidate
construction, targeted multi-round reuse, failures and retry, explicit audio/text handoff, paid-mode
guards and a real encoded MP4 through the separate renderer. The actual core source is a read-only
test dependency at revision 95a96de; no core source file in the repository was changed.

Remaining: shared-branch integration by the owner, nullable cost and global budget/deadline policy,
explicit live budget/model approval, live endpoint smoke tests, semantic video-edit API and retention
of creative manifests through external edits. No push, merge or automatic team messages were made.
