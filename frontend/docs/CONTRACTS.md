# Backend contract audit

> Internal engineering reference from the initial artifact viewer. The consumer
> simplification removes these controls from the product. The adapters and their
> validation remain internal; the old field-to-interface mapping below records
> the earlier viewer, not the current user experience. Current design: DESIGN.md.

Reviewed the actual UNFLAT repository rather than assuming an API from the brief.
At inspection, `main` contained the hackathon starter. Implementation lived in
the following branches; no existing frontend or HTTP job API was found there.

| Source | Inspected revision | Evidence |
|---|---|---|
| `core-agent` | `1f920da8d6c013dd26bd049bd539a4aa70e1dc69` | `core/schemas.py`, pipeline, trace writer, README, five JSON fixtures |
| `feature/semantic-editing` | `2b6efc7b18c59f14bc748333ecffb663eb865cbf` | File tree, actual semantic-demo media artifacts |
| `vision` | `5ca6a76fe8b25ee3449962020415a97346158880` | File tree; public shared contracts remain in core |
| local `rendering/` | Read on 2026-11-28 | README, timeline compiler, QC implementation, trace fragment writer |

Primary sources:
[core schemas](https://github.com/kwerui/no-slop-allowed/blob/core-agent/core/schemas.py),
[pipeline](https://github.com/kwerui/no-slop-allowed/blob/core-agent/core/pipeline.py),
[trace writer](https://github.com/kwerui/no-slop-allowed/blob/core-agent/core/trace.py),
[rendering](https://github.com/kwerui/no-slop-allowed/tree/damir/timeline-rendering/rendering).

## Field-to-interface mapping

| Artifact | Fields consumed | Presentation |
|---|---|---|
| Plan | `plan_id`, `brief_id`, `concept`, `format`, `style`, `aspect_ratio`, `duration_s`, `shots`, `alternatives` | Selected direction, player aspect, storyboard, alternatives disclosure |
| Candidate | `candidate_id`, `plan_id`, `brief_id`, `parent_id`, `round`, `asset_uri`, `duration_s`, `cost_usd` | Version, actual file link, immediate-parent comparison, per-candidate cost |
| VisualReport | `candidate_id`, `checks[].name/score/severity/evidence/region/confidence`, `suggested_edits` | Observations, confidence when supplied, proposed corrections; physics only if actually reported |
| SemanticReport | `candidate_id`, `brief_coverage`, `preservation[].element/score/status/evidence/mask_uri`, `engagement`, `notes` | Preservation, mask inspection, missing engagement handling |
| Decision | `candidate_id`, `decision_id`, `verdict`, `score`, `dimensions`, `gates`, `reasons`, `next_action`, `policy_version` | Acceptance, core quality, next step and gates; no local policy recreation |
| timeline.json | `fps`, `duration_ticks`, `video_track[].timeline_in/duration_ticks/shot_id`, `timeline_id` | Compact proportional timeline and rational frame-rate timing |
| qc_report.json | `technical_pass`, `decision`, `checks[].name/passed`, `note`; full raw payload retained | Technical file result, clearly separate from acceptance |
| traces.json | `steps[].outputs.plan`, `lineage[].candidate/visual/semantic/decision`, `modules`, `final`, `output_video`, `started_at`, `finished_at` | Stage evidence, lineage, final/rollback reason, elapsed run time |

Unknown fields survive intact in downloaded original JSON. Renderer trace fragments
with `stage` and `steps` can be inspected independently. The starter trace shape
without lineage can display steps but cannot manufacture reports or candidates.

## Integrity rules

- Validate shape, numeric ranges and required IDs before ingestion. Import failures
  identify the offending file. A trace with an invalid child fails atomically.
- A report is only displayed for its matching Candidate ID. A Plan is matched by
  Plan ID. Never merge a sample into an imported run.
- The server's `final.candidate_id` is authoritative for delivery. Unknown IDs are
  absent; do not silently substitute another candidate. Earlier candidates remain
  inspectable locally without changing the system's final selection.
- Technical QC is not creative quality. The file-level report has no required
  Candidate ID; therefore its linkage is explicitly unverified.
- Do not synthesize a visual aggregate if `Decision.dimensions.visual` is absent.
  Do not infer physics from geometry or engagement from brief coverage.
- Time is `finished_at - started_at` only when both values are valid and ordered.
  Candidate latency is not total generation time. Zero cost is valid; missing cost
  is unavailable. No estimated global cost or cumulative double counting.
- `modules` provenance warns about stub/mock/template sources. Imported data are
  shown as supplied; the viewer cannot independently certify evaluators.
- Local blob URLs only for media. No remote artifact URL fetching, shell commands,
  paid APIs or execution of imported content. Every imported string is escaped.
- Report JSON import limit is 20 MB per file. Reference attachments are 50 MB per
  file and stay local. Reference file names in exported briefs are not attachments.

## Coordinated integration still required

An owning backend module must provide a real create-job endpoint, job status/events,
artifact manifest and an explicit cancellation/rollback contract before those
controls can be enabled. Asset authorization and serving also belong to that API.
The frontend's adapter can ingest each delivered artifact without changing the
four-stage product journey. No existing creative, rendering, vision, semantic or
core implementation was modified for this work.
