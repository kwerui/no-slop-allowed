# Bounded shot execution through the existing Gateway

Independent shots overlap under `max_parallel_shots` (default 2, integer 1–4),
supplied explicitly or through the existing creative configuration. This bounds
active shot work; it does not replace Gateway provider concurrency, financial
admission, request accounting or the authoritative run/stage deadline.

Each shot retains its own accepted-keyframe → motion dependency. Motion receives
that shot's keyframe and current hash-bound evaluation; another shot's PASS cannot
authorize it. Currently all source references are immutable approved inputs.
Unsupported cross-shot generated-input `depends_on` bindings are explicitly blocked
rather than ignored or guessed. No second scheduler or dependency schema is introduced.

Tasks return results in plan order. Cache updates are serialized and atomically
published, so concurrent completed stages are not lost. Asset filenames use stable
shot/stage/endpoint/request identity, never the changing directory file count.
Failure/cancellation cancels and awaits sibling tasks through the existing Gateway;
unknown provider outcomes retain Core's reservations and are not resubmitted.
Completed artifacts may remain cached for an explicitly admitted subsequent run.

The regression fixture uses two fake image requests and one video concurrency slot.
It verifies actual overlap, own-shot keyframe admission, ordered output and all four
cache entries. Separate tests exercise failure cleanup and invalid concurrency values,
and existing Core tests check the shared budget/concurrency policies. The actual
offline flower pilot and local repair/render tests also run through this path.
Fake-provider overlap is not evidence of model action, identity or creative quality.
