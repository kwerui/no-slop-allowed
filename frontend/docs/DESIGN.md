# UNFLAT / Organic Minimalism

## Intent

One calm workspace around the creation of a film. Describe starts with a central
composer. Create exposes the creative reasoning and shot sequence. Refine gives
the video most of the width and keeps evidence a disclosure away. Deliver follows
the system's final choice, even after the user inspects an ancestor in Refine.

The implementation is a functional artifact viewer and brief composer. Its layout
is ready for a future job transport, while its copy accurately describes what is
available today. There is no decorative simulated generation sequence.

## Reference study

Reviewed on 28 November 2026:

- [ZALU design v3](https://github.com/cprite/zalu/blob/main/frontend/docs/design-v3/DESIGN-V3.md):
  shared preferences, theme before paint, system updates, a single settings dialog.
- [Organic motion](https://github.com/cprite/zalu/blob/main/frontend/docs/motion-polish/ORGANIC-MOTION.md):
  150/220/320 ms, compositor animation, restrained press, authentic progress.
- [ZALU tokens](https://github.com/cprite/zalu/blob/main/design/tokens.json) and
  [global CSS](https://github.com/cprite/zalu/blob/main/frontend/src/app/globals.css):
  semantic colors, rem typography, neutral surfaces, reusable controls.
- Inspected the actual light desktop and dark mobile screenshots under
  `frontend/docs/design-v3/after/`; copies are in `docs/references/`.

Apple informs restrained hierarchy, readable type and deliberate state changes.
ChatGPT informs the centered task-first composer and progressive disclosure.
UNFLAT has its own graphite/forest palette and small three-stroke identity;
neither ZALU's blue branding nor another product's layout is copied.

## Foundations

The canonical implementation tokens live at the top of `src/styles.css`.
`design/tokens.json` records the same foundations for design handoff.

| Role | Light | Dark |
|---|---|---|
| Canvas | `#F8F9F7` | `#151A17` |
| Surface | `#FFFFFF` | `#1D2420` |
| Subtle surface | `#EDF0EB` | `#272F29` |
| Main text | `#232923` | `#EDF1E9` |
| Secondary text | `#4E594F` | `#C0C9BB` |
| Muted text | `#657064` | `#A5B19F` |
| Accent | `#304D3B` | `#C3D4B6` |
| Accent text | `#FFFFFF` | `#1B2A1C` |

System sans-serif avoids a remote font dependency. Headings use 500 weight and
modest negative tracking; body text is 16 px, composer text 17 px on desktop.
Controls are 14 px, secondary metadata 12–13 px, display headings 32–56 px.
Small uppercase eyebrows are nonessential context, never the only control label.
Spacing follows 4/8/12/16/24/32/48/64 px. Corner radii are 10/16/24 px;
fully rounded styling is reserved for segmented selection and small suggestion chips.
Controls have 44 px primary hit targets and visible keyboard focus.

## Reusable components

| Primitive | Purpose / states |
|---|---|
| `button`, `icon` | Primary, secondary, quiet, disabled, focus, press |
| Journey indicator | Four navigation stages, one shared spring selection |
| Composer | Empty, typing, URL validation, attached references, invalid brief |
| `heading` | One title, supporting copy, optional contextual control |
| `disclosure` | Native keyboard-accessible, collapsed by default |
| `preview`, `videoPlayer` | Empty, missing media, linked playback, decode error |
| `storyboard` | Ordered Plan shots and actual shot durations |
| `metric`, `evaluation` | Reported value or explicit missing measurement |
| `evidence`, `mask` | Defect severity, preservation, static mask availability |
| `revisions` | Local inspection, parent IDs, recorded system final choice |
| `technical`, `raw` | Secondary QC and JSON inspection/download |
| Settings dialog | Modal focus, Escape/outside dismissal, persistent theme |
| Notice/status | Working, success, validation error, partial import |

## Responsive behavior

- Desktop: 1120 px content maximum; 760 px composer; video uses about two thirds
  of the refinement row. Storyboard uses four columns.
- Below 1000 px: narrower margins and media/evidence gap.
- Below 700 px: video then insights, two-column metrics/storyboard, composer
  action on its own row, stacked comparison, compact header.
- At 320 px: format controls and navigation remain reachable without horizontal
  scrolling. Full text and browser zoom remain available; no truncation of evidence.

## State vocabulary

| State | Actual trigger | User sees |
|---|---|---|
| Empty | No artifacts loaded | Composer or stage-specific import guidance |
| Loading | Fetching sample or reading selected files | Reading artifacts; no percentage |
| Error | Invalid JSON/schema or undecodable video | Specific file/error and retry via import |
| Partial success | Some imports valid, others rejected | Successful files retained; failure details |
| Partial run | Candidate lacks report/media/final choice | Missing values and contextual next step |
| Refinement | Core `revise` | Recorded reasons and proposed corrections |
| Not accepted | Core `reject` | Explicit nonacceptance; export still possible |
| Completed | Core `accept` | Acceptance from core and available output evidence |
| Sample | Repository fixtures loaded | Persistent fixture disclosure; no invented media |
| Stubbed | Trace provenance names stub/mock/template modules | Warning that measurements are illustrative |

## Final product review

1. **Understandable without instructions:** Describe has one question, one
   composer and one primary action. Missing media has an actionable link. Each
   stage states what is available and what comes next.
2. **Unnecessary elements removed:** no persistent editor chrome, inspector rail,
   chart dashboard, fake thumbnails, duplicate download bar or empty alternatives
   cards. Technical details remain collapsed.
3. **Purposeful interactions:** selection tracks navigation, press confirms input,
   content reveals on stage changes, comparisons follow actual parent lineage.
   Missing capabilities are described at the point where they affect a decision.

Future generation transport should replace the brief handoff with a genuine
create-job action, stream real stage events, and update the same artifact state.
It should not introduce a second dashboard or a new primary navigation hierarchy.
