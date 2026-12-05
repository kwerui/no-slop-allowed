# Production reliability fixes BUG-01..04 (Louis Vuitton failure)

Base `027b276`. Offline only: no live inference, uploads or paid requests were made. The original Louis Vuitton
workspace (`K:/unflat-production/louis-vuitton-live`) was read, never written (verified by hashing every file before
and after the replay).

## Evidence correction

The extraction reported both a1 OCR reads as likely false positives. Full-resolution inspection shows otherwise:

| Image | OCR (saved Florence-2) | What is visible | Verdict |
|---|---|---|---|
| a1 first `8e07dbbf…` | `11` | steel ruler with model-drawn numerals `21 23 37 67 00 11` | genuine unauthorized text |
| a1 repaired `6403a380…` | `0` | hands, needle, thread, brass button, awl, scissors | OCR false positive |
| a3 `1a233766…`, `abe94a97…` | `٠٠` | trunk, brass clasps, rivets, leather goods | OCR false positive |

Both a3 keyframes also carry a saved `composition:subject_visible@a3` FAIL from the Haiku image inspection, so a3 was
rejected for composition, not only for text.

## BUG-01 OCR evidence

- `core/evaluation.py`: an OCR read is conclusive on its own only when it is localized and confident
  (`bbox` and confidence >= `OCR_CONCLUSIVE_CONFIDENCE` 0.8). Florence-2 and textcheck reads carry neither.
- Keyframes: a stray read that is not conclusive adds one corroboration statement to the image inspection the keyframe
  already receives (same request, no extra cost). `resolve_text_evidence`:
  visible writing confirmed -> FAIL; inspection positively finds no writing (confidence >= 0.5) -> PASS with both
  measurements recorded (`ocr_false_positive: true`); anything else -> NOT_VERIFIED + remeasure (the existing single
  asset remeasurement, already quoted).
- Final cut: `unexpected_text_checks` records each stray read's time and conclusiveness; `corroborate_cut_text`
  decides an inconclusive FAIL with one inspection of the exact delivered frame (one upload + one VLM request per
  generative shot, added to `core.final_cut.items`). Exact-copy (`text:rendered`) and fact checks are unchanged.
- Short strings, digits and non-Latin characters are never ignored; permitted text is matched exactly as before.
- `EVALUATOR_VERSION` 2.1.0 -> 2.2.0; the evaluator fingerprint changes with the checker module hashes, so configs
  priced for the old fingerprint fail closed until rebuilt (`production_config --assets ... --out ...`).

## BUG-02 / BUG-03 bounded asset recovery

`creative/production.py` `_generate_checked` (the existing HAPE path, extended):

1. confirmed defect a prompt component can address -> one HAPE prompt patch (unchanged behaviour);
2. patch not admissible (e.g. locked camera, already-stated wording), refused, or patched child rejected -> one fresh
   sample of the unchanged validated request: same route, prompt version, references and accepted keyframe, under a
   new journaled identity (`resample_of` = the first rejected bytes; operation `creative.<stage>:<shot>:resample:<sha16>`);
3. evidence that could not be acquired (missing mandatory evidence, analyzer unavailable/failed, no time) is terminal
   (`recovery_class`): no generation is spent on it.

`ASSET_RECOVERY_GENERATIONS = 2` per stage. Every step is written to `asset-recovery-<shot>-<stage>.json`; every
rejected asset keeps its `rejected-<asset>.json`. Recovery eligibility no longer depends on the planner writing
`retry_same_stage`: every generated shot of an initial production is eligible unless the plan explicitly says
`permitted_fallback: fail`. A resample of a replay-only stage (restart) is replay-only too, so a restart can never
submit outside the quote.

a2 camera evidence: the saved clip remeasured offline twice with the same optical-flow method gives the identical
result, static 0.0027 (< 0.004 band, 47 tracked pairs) against a planned tilt-down. The measurement is conclusive, so
the shot is resampled rather than remeasured. The camera intent stays locked and the request is byte-identical.

## BUG-04 pre-candidate recovery

The recovery now runs inside each shot before an exception reaches `_collect_shots`, so a recoverable shot failure
never stops admission of other shots. An exception that does reach it means that shot's bounded recovery is exhausted
or terminal. Delivery is then impossible, so no new shot is admitted. Healthy in-flight shots still drain and keep
their verified cache. `core/pipeline.py` is unchanged: its round-0 path receives either a candidate or a genuinely
terminal error.

HAPE history (`creative/prompt_engine/history.py`): the shared index was rewritten read-modify-write by concurrent
shot workers without a lock. That could lose entries and, on Windows, raised `PermissionError` on replace (reproduced
in the replay). It is now serialized with a lock, plus a bounded replace retry.

## Admission

`creative/route_selection.validate_paid_routes` quotes `1 + ASSET_RECOVERY_GENERATIONS` generations per repair-eligible
stage (a foreground-cue motion keeps at least one re-generation) and the matching cold evaluations, and the final cut
quotes the corroboration requests. The foreground-audio retry never enters the recovery ladder
(`repair_eligible ... and not audio_retry`), and it is skipped once the ladder spent a generation (`motion_repaired`), so
a cue shot executes at most 3 motions (initial + patch child + fresh sample) or 2 (initial + audio retry), never more
than the quoted `1 + ASSET_RECOVERY_GENERATIONS`; listening runs only on accepted motion, at most twice. Effect on the pending NORTH PIER launch (same procedure as `live-admission.json`,
recomputed into scratch only; the launch inputs were not modified):

| Plan | max_rounds | Before (fp `e3508b7c`) | Now (fp `ee5ea2f1`) |
|---|---|---|---|
| proxy 4/4/4 + 6 s card | 3 | $56.54, 4,733 req, admitted | **$80.48, 6,605 req, refused** (> $79.96 / 6,000) |
| proxy 4/4/4 + 6 s card | 2 | n/a | $61.16, 4,955 req, admitted |
| 6/6/6 Veo, no card | 3 | $69.26, admitted | $99.60, refused |

The previously presented NORTH PIER launch is therefore not admissible as-is. It must be rebuilt for the new
evaluator fingerprint and re-admitted, either with `max_rounds=2` or with a different envelope.

## Offline Louis Vuitton replay

`python -m creative.experiments.lv_recovery_replay` runs the saved plan through the real `creative.production.render`
with HAPE (structured, local) and a paid=False controlled provider. Output:
`K:/unflat-production/louis-vuitton-recovery-replay/20261205T185405/replay-result.json`.

| Shot | Saved evidence replayed | Recovery path | Result |
|---|---|---|---|
| a1 kf | `8e07…` (`11`, genuine; composition FAIL) | prompt patch -> real repaired child `6403…` (`0` corroborated false positive) | accepted |
| a2 kf | `8bba…` | none | accepted, hash `7768b9bc…` unchanged |
| a2 motion | real Veo clip, measured static | patch not admissible (camera locked) -> fresh sample | accepted (tilt-down measured by optical flow) |
| a3 kf | `1a23…`, `abe9…` (composition FAIL both) | patch rejected -> fresh sample | accepted |
| a4 | never generated in the run | none | accepted |

7 keyframe and 5 motion requests against a quote of 12 + 12; complete 18 s candidate `b129a2f8…`. A restart in the same
workspace made 0 new requests: 4 journal replays of the rejected first samples ($0 in a paid run), every recovered
asset from the verified cache, identical asset hashes and the identical final cut. A second run, with an a3 substitute
that fails `delivery:aspect` (`…T184122-terminal-a3`), shows the terminal path: a3 exhausted, a4 never started, and the
in-flight a1 work preserved.

Controlled inputs, labelled per request in the manifest:
- corroboration answers taken from an operator's visual inspection of the saved images;
- perception answers for bytes the run never evaluated;
- substitute keyframes for requests the run never reached (cropped approved references);
- motion clips derived from the one real Veo clip with synthetic camera moves.

The replay proves recovery mechanics, admission, preservation and restart. It does not prove creative quality or what
the real VLM answers.

## Remaining limitations

- The real VLM's answer to the corroboration statement is unmeasured: no live inference was allowed.
- A fresh sample relies on provider sampling (no seed is sent). An identical-bytes answer would be evaluated and
  rejected again, within the bound.
- The foreground-audio retry is still skipped once the visual recovery used any recovery generation. This stays
  inside the quote but does not use the remaining capacity.
- Foreground listening that is inconclusive (NOT_VERIFIED) is not remeasured. This differs from the asset and
  final-cut contract; it was left unchanged under the earlier instruction not to rewrite the audio implementation.
- Pre-existing: a clip whose frame count is not a multiple of the proxy step can report a usable interval ending
  after the clip (4.083 s on a 4.042 s clip), which rejects it. Provider clips (96 frames) are unaffected.
- Pre-existing planning risk: a 3 s shot generated as a 4 s clip whose action spans the whole clip has no usable
  interval (reproduced with the real a2 footage).
- A recovered asset can only improve on the defects the evaluator measures. a1's genuine ruler numerals were fixed by
  the HAPE wording; a future model may still draw text, which then costs the bounded fresh sample.
