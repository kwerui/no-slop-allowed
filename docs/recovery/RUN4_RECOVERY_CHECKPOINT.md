# Run4 recovery handover (2026-12-06), for Codex

Implementation is stopped. No tests, paid requests or runs were made after this point.

## Repository
- Worktree: `K:\Codex\Data\.codex\visualizations\2026\12\01\01a23202-16e9-7610-bd17-b4c6e1efc9dd\unflat-production-readiness\lv-recovery`
- Branch: `codex/unflat-lv-recovery`. It tracks `origin/codex/unflat-lv-recovery` at `https://github.com/kwerui/no-slop-allowed.git`.
- Python: `...\unflat-w0\venv\Scripts\python.exe`
- Evidence: `..\lv-recovery-evidence\` (v6-run3-replay, v7-run4-amendment, plus this file). A copy of this file is at `docs/recovery/RUN4_RECOVERY_CHECKPOINT.md`.
- Commits since `23a622b` (the OCR settling fix). Each was verified with targeted tests only; no full regression has run since `23a622b`.
  - `dce4822`: `shot_direction.delivery_windows` accepts `transition_in: "cut"`. This was the run3 crash. Fingerprinted, so the config was rebuilt.
  - `92e7668`: reconciliation records a provider-refused result (HTTP 499, `ProviderJobFailed`) as `failed`, with the cost kept at risk.
  - `817e188`: the HAPE compiler labels the motion camera ("Camera movement: …"). A camera defect on a locked camera restates the planned move in the motion text.
  - `0999bab`: settling waits, within the deadline, for the result of an `unknown` request that is still running. In-flight `submitted` requests are untouched.
  - `5106cd2`: `creative/shot_amendment.py`, a local shot amendment after recovery exhaustion. It adds one `same_intent_staging` alternative and/or changes a camera to static if every exhausted step failed the camera check. It recompiles with `to_plan` and refuses any change to other shots. One amendment per shot; the original is archived and every amendment recorded.
  - `3168f28`: HAPE judge requests send `reasoning: true`. Without it the router returned HTTP 422 "Reasoning is mandatory". The judge now works live.
  - The handover commit (this file).

## Config
- `K:\unflat-production\louis-vuitton-v3\config\creative-production.json`: sha `a41e2c75…`, evaluator fingerprint `9666c7d7…`.
- Run4's resume binding pins this config sha, along with the brief sha, `references.json` sha `a5338d95…` and duration 18.

## Run4 (`K:\unflat-production\louis-vuitton-v3\run4`, run_id `run_5386dcc290e7`, plan `plan_3c77f1c04f90`)
- **Plan:** `louis-vuitton/plan-checkpoint.json` is amended. The original is `plan-checkpoint.before-amendment-1.json`. The record is in `creative_planning.shot_amendments`, and the input is `lv-recovery-evidence/v7-run4-amendment/amendments.json`.
  - a_s0: camera changed from "slow push in" to static, plus the alternative "slow-steady-stitch".
  - a_s1: the alternative "full-upright-swing".
- **Shots:**
  - a_s0: 4 s macro, needle and thread.
  - a_s1: 4 s, trunk lid opens.
  - a_s2: 6 s, woman walks along the Seine.
  - a_s3: 4 s title card.
- **Provider journal:** `.provider-journal.jsonl` holds 186 attempts, all `succeeded` or `failed`; none are `unknown`. Responses are saved in `.provider-journal.jsonl.responses/`. Motion and keyframe logical IDs are deterministic, so a resume replays the saved answers for free.
- **Cumulative estimated spend** (journal estimates; no confirmed costs reported): **$19.83**.

  | Item | Requests | Cost |
  |---|---|---|
  | Planning | 3 | $2.10 |
  | Keyframes | 5 | $0.30 |
  | Veo motion | 19 | $16.40 |
  | VLM | 28 | $0.48 |
  | OCR | 6 | $0.03 |
  | HAPE judge | 4 | $0.52 |
  | Uploads | 121 | $0 |

  The run cap is $79.96.
- **Accepted assets** (work dir `louis-vuitton/work/run_5386dcc290e7/creative-af8ddcc85b9ecab50fed/`):
  - Keyframes: a_s0 `d6e47af9…` (original) and `90adbdfd…` (after the static-camera amendment); a_s1 `6b34ab0c…`; a_s2 `f63172a7…`.
  - a_s2 motion: `433d1505…` (`844c2d63….mp4`, an earlier resume) and `5edb805e…` (`abc0e7fc….mp4`, the latest resume, recovered by fresh sample).

## Failed shot evidence (latest resume)
- **a_s0:** 8 Veo samples have failed: 6 with the push-in, then 1 with the static ladder plus the restage. Restaging is once-only. On the last restage (`98b78ee3`):
  - camera PASS (static);
  - action FAIL ("no subject motion", residual p90 max 1.12 px);
  - end_state FAIL (the VLM says the thread trails sideways and is never pulled taut).

  The receipt is `asset-recovery-a_s0-motion.json` (exhausted), and the rejected assets are in the `rejected-asset_*.json` files. Conclusion: Veo can't do this action and ending, so only an action or ending amendment, which needs the user's approval, can recover it.
- **a_s1:** the ladder was exhausted, then the restage ran (`creative.motion:a_s1:resample:3c89b5cb…`). It failed `temporal:single_take@a_s1` and deformation. Earlier samples failed end_state, with the lid stopping at about 70–80° instead of fully open.
- **a_s2:** the clip was accepted (fresh sample), then the run crashed with `KeyError: 'source_in_s'`.
  - **Suspected location:** `creative/production.py:1686`. In the cache-reuse path, `next(c for c in report.checks if ':usable_interval@' in c.check_id)` can pick `end_state:usable_interval@…` (written by `measure_ending`, with no `source_in_s`) before `action:usable_interval@…`. Select `action:usable_interval@{shot}` explicitly. Also check line 610, which reads `measured.observed['source_in_s']`.
  - Unconfirmed: no traceback was captured. Reproduce offline with a cached a_s2 report.
- **a_s3:** not started.

## Remaining blockers
1. **The a_s2 KeyError fix requires editing `creative/production.py`, which is evaluator-fingerprinted.** The config must be rebuilt with `python -m creative.experiments.production_config --assets K:/unflat-production/north-pier-live/assets --out <config dir>`. The config sha then changes, so run4's `--resume` is refused ("Resume requires the original brief and admitted production configuration").
2. **Config migration needed to keep run4's work.** Run4 needs an audited way to re-link its resume to the rebuilt config. One approach is a recorded binding migration that keeps run_id, plan_id and the journal, so motion and keyframe logical IDs (fingerprint of root name, shot, stage, endpoint, args) still replay for free. Root name = `creative-` + fingerprint of `[plan_id, parent, feedback]`, which is unchanged. Without it, the alternative is a fresh run.
3. **a_s0 needs an action/end_state amendment**, which the user must approve; `shot_amendment.py` deliberately forbids it today. Example: a hand smoothing the finished stitched seam, keeping the "made by hand" opening purpose.
4. **a_s1 is unresolved** after its restage (single take, deformation).
5. The judge cap is 1200 output tokens with mandatory reasoning. It worked on this run, but it could truncate on longer prompts.

## Resume command (valid only while the config and code fingerprint are unchanged; FAL_KEY is set by the user)
```powershell
Set-Location "K:\Codex\Data\.codex\visualizations\2026\12\01\01a23202-16e9-7610-bd17-b4c6e1efc9dd\unflat-production-readiness\lv-recovery"; $env:SLON_CREATIVE_CONFIG='K:\unflat-production\louis-vuitton-v3\config\creative-production.json'; $env:SLON_MAX_SPEND_USD='79.96'; $env:SLON_MAX_REQUESTS='6000'; $env:SLON_MAX_CALL_USD='3.20'; $env:SLON_PLANNING_MODEL='anthropic/claude-sonnet-5.5'; $env:SLON_UPLOADS_AUTHORIZED='1'; $env:SLON_PAID_AUTHORIZED='1'; & "K:\Codex\Data\.codex\visualizations\2026\12\01\01a23202-16e9-7610-bd17-b4c6e1efc9dd\unflat-w0\venv\Scripts\python.exe" -m agent run briefs/hidden/louis-vuitton.md --references K:\unflat-production\louis-vuitton-p0\references.json --duration 18 --hape --candidates 1 --max-rounds 2 --budget-min 90 --out K:\unflat-production\louis-vuitton-v3\run4 --planning-model anthropic/claude-sonnet-5.5 --authorize-paid --authorize-uploads --max-spend-usd 79.96 --max-call-usd 3.20 --max-requests 6000 --resume
```

## Constraints
- Never print FAL_KEY.
- No paid calls without approval.
- No force-push, and no merge to main.
- Targeted tests only; a full regression needs approval.
- Never weaken validators.
- Keep artifacts on K:.
