# Media fixture provenance

`original.mp4` and `edited.mp4` are the actual small semantic-demo artifacts from
`kwerui/no-slop-allowed`, branch `feature/semantic-editing`, commit
`2b6efc7b18c59f14bc748333ecffb663eb865cbf`, under `outputs/semantic-demo/`.

Used only to test browser decoding, local comparison and byte-preserving download.
The browser tests construct clearly test-only Candidate/Decision payloads to exercise
states; those payloads are not production samples and do not certify these videos.
The one-pixel mask is a test fixture, not a product segmentation result.

`renderer-timeline.json` was produced by the existing local renderer's actual
`compile_timeline(BASE_SB, report(*BASE_ASSETS))`, importing its existing
`rendering.tests.test_timeline` inputs without editing backend code. It tests the
real `video_track` output contract; it is not a generated promotional film.
