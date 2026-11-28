# Integration replacement — 2026-11-28

Verified integration/base: `d5626a7ccc49744140aa979530de5874c765f208`.
Compared temporary adapter: `04db5634e0ff176dd26a6b4a3db3da697da5baef`, plus `53c2c50` font/fallback fix.
Only creative-owned source is changed. No integration merge or paid calls.

## Replacement

Damir explicitly authorized Creative ownership and replacement. A2A messages came from Nikolay's
agent; they are not evidence of Nikolay's personal approval. The agent subsequently disputed the
earlier confirmation attribution, so no human approval is claimed here.
Our `creative/__init__.py` exports `integration.render`; it replaces the temporary single-file
implementation, not a second competing creative module. This branch is now rebased onto d5626a7;
the add/add conflict on this file is resolved in this branch, with only our export/implementation kept.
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

Regressions executed on integration 46dcffd. The final rebase to d5626a7 adds only upstream
Vision sampling/physics changes: Git confirms Core, agent, textcheck, Rendering and Creative code
are identical to the tested versions. Those regressions were not redundantly rerun; no claim is
made about live Vision evaluation.


The branch contains the actual upstream Core and Rendering inherited unchanged from integration.
Tests load these modules directly, not the old .venv core snapshots. No upstream production code is
copied into creative. compatibility/core-agent.json retains its legacy filename and pins integration
source hashes, including textcheck. No starter handoff packages were refreshed.

From `K:\Nostr-a2a\.venv\no-slop-creative`:

```powershell
$env:PYTHONPATH = 'K:\Nostr-a2a\.venv\creative-live-sdk'
K:\Nostr-a2a\.venv\Scripts\python.exe -X utf8 -m unittest discover -s creative/tests -q
```

Result: **61 Creative tests passed**, no skips. **73 Rendering tests passed**, no skips. Results are also recorded in
compatibility/regression.json. Core/textcheck pytest: **15 passed, 2 skipped, 7 failed**.
The skipped tests require live OCR. All seven failures are in unchanged core.modules.stub_render:
Windows FFmpeg crashes with exit
3221225477 when drawtext has no font_file. Explicit Fontconfig setup did not fix it; the same
minimal FFmpeg call reproduces outside Core. Our real font-selected Creative rendering passes.
This upstream failure is reported to Nikolay; the overall Core suite is not claimed green.
The integration regression loads the real core entry point,
uses the real current renderer/FFmpeg, and exercises baseline -> policy text:s2 -> targeted revision
-> acceptance -> final.mp4/traces.json -> cache reuse. s1 hashes remain unchanged; audio and captions
survive. Generation and visual/semantic evaluation are labelled fixtures. OCR, network and FalProvider
are disabled/intercepted, so passing this test does not claim live model quality or endpoint execution.
Rendering 0.3 and its batch CLI are now included in integration. Our data-only JSON projection is
tested against its real input validation; the runner remains owned by agent 2.

The actual CLI was also run offline on briefs/02-nike.md, with --offline-planner,
--stub vision,semantic and --max-rounds 0. It produced a real 12-second H.264/AAC final.mp4,
traces.json and technical QC under creative/.work/integration-p0-smoke/02-nike/. This uses
mock media and stub evaluators; its core decision is reject and the packaged result is best available
(not accepted), not live acceptance. Latest outputs are under creative/.work/integration-p0-latest/02-nike/.

## LTX and unattended live configuration

`config/live.json` is the complete unattended template, consumed through SLON_CREATIVE_CONFIG.
It explicitly sets provider=fal, image/video profiles, seed, bounded concurrency/retries/timeouts,
aspect-specific delivery sizes, 30/1 FPS, font discovery, -14 LUFS/-1 dBTP and an explicit instrumental
music role. No VO text is invented. Shot.audio cues remain preserved independently.

Primary video: fal-ai/ltx-video-13b-distilled/image-to-video. Official API schema checked:
https://fal.ai/models/fal-ai/ltx-video-13b-distilled/image-to-video/api
Prompt and image_url are required; output is video. The profile uses frame_rate, not Wan's
frames_per_second. Prompt expansion/detail pass are off. Schema verified; live/pricing unverified.
121 frames is an explicit local generation cap, not a claimed API limit. Longer shots use the existing
renderer freeze-tail policy. Choose profiles/fal_wan.json explicitly for the retained Wan alternative;
other endpoint profiles remain configurable through the same documented JSON interface. No automatic
second paid model is launched on timeout; queue checkpoints are retained for reconciliation/resume.

Check preparation without credentials, requests, prompts or output artifacts:

```powershell
python -m creative.preflight --config creative/config/live.json
```

It returns exit 2 with paid_disabled/cost_contract (and missing_key when absent) until blockers clear.
The committed template intentionally has allow_paid=false and budget_usd=null. It is not spending
authorization. Only after explicit approval, copy it to a local config, set allow_paid=true and the
exact approved positive budget_usd, retaining FAL_KEY only in the environment. Resolve Core cost/OCR
authorization first. Then the operator can run the existing agent entry point, without interaction:

```powershell
$env:SLON_CREATIVE_CONFIG = 'C:/absolute/path/to/approved-live.json'
python -m agent run briefs/02-nike.md --out outputs/live --budget-min 15
```

This command is documented, not executed with live settings. It uses the existing planner and
evaluation modules, which have their own dependencies, network access and authorization requirements.
There is no new batch runner. The budget field is an admission guard, not a global financial cap.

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
  The seven Windows core stub-render test failures described above also remain Core-owned.
- **Kirill/Kristina:** external edits must return valid shot/asset mapping, transformations and exact
  lineage. A stale manifest pointer or changed cut is refused to avoid losing corrections. Temporal-mask
  editing and live evaluator availability are outside this implementation and were not tested here.

No live model inference was run. LTX schema/payload were tested only with injected transport and
the official API documentation. Tests do not establish
that the complete live generation/evaluation pipeline is ready for rehearsal.
