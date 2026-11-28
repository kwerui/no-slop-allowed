# UNFLAT Backend Integration API v0.1

Owner: Damir / Codex. Branch: damir/backend-integration-api. Additive backend/ only.
Base integration f39fdc5; frontend inspected at 28de26d plus its uncommitted native editor handoff,
semantic at 2b6efc7, rendering a361cef. Core's new optional semantic.repair slot is observed too.
No merge, provider inference, segmentation, object transforms or frontend design implemented here.

## Run

Python 3.11+. HTTP/storage/supervision use the standard library. Core, semantic and Rendering retain
their own dependencies. From this checkout:

```powershell
python -m backend --root backend/.state/projects --port 8080 --settings backend/settings.example.json
```

The server binds 127.0.0.1 only. Set UNFLAT_BACKEND_TOKEN in the environment for bearer authentication;
the token is never written to a config or returned. Allowed frontend origins are explicit. Remote
hosting/reverse-proxy/multi-user access is not implemented. /api/client.js exports the host integration
client; it does not change or automatically enable the frontend UI.

## Endpoints

| Method | Path | Result |
|---|---|---|
| GET | /api/health | Configured capabilities and fixture/spending state |
| POST / GET | /api/projects | Create with {brief:{text,title?,url?,aspect?,duration?}} / list projects |
| GET | /api/projects/:id | Brief, current version and timestamps |
| POST | /api/projects/:id/assets?filename=reference.mp4 | Raw File/Blob bytes, Content-Type, Content-Length; registered hash/asset ID/URL |
| GET | /api/projects/:id/assets | Registered files; immutable source/reference metadata |
| GET | /api/projects/:id/assets/:asset_id/media | Actual bytes; one HTTP Range supported; ETag is SHA-256 |
| GET | /api/projects/:id/manifest?version=:version_id | Version envelope containing the project manifest |
| PUT | /api/projects/:id/manifest | {base_version,manifest}; atomic optimistic save, 409 on conflict |
| GET / PUT | /api/projects/:id/editor | Native unflat.editor/1 graph; PUT {base_version,project}, lossless nested storage |
| GET | /api/projects/:id/versions | Immutable version history, parents and reasons |
| POST | /api/projects/:id/versions/:version_id/restore | {base_version}; creates a new version, never rewrites history |
| GET | /api/projects/:id/layers?version=:version_id | Actual owner layers, semantic status and media mapping |
| POST / GET | /api/projects/:id/jobs | Start / list jobs |
| GET | /api/jobs/:job_id | Actual state/result/blocker; progress.percent is null |
| GET | /api/jobs/:job_id/events?after=:cursor | Persisted real events, monotonic next_cursor; poll/reconnect safely |
| POST | /api/jobs/:job_id/cancel | Idempotent cancellation; kill supervised worker and its process tree |
| POST | /api/jobs/:job_id/retry | Explicit recovery; potentially paid jobs require provider reconciliation by default |

Create a job with {kind:"generate|ingest|decompose|export",base_version?,source_asset_id?,timeout_s?,
options?:{output?,loudness?}}. Use Idempotency-Key for safe duplicate HTTP submissions. The server does
not accept client callables, shell commands, arbitrary filesystem paths, credentials or live flags.
One active job per project; bounded cross-project concurrency. ingest requires a registered local
source video and explicitly reports that no generation occurred. It supports already-generated media.

Successful generate/ingest atomically saves source/preview/version plus a queued decomposition child.
The parent result includes decomposition_job_id. Failure to load Claude's module blocks the child,
retains the video, and records semantic.status=blocked; no masks/layers are fabricated.

Jobs: queued -> running -> completed|blocked|failed|cancelled|timed_out|interrupted.
Core callbacks emit actual start/completion events for planning, render and evaluation. Percentages,
GPU queue progress and invented provider stages are not manufactured. Adapter progress is forwarded.
Completion/QC is technical only; creative acceptance remains Core's existing decision.

## Editable project envelope

schema=unflat.backend.project/0.1 is a backend transport envelope, not a replacement for Core or
semantic schemas. storyboard is the existing renderer JSON; assets preserve the owner asset_id,
kind and hash, adding backend_asset_id and a project-scoped HTTP URI. The export adapter resolves
those IDs to registered local files and invokes rendering.render_storyboard.

layers and semantic.owner_manifest are the decomposition owner's JSON, preserved without reconstructing
semantic meaning. Existing layer/source/provenance fields are immutable. Save requested changes under
editor.layer_edits, e.g. [{layer_id,op,...owner_fields}]. Arbitrary editor fields are persisted exactly;
they are not executed. Storyboard cuts/trims/text/audio use the existing renderer contract. Unsupported
layer edits are blocked at export until the owner compositor is configured; they are never ignored.

Editor saves require a matching base_version. Jobs use a captured version. If the editor saves during
a job, the result is retained as an inactive child version (activated=false), never overwriting edits.
Restore selects a prior snapshot by creating another version; source files remain immutable.

Uploads are limited to 50 MiB by default; project upload quota 512 MiB. Layer assets can be mask files,
cutouts or previews supplied by the owner, including lossless owner formats. The backend does not
convert NPY/RLE into visual overlays itself. The owner must provide browser-readable mask/preview
assets if required by the frontend. PDF/SVG/script execution and arbitrary path serving are not enabled.

## Adapter contract (provisional pending Claude/frontend confirmation)

Server-only settings select module:function callables. invoke filters unsupported optional keyword
arguments and accepts sync/async callables; no endpoint/model names are guessed. No auto-install occurs.

Generation: callable(context=JobContext) -> {video_path,trace_path?,storyboard_path?,assets_path?,provenance?}.
Default backend.adapters:core_generation invokes current Core/planner/creative and preserves real
traces. Reference files are persisted and passed in Brief.reference_assets; actual reference
conditioning depends on the existing planner/creative and is not claimed by this API.

Decomposition: callable(source_video,source_sha256,workdir,metadata,progress,cancelled,context) ->
{manifest:dict|local_json_path}. manifest must carry source_sha256, exact fps/frame_count, layers[]
with unique layer_id, and assets:[{asset_id,kind,path}]. paths are local under the job directory or
registered project assets. Owner fields survive unchanged. The hash is checked before/after invocation.
This transport adapter is ready; automatic segmentation remains Claude/Kristina's implementation.

Compositing: callable(context,manifest,workdir,progress,cancelled) -> {storyboard:dict|path,assets:dict|path}.
The owner implements object transforms/compositing; the backend only resolves safe local files then
calls the existing renderer. Backend fixture compose calls existing semantic.apply directly on its
known synthetic mask tracks, then rendering.render_storyboard. That proves wiring, not generic editing.

## Failure, recovery and spending

SQLite atomically records versions/jobs/events. A single-instance OS lock owns a state directory.
Workers have process groups, bounded runtime and leases; cancelled/stale workers cannot publish results.
Heartbeat watchdog exits orphan workers. Graceful shutdown kills tracked descendants. Restart marks
unfinished jobs interrupted and retains history/artifacts; nothing potentially paid is automatically
replayed. Retry preserves the job working directories; adapters must attest resume safety after
reconciling provider request IDs. Killing a local worker does not promise cancellation of a remote GPU job.

Paid operations require server allow_paid=true, a positive budget_usd and explicit approval_id.
FAL_KEY by itself grants nothing. Credentials are removed from unpaid workers. Client live flags are
rejected. This is an admission guard, not a global/provider financial cap. Default live generation is
blocked; no paid tests were run. Core's unknown-cost and OCR authorization issues remain upstream.

## Frontend handoff

Inspected frontend exposes connectCreator(handler), showResult({traces,files}) and no HTTP API yet.
Use backend/client.js:createCreator as the host adapter, or call the endpoints directly. It uploads
actual File references, starts/polls generation using real events, reads actual Core traces and maps
registered preview URLs into the frontend's Map. It refuses to invent missing traces. Editor UI must
use version IDs and explicit layer-edit capabilities. No frontend files were changed.

## Final owner binding (feature flagged)

backend.owner_adapters binds Claude's actual decompose.decompose_video with explicit LocalDiscoverer,
preserves unflat.project/0.1 inside semantic.owner_manifest.owner_project, registers plates/masks/RLE/
previews using owner_path mapping, and delegates editor.layer_edits to decompose.edit/export. The
optional compositor returns the owner RenderArtifact, verified and served without duplicate encoding.
Native unflat.editor/1 remains a distinct frontend graph and is blocked unless its export binding exists.
Default settings keep both adapters off. The external owner package is not published in this branch;
see HANDOFF.md and VERIFICATION.json for tested snapshot and remaining integration steps.
