# Temporal choreography: integration notes, limitations and evidence

Branch `claude/unflat-temporal-choreography`, which is based on the lead checkpoint `8f06106`.

UNFLAT adverts can now plan, generate and evaluate a shot whose single action unfolds over time, instead of a
static frame, a repeated camera move or an arbitrary cut. Everything below runs through the existing pipeline:

Creative planner → HAPE → generation → existing evaluation → dynamic editing → final render → progression report

No new planner, editor, repair engine, model or provider call was added.

## Upstream sources (copied, then adapted)

Both repositories are recorded in `docs/research/hape/UPSTREAM_LOCK.json` as `U09` and `U10`. The lock records
their licences, the source line ranges and the git-blob hashes.

| Upstream | Pinned commit | Verbatim copy | Adapted in |
|---|---|---|---|
| jingw193/TempAct (Apache-2.0) | `83096848b86fd58fb7b9fc0ac7ebf6e42391524d` | `creative/prompt_engine/vendor/tempact_prompts.py` + `LICENSE-TempAct.txt` | `creative/prompt_engine/temporal_templates.py` |
| PRIS-CV/VGIF-SCORE (Apache-2.0) | `86a76525eeb2087097f4dd829edff114e69456ce` | `core/vendor/vgif_dependency.py` + `LICENSE-VGIF-Score.txt` | `core/temporal_dependency.py` |

What was copied from each:

- **TempAct**
  - `PE_detail_instruction_prompt` and `PE_global_instruction_prompt`, from `causal_pipeline.py` lines 584–741.
  - The `_build_judge_single_promptv3` criteria.
  - The clipwise and framewise evidence prompts.
  - Not copied: model loading, the inference loops, the repeated-prompt fallback, reward scoring, API clients and
    frame padding.
- **VGIF**
  - `build_dependency_rounds`, `extract_dependency_ids`, `evaluate_dependency_expression` and
    `evaluate_predictions`.
  - The four relevant `tests/test_dependency.py` cases. They run unchanged against the verbatim copy and in adapted
    form against UNFLAT's version.

The adaptations are documented in each module's docstring. The main ones:

- **VGIF:**
  - Results use PASS, FAIL and NOT_VERIFIED with Kleene logic.
  - A missing observation counts as NOT_VERIFIED, not FAIL.
  - Strict validation rejects unknown IDs, duplicate IDs, malformed expressions, self-reference and cycles.
- **TempAct:**
  - The photoreal descriptor rules (detail rules 10, 11 and 16, and global objective 5) are excluded. Stage wording
    follows the selected art direction (`style_clause`), so illustrated and surreal adverts are not pushed toward
    photorealism.
  - "Split evenly" is excluded. Stage boundaries are motivated by the plan.

## How it flows

1. **Planning.** A concept shot may carry an optional `action_stages` list (`creative/action_stages.py`):
   - 2–3 stages of the shot's one declared action or camera reveal.
   - Fields: `stage_id`, `start_s`, `end_s`, `event`, optional `start_state`, `end_state`, `subject_ids`,
     `depends_on` (a VGIF expression over earlier stages) and `hold_reason`.

   The existing `validate_concept` checks:
   - IDs, order and overlap;
   - dependency validity, including that each dependency starts earlier;
   - the multi-event wording check on every stage;
   - label-like or near-identical stages (TempAct judge criteria, checked deterministically);
   - no planned interval longer than 1.5 s without a stage. A deliberate hold must be its own stage with
     `hold_reason`.

   The existing rules are untouched: at most one `subject_actions` item, complexity 1–2, and capability
   qualification. The planner prompt gains the stage contract (`temporal_templates.planner_contract`). Repairs to
   the stage fields are mapped in `agent/planner.SHOT_ISSUE_FIELDS`.
2. **HAPE.**
   - `to_plan` carries the stages unchanged into `creative_planning['shots']`.
   - `structure_prompt` turns them into the existing `TemporalSegment` records for the motion stage.
     `TemporalSegment` gains `depends_on` and `hold_reason`, both defaulting to "". `PromptVersion` validates the
     segment graph.
   - The existing compiler emits "Intended shot interval a to b seconds: …" (`temporal_mode` "soft", advisory).
   - `expand_prompt` adds the fixed stages and the adapted TempAct rules to the expansion payload, but only for staged
     shots. Unstaged payloads, and therefore replay identity, are unchanged.
3. **Evaluation.**
   - `clip_checks.temporal_checks` adds one `event:{shot}:{stage}` question per stage to the existing single
     `inspect_frames` request: the same 6 frames, no new calls or uploads.
   - `GatewayVLM.inspect_frames` parses `frame_range` into an observed interval.
   - `core/temporal_events.py` then adds:
     - `temporal:dependency@{shot}`, using the VGIF-adapted three-valued logic;
     - `temporal:order@{shot}`, built from the observed start times. A passing dependency check does not prove
       order.

   Missing or ambiguous evidence gives NOT_VERIFIED.
4. **Final render.**
   - `creative/progression_report.py` decodes the actual final render and measures progression
     (`core/progression.py`). It maps every planned stage through the actual `render/timeline.json`:
     - the original-plan interval;
     - the observed clip interval;
     - the effective output interval after trims, transitions and frozen tails;
     - whether the stage was trimmed.
   - It writes `render/progression.json` and `render/progression.md` and adds `params['progression']`.
   - `progression` is registered as a measurement parameter, so it is never inherited by a child candidate.

## Progression rule (decoded frames)

The default limit is 1.5 s without meaningful progression. Each 12 fps proxy frame is compared with the frame
0.5 s earlier.

**How the comparison works**
- **Camera alignment.** A similarity transform is fitted from LK tracks with RANSAC.
- **Gain compensation.** This removes flicker and exposure drift.
- **Changed area.** The fraction of changed pixels is measured after a 3×3 opening. This captures subject action,
  object state, animation and new information.
- **Sustained camera moves.** A camera move counts only if, over a centred 1.5 s window, its net path is at least
  half of its total path. This excludes repetitive zoom and shake.
- **Cuts.** A cut at a planned timeline boundary counts as motivated when the decoded frames show a change spike
  there. Unplanned cuts are not counted.

**What is reported**
- the longest interval without verified progression;
- confirmed dead zones, where every frame in the run is labelled none;
- uncertain intervals, listed separately;
- justified holds, mapped from `hold_reason` stages onto output time.

**States**
- FAIL: a confirmed dead zone exists.
- PASS: the longest gap is within the limit.
- NOT_VERIFIED: otherwise.

Audio is never decoded, so music cannot count as progression.

## Verification

Results are in `logs/temporal_*.txt`. Final run at `5265be2` plus these docs: the full suite gave **1174 passed, 2 skipped** (12.5 min). The upstream VGIF `tests/test_dependency.py` at `86a76525` gave **5 passed** in its own checkout.

**Decoded-video evidence** (`tests/test_progression_decoded.py`, synthetic H.264 footage)
1. A static scene with music fails with a 0–4 s dead zone.
2. A static camera with meaningful subject action passes with no cut, and the measured camera motion is static.
3. Three stages of one action pass.
5. A missing intermediate stage gives a confirmed 1.5–3.5 s dead zone, and its uncertain edge is reported
   separately.
6. Repetitive zoom plus flicker: no frame is credited, and the clip fails.
7. A 2 s hold fails without a reason and passes when the plan justifies it.
8. Retimed footage: events map from clip time to the actual output time, and partially trimmed events are flagged.
   The planned boundary is credited as a motivated cut; the same soft scene change without a boundary is not.

**Mocked-evaluator plumbing** (`tests/test_temporal_events_mocked.py`; every semantic answer is scripted)
- 3: Correct order: the dependency and order checks pass.
- 4: Correct actions in the wrong order: the dependency check passes and the order check fails.
- 5: Missing intermediate stage: the dependency check fails and the order is NOT_VERIFIED.
- Ambiguous or unlocated evidence gives NOT_VERIFIED.
- Event answers require a `frame_range`.
- `temporal_checks` puts every stage question into one request, on real decoded footage.

**Other tests**
- Planning and HAPE: `tests/test_action_stages.py`.
- Dependencies: `tests/test_temporal_dependency.py`, plus the upstream suite in its own checkout.

## Production rehearsal: before and after

Both arms used the offline LV production rehearsal through the full production pipeline (planner, HAPE, fixture
generation, evaluation, rhythm editing, final render), with the same re-bound fixture config. There were no
provider calls and no uploads. The reports are in `logs/rehearsal-{before,after}-progression.md` and the run logs
in `logs/rehearsal-{before,after}.txt`. The 30 s renders stay outside the repository, under
`K:/no-slop-wt/.tmp/temporal/rehearsal-*/louis-vuitton/final.mp4`.

| | before (no stages) | after (`--temporal-stages`) |
|---|---|---|
| Production decision | ACCEPTED, score 0.817, 1 round | ACCEPTED, score 0.816, 1 round |
| Progression state | **FAIL** | **NOT_VERIFIED** |
| Confirmed dead zones | 24.5–30.0 s (5.5 s, end card s4) | none |
| Longest interval without verified progression | 7.5 s (0–7.5 s) | 4.0 s (3.5–7.5 s) |
| Uncertain intervals | 3 (7.0–7.5 s each) | 3 (4.0 s each, the slow middle of each camera reveal) |
| Justified holds | none | 25–30 s, s4/rest ("the brand sign-off holds so the name can be read") |
| Stage events mapped plan → output | n/a | 11 stages across 4 shots, none trimmed |
| Event, dependency and order states | n/a | all NOT_VERIFIED |

How to read this:
- **Dead zone removed.** The staged end card changes in its first second (the signature fades up), and its
  remaining 5 s is an explicitly justified hold. The dead zone was not removed by loosening any band.
- **Reveals still uncertain.** The staged camera reveals move faster at their stage boundaries. The slow middle of
  each reveal still falls between the change bands, so it is reported as uncertain rather than credited as
  progress. That is why the after arm is NOT_VERIFIED rather than PASS.
- **No semantic claim.** The fixture vision model answers the new event questions with "not located in sampled
  frames". Every event therefore stays NOT_VERIFIED with no observed interval, and dependency and order are
  NOT_VERIFIED too. The fallback behaves as designed, but this run proves nothing about semantics.
- **Acceptance unchanged.** Because the temporal checks are diagnostic, the acceptance decision is the same in
  both arms.

**18 s rehearsal: not run on this branch.** The 18 s readiness driver lives in the lead worktree, with dependencies
this branch does not carry. Run it after merging this branch into the lead integration branch.

## Known limitations

- **No live evaluator capability is claimed.** The event, dependency and order logic was exercised only with
  scripted answers and a fixture vision model. Whether the production VLM can locate stage events within 6 sampled
  frames is unqualified. Six frames over 8 s also gives about 1.3 s resolution on observed starts. Events whose
  starts share a frame stay NOT_VERIFIED.
- **Stage and progression checks are diagnostic (`mandatory=False`).** Agent A's required-check inventory and the
  acceptance policy are unchanged. A FAIL carries a `regenerate_motion` suggestion, and a dead zone names its shot
  and the existing route (targeted motion repair, or a re-cut by the rhythm editor). Making these checks mandatory
  needs real-footage qualification, as in the qualification plan's E1 stage.
- **Timing is advisory.** Hosted models receive ordered prose ("soft" temporal mode), not frame-level control.
- **Bands are provisional.** The progression bands (`ProgressionBands`) were set on synthetic footage, like
  `clip_checks.Bands`. They are not calibrated on real adverts. A very slow uniform push-in (about 2% scale per
  0.5 s or less) counts as no progression by design.
- **Some semantics are not measured.** Pixel change cannot tell a meaningful action from a meaningless one; that
  is left to the stage-event questions. A large meaningless motion, for example a random object sliding through,
  would count as progress.
- **The renderer has no speed changes today.** `clip_windows` supports a `speed` field, but no producer writes one
  yet.
- **The fixture config was re-bound.** The evaluator change alters the evaluator fingerprint. Offline fixture
  configs therefore need their evaluation prices re-bound, as was done for the rehearsal; the prices themselves are
  unchanged. Real configs are re-issued with `creative.experiments.production_config`.

## Integration instructions

- **Planner.** No action needed: the contract is appended to `agent/planner.SYSTEM`. Planners may emit
  `action_stages`; omitting them keeps today's behaviour exactly.
- **Evaluator.** Nothing to call. Stage checks appear in clip reports when a plan has stages. Read
  `params['progression']` on the final candidate, or `render/progression.md`.
- **Rehearse offline.** Run both arms with the same fixture config:

  ```powershell
  python -m creative.experiments.lv_production_rehearsal --config <cfg>/creative-production.json --references <cfg>/references.json --out <dir> [--temporal-stages]
  ```
- **Promote to a gate later.** After an E1-style qualification on real footage, set `mandatory=True` in
  `core/temporal_events.py` and add the checks to `core/requirements.expected_inventory`. This is a contract change
  for Agent A.
