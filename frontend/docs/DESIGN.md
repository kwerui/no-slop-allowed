# UNFLAT / Consumer simplification

The interface serves two intentions: describe a video and receive a video.
The user does not need to understand the generation pipeline.

## Composer

A quiet wordmark, one question, one text field, optional references and one
primary action. No stage navigation, suggestion chips, decorative eyebrow,
settings panel, source badge, footer slogan or sample-mode controls.

The optional format, duration and product URL live in one collapsed disclosure.
No controls for importing JSON, inspecting reports or selecting candidate IDs
are rendered, including in hidden menus.

While creation is unavailable, **Save idea** is a real local action with a simple
confirmation. When a host connects a real creator, the same button becomes
**Create video**. Working state exists only during that actual operation.
Failures use one short sentence and preserve the idea.

## Result

The video takes the full content width. Two actions remain: **Download video**
and **New idea**. No scores, QC gates, traces, costs, revision counts, policies,
mask controls, timelines or developer explanations appear. Missing media gets
a plain-language message instead of file paths or an import workflow.

## Visual system

Neutral near-white / forest-dark canvas, system sans-serif and a restrained green
primary action. The composer is 680 px maximum; results are 880 px maximum.
Mobile uses 16 px side margins and the same composition. Main controls have
44 px targets. Only optional settings use a secondary surface.

Appearance follows the device without another control. Focus is visible, labels
are explicit, native video controls remain available and reduced motion is
respected. Shared base values are recorded in `design/tokens.json`.

The original ZALU references remain relevant for whitespace, typography,
semantic colors and organic timing. Reference screenshots are retained in
`docs/references/`; current product captures are in `docs/screenshots/`.

## Review

- The first screen communicates its purpose with one question and one action.
- Engineering controls were removed from the experience, rather than moved into
  another user-facing panel.
- The result focuses on watching and saving the film.
- There is no fabricated progress or successful generation.
