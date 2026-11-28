# Editor verification / 28 November 2026

**19 state/contract tests and 10 browser scenarios pass.** Browser verification
uses installed Microsoft Edge and actual local HTTP/media requests. Browser
assets build successfully; runtime export requires the local Python adapter.

Verified:

- Minimal composer and light/dark at 1440, 390 and 320 px.
- Actual filmed MP4 selection, transforms, resize handles, undo/redo, locking,
  duplicate/delete, stacking, project save/reopen, and desktop/mobile layout.
- Completed generation callback opens the editor; saved projects can resume.
- Timeline drag/trim, frame-clock playback/playhead, measured audio waveforms.
- Source tracks imported from renderer schema with actual SHA-256 binding,
  trims, held frames, loops, fades and ducking.
- Actual source-bound NPY masks: attached state, disabled unsupported transforms,
  aligned real replacement background, independent cutout movement and MP4 export.
- Export decode checks moved-object pixels, frame count, AAC presence and edited
  audio timing. Source hashes stay unchanged.
- A filmed-video/text/rotation export verifies actual decoded content and edited
  duration. A separate export exercises actual loop/fade/ducking processing.
- Wrong-source masks fail without creating a fake object layer.

Footage: MDN's flower.mp4 from
https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4.
It is not displayed as a user's generated film.

Semantic evidence uses the repository's deterministic semantic-demo original.mp4
and product_masks.npy from 2b6efc7. The red background and audio tone are explicit
local test fixtures. These prove editing, compositing, synchronization and
encoding, **not** live segmentation or AI regeneration on filmed footage.
No paid inference ran.

Current screenshots: editor-desktop.png, editor-mobile.png, editor-film.png and
editor-semantic.png under screenshots/. The semantic capture is a synthetic
repository fixture and is labelled as such in the implementation handoff.

Not certified: automatic semantic discovery, clean-plate synthesis, remote job
recovery, exact source typography restoration, distributed version integration
or production hosting. See EDITOR_HANDOFF.md for the missing owner contracts.
