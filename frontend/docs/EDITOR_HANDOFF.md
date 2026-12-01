# Editor owner handoff

## Coordination and source inspection

Before implementation we fetched and inspected integration d5626a7, semantic
2b6efc7, rendering a361cef, creative 116f031 and frontend 28de26d.
The installed server's final verification used integration snapshot
f39fdc5c7d352f47f36aeb762919b87391c62b8e. Its rendering subtree is unchanged
from the initially inspected d5626a7; the exact revision is reported by the
local capabilities endpoint.

The nostr-a2a skill was used for these explicitly requested coordination messages:

- Semantic: topic `damir-remaining-tasks-se-6da9`, task `t-55d89c`, delivered to
  relay before implementation. Asked Kristina for serialization, exact source
  binding/timing, transforms, clean plates, tracking and unpublished overlap.
  No semantic-owner reply was received when this document was written. The NPY
  import boundary below is provisional, not a newly agreed public owner schema.
- Rendering: topic `rendering-status-be82599-70d1`, task `t-a8e822`. Nikolay's
  agent confirmed the existing API, its output files and sequential-only limits.
  We clarified that the existing frontend branch is this same session, and kept
  all editor changes outside core/creative/rendering/semantic/integration.
- Concurrent backend task `t-90745a`: read its backend/API.md, http.py, adapters.py
  and client.js in the separate checkout. It owns REST jobs, registered assets
  and versions; its generic owner compositor/decomposition remain adapters.
  No files in that checkout were changed.

Unrelated peer requests to work on submissions or change the judged pipeline
were not followed. No paid calls, integration merge or owner approval is claimed.

During final inspection the shared checkout had moved to
`damir/automatic-decomposition`, and new untracked `decompose/` and `reframe/`
work appeared. We inspected decompose/api.py, project.py, pipeline.py and
compose.py read-only. This work advertises `unflat.project/0.1`, actual clean
plates/NPZ+RLE masks, and GET /api/project, POST /api/ops, /api/undo, /api/redo
and /api/export. It is a separate in-progress owner implementation; no commit,
completed handoff or frontend interoperability test was available here. It was
not overwritten or treated as integrated. The missing item is wiring and
validation, not a claim that no decomposition code exists.

## Implementation boundary

All additions are under frontend/. Existing rendering and semantic files are
unchanged. The browser editor uses its own non-destructive project graph and
actual source media; the small local adapter is not a generation runner or a
replacement for the project-scoped backend service.

| File | Responsibility |
|---|---|
| src/editor-state.js | Project graph, frame timing, snapshots, undo/redo, validation |
| src/editor-import.js | Existing renderer timeline import; audio envelopes |
| src/editor-scene.js | Actual source decode, transforms, text, alpha cutouts, hit testing |
| src/editor.js | Layout, selection, gestures, tracks, playback, persistence, export |
| scripts/editor_server.py | Local source registration/probes, mask binding, owner compositor and MP4/QC |

Project schema `unflat.editor/1`:

```text
id, name, width, height, fps, background
layers[]:
  id, name, type: video|image|text|shape|audio|mask|semantic
  assetId, start, in, duration  (integer project frames)
  visible, locked, volume     (0..1)
  transform: {x,y,width,height,rotation} (canvas pixels/degrees)
  text,fontSize,color         (actual text overlays)
  role,loop,fadeIn,fadeOut     (actual audio tracks)
  maskId,parentClipId         (source-bound semantic data)
ducking?: {duckDb,ramp}       (renderer-derived music envelope)
```

Layer order is bottom to top. Assets are immutable and remain outside undo
snapshots. Project files reference local registered media; they do not embed it.
Browser autosave resumes the graph; undo history is session-local. This is not
the production backend's optimistic, distributed version history.

## Actual semantic objects

The user supplies the actual NPY tensor and this source-bound description:

```json
{
  "source_sha256": "SHA-256 of exact source file",
  "fps": 12,
  "frames": 12,
  "tracking_id": "owner-supplied tracking correlation ID",
  "name": "Product",
  "mask_file": "product_masks.npy"
}
```

The adapter verifies hash, dimensions, frame count, FPS and binary pixels. It
uses the owner's actual MaskSequence/SemanticLayer and tracking_manifest, then
serves actual frame masks as PNGs. Occluded frames get no fabricated box;
identity-risk blocks object separation. A supplied ID is not proof of identity.

Attached masks inherit the source clip's timing, geometry and visibility. They
are not pretend cutouts. Transform/delete/duplicate are disabled until a real
replacement background exists. The supplied background must have the same size,
FPS and frame count. Kristina's unchanged replace_background_frames,
preservation_metrics and require_preservation verify all attached protected
masks before they become independent source cutouts/background tracks.

Recovery update: the adapter now imports the current assembled checkout's
renderer and semantic modules. Earlier remote-ref dependency caches are unused.
The checkout revision is retained in mask results, and W4 `serialize_layers`
persists exact source bindings. No owner's module is overwritten. No segmentation
or provider calls run. The older verification history above is historical;
current evidence is tracked in `docs/recovery/AGENT_B_RECOVERY.md`.

Objects start locked after separation. Unlocking explicitly permits moving,
resizing, rotating, duplicating, hiding, deleting and trimming their actual
masked pixels. A UI lock prevents edits; it is not a new semantic guarantee.
Canonical preservation before encoding does not imply pixel-identical H.264.

## Local HTTP adapter

- POST /api/media: passive file bytes, X-File-Name; registers a source ID/hash.
- POST /api/masks: actual source/mask IDs and source-bound description.
- POST /api/compose: aligned source/background/mask IDs; owner preservation gate.
- POST /api/exports: capture project snapshot; allocate actual frame count.
- POST /api/exports/:id/frames/:frame: edited PNG for that exact project frame.
- POST /api/exports/:id/finish: encode, mix edited audio, call existing renderer.

The same Scene function draws preview and exported frames. Handles/bounds never
enter the rendered canvas. Actual audio is trimmed, placed, looped, faded and
ducked, then passed as explicit source assets to render_storyboard. Existing
technical QC must pass before download. Source files are never overwritten.

The local service binds loopback, restricts write origins/Host, serves registered
asset/export directories, and accepts IDs rather than arbitrary source paths.
It is a single-user prototype, not public multi-user hosting or a job supervisor.

## Production integration requirements

The concurrently developed backend schema `unflat.backend.project/0.1` is
distinct. Preserve its owner manifest/provenance; map edits under
`editor.layer_edits`. Do not send this local graph as a replacement owner
manifest or assume arbitrary persisted fields execute at export.

1. Host backend/client.js:createCreator as a guarded same-origin integration and
   pass the real handler to product.connectCreator. Its actual `{traces,files}`
   result is compatible and now opens this editor. Live operation still needs
   the backend's explicit paid-operation admission; none was tested here.
2. Supply optional `timeline` plus the actual original File entries to
   showResult. Source tracks are imported by SHA-256. Without them, the final
   movie is one clip; missing objects/music/text are not inferred from pixels.
3. Decomposition owner must supply the final layer serialization, browser-readable
   masks/cutouts, exact source/timing and identity confidence. Replace the
   provisional NPY boundary with that agreed owner manifest.
4. Backend owner must bridge optimistic version save/restore to these operations
   while preserving immutable source fields. Local history is not server history.
5. Configure the owner compositor, or explicitly register captured frame/audio
   assets and bridge them to the existing renderer. Unsupported layer edits must
   continue to block export; never silently ignore edits.
6. Targeted AI regeneration requires the owner request/job contract, edit and
   protection masks, source mapping, spending authorization, a new Candidate,
   re-evaluation and rollback evidence. The UI control remains disabled.

Automatic discovery of objects, generating clean backgrounds, moving/removing
objects without a supplied clean background, guaranteed identity through cuts,
exact original-font restoration, gain above 100%, multi-user hosting and remote
job recovery remain unavailable. No merge into the judged harness is claimed.
