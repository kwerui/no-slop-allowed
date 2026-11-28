# UNFLAT studio

A local, responsive frontend for **Describe → Create → Refine → Deliver**.
No runtime packages, API keys, remote fonts or external services are required.

```powershell
cd K:\no-slop-allowed\frontend
npm start
# Open http://127.0.0.1:4173
```

`npm run build` creates a static `dist/` directory for an existing host. No service
has been published. `npm start` works without installing development dependencies.

## What works

- Compose a brief with an optional product URL and requested aspect/duration;
  attach local references and export a CLI-compatible Markdown brief.
- Explore unmodified repository sample artifacts, explicitly labelled as fixtures.
- Import one or more Plan, Candidate, VisualReport, SemanticReport, Decision,
  `traces.json`, `timeline.json` and `qc_report.json` files. Trace lineage expands
  into candidates and reports; each report stays tied to its candidate ID.
- Link local MP4/WebM files, play videos, compare a candidate with its immediate
  parent, inspect observations, proposals, preservation and supplied static masks.
- Inspect revision lineage and the system's recorded final selection/rollback.
- Export the linked video unchanged and download supplied reports individually.
- Follow light/dark/system appearance, keyboard navigation and OS reduced motion.

Choose **Import run**, select JSON artifacts and their media together, or add them
in successive imports. Media links use the exact relative path, then a unique
basename. Duplicate basenames must be renamed to avoid ambiguous links. Assets
referenced by URLs are not fetched automatically. A relative `asset_uri` such as
`outputs/02-nike/work/cand-r0.mp4` links to an imported `cand-r0.mp4`.

Use `traces.json` for full-run lineage and final selection. Standalone artifacts
can still show partial results. Importing real files replaces a loaded sample;
it never combines sample measurements with an imported run. Reloading clears
media and reports, while the brief and appearance preference persist locally.

## Current boundary

The reviewed repository exposes a Python CLI and contracts, **no HTTP job API**.
The studio does not launch generation, poll jobs, apply corrections, restore a
server-side revision, transcode media or invent progress. Its primary action is
therefore **Prepare brief**. Export it and pass its path to the existing CLI, then
import the resulting output. References are retained only in this tab and are
listed by name in the brief; they are not embedded or uploaded.

Acceptance comes only from `Decision.verdict`. Technical QC is a separate imported
file report, with candidate linkage explicitly unverified. Missing values are
unavailable, never zero. Recorded candidate cost is not represented as total run
cost. Stub provenance in `traces.modules` is shown. An imported report is evidence
as supplied, not proof that its measurements came from real evaluators.

PNG/JPEG/WebP masks can be inspected as static artifacts. Temporal alignment is
not assumed. `.npy` masks need an image export from the semantic module.

## Development and verification

```powershell
npm test                   # Contract adapter tests; no installation needed
npm run build              # Static build; no installation needed
npm ci                     # Browser-test development dependencies only
npm run test:browser       # Existing Windows Edge, headless
```

For a different Chromium installation, set `BROWSER_PATH` to its executable before
running browser tests. The test suite starts/stops its own loopback preview server.
`PORT` overrides the normal preview's default 4173.

Architecture: `src/contracts.js` is the pure artifact adapter. `src/app.js` owns
the local state, reusable rendering primitives and stage compositions.
`src/styles.css` provides the shared token system and responsive behavior.

See [design system](docs/DESIGN.md), [contract audit](docs/CONTRACTS.md),
[motion specification](docs/MOTION.md) and [verification](docs/VERIFICATION.md).
