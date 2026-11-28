# Media fixture provenance

`original.mp4` and `edited.mp4` are the actual small semantic-demo artifacts from
`kwerui/no-slop-allowed`, branch `feature/semantic-editing`, commit
`2b6efc7b18c59f14bc748333ecffb663eb865cbf`, under `outputs/semantic-demo/`.

Used only to test browser decoding, local comparison and byte-preserving download.
The browser tests construct clearly test-only Candidate/Decision payloads to exercise
states; those payloads are not production samples and do not certify these videos.
The one-pixel mask is a test fixture, not a product segmentation result.

The editor additionally uses actual filmed footage from MDN:
https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4
It is test footage, never a default generated result. `product_masks.npy` is the
actual semantic-demo mask artifact at the same semantic commit. `background.mp4`
is an explicit one-second 96x64 red video at 12 fps, and `tone.wav` is a one-second
440 Hz tone. Both were made locally with FFmpeg solely for deterministic tests;
they are not live product footage, segmentation results or generated voiceover.

`renderer-timeline.json` was produced by the existing local renderer's actual
`compile_timeline(BASE_SB, report(*BASE_ASSETS))`, importing its existing
`rendering.tests.test_timeline` inputs without editing backend code. It tests the
real `video_track` output contract; it is not a generated promotional film.
