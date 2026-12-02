# Native editor compositor checkpoint

Callable: `rendering.editor_adapter:compose(*, context, manifest, workdir, progress,
cancelled) -> {artifact: RenderArtifact.to_dict()}`. Consumes A2
`327f43989752edd7c0de1d95821a9e9918654beb`, SHARED_CONTRACTS section 17.

The immutable job base contains `manifest.editor.project` (`unflat.editor/1`).
Every media asset resolves through `context.verified_path(assetId)`, never a URL,
filename match or browser-supplied path. Source hashes are rechecked after export;
the parent graph and assets are unchanged. The adapter calls the existing
`render_storyboard`; that engine compiles/composites layers, mixes audio, normalizes
it and performs the existing final technical QC. Full file-bound QC accompanies
the artifact for Backend's independent verification. Export is **pending Core
acceptance**, not a claim that edited copy/content is correct.

Implemented: visible layer order, source image/video transforms and rotation,
exact source/timeline frame offsets, explicit looping, ordinary source exhaustion
rejection, shapes, file-backed exact text, timed original/music/voice tracks,
multiple beds, trims/loops/fades/ducking, configured loudness and exact frames.
The visual-copy fingerprint covers the native graph and font. All subprocesses
use the existing renderer bounds, clipped to the remaining Backend job allowance.
Cancellation is checked before rendering and before returning; A's supervisor
owns interruption during a process.

Explicit limitations: visible semantic/mask layers, frozen-tail padding, rotated
text, text requiring Canvas horizontal compression, nonzero volume below -60 dB,
and delivery overrides differing from the saved canvas are rejected. Server font
is required for text. Browser/renderer glyph metrics and font-weight parity are
not certified; FE-023/029 remain partial. Intermediate surfaces are bounded to
4096 pixels per dimension / 8 million pixels. No unsupported layer is silently
flattened or omitted. Semantic support needs source-bound mask transport rather
than pretending that a box is an alpha mask.

`rendering/tests/test_editor_adapter.py` verifies actual local pixels at exact
start/end frames, loop/source mapping, exact `$4,000` copy, normalized audio,
hashes, parent immutability and invalid/cancelled inputs. It also runs the real
Backend worker and Store through native composition and file-bound QC. It does
not patch the public capability gate. The complete checkpoint's targeted suite
passed 116 tests in 171.82 seconds (zero failures/skips/deselections).

**Agent A integration action:** after reviewing this exact checkpoint, register
`rendering.editor_adapter:compose` in A-owned `VERIFIED_NATIVE_COMPOSITORS` and
configure `compositor_callable` plus the approved server font. Until then the
public API correctly returns `native_export_unavailable` /
`compositor_not_verified`. B does not modify or bypass the allowlist. Browser
production export must use this Backend job path; the legacy local editor's
PNG-upload export is not a substitute for native capability readiness.
