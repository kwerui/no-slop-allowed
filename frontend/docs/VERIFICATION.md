# Verification / 28 November 2026

## Automated checks

- **11/11 contract tests passed** with Node's built-in test runner.
- **5/5 browser scenarios passed** in the existing Microsoft Edge installation,
  driven by Playwright. The responsive scenario repeats at 1440, 390 and 320 px.
- Static production build passed. Runtime has zero package dependencies.

Contract coverage includes the real renderer compiler's output shape, unmodified
repository fixtures, cross-candidate report isolation, trace transaction failures,
missing metrics, invalid numeric inputs, QC/acceptance separation, absent final
candidate IDs, ambiguous media filenames and rational frame timing.

Browser coverage includes the four stages, local brief persistence/export,
light/dark/system themes including live OS updates, reduced motion, dialog focus
return, malformed JSON, partial imports, sample disclosure, lineage selection,
completed and nonaccepted states, report download, actual media decoding/playback,
parent comparison, static mask display, MP4 download and technical QC inspection.
No external requests occurred during the linked-media scenario.

## Visual inspection

Inspected rendered desktop composer and refinement views, mobile light/dark
composer views, and their layout against the supplied ZALU references. Screenshots
are captured at settled states with animations disabled for capture only; normal
product motion remains enabled unless the OS requests reduced motion.

| View | Evidence |
|---|---|
| Desktop composer | [1440 px light](screenshots/1440-describe-light.png) |
| Mobile composer | [390 px dark](screenshots/390-describe-dark.png) |
| Create | [1440 px light](screenshots/1440-create-light.png) |
| Refine | [1440 px light](screenshots/1440-refine-light.png) |
| Deliver | [390 px light](screenshots/390-deliver-light.png) |
| Minimum width | [320 px composer](screenshots/320-describe-light.png) |

All three tested widths passed the browser check for horizontal overflow.
Additional screenshots include expanded dark refinement and a completed import
scenario. **`completed-import.png` uses a synthetic browser-test Decision to
exercise acceptance layout; it is not evidence of a real accepted generation.**
Production sample mode uses only the unmodified repository fixture reports and
contains no fabricated successful revision or video.

## Limits

No live generation endpoint exists in the reviewed branches, so create-job,
streaming generation, server rollback and end-to-end autonomous generation were
not exercised or claimed. QC linkage to a specific candidate remains unverified
and is labelled accordingly. Static mask display does not claim frame alignment.
This is not a comprehensive assistive-technology audit; keyboard dialog behavior,
visible focus and native controls were checked in Edge.
