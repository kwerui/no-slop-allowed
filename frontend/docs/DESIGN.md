# UNFLAT editor design

The initial view remains a central composer with one primary action and a quiet
entry to edit an existing video. A completed generation opens a separate editor.

Desktop composition follows familiar video-editor conventions:

- Left: real layers and media library, with selection, visibility and locks.
- Centre: interactive Canvas preview, actual object/media bounds and handles.
- Right: contextual name, transforms, timing, text/audio and supported actions.
- Bottom: frame-based multitrack timeline, actual source thumbnails, measured
  audio waveforms, playhead and draggable clips/trim handles.
- Top: project name, undo/redo, open/save project and MP4 export.

UNFLAT keeps its graphite/forest palette, system typography, restrained corner
radii and 150/220/320 ms motion. Appearance follows the device. Playback and
export are functional operations, not transition choreography. System reduced
motion disables decorative movement. A narrower layout moves properties below
preview while retaining the library and horizontally scrollable timeline.

An object box comes only from a real source-bound tracking mask. A source-video
transform box describes the whole source clip; it is not presented as semantic
segmentation. Attached masks remain read-only until an actual background is
provided. Missing source tracks are not reconstructed from the final movie.

Unsupported AI regeneration is visibly disabled with its blocker. Transform
controls are disabled for locked layers and attached objects without a clean
replacement. Empty inspector and source-import states explain the next useful
action instead of displaying fabricated layers.

Current captures: editor-desktop.png, editor-mobile.png, editor-film.png and
editor-semantic.png under screenshots/. The semantic capture is a clearly
synthetic repository test fixture, not proof of segmentation on arbitrary films.
