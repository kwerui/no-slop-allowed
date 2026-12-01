# UNFLAT Recovery 04 — Rendering and Intelligent Post-production

| | |
|---|---|
| **Status** | **PASS**: investigation complete; 10 critical defects reproduced offline against the real rendering engine; 1 historical defect (REN-011) explained but not reproduced byte-for-byte; no production code changed |
| **Baseline** | `8af2b9faed9efc7d3626ee6f505db953b5022a79` |
| **Branch** | `codex/recovery-critical-04-postproduction` (isolated worktree) |
| **Scope** | creative adapter → `assets.json` + `storyboard.json` → `rendering/` validate → compile → encode → loudnorm → QC → core |
| **Out of scope** | Agent 01: source generation (keyframes, i2v, music content). Agent 02: global resource scheduling. Agent 03: creative observation of the actual videos. Source defects are attributed to the renderer only where rendering demonstrably made them worse. |
| **Evidence** | [`04_postproduction_evidence/`](04_postproduction_evidence/): `test_ren_regressions.py` (21 tests), `pytest_run.txt`, `existing_rendering_tests.txt` (73/73 OK), `analyze_outputs.py` + `outputs_analysis.json` (measurements of the 6 submitted videos) |
| **Provider calls** | none; all media is synthesised with FFmpeg `lavfi` at test time and nothing large is committed |

---

## 1. Summary

The rendering engine is a sound, deterministic, well-tested *conformer*. It does exactly what it is told: frame-exact hard cuts, scale/crop, burned-in captions, a music bed with optional VO ducking, two-pass loudness and technical QC. **It was told almost nothing.**

The creative adapter emitted a storyboard with no edit intent: no trim points, no motion, no transitions, no SFX, no end card, and every caption at `bottom`. Every measured competition run lost its image-to-video clips upstream (see 02_EXECUTION EXE-006/013). The renderer then turned 7–8 stills per brief into **100 % motionless slideshows**, and technical QC passed them.

Measured on the six submitted files (`outputs_analysis.json`, FFmpeg 9.1 `freezedetect` / `blackdetect` / `scdet` / `ebur128`):

| Run | Canvas | Duration | Frozen fraction | Near-black | Integrated / LRA / TP | Renderer QC |
|---|---|---:|---:|---|---|---|
| drake-1 | 1080×1080 | 15.0 s | **1.00** (8 stills) | — | **−27.1 LUFS** / 9.7 / −5.8 | run aborted (RenderTimeout); delivered file **not loudness-normalised** |
| louis-vuitton-1 | 1080×1080 | 14.2 s | **1.00** (7 stills) | — | −14.8 / 2.1 / −0.8 | **failed `audio_duration`**; loudnorm fell back to **dynamic** (LRA 6.3 → 1.9) |
| louis-vuitton-2 | 1920×1080 | 15.5 s | **1.00** (8 stills) | — | −14.0 / 1.0 / −1.0 | aborted run |
| louis-vuitton-3 | 1920×1080 | 12.0 s | **1.00** (4 stills, 3.0 s each, a caption on every shot) | — | −13.8 / 0.6 / −3.0 | pass |
| no-slop-allowed-1 | 1080×1080 | 16.0 s | **1.00** (8 stills) | — | −14.6 / 10.5 / −0.5 | aborted run |
| no-slop-allowed-2 | 1920×1080 | 14.0 s | **1.00** (7 stills) | **0.0–1.3 s: the hook** | −13.9 / 5.4 / −3.8 | **pass**, with "1.30s of near-black video detected" as a warning only |

These are **technically valid MP4s**: H.264/AAC, exact frame counts, −14 LUFS where normalised. They are **not edited advertisements**:

- no shot has internal motion;
- every join is a hard cut at durations unrelated to the music;
- captions are one uniform white-on-grey-box size at the bottom;
- there is no brand end card, no SFX and no colour continuity;
- the opening hook of one cut is black.

The corroborating evidence is consistent: `vision.measure` reported `frozen_ratio=1.00` on all three measured runs but scored it only `0.5 / warn`. Core never read the renderer's `technical_pass` (REN-010).

### Technically valid vs professionally edited

| Property | Technically valid (what QC checks today) | Professionally edited (what an ad needs) | Competition result |
|---|---|---|---|
| Container, codec, fps, frame count, A/V duration | ✔ checked | ✔ prerequisite | ✔ (LV-1 failed audio duration) |
| Loudness | integrated ±1 LU, TP | plus consistent dynamics, no pumping | ✔ / LV-1 dynamic, drake un-normalised |
| Motion | not checked | every shot moves (subject or camera) | ✘ 0 % motion |
| Hook | not checked | readable first second, never black | ✘ NSA-2 black hook |
| Cut rhythm | not checked | cut on beats or phrases, varied pacing | ✘ arbitrary cut points |
| Transitions | not checked | intentional cuts, dips or match cuts | ✘ hard cuts only |
| Typography | fits title-safe | hierarchy, brand font, animated in/out, end card | ✘ one size, one style, no end card |
| Colour | BT.709 tags | shot-to-shot consistency, look | ✘ untreated (NSA-2 luma 0.07, 53 % crushed) |
| Audio layers | audio present, not silent | music + SFX/ambience (+VO), mixed and ducked | ✘ music only |

---

## 2. Production path (as executed)

```
creative._render (creative/__init__.py:162-225)
  ├─ per shot: keyframe (image) → i2v attempt (wait_for 150 s → LTX 90 s → silent still fallback, :113-130)
  ├─ music: stable-audio, prompt = the plan's per-shot "audio" cues joined (:137-147), length plan+2 s
  ├─ assets.json: image | video | audio, one asset per shot + "music"                         (:209)
  └─ storyboard.json (:199-208):
        shots[i] = {shot_id, duration_s (plan), fit:"cover", [on_screen_text, text_position:"bottom"]}
        audio    = {music:{gain_db:-6, fade_in_s:0.3, fade_out_s:1.0, loop:true}, on_missing:"none"}
     → rendering.render_storyboard(timeout_s=300, loudness -14 LUFS/-1 dBTP, typography={font_file})  (:210-214)
rendering.render_storyboard (rendering/api.py:80-198)
  validate_assets   ffprobe + FULL DECODE of every asset (assets.py:224-225)
  compile_timeline  hard cuts in storyboard order; video preferred over image; source_in 0; freeze tail
  typography        measure each text on a 3×-canvas bbox render (typography.py:147), pick size ≤ 6.5 % H
  encode            one filtergraph: image → -loop 1 (static) | video → trim/fps/tpad; scale+crop;
                    concat; drawtext; music atrim/volume/afade/apad; libx264 medium CRF18 (render.py:20-158)
  loudnorm          pass 1 measure; pass 2 "linear=true" re-encode audio (loudness.py:96-127)
  technical_qc      ffprobe -count_frames + full decode + blackdetect/ebur128 = 3 decodes (qc.py:68,96,107)
→ Candidate.params.render.qc   (never read by core: REN-010)
```

The trace records where the time went (no-slop-allowed-2, uncontended): validation 8 × ~0.3 s, text measurement 8 × 0.2–0.5 s, encode 18.5 s, loudnorm 0.7 + 1.1 s, QC 2.2 + 1.6 + 1.8 s. Rendering costs about 30 s of local tools, against 116 s of serialised fal keyframes and a 108 s music call. Under the 12-process contention of louis-vuitton-1 the same encode took **230.6 s** (scheduling: Agent 02).

---

## 3. Capability matrix

"Used" means it appears in the competition storyboards or traces at the baseline. *Fixture* means the rendering unit or e2e tests cover it (73/73 pass, `existing_rendering_tests.txt`).

| Capability | Exists | Used in competition | Verified limitation | Required improvement |
|---|---|---|---|---|
| Asset validation (sha256, ffprobe kind, full decode) | ✔ fixture | ✔ | full decode of every input on every render (CPU) | `decode="header"` mode for producer-hashed assets (REN-009) |
| Shot order / duration (frame-exact ticks) | ✔ fixture | ✔ plan order and durations | none in the engine | durations should come from an edit planner (beats, REN-007) |
| Video trimming (`source_in_s`, freeze tail) | ✔ fixture | ✘ adapter never sets it | — | trim-window choice in the adapter (REN-004) |
| Image clips | ✔ | ✔ 100 % of shots | rendered as a static loop (`render.py:82-85`) | procedural motion presets (REN-001) |
| `fit` cover / contain | ✔ | cover only | — | — |
| Transitions | field `transition_in` hard-coded `"cut"` (`timeline.py:224,286`) | ✘ | only `concat` (`render.py:101-105`); unknown fields ignored silently | `cut \| dip \| crossfade` via `xfade` (REN-005) |
| Camera motion / Ken Burns | ✘ (README "Not yet", `rendering/README.md:264-267`) | ✘ | — | in-graph `scale`/`crop` expressions (REN-001) |
| Captions (drawtext, bbox fit, title-safe, wrap/shrink, positions top/center/bottom, colour, box opacity) | ✔ fixture | ✔ bottom only, default style | fixed max size 6.5 % H, no hierarchy, no animation, no brand font | style per role + fade in/out (task 2) |
| End card (`end_card: true`, solid background, centred text) | ✔ fixture | ✘ the brand/URL was a caption over a still | — | the adapter emits the end card (REN-004) |
| Font fallback | adapter list (DejaVu / Arial) → explicit `font_file`; missing → caption dropped + QC fail | ✔ `font.ttf` | no brand font channel | `typography.font_file` from brand kit (contract §7) |
| Logo / graphic overlay (alpha) | ✘ ("alpha compositing" not yet) | ✘ | — | `overlays[]` PNG/alpha with deterministic position (REN-005) |
| Colour treatment | BT.709 conversion and tags only; `vision/correct.py` has exposure and white-balance grade keyframes (whole-cut OpenCV re-encode) | ✘ (vision.apply never reached: 1 round) | no per-shot matching in the renderer | per-shot `eq`/`colorbalance` from measured stats (REN-008) |
| Music: assignment, loop, source_in, gain, fades | ✔ fixture | ✔ loop, −6 dB, 0.3/1.0 s fades | prompt mixes SFX cues into music; no beat info | music analysis → beats (REN-007) |
| Voice-over + ducking (piecewise envelope) | ✔ fixture (VO onset ±0.1 s, duck 9–15 dB) | ✘ no VO generated | VO-interval ducking only | reuse for SFX ducking (REN-006) |
| SFX / ambience | ✘ (fields ignored with a warning) | ✘ plan cues were dropped | — | `audio.sfx[]`, `audio.ambience` through the existing adelay/amix chain (REN-006) |
| Beat detection / sync | ✘ | ✘ | — | offline onset/beat grid → snap cut ticks (REN-007) |
| Loudness, two-pass | ✔ fixture | ✔ | dynamic fallback on peaky beds; pass 2 lacks a limiter and `atrim` (REN-003, REN-011) | pre-limiter + exact sample trim |
| Technical QC | ✔ fixture | ✔ | black only a warning; no motion check; 3 full decodes | single pass + `black_opening` / `motion_present` (REN-002, REN-009) |
| Re-render from `timeline.json` (`render_timeline_file`) | ✔ | ✘ | — | use for cheap revisions (no re-validation) |
| Batch runner, offline-preview profile | ✔ fixture | ✘ | — | offline demos of tasks 1–5 |
| Frontend multi-track editor (`frontend/`), export through `rendering/` | ✔ browser tests | ✘ | no motion, transition or SFX features (grep) | consumes the same storyboard v0.2; no rebuild needed |
| vision.apply (reframe, regrade, stabilise) | ✔ | ✘ (no revision round ran) | whole-cut, OpenCV per-frame re-encode | keep for repair; do not use as the edit engine |

---

## 4. Defects

Severity: **S1** = output is not an edited advert, or the technical result is wrong; **S2** = degrades quality or wastes CPU; **S3** = hygiene.
Confidence: **High** = reproduced offline and seen in the submitted files; **Medium** = reproduced offline only, or historical only.
Run: `python -m pytest -p no:cacheprovider -q -rxX docs/recovery/critical/04_postproduction_evidence`. For every defect, `characterise` passes and proves the defect exists; `acceptance` is `xfail(strict=True, raises=AssertionError)` and states the fixed behaviour.

### REN-001 — Still images become frozen frames · S1 · High
- **Where:** `rendering/render.py:82-85` (`-loop 1` → `fps` → `trim`, no motion filter); README "Not yet: Ken Burns".
- **Expected:** a still shot carries deterministic camera motion (push-in, pull-out, pan, or parallax drift), so no shot is static unless that is an explicit choice.
- **Actual:** frozen fraction 1.00 in all six submitted videos; 0.99 in the offline repro.
- **Root cause:** the engine was designed for i2v clips; stills were only a safety fallback. Upstream (Agent 01) every i2v attempt failed, so the fallback became the whole film. This is a source problem, but the renderer had no way to mitigate it.
- **Minimal fix:** `shot.motion = {type: push_in|pull_out|pan_left|pan_right|drift, scale_to: 1.04–1.12, ease: "inOutSine"}`, compiled into the existing per-clip chain as an oversampled `scale` + `crop=w:h:x(t):y(t)` expression (zoompan quantises to whole pixels and jitters, so avoid it). No new process, no new dependency.
- **Test:** `test_REN_001_*` (two textured stills, 1.5 s each, `freezedetect n=0.003 d=0.3`).
- **Acceptance:** frozen fraction < 0.2 with `motion` set; `timeline_id` stays deterministic.

### REN-002 — Technical QC passes a black hook and a motionless cut · S1 · High
- **Where:** `rendering/qc.py:107-111`: `blackdetect` is measured but only added to `warnings`. There is no freeze or motion measurement.
- **Expected:** a near-black opening (≥ 0.2 s inside the first 1.5 s) fails a `black_opening` check. `motion_present` (frozen fraction) is reported, with severity set by the delivery profile.
- **Actual:** `technical_pass: true` with "1.30s of near-black video detected" (no-slop-allowed-2 and the repro).
- **Root cause:** QC was scoped to file conformance ("not an assessment of creative quality"), and nothing else checks these properties before core. *The dark keyframe itself is a source defect (Agent 01); the renderer neither worsened nor flagged it.*
- **Minimal fix:** add `freezedetect` to the existing `measure_signal` pass (same decode); add checks `black_opening` (error) and `motion_present` (warn by default; error in the `ad_delivery` profile).
- **Test:** `test_REN_002_*`.
- **Acceptance:** the check fails and is listed in `failed_checks`; QC decode count does not increase.

### REN-003 — Loudnorm falls back to dynamic mode and can miss the target · S1 · High (repro) / Medium (LV-1)
- **Where:** `rendering/loudness.py:96-127`. Pass 2 asks for `linear=true`, but FFmpeg falls back to dynamic mode whenever `measured_TP + gain > TP target`. No limiter runs before it.
- **Expected:** linear gain to −14 LUFS ±1 with TP ≤ −1 dBTP, preserving the music's dynamics.
- **Actual:** in the repro, `normalization_type: dynamic` and **−17.9 LUFS** (fails `loudness_integrated`). In LV-1, dynamic mode squashed LRA 6.3 → 1.9 (the music pumps and loses its accents).
- **Root cause:** a peaky music bed (stable-audio output plus −6 dB gain) needs about +10 dB of gain with only 5 dB of true-peak headroom.
- **Minimal fix:** if `input_tp + (target_I − input_I) > target_TP`, insert `alimiter=limit=<target_TP−0.3 dB>:attack=5:release=50` (4× oversampled `aresample` around it) before pass 2. Re-measure; keep linear mode. Record `limiter_gain_reduction_db` in the report.
- **Test:** `test_REN_003_*` (periodic 0.9-amplitude clicks on a −30 dBFS sine).
- **Acceptance:** `normalization_type == "linear"` and `technical_pass`.

### REN-004 — The creative adapter emits a slideshow storyboard · S1 · High
- **Where:** `creative/__init__.py:199-208` (storyboard), `:137-147` (music prompt from per-shot cues), `:123-130` (silent still fallback).
- **Expected:** the storyboard carries edit decisions:
  - a trim window for each video;
  - motion for each still;
  - transitions;
  - per-shot SFX and ambience from `plan.shots[].audio`;
  - a brand end card;
  - caption roles and positions.
- **Actual:** shot keys are exactly `{shot_id, duration_s, fit, on_screen_text, text_position}`; every caption is at `bottom`; audio is only `{music, on_missing}`; the per-shot cues ("glass clink", "whoosh") go into the *music* prompt; the URL or brand is a caption over a still, not an `end_card`.
- **Root cause:** the adapter was written at 14:00 on the day "because nobody owned it" (its own docstring). It maps the plan to the renderer 1:1 and has no editorial stage. *Generation semantics (Agent 01) are not at fault here: this is the hand-off layer.*
- **Minimal fix:** a pure, offline-testable `edit.plan_edit(plan, assets, music_analysis, brand) -> storyboard_v0_2` between generation and `render_storyboard`, owned by post-production and called by the adapter.
- **Test:** `test_REN_004_*` (adapter run with a fake fal client that fails i2v, as in competition; the storyboard is captured).
- **Acceptance:** every non-card shot has `motion` (stills) or `source_in_s` (video); `audio.sfx` is present when the plan has cues; the last shot is an `end_card` when the plan has a URL or brand line.

### REN-005 — Editorial fields are dropped silently; only hard cuts exist · S2 · High
- **Where:** `rendering/timeline.py:185-288`: unknown shot keys are never reported (unlike unknown audio keys, `:330-334`); `transition_in` is hard-coded `"cut"` (`:224`, `:286`); `render.py:101-105` uses only `concat`. There is no overlay support.
- **Expected:** unsupported fields produce a warning; `transition_in ∈ {cut, dip_to_black, crossfade}` and `overlays[]` (PNG with alpha, anchored, fade) are rendered.
- **Actual:** `motion`, `overlay` and `transition_in` objects were accepted with **no warning**, and the output used cuts only.
- **Minimal fix:**
  1. warn on unknown shot keys (one line, mirroring `_unknown`);
  2. compile transitions as an overlap in ticks and render them with `xfade` (offset in frames, total length preserved by extending the outgoing clip with `tpad`);
  3. `overlay` filter for `overlays[]` (`-loop 1` PNG input, `format=rgba`, `enable=between(n,a,b)`).
- **Test:** `test_REN_005_*`.
- **Acceptance:** warnings name each ignored field until it is supported; a crossfade renders with an unchanged frame count.

### REN-006 — No SFX or ambience tracks · S2 · High
- **Where:** `rendering/timeline.py:324-334` (`AUDIO_KEYS` = music, voiceover, ducking, on_missing).
- **Expected:** `audio.sfx[] {asset_id, start_s | at_shot, gain_db}` and `audio.ambience {asset_id, loop, gain_db}` mixed through the existing chain (`adelay` → `apad` → `amix normalize=0`), with optional music ducking under SFX hits.
- **Actual:** SFX is ignored with a warning; the only track is music.
- **Minimal fix:** generalise `_compile_audio` VO handling to `role ∈ {voiceover, sfx, ambience}`; ducking intervals from VO plus SFX with `duck_db` per role.
- **Test:** `test_REN_006_*`.
- **Acceptance:** an `sfx` track is in `timeline.audio.tracks`; a mix test like `tests/test_integration.py` measures the onset ±1 frame.

### REN-007 — Cuts ignore the music's beat grid · S2 · High
- **Where:** cut ticks come only from `plan.shots[].duration_s` (`timeline.py:197-201`); there is no beat analysis anywhere.
- **Expected:** with `audio.music.sync_cuts: "beats"`, each cut snaps to the nearest beat or downbeat within ±40 % of the shot length, and the total length is preserved.
- **Actual:** the worst cut is ≥ 0.1 s off a 120 BPM grid in the repro. In competition, cut points (1.3, 3.4, 5.2 …) are unrelated to the music.
- **Minimal fix:** `analyse_music(path) -> {bpm, beats_s[], downbeats_s[], onsets_s[]}` using FFmpeg (`aresample=11025`, onset energy from `astats`/`ebur128` momentary values) plus NumPy autocorrelation, which is already a dependency. Snap in tick space; store `beats` in the timeline so the snap is deterministic.
- **Test:** `test_REN_007_*` (synthetic 120 BPM click bed).
- **Acceptance:** worst cut offset ≤ 1 frame from a beat.

### REN-008 — No cross-shot colour treatment · S2 · High (repro) / Medium (impact)
- **Where:** per-clip chain `render.py:94-96`: scale, format and BT.709 tags only.
- **Expected:** optional `color.match: "median"` normalises each shot's mean luma and white balance towards the cut's median (bounded gain, e.g. ±0.6 EV), plus an optional global look. The dark NSA-2 hook (luma 0.07, 53 % crushed, a *source* defect) would be lifted rather than shipped black.
- **Actual:** mean luma ~40 vs ~200 passes through unchanged (repro: difference > 100).
- **Minimal fix:** measure YAVG/UAVG/VAVG per asset during validation (in the same decode REN-009 keeps); compile `eq=brightness:contrast:gamma` and `colorbalance` per clip. Reuse `vision/schemas.ColorGradeKeyframe` as the parameter shape so vision's repair and the renderer agree.
- **Test:** `test_REN_008_*`.
- **Acceptance:** mean-luma difference < 40 with `match` enabled; unchanged without it.

### REN-009 — Redundant full decodes · S2 · High
- **Where:** `rendering/assets.py:224-225` (full decode of every input), `qc.py:68` (ffprobe `-count_frames`), `:96` (decode-error pass), `:107` (blackdetect + ebur128 pass); loudnorm adds 2 audio passes.
- **Expected:** one post-encode decode pass (frame count from the encoder's known `-frames:v` plus a cheap ffprobe; decode errors, black, freeze and loudness in a single `-f null` run).
- **Actual:** 3 full decodes of the final file per render, plus one per input asset. They were cheap uncontended (~6 s total in NSA-2). Under contention the renderer's post-render step timed out in 3 of 6 hidden-brief runs (trace notes; historical, see 02_EXECUTION). Two of those three files (LV-2 −14.0 LUFS, NSA-1 −14.6 LUFS) are already loudness-normalised, so the timeout most likely hit during the QC decode passes; drake-1 (−27.1 LUFS) stopped before or during loudnorm. How renders are scheduled is Agent 02's decision.
- **Minimal fix:** merge the QC passes into `measure_signal` (`-v info` with `-xerror` off, and parse decode errors from the same stderr); add `validate_assets(decode="header")` for assets whose sha256 the producer just computed.
- **Test:** `test_REN_009_*`.
- **Acceptance:** ≤ 2 QC tool calls; identical QC verdicts on the existing 73 tests.

### REN-010 — Render QC failures are not seen by core · S1 · High
- **Where:** nothing in `core/`, `creative/`, `vision/`, `semantic/` or `agent/` reads `technical_pass` (grep); `core/policy.py:gates` has no QC input.
- **Expected:** `technical_pass == false` is a hard gate (or routes to a re-render with the failed checks as feedback).
- **Actual:** with `failed_checks: ["audio_duration"]` (the LV-1 result) and good evaluator scores, core returns **accepted** (repro).
- **Minimal fix:** core reads `candidate.params.render.qc` and adds gate `render_qc` plus reasons; an editorial QC (REN-002) failure routes to `creative` with a `render:` target.
- **Test:** `test_REN_010_*`. Ownership: core. Listed here because it is the renderer → core contract.
- **Acceptance:** the verdict is not `accepted`; the reason names the failed check.

### REN-011 — Audio duration off after loudnorm pass 2 (LV-1) · S2 · Medium (historical, not reproduced)
- **Where:** `rendering/loudness.py:113-117`: pass 2 re-encodes the audio without `atrim=end_sample=N` after `loudnorm`. In dynamic mode loudnorm works at 192 kHz with look-ahead, so the sample count can drift.
- **Evidence:** LV-1 QC `failed_checks: ["audio_duration"]` together with `normalization_type: dynamic`. The offline dynamic-mode repro (REN-003) kept the duration within tolerance on FFmpeg 9.1/Windows; the Pi's FFmpeg build is unknown.
- **Minimal fix:** `loudnorm=…,aresample=48000,atrim=end_sample=<timeline samples>,apad=whole_len=<same>` in pass 2. This also disappears if REN-003 keeps pass 2 linear.
- **Acceptance:** QC `audio_duration` passes for the REN-003 fixture on both linear and forced-dynamic paths.

### Observations attributed to source or plan (not renderer defects)
- **Every shot a still:** i2v never succeeded in any measured run (02_EXECUTION EXE-006/013, Agent 01).
- **Dark, crushed NSA-2 hook:** the keyframe itself; vision reported luma 0.07 and 53 % crushed shadows.
- **Captions on all 4 shots of LV-3, and 4 captions in NSA-2:** the template plan, and a planner that broke its own "≤ 3 captions" rule. The renderer drew what it was given.
- **Flat music (LRA 0.6–1.0 in LV-2 and LV-3):** the pass-1 input LRA was already 1.9, so this is source material, not loudnorm.
- **drake-1 at −27.1 LUFS:** that run aborted in the renderer's post-render step under contention (trace note). The delivered file is the un-normalised encode. The cause is contention/scheduling (Agent 02); the fix on the renderer side is for an aborted render to report `loudness_applied: false` explicitly.

---

## 5. Offline test results

| Suite | Command (bounded) | Result |
|---|---|---|
| Existing rendering tests | `timeout 900 python -m unittest discover -s rendering/tests -t .` | **73 tests, OK**, 0 skipped, ~98–101 s (2 runs) |
| REN regressions | `timeout 600 python -m pytest -p no:cacheprovider -q -rxX docs/recovery/critical/04_postproduction_evidence` | **11 passed, 10 xfailed**, 22–28 s, 4 identical runs |
| Submitted-video analysis | `python -I …/analyze_outputs.py outputs` (sequential, `-threads 2`, 300 s cap per file) | `outputs_analysis.json` (table §1) |

Per defect: REN-001 … REN-010 `characterise` PASS and `acceptance` XFAIL; the import guard PASS. Host: Windows 11, CPython 3.12.2, FFmpeg 9.1 (gyan full build). Fixtures are 320×180 or 640×360, ≤ 16 s, generated in pytest's temp dir; nothing is written to the repo.

---

## 6. Proposed improvements (smallest effective set)

All of them extend the existing engine's single filtergraph and deterministic tick compiler; nothing is rebuilt. Each can be demonstrated offline with the renderer's own fixtures (`rendering.fixtures.make_fixtures`) and the existing six competition keyframe sets.

| Area | Change | Where |
|---|---|---|
| Intelligent shot selection and editing | `edit.plan_edit`: choose the best video window by motion energy (skip the first ~0.3 s, which is the i2v keyframe hold); keep stills only with motion; order is still the plan's, but the hook shot is checked for luma ≥ 0.12 and moved or lifted otherwise | new `edit/` module (pure Python + ffprobe), called by the adapter |
| Timeline integration | storyboard **v0.2** fields (§7) compiled into existing clip records (`motion`, `transition_in`, `color`, `overlays`); unknown fields warned | `rendering/timeline.py` |
| Narrative pacing | hook ≤ 1.3 s, body shots 1.2–2.5 s snapped to beats, the final shot held to a downbeat plus the end card 1.5–2.0 s; durations redistributed within ±40 % | `edit.plan_edit` |
| Intentional motion graphics | 5 deterministic camera presets; caption fade 6 frames in/out (`alpha` expression in drawtext); end card with logo overlay | `render.py`, `typography.py` |
| Typography and brand overlays | role styles (`caption`, `title`, `end_card`), brand font and colour from a brand kit, `overlays[]` with safe-area anchoring, the existing bbox-fit kept | `typography.py`, `render.py` |
| Consistent colour | median-match per clip + optional global look, bounded gains, reported in the timeline | `render.py` (+ stats from validation) |
| Music-synchronised editing | `analyse_music` → beats/downbeats stored in the timeline; snap cuts; transitions land on beats | `rendering/music.py` (new, offline) |
| Separate tracks and mixing | `sfx[]`, `ambience` roles; ducking under VO and SFX hits; limiter before linear loudnorm; exact sample trim after it | `timeline.py`, `render.py`, `loudness.py` |
| Technical media validation | single QC decode with `freezedetect`; checks `black_opening`, `motion_present`; profile-dependent severity; core gate | `qc.py`, core |

---

## 7. Shared contracts (agree before parallel work)

1. **Storyboard v0.2** (post-production ↔ Agent 01 adapter ↔ frontend editor). Additive; v0.1 storyboards compile unchanged.
   ```json
   {"shots": [{"shot_id": "s1", "duration_s": 1.3, "asset_id": "s1-vid", "source_in_s": 0.4,
               "motion": {"type": "push_in", "scale_to": 1.08, "ease": "inOutSine"},
               "transition_in": {"type": "cut|dip_to_black|crossfade", "duration_s": 0.2},
               "on_screen_text": "MADE TO LAST", "text_role": "caption|title", "text_position": "bottom"},
              {"shot_id": "end", "end_card": true, "duration_s": 1.8, "on_screen_text": "brand.com",
               "overlays": [{"asset_id": "logo", "anchor": "center", "width_frac": 0.3, "fade_s": 0.2}]}],
    "color": {"match": "median|none", "look": null},
    "audio": {"music": {"asset_id": "music", "loop": true, "sync_cuts": "beats|none"},
              "sfx": [{"asset_id": "sfx1", "at_shot": "s2", "offset_s": 0.0, "gain_db": -6}],
              "ambience": {"asset_id": "amb1", "loop": true, "gain_db": -18},
              "voiceover": [], "ducking": {"enabled": true, "duck_db": -12, "under": ["voiceover", "sfx"]}}}
   ```
2. **assets.json roles** (Agent 01): `kind: image|video|audio`, plus `role: keyframe|clip|music|sfx|ambience|vo|logo`, and `has_alpha` for logos. The producer's sha256 lets validation skip the full decode.
3. **Music analysis artefact** `music_analysis.json` `{bpm, beats_s, downbeats_s, onsets_s, analyser_version}`. It is produced offline by post-production; Agent 01 may supply better metadata if the generator returns it.
4. **Render QC → core** (core owner): `params.render.qc.{technical_pass, failed_checks, editorial: {frozen_fraction, black_opening_s}}` becomes a hard gate plus routing targets `render:<check>`.
5. **Resource hooks** (Agent 02): `render_storyboard(..., timeout_s, threads=None)`, a QC profile `fast|full`, and per-step durations already in the trace fragment. Post-production never schedules its own concurrency.
6. **Observation vocabulary** (Agent 03): map observed issues (`static_shot`, `black_hook`, `off_beat_cut`, `caption_clutter`, `colour_jump`) to QC check names, so editorial QC and human or VLM observation use one vocabulary.

---

## 8. Five highest-impact implementation tasks (dependency order)

| # | Task | Fixes | Depends on | Demonstrable offline with | Done when |
|---|---|---|---|---|---|
| 1 | **Storyboard v0.2 contract + compiler warnings**: accept and validate `motion`, `transition_in`, `color`, `overlays`, `sfx`, `ambience`, `sync_cuts`; warn on any unknown shot key | REN-005 (warnings) | §7.1–7.2 agreed | compile-only tests | `test_REN_005_acceptance` XPASS (marker removed); 73 existing tests still green; v0.1 `timeline_id`s unchanged |
| 2 | **Motion + transitions + end card/overlay in the existing filtergraph**: still-image camera presets, `xfade` cuts/dips/crossfades with exact frame count, caption fades, logo overlay | REN-001, REN-005 (render) | 1 | competition keyframes (`outputs/*` stills re-rendered locally) and fixtures | `test_REN_001_acceptance` XPASS; frame-count QC passes for every transition type |
| 3 | **Audio layers and loudness**: `sfx`/`ambience` roles, ducking under VO and SFX, pre-limiter before linear loudnorm, `atrim` after pass 2 | REN-003, REN-006, REN-011 | 1 | fixture music, VO and SFX (band-separated as in `test_integration.py`) | `test_REN_003/006_acceptance` XPASS; onset ±1 frame; LRA preserved within 1 LU of the pre-mix in linear mode |
| 4 | **Edit planner (`edit.plan_edit`) used by the adapter**: music analysis and beat snapping, video trim-window choice, still motion assignment, end card from the brand line, per-shot cues → SFX requests, colour-match stats | REN-004, REN-007, REN-008 | 1, 2, 3 | the six competition plans, keyframes and music from `outputs/` (no generation) | `test_REN_004/007/008_acceptance` XPASS; re-edited competition cuts have frozen fraction < 0.2 and beat offset ≤ 1 frame |
| 5 | **Single-pass technical and editorial QC + core gate**: merge decodes; add `black_opening` and `motion_present`; core reads `technical_pass` | REN-002, REN-009, REN-010 | 2 (otherwise every still-only cut is rejected), core agreement §7.4 | fixtures and competition files | `test_REN_002/009/010_acceptance` XPASS; QC tool calls ≤ 2 |

---

## 9. Blockers and limits

- **Not blocked** for offline work. Live demonstration of tasks 2–4 on new material depends on Agent 01 delivering clips and SFX, and on Agent 02's scheduling for contention behaviour.
- **REN-011** was not reproduced on this host. The Raspberry Pi's FFmpeg build and the exact code that ran are unknown; traces don't record them (02_EXECUTION EXE-012).
- **Editorial judgement** ("is this a good advert") belongs to Agent 03. The editorial QC proposed here only measures objective proxies: motion, black, beat offset and luma jumps.
- **No paid or external calls; no dependency changes.** FFmpeg operations were bounded, run sequentially and limited to 2 threads. Media fixtures are generated in temp directories and not committed.
