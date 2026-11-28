# Four starter handoffs — explicit configuration

Historical preparation checkpoint; no further package preparation is in progress. Current tests
and runtime compatibility are documented in INTEGRATION.md against integration 53c2c50. The earlier
core revision and generated package provenance below describe those existing artifacts, unchanged.

Owner: Damir / creative agent. Source changes are only in `creative/`.
Reviewed core-agent: `1f920da8d6c013dd26bd049bd539a4aa70e1dc69`.
`compatibility/core-agent.json` records normalized upstream hashes of schemas, modules, pipeline,
policy and planner. Core/agent/textcheck are separate test dependencies under ignored `.venv/core-current/`,
not copied into production creative or merged into this branch.

## Commands

From the creative worktree:

```powershell
$env:PYTHONPATH = 'K:\Nostr-a2a\.venv\no-slop-creative\.venv\core-current;K:\Nostr-a2a\.venv\creative-live-sdk;K:\no-slop-allowed'
& K:\Nostr-a2a\.venv\Scripts\python.exe -X utf8 -m creative prepare --config creative/fixtures/starter-preview.json --out creative/.work/starter-handoff
& K:\Nostr-a2a\.venv\Scripts\python.exe -X utf8 -m unittest discover -s creative/tests -v
```

Preparation invokes no renderer, LLM, brand scraper, OCR or paid model. It rejects provider=fal even
with paid authorization. Incidental FAL_KEY or ambient SLON_CREATIVE_CONFIG cannot enable paid work
in this explicitly configured preparation command. The original standalone creative CLI still works.
If the installed core source differs from the reviewed snapshot, preparation fails explicitly with
core_revision_unverified. Regular creative.render does not require source-hash equality.

Preview config settings (640×360, 30/1 fps, Arial, −16 LUFS, −1.5 dBTP) are labelled **offline test
settings**, not agreed final delivery requirements. Use an explicit installed font on other machines.
This command creates no final video; agent 2 owns batch rendering.

## Configuration

`config.load_config(path_or_dict)` validates:

| Fields | Behaviour |
|---|---|
| provider, profiles | mock default; endpoint role objects or a JSON path relative to config |
| kinds, seed | unique visual tasks image/video and explicit generation seed; no extra concept selection |
| concurrency, timeout_s, retries | bounded generation settings |
| render_timeout_s | renderer budget, not the global deadline |
| renderer.output | dimensions/FPS/fit; also generation dimensions; aspect must match Plan |
| renderer.typography | explicit font_file; relative font resolves against config |
| renderer.loudness | explicit target_lufs and true_peak_dbtp |
| audio_overrides | brief_id→explicit music/voiceover/ducking/on_missing, optional * default |
| audio_fixture, profile_label | provenance of added test audio and preview/delivery designation |
| allow_paid, budget_usd | authorization guards, not a completed global financial controller |

Unknown fields, invalid limits, missing fonts and credential fields are refused. FAL_KEY is read
only from the environment; its value never enters the resolved configuration or artifacts.
Relative profiles, font and config-owned audio URI paths resolve against the config directory.

Existing core callers can set SLON_CREATIVE_CONFIG to the config path, or pass
`await creative.render(..., config=config_path)`. Explicit invocation keywords override config.
The original Plan is not mutated. Effective generation seed/output/audio are recorded separately.
The supplied concept is not reselected; renderer output is checked against Plan aspect.

## Plans, audio and provenance

A supplied Plan is preferred from `--plans-dir/<brief_id>.json` or a unique saved Plan in repository
plans/ or outputs/<brief_id>/plan.json. Different conflicting Plans or wrong brief IDs are blockers.
Otherwise preparation calls **Nikolay's** agent.planner.plan(offline=True, seed=...). Its original
template Plan is saved/reused on repeat, retaining plan_id and cache keys. It is never called an
LLM-selected concept, and no brand URL is fetched.

Audio overrides use the existing handoff contract in HANDOFF.md. VO prompt is the exact text,
with explicit start_s and optional shot_id. Shot.audio is retained as a cue, not interpreted as
a music/VO role. Missing roles generate a warning, no guessed audio. Config-added mock roles
produce tones, never real speech/music. Original source Plan and effective Plan are both saved.
on_screen_text passes unchanged to renderer; AI prompts leave typography to post-production.

## Packet layout

`creative/.work/starter-handoff/` contains core-compatibility.json, config.resolved.json,
handoff-index.json, preparation-report.json, validation-report.json (delivery check), and:

- 01-ep-133/
- 02-nike/
- 03-minor-figures/
- 04-granola/

Each packet contains original brief.md, brief.json, plan.source.json, effective plan.json,
storyboard.json, assets.json, generation-trace.json, provenance.json and media/.
Source hashes, template/team-plan origin and config provenance are explicit. All 40 generated
media files are fixtures. Asset URIs are manifest-relative; SHA-256 and observed metadata are checked.
Repeated unchanged preparation reuses saved Plans and prepared media. Use one writer per output directory.

## Agent 2 boundary

handoff-index.json is a **creative-owned input index**, kind=creative.handoff, schema_version=0.1,
with jobs[]. Ready rows include job_id, status, storyboard_path, assets_path, separate recommended
out_dir, timeout_s, explicit output/typography/loudness and provenance_path. Failed rows have status=blocked
and a stable error code. Ready means available inputs, not quality acceptance. Paths are local absolute
paths for this machine; media URIs stay relative.

Agent 2's newly available rendering.batch accepts jobs[]. The data-only adapter writes
renderer-jobs.json containing ready jobs and only its documented keys. No competing executor is
implemented. Tests exercise the real load_jobs/run_job input validation with encoding replaced by
an explicitly failing fixture boundary, proving all four jobs reach the renderer with their settings.
Agent 2 can run its existing CLI (not executed during creative preparation):

```powershell
python -m rendering batch --jobs creative/.work/starter-handoff/renderer-jobs.json --report creative/.work/starter-handoff/batch-report.json
```

Output folders must be empty; the renderer intentionally refuses to overwrite earlier renders.

## Profile verification

profiles/fal_verified.json separately records schema_verified=true, live_tested=false and
pricing_verified=false for every role, official source links and API required-field lists.
FLUX schnell, Wan 2.2 5B I2V, Stable Audio and Kokoro schemas were rechecked. No new model, inference,
pricing or account entitlement was tested. Schema verification does not authorize budget spending.

## Exact owner blockers

**Nikolay:** Candidate.cost_usd remains float, while actual fal cost can be unknown. Agree nullable
accounting and adapt sum(candidate.cost_usd); ToolCall's nullable field alone is insufficient.
budget_usd is not a global cap. Current policy can emit geometry/exposure/product labels instead
of shot IDs; a regression reproduces targets=['geometry'] → ambiguous_targets. Supply explicit
shot identity/mapping instead of forcing a full reroll. Forward structured audio roles/runtime config.
Global deadline, unavailable-evaluator gates, the disabled coverage gate and final acceptance remain
core-owned. Current setuptools packages include core/agent/textcheck only: shared deployment must
include integration packages. No core policy/schema/packaging file was changed.

**Kirill:** External edits must retain a valid creative manifest plus shot mapping and declare
transformed assets. Keeping an old pointer is insufficient if the cut changed. The adapter refuses
parents lacking valid mapping, avoiding silent loss of vision corrections. Supply affected shot IDs
and coordinate reframe transforms with semantic masks.

**Kristina:** Agree the versioned temporal video-edit wrapper contract: mask polarity, tracking,
frame/FPS alignment, returned assets, actual cost and tool calls. Image inpaint does not imply video
compatibility. Preservation evidence must reference exact candidate/asset identities, retaining
source manifests/transforms through edits. Live SAM/VOID needs separately authorized access/budget;
this task made no such calls.

Tests cover preserved functionality, current core discovery/loop, targeted revisions, explicit config,
four packets, hashes, saved Plan/cache reuse and supplied-plan precedence. Offline core-loop tests
disable optional live OCR and clearly label fixture evaluators. No push, merge or automatic messages.
