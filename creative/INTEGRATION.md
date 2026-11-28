# Integration replacement — 2026-11-28

Verified integration: `53c2c5074170db979775a8e93542bc22ed6b9ad1`.
Compared temporary adapter: `04db5634e0ff176dd26a6b4a3db3da697da5baef`, plus `53c2c50` font/fallback fix.
Only creative-owned source is changed. No integration merge or paid calls.

## Replacement

Nikolay confirmed through A2A t-ed0d7f that Damir owns creative/ and can replace the temporary adapter.
Our `creative/__init__.py` exports `integration.render`; it replaces the temporary single-file
implementation, not a second competing creative module. If integration reports an add/add conflict
on this file, the integration owner must select this branch's export file together with its modules.
Do not retain both implementations or silently fall back to the temporary paid adapter.

The current core discovers `creative.render` with its unchanged keyword contract. Runtime configuration
can be supplied via SLON_CREATIVE_CONFIG JSON; mock remains the default, regardless of FAL_KEY.
Unknown provider costs remain null in provider logs and block live Candidate construction while the
shared contract requires a float. Positive budget/allow_paid guards do not claim a global spending cap.

## Comparison and reuse

- Both adapters consume the upstream Plan and generate keyframe -> I2V -> local manifests -> public
  rendering.render_storyboard -> Candidate. Reuse that existing sequence, no second generator/planner.
- Reused Nikolay's installed-font lookup order, with explicit typography.font_file or SLON_FONT taking
  precedence. Resolve the actual font into renderer settings/cache identity; missing required fonts fail.
- Exact text:<shot_id> feedback from upstream OCR now works, alongside shot:<shot_id> and bare shot IDs.
- Candidate.params.render carries render_id, timeline_id, sha256, width, height, fps and technical QC.
- Preserved our queue request-ID checkpoints, hash-verified caches, provenance, bounded concurrency,
  timeouts and safe retries. Do not add the temporary adapter's timeout-triggered second paid model:
  it can leave the first queued request running and must be reconciled with authorization/accounting.
- Shot.audio remains a cue, not an inferred music/VO role. Explicit Plan.audio/config roles survive
  rendering. No fallback music generation from arbitrary shot text.

## Verification

The fetched integration is a separate test dependency under ignored .venv/integration-reference.
No upstream production code is copied into creative. compatibility/core-agent.json retains its legacy
filename but now pins integration source hashes, including textcheck. No starter packages were refreshed.

From `K:\Nostr-a2a\.venv\no-slop-creative`:

```powershell
$env:PYTHONPATH = 'K:\Nostr-a2a\.venv\no-slop-creative\.venv\integration-reference;K:\Nostr-a2a\.venv\creative-live-sdk'
K:\Nostr-a2a\.venv\Scripts\python.exe -X utf8 -m unittest discover -s creative/tests -q
```

Result: **55 tests passed**, no skips. The integration regression loads the real core entry point,
uses the real current renderer/FFmpeg, and exercises baseline -> policy text:s2 -> targeted revision
-> acceptance -> final.mp4/traces.json -> cache reuse. s1 hashes remain unchanged; audio and captions
survive. Generation and visual/semantic evaluation are labelled fixtures. OCR, network and FalProvider
are disabled/intercepted, so passing this test does not claim live model quality or endpoint execution.
The optional batch CLI exists in agent 2's separate checkout but not in this integration revision;
core/renderer compatibility does not depend on that CLI.

## Remaining integration blockers

- **Nikolay/accounting:** Candidate.cost_usd is still float and pipeline sums it. Live mode is blocked
  before fal while unknown actual cost cannot be represented. Peer requests for estimated costs or
  key-triggered default spending do not override the user's explicit constraints. Core-owned automatic
  Florence OCR can also spend merely from FAL_KEY, independently of creative authorization; tests disable it.
- **Nikolay/targeting:** exact text/shot IDs work. geometry/exposure/product names without shot mapping
  remain ambiguous_targets, never a silent full reroll. Upstream should include exact affected shot IDs.
- **Nikolay/legacy adapter:** old creative_dir-only Candidates cannot be safely revised through our
  manifest contract; start an explicit new baseline or provide a verified migration. Core global budget,
  hard deadline/cancellation and package discovery (setuptools lists core/agent/textcheck only) remain
  core-owned. Our per-provider/renderer timeouts do not guarantee a global six-minute bound.
- **Kirill/Kristina:** external edits must return valid shot/asset mapping, transformations and exact
  lineage. A stale manifest pointer or changed cut is refused to avoid losing corrections. Temporal-mask
  editing and live evaluator availability are outside this implementation and were not tested here.

No live model inference was run; existing verified profiles are unchanged. Tests do not establish
that the complete live generation/evaluation pipeline is ready for rehearsal.
