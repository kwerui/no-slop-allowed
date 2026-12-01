# UNFLAT creative editor

Minimal idea composer, then a dedicated desktop-style video editor. All changes
are additive under `frontend/`; existing generation, semantic and rendering code
is unchanged.

```powershell
cd K:\no-slop-allowed\frontend
npm start
# http://127.0.0.1:4173
```

The local server uses Python, NumPy, Pillow and OpenCV plus the existing renderer
and FFmpeg/ffprobe. These dependencies were available on the tested machine.
`requirements-editor.txt` lists the Python packages. Set `PYTHON` if another
Python executable is required. Set `UNFLAT_REPO` only when running the frontend
outside the UNFLAT checkout.

Run the assembled recovery checkout with its current `rendering/`, `semantic/`
and `core/` modules. The adapter imports these files directly and records the
checkout revision. It does not load older remote refs or copy owner modules.
`UNFLAT_EDITOR_DATA` can select a writable local data directory; the default is
the ignored `frontend/.editor-data/` folder.

## Use

Choose **Open a video to edit**. Add real images, video or audio from **Media**.
Select a layer in the preview, left panel or timeline. Drag it in the preview;
use the corner/rotation handles or properties. Drag clips horizontally, or their
edges to trim. Visibility, lock, duplicate, delete and stacking operate on the
selected layer. Text is rendered as a real editable overlay.

Music and voiceover are independent only when their actual source files exist.
An embedded audio stream is labelled **Original audio**; it is never presented
as separated music/voiceover. A flattened film stays one visual clip.

**Open project** accepts saved `.unflat` files or a renderer `timeline.json`.
For a renderer timeline, add its original media first. Sources must match the
recorded SHA-256 values. Actual cuts, trims, held frames, background cards,
captions, music and voiceover become editable tracks. Captions use Arial in this
editor, and that exact appearance is included in export. Imported loops, fades
and music ducking remain active. Gain above 100% is explicitly unsupported.

Projects autosave locally. **Continue editing** resumes the last graph. **Save
project** downloads its non-destructive edit graph; source files remain in the
local server's ignored `.editor-data/` directory. Project files do not embed
media and are not standalone portable archives. Undo/redo covers editor edits;
new edits invalidate redo. Keyboard: Space, arrows, Ctrl/Cmd+Z, Shift+Z, D, Delete.

## Semantic objects

**Add object masks** takes a source-bound JSON description and the actual NPY
mask file together. The description requires `source_sha256`, `fps`, `frames`,
`tracking_id`, `name`, optionally `mask_file`. Masks must match every frame
and source dimension; a different hash or timing is rejected.

Without a replacement background, the masks select actual tracked pixels and
show actual per-frame bounds, while object transforms/deletion stay disabled.
Add an aligned replacement video, select the tracked object, choose that video
under **Background**, and use **Separate with background**. Kristina's compositor
and preservation gate verify the source-bound masks. The actual replacement
background and masked source pixels then form independent tracks. Unlock the
object to move, resize, rotate, hide, duplicate, trim or delete it. Tracking
identity-risk blocks separation. No background, masks or clean plates are invented.

The current checkout's W4 serializer binds each stored mask to the exact source
hash, dimensions, frame rate and measured frame count. The imported mask is
immutable. Supplied mask geometry is explicitly distinct from verified model
identity evidence. Oversized or malformed NPY headers are refused before loading.

## Export

**Export MP4** captures every edited Canvas frame deterministically, extracts
and mixes the actual edited audio, then invokes the existing
`rendering.render_storyboard` API. Final technical QC must pass before download.
This is an actual rendered export, not a download of the untouched source.

Limits: local single-user editor; 120 seconds, at most 1920 px per canvas side,
100 layers. Semantic separation has a decoded-pixel memory cap. Export is local
and may take time. H.264 is lossy; canonical protected-pixel preservation before
encoding is not a claim of identical delivery-file pixels.

## Generation and integration

No live creator or targeted AI service is configured by default. The idea button
saves locally. A host can supply `connectCreator(handler)`; a real completed
`showResult({traces,files,timeline?})` opens the editor automatically. Supplying
the actual source files and compiled timeline enables separate tracks. Otherwise
the final video is one clip. **Regenerate selection** stays disabled.

The concurrently developed project-scoped backend is a separate integration,
not silently substituted for this local adapter. See
[owner coordination and integration](docs/EDITOR_HANDOFF.md).

## Verify

```powershell
npm test
npm run build
npm ci
npm run test:browser
```

Browser tests use installed Windows Edge; override `BROWSER_PATH` as needed.
`TEST_PORT` selects a separate preview port. Browser assets in `dist/` need the
local media/export server; static hosting alone cannot perform editing exports.
