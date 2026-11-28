# Editor motion and interaction

150 ms hover/press feedback (scale .98); 220 ms optional-detail reveals;
320 ms supplied-result appearance. Easing cubic-bezier(.2,0,0,1).
System reduced motion disables these transitions and press movement.

Playback uses the project frame clock and synchronized source elements. Exact
seeked frames drive paused preview and export. The playhead derives from actual
project time; exporting reports actual captured frame counts, then actual
renderer completion. There are no simulated percentages or invented AI stages.

Dragging uses project pixels/frames; the complete gesture is a single undo step.
Properties make numerical changes directly. Selection is separate from project
mutation. Media sources stay immutable. Preview overlays are excluded from
export; real transforms/text/mask cutouts remain in the exported composition.
