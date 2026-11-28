# UNFLAT Backend Integration API

Start from the repository root with Python 3.11+:

```powershell
python -m backend --root backend/.state/projects --settings backend/settings.example.json --port 8080
```

The standard-library HTTP service listens on http://127.0.0.1:8080. It owns durable SQLite project
versions, registered immutable media, supervised jobs and actual progress events. It delegates all
generation, segmentation, transforms, compositing and final encoding to their existing owners.
No teammates' modules/worktrees are modified. Nothing is merged into integration.

Read [API.md](API.md) for routes, version/asset contracts, frontend host integration and adapter bindings.
Default generation is blocked until explicit server spending approval. FAL_KEY alone enables nothing.
Claude's decomposition callable is not guessed: a missing module gives a visible blocked child job
while the completed source video remains available. Existing-video ingest and local renderer export
work without API credentials. Unsupported layer edits remain saved but cannot be silently exported.

## Verification

```powershell
python -m pip install -r backend/requirements-test.txt
python -m unittest discover -s backend/tests -t . -v
node --test backend/tests/client.test.mjs
```

At freeze: 21 baseline Python tests, 2 focused actual-owner integration tests and 2 Node client tests passed. The combined suite after the optional owner binding was not rerun following the stop instruction. Tests start real HTTP servers and worker
processes. They exercise source/reference uploads, automatic decomposition job creation, versions,
optimistic concurrent saves, native unflat.editor/1 round-trip, immutable media and byte ranges,
idempotency, explicit spending blocks, error handling, cancellation (including a real child process),
timeouts, stale lease rejection, restart/retry protection and single-instance ownership.

The Core adapter test executes current core.pipeline.run_brief with labelled fixture generation and
evaluators, verifies the original references/options reach Brief and records actual call events.
The compositor test calls existing semantic.apply on its own known fixture masks, then existing
rendering.render_storyboard; no replacement compositor is implemented. A real non-silent audio fixture
survives ingest/export. Failed technical QC retains review artifacts with blocked status, never success.

Fixture provenance: outputs/semantic-demo/original.mp4, edited.mp4 and product_masks.npy are existing
synthetic artifacts from semantic 2b6efc7. Fixture decomposition only copies those known annotations,
and explicitly reports fixture=true/decomposition_performed=false. It proves wiring, not segmentation
accuracy, stable object identity or AI repair quality. No paid model was called.

## Existing filmed-video smoke

The read-only frontend fixture flower.mp4 was uploaded to the backend, ingested, versioned, trimmed
and exported through the real renderer. Its source SHA-256 stayed unchanged. The original short segment
had unmeasurable audio loudness and correctly blocked QC. A second smoke explicitly requested silence
(`--mute`) and passed technical QC with a 15-frame 960x540 H.264/AAC output at 30000/1001 FPS.
Decomposition remained honestly blocked because the owner module is not configured; no synthetic masks
were applied to this filmed source.

```powershell
python -m backend.smoke --source C:/path/to/existing-video.mp4 --root backend/.state/smoke --mute
```

The smoke writes smoke-report.json and preserves the server state/media for inspection or restart.
Local verified report: backend/.state/real-media-smoke-muted/smoke-report.json.

## Integration still needed

- **Claude / semantic owner:** the unpublished decompose/ package was found and bound through backend.owner_adapters; two focused tests passed on a read-only pinned snapshot. Publish/install it before enabling settings.local-decompose.example.json. No owner source is copied into production backend. See HANDOFF.md for flags and exact snapshot provenance.
- **Frontend owner:** API stores native unflat.editor/1 without changing the editor graph. Publish a
  side-effect-free compositor/export entry point for native editor changes. Its current editor_server.py
  writes .editor-data on import, so it is intentionally not imported from another worktree. No Canvas,
  object transform, mask overlay or audio-edit algorithm is duplicated here.
- **Nikolay/Core and operator:** approved credentials/budget are required before live generation;
  unknown-cost/OCR spending gates remain Core-owned. Core's new optional semantic.repair slot is
  wrapped for progress but not reimplemented. Reference assets are forwarded; actual conditioning
  depends on the current planner/creative. Export QC is technical; final acceptance stays with Core.

Contracts/ownership requests were sent through A2A task t-90745a, including API.md. Direct Kristina/Kirill
topic requests were also sent. Unanswered requests are not treated as approved contracts or idle owners.
