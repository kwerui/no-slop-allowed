# UNFLAT Recovery 03 — Independent Video Forensics and Creative Quality Baseline

**Status: PARTIAL.** All six competition MP4s were accessible, decoded and visually inspected through timestamped contact sheets; the objective baseline is complete. Soundtrack signals were measured but **not heard**. Full continuous audiovisual playback, a human review panel and decoded professional reference films were not available in this audit. These limits prevent a complete perceptual sound/emotional-impact benchmark; they do not invalidate the measurements or visible defects below.

Baseline: `8af2b9faed9efc7d3626ee6f505db953b5022a79`. Branch: `codex/recovery-critical-03-video-forensics`. Audit date: 1 December 2026. Only this report, `video_baseline.json` and lightweight audit evidence are changed. No production changes, paid calls, provider jobs, new generation or main merge. Implementation causes belong to other recovery agents.

## Executive finding

The outputs are valid, short H.264/AAC files, but their shot content is effectively a sequence of held images. This is not inherently poor advertising: photography and graphic treatments can be excellent. Here, however, saved plans/prompts depend on actions such as assembly, tearing, scrolling and typing that are not visible in the finished shots. Other directly observable weaknesses are malformed text, discontinuous product identity, off-brief imagery and an incorrect prize currency. Clean encoding, composition scores and an audible-energy measurement cannot resolve those creative defects.

The most damaging five findings are VID-001 through VID-005. Provider failure, cancelled generation, scheduling and integration choices are **not diagnosed from these files**.

## Evidence, access and what was actually inspected

| Asset | Located evidence |
|---|---|
| Louis Vuitton #1/#2/#3 | `outputs/louis-vuitton-{1,2,3}/final.mp4` and `traces.json`; brief `briefs/hidden/louis-vuitton.md` |
| No Slop Allowed #1/#2 | `outputs/no-slop-allowed-{1,2}/final.mp4` and `traces.json`; brief `briefs/hidden/no-slop-allowed.md` |
| Drake #1 | `outputs/drake-1/final.mp4` and `traces.json`; brief `briefs/hidden/drake.md` |
| Competition requirements | `docs/CHALLENGE.md`: adaptable, distinctive, polished finished videos from passed-in briefs |
| Manifests/plans | Three Core traces embed plans and candidate metadata; three renderer-only traces embed storyboards and asset summaries. Original per-shot `assets.json`/source keyframes/provider clips are not committed under these competition outputs |
| Other media | `frontend/tests/fixtures/`, `outputs/semantic-demo/` and documentation screenshots exist, but are not authenticated original competition sources |

The full-source representative frames used in all six contact sheets were inspected with image tools. All decoded video frames were analysed at low resolution; that is signal analysis, not a claim of watching the full videos in real time. Sound was decoded and measured with FFmpeg, without listening or identifying instruments/voices. No conclusion below says a track was heard, that music was pleasant, or that it was perceptually synchronized.

SHA-256 fingerprints of every MP4 and trace, exact sample times, cut times, metrics, saved internal scores, review observations and benchmark criteria are in [video_baseline.json](video_baseline.json). The three Core candidate render hashes match the corresponding MP4 hashes (LV-1, LV-3, event-2). For the renderer-only files there is no equivalent committed candidate hash; the audit's hashes establish repeatability, not original-media authenticity.

## Independent methodology and limits

Reproduction: `python docs/recovery/critical/evidence/03_audit.py` from the repository root. Requires already-installed NumPy, OpenCV, Pillow, FFmpeg and FFprobe. The script is read-only against production/media and writes audit JSON/contact sheets only.

- **Integrity:** FFprobe stream/container metadata; full bounded FFmpeg decode using `-xerror`, 25-second/900-frame cap, one decoder/filter thread and a 50-second timeout per subprocess. All six inputs are under the cap. Decoded frame counts equal stream counts. Audio was independently decoded with error checking. No errors were emitted.
- **Motion and cuts:** decode every frame to RGB at width 192, preserving aspect ratio. Compute adjacent-frame mean absolute channel difference (MAD, 0–255 units) and changed-pixel fraction. Hard-cut candidates require MAD >12 and ≥0.25 seconds separation. The resulting 42 shots visually match the contact sheets and agree with the embedded shot counts/timing. Dissolves/subtle cuts might be missed on other media; this is a baseline-specific detector, not a universal editor.
- **Duplicates:** exact duplicates mean identical *decoded downscaled* arrays, not duplicate encoded packets. Near-duplicate means MAD <0.1/255 levels in 0–255 units (i.e. `<0.1`, not `<25.5`). Cuts are excluded for the within-shot denominator. Sensitivity is also reported at 0.05, 0.5 and 1.4025. At 0.1 all non-cut pairs are near-duplicates. This supports no meaningful detected within-shot motion at the chosen scale; it does not prove every original-resolution pixel is unchanged.
- **Black/exposure:** near-black frame requires mean Rec.709-weighted gamma-coded RGB luma <8 and >98% of pixels below 16. Per-shot representative luma, shadow/highlight fractions and RGB means are descriptive statistics, not calibrated exposure readings or proof of clipped sensor data. “Above 235” measures bright pixels, not necessarily clipping in RGB. Dark creative treatments are not automatically defects.
- **Visual review:** three source seeks per independently detected shot, at 10%, 50%, 90% of its frame interval: 126 thumbnails total. Resized maximum 360×240 in contact sheets. These expose large typography/identity problems but cannot verify small text, fine logo accuracy or subtle anatomy at full native resolution. No OCR ground truth or professional product reference was available.
- **Audio:** stereo PCM at 16 kHz, combining channel energies (avoids phase-cancelling mono downmix); 50 ms RMS windows, near-silence below -50 dBFS, and FFmpeg loudnorm's input integrated LUFS, true peak and loudness range. Loudnorm's output is discarded; files were not normalized. Short-clip/gating effects and resampling matter. The JSON also stores distances from cuts to simple amplitude rises; these are **not** beat detection or proof of semantic sync.

Tools: Python 3.10.6, OpenCV 5.0.0, NumPy 2.2.6, Pillow 12.3.0, FFmpeg 9.1. This is a standalone audit, not certification of the application's Python ≥3.11 runtime. No extra dependencies installed. Work ran sequentially; no parallel workers or full-resolution renders were launched.

## Objective baseline

All streams: H.264 video, yuv420p, reported average and nominal 30/1 fps; AAC stereo at 48 kHz. This does not independently prove uniform packet timestamps. All start times are zero. No near-black frame met the specified detector threshold. Files range from 1.73 to 4.00 MB; no missing binaries.

| Video | Video / container duration (s) | Size | Decoded frames | Shots | Shot duration range (s) | Exact duplicate pairs | Near-duplicate pairs including cuts |
|---|---:|---|---:|---:|---:|---:|---:|
| LV #1 | 14.20 / 14.30 | 1080×1080 | 426 | 7 | 1.6–2.4 | 0.24% | 98.59% |
| LV #2 | 15.50 / 15.60 | 1920×1080 | 465 | 8 | 1.4–2.4 | 0.65% | 98.49% |
| LV #3 | 12.00 / 12.01 | 1920×1080 | 360 | 4 | 3.0–3.0 | 0.84% | 99.16% |
| Event #1 | 16.00 / 16.00 | 1080×1080 | 480 | 8 | 1.4–2.3 | 7.31% | 98.54% |
| Event #2 | 14.00 / 14.016 | 1920×1080 | 420 | 7 | 1.3–2.5 | 8.59% | 98.57% |
| Drake #1 | 15.00 / 15.00 | 1080×1080 | 450 | 8 | 1.3–2.3 | 4.23% | 98.44% |

Within-shot near-duplicate ratio is **100% for every output**, using the independent strict MAD <0.1 threshold. Maximum within-shot MAD is 0.0245–0.0796 across the six videos; only cut transitions create material image change. This is much stronger evidence than inferring motion from an `.mp4` extension or declared model name. Exact-duplicate ratios are much lower because compression reconstruction fluctuates slightly.

Cut times (seconds, first displayed frame after each cut; ±one frame for display rounding):

| Video | Cuts |
|---|---|
| LV #1 | 1.60, 3.90, 5.80, 7.90, 9.60, 12.00 |
| LV #2 | 1.60, 3.70, 5.50, 7.80, 9.20, 11.60, 13.50 |
| LV #3 | 3.00, 6.00, 9.00 |
| Event #1 | 1.40, 3.40, 5.30, 7.50, 9.60, 11.50, 13.80 |
| Event #2 | 1.30, 3.20, 5.40, 7.10, 9.20, 11.50 |
| Drake #1 | 1.30, 3.40, 5.20, 7.50, 9.50, 11.40, 13.60 |

### Does frozen_frame_ratio = 1.0 accurately describe the footage?

**Yes as an operational within-shot near-static measure; no as a literal all-frame duplication claim.** The three saved Core visual reports record `frozen_ratio=1.00`. Baseline `vision/physics.py:332–344` skips detected cuts and nonadjacent samples; `vision/cinematography.py:338–345` classifies sampled normalized grayscale MAD <0.0055 (about 1.4025/255) as frozen. It is therefore conditional on sampled, eligible pairs. It does not mean 100% of all frames are identical, nor does it determine whether the stillness was intended.

This independent all-frame low-resolution analysis excludes the visible cuts and reaches 1.0 with a much stricter threshold. Including cuts yields 98.44–99.16%. Sensitivity at 0.05 remains 99.58–100% within shots. Near-static content is verified; the generation/provider reason is not. LV #3's template has no explicit movement requirement and should not fail purely for still photography. In the other five, saved descriptions/prompts ask for visible changes that the final images do not demonstrate. A locked camera can still require moving subjects; conversely, an intentional held photograph can be correct.

### Audio signal baseline — no listening claim

| Video | Integrated LUFS | True peak dBTP | LRA LU | 50 ms windows below -50 dBFS |
|---|---:|---:|---:|---:|
| LV #1 | -15.12 | -0.76 | 3.1 | 1.06% |
| LV #2 | -14.09 | -1.02 | 1.1 | 0.00% |
| LV #3 | -14.00 | -2.97 | 1.8 | 0.42% |
| Event #1 | -15.12 | -0.51 | 10.6 | 0.94% |
| Event #2 | -14.06 | -3.77 | 4.9 | 70.00% |
| Drake #1 | -27.69 | -5.84 | 9.8 | 18.67% |

All have non-silent audio streams; no measured true peak exceeds 0 dBTP. The repository advertises -14 LUFS; that is a project delivery target, not a universal advertising standard. Drake is 13.69 LU below it (VID-008). LV #1 and event #1 are approximately 1.12 LU below it; do not overinterpret a 0.12 LU excess beyond a ±1 tolerance across analysis/tool versions. LV #1/#2 audio outlasts video by 100 ms; LV #3/event #2 differ by 10/16 ms. This is stream-duration tail evidence, not lip-sync proof.

Event #2 has long low-energy intervals (e.g. 0.35–2.00, 3.10–4.40, 4.60–5.65 s), although gated integrated loudness is near -14. Its saved shot audio cues request beeps/silence/clicks, so this is not automatically missing music. Drake has a 14.50–15.00 s low-energy tail. Music generation is declared in traces, but actual musical character, voice content, distortion, emotional appropriateness, transitions and perceived sync remain unassessed. Sparse sound can be intentional; integrated loudness alone cannot establish a coherent sound bed. Amplitude rises near some cuts do not establish purposeful edit-to-beat sync, especially with event effects and no audible playback.

## Finding register: observable defects, not implementation causes

| ID | Severity / confidence | Verified observation and timestamps | Creative damage / boundary |
|---|---|---|---|
| **VID-001** | P1 / high measurement; intent conditional on saved plan/prompts | Every detected shot is near-static. LV #1 3.90–7.90 s does not show planned rising slats/stud assembly; event #1 0–1.40 s does not show tearing; event #2 1.30–11.50 s does not show typing/progress/playback | Removes causal action/payoff. Five action-dependent cuts affected; not a blanket ban on stills and not proof of a provider failure |
| **VID-002** | P1 / high visual | Drake 3.40–5.20 s contains nonsensical lettering; event #2 1.30–11.50 s contains dense pseudo-code/interfaces; event #1 11.50–16.00 s contains unresolved scribbles/signage | Text/UI credibility and readability break. Short composited captions are often readable and should be distinguished from generated scene text |
| **VID-003** | P1 / high for visual changes | LV #2 0–1.60 s black rounded duffel → 1.60–3.70 s brown canvas-like bag → 5.50–7.80 s orange-brown leather bag → 7.80–9.20 s rigid-looking case | Recurring product cannot be followed consistently. Exact authentic SKU/material is unverified without approved references; no counterfeit claim |
| **VID-004** | P1 / high | LV #3 3–6 s film/photography set under “What it does”; 6–9 s camera under “Made for you” | Off-category middle implies filmmaking/cameras rather than the brief's fashion/luggage house; correct URL cannot repair the proposition |
| **VID-005** | P1 / high factual | Event #2 11.50–14.00 s overlay “£4,000 IN PRIZES”; actual brief specifies “$4,000” | Objective promotional misinformation; does not depend on aesthetic preference or a model score |
| VID-006 | P2 / high luminance; subjective impact | Event #2 0–1.30 s mean luma 8.89/255, 96.83% below 16; very small text on dark blue | Weak visual hierarchy and opening-hook legibility; does not meet the stricter global near-black detector and is not an encoding blackout |
| VID-007 | P2 / high evidence gap | LV #1 0–1.60 s overlay “198 pieces” | Number is not substantiated by the supplied brief/reference assets. Unsupported is not the same as proven false |
| VID-008 | P2 / high signal; perceptual effect unassessed | Drake entire 0–15 s, -27.69 LUFS against project target -14 | Material delivery-level inconsistency. No allegation of total silence or bad musical taste without listening |
| VID-009 | P2 / medium subjective | Drake 0–13.60 s is largely annotation/web-page imagery; 13.60–15 s ends on a laptop/URL | Stronger visual promotion of an annotation experience than a clearly articulated artist proposition. Brief did not mandate Drake's face, so its absence is not itself a defect |

Full observation records with times, strengths and confidence are in [03_review.json](evidence/03_review.json), also embedded in the baseline JSON. No hidden human ratings, model-ranking results or audience preference claims are implied.

## Individual video reports

### Louis Vuitton #1

[Contact sheet](evidence/03_louis-vuitton-1_contact.jpg). Brief: a Paris fashion house founded in 1854 as a trunk maker, with luggage, bags and other collections. Saved idea: submerged trunk assembly.

- **Visible strengths / cinematography:** the underwater/brass/green palette is coherent and more distinctive within this submission set than a generic product montage. Macro and wider views give compositional variety. These are single-auditor visual judgments, not originality research or professional preference data.
- **Defects / temporal identity:** VID-001, VID-007. The slats at 3.90–5.80 s, studded fabric at 5.80–7.90 s and open trunk/bubbles at 9.60–12.00 s hold still; there is no visible assembly. A viewer must infer the transformation from unrelated tableaux. Product authenticity and exact model consistency cannot be verified from these component views without an approved reference.
- **Light / color:** last shot 12.00–14.20 s is dark (mean luma 35.31, 46.99% below 16). It may be a deliberate mystery treatment, but reduces hero-product readability; not a black-frame failure. Brass highlights and green water remain consistent.
- **Text / brand:** “Louis Vuitton” overlay at 9.60–12.00 s is readable; the initial “198 pieces” is unsupported. No verified brand-reference match for the rendered trunk/logo.
- **Story / hook / emotion:** intriguing submerged object opens the cut; completion should be the payoff, but no build action occurs and the final lamp-lit trunk does not clearly resolve a purchase/heritage proposition. Emotional effect is an auditor inference, not measured audience response.
- **Rhythm / sound:** seven 1.6–2.4 s holds; cut variation exists but has no within-shot development. Audio signal: -15.12 LUFS / LRA 3.1; not heard. No claim that bubble/metal sounds are present or synchronized.
- **Against internal scores:** Q 0.6500 reject; composition 0.8968, physics 0.8989, motion 0.5. Independent finding agrees on stillness but shows why high geometry/physics scores are not evidence of an executed assembly. Semantic and OCR evaluations timed out; absent evidence is not a pass.

### Louis Vuitton #2

[Contact sheet](evidence/03_louis-vuitton-2_contact.jpg). Brief as above; creative trace depicts a musician's bag travelling through an airport/aircraft and everyday misuse.

- **Visible strengths:** airport/counter/security/cabin/car progression supplies a recognizable journey. The contrarian luxury-in-everyday-use concept has a legible direction; irreverence is not automatically slop.
- **Identity / artifacts:** VID-003 is the decisive defect: color, silhouette, handle arrangement and apparent material shift between the recurring bags. At 7.80–9.20 s it looks like a rigid case; later “Still soft-sided” at 9.20–11.60 s does not make those objects the same product. This is cross-shot continuity failure, not observed dynamic morphing within a shot.
- **Motion / rhythm:** VID-001; eight held frames with hard cuts, 1.4–2.4 s each, cannot show dragging/shoving/compressing described in prompts. Only stills of intermediate situations are shown.
- **Composition / light:** consistent muted cinematic travel grading, mostly low-key; the pizza-in-bag frame at 3.70–5.50 s has 35.32% pixels below 16 at the representative sample. Shadows are not proof of exposure failure. Reframing varies but is not moving camera footage.
- **Brand / story / hook:** black bag opening could advertise many travel brands. Later toilet placement at 11.60–13.50 s is conspicuous but may damage luxury desirability; that is a subjective brand-fit risk. Ending “Louis Vuitton” at 13.50–15.50 s restores a name without resolving the product mismatch. No requirement to show all collections is inferred.
- **Typography / sound:** short overlays are readable. Audio is -14.09 LUFS / LRA 1.1, no detected 50 ms silence windows; musical appeal/sync unassessed.
- **Internal comparison:** renderer-only output, no saved Core Q or visual/semantic evaluation. It must not be labelled accepted or assigned an invented internal score.

### Louis Vuitton #3

[Contact sheet](evidence/03_louis-vuitton-3_contact.jpg). Saved planner explicitly used the generic offline template.

- **Brand / brief:** first 0–3 s has LV-like patterned material and metal emblem; authentication unverified. VID-004 at 3–9 s: filming equipment does not explain the fashion house. “What it does” and “Made for you” are readable but semantically uninformative. Final 9–12 s luggage/URL returns to category without a reason to care.
- **Cinematography / temporal consistency:** warm, softly lit photographic images are technically legible. No specific subject-action requirement exists in the template; static photography is not independently marked failed generation here. There is no coherent recurring product to validate across the camera shots.
- **Editing / narrative / emotion:** four identical three-second holds feel like a generic presentation. A brand emblem is a recognition cue, but the middle loses the promise rather than developing it. “No emotional progression demonstrated visually” is a qualitative observation, not audience measurement.
- **Typography / sound:** composited copy and URL are clear. Camera screen lettering is visible, but small-letter accuracy is not verified at contact-sheet scale. Audio -14.00 LUFS / LRA 1.8; not heard.
- **Internal comparison:** Q 0.6608 reject, composition 0.898, geometry 0.9531, motion 0.5. Independent audit finds four shots; internal `shots_detected=3` misses a boundary. High composition scores do not establish fashion relevance. Semantic/OCR timed out.

### No Slop Allowed #1

[Contact sheet](evidence/03_no-slop-allowed-1_contact.jpg). Brief: a one-day 36 Labs × fal hackathon at Ramen Space, Dalston, turning briefs into videos, $4,000 prizes.

- **Concept / hook:** tearing a paper brief is a tactile hook and the paper's reuse/damage gives a possible making-process metaphor. VID-001: opening 0–1.40 s is already a held tearing pose; later folds/scraps never visibly change.
- **Typography / brand:** “ONE DAY”, “$4,000” and “NO SLOP” overlays are readable, with correct dollar currency. Generated handwriting/imitation marks at 3.40–5.30 s and scribbles at 11.50–13.80 s are inconsistent with a clean, precise event proposition. Final neon at 13.80–16 s does not reliably establish the venue's full name; no exact logo authentication.
- **Identity / artifacts:** paper size/layout/content changes across scenes. Because the premise includes tearing/annotations, some changes are intended; correspondence to one physical brief is unverified. No live within-shot identity deformation is observed. Greasy paper/food on keyboard at 5.30–7.50 s is visible; a subjective hygiene/brand tone issue, not a technical defect by itself.
- **Cinematography / color:** tactile warm interiors, top-down details and side angles give useful variation. The final neon is a strong palette jump, but may intentionally mark arrival/end-of-day. Not counted as exposure flicker within a shot.
- **Story / rhythm / emotion:** eight 1.4–2.3 s held images hint at a day of making, but do not show a satisfying finished-video payoff or clearly readable complete event message. No genuine audience engagement measurement.
- **Audio / internal:** -15.12 LUFS, LRA 10.6, near-silence 0.94%; whether dynamics enhance the paper metaphor requires listening. Renderer-only trace has no Core acceptance score.

### No Slop Allowed #2

[Contact sheet](evidence/03_no-slop-allowed-2_contact.jpg). Same actual event brief; saved concept “Error-Driven Development — Debugging as Drama.”

- **Hook / readability:** VID-006 at 0–1.30 s is extremely dark with a tiny error message. It is not a fully black frame. At 1.30–3.20 s, 68.20% of sample pixels are below 16; 7.10–9.20 s is 80.86%. This may evoke terminals, but it demands reading rather than quickly showing a promotional benefit.
- **Motion / narrative:** VID-001/002: error/typing/render-progress scenes stay fixed. A suggested error-to-success arc exists in the captions, but output footage does not demonstrate working video. At 3.20–5.40 s the much brighter split interface creates a large shot-to-shot luma jump; no within-shot flicker is detected.
- **Brand / facts:** “24 HOURS. DALSTON.” and “36 LABS × fal” are readable overlays. VID-005: the 11.50–14.00 s price uses £, conflicting with $. Venue/event-title presentation is less explicit than the supplied brief. The code's small labels are not treated as verified event facts.
- **Style / rhythm / emotion:** seven 1.3–2.5 s hard-cut terminal holds provide technical context but little visual escalation; generic debugging drama may obscure the creative hackathon proposition. This is an editorial judgment, not an originality benchmark against unseen professional work.
- **Sound:** 70% of 50 ms windows are below -50 dBFS, while gated loudness is -14.06 LUFS / LRA 4.9. Sparse effects/silence are consistent with plan cues; whether timing works was not heard. No automatic sound defect is assigned from that percentage alone.
- **Internal comparison:** Q 0.6984 reject, composition 0.8904, geometry 1.0, exposure 0.1639, motion 0.5; low exposure score broadly matches the dark presentation. Internal detector reports 3 shots versus 7 independently detected. Semantic coverage 0.8/engagement 0.7 notes the £4,000 text but does not flag its conflict with the brief; this audit does. OCR timed out. All three measurements can coexist with poor factual/creative execution.

### Drake #1

[Contact sheet](evidence/03_drake-1_contact.jpg). Brief: Toronto rapper/singer/songwriter spanning hip-hop, R&B and pop; albums Take Care, Views, Scorpion; artist site URL.

- **Originality / brand:** the annotation-community premise is a specific cultural angle, not a random luxury/sports montage. Album-name overlays and `DRAKERELATED.COM` connect to supplied facts. However, VID-009: Genius-like pages dominate 0–13.60 s; the first recognizable brand cue is the annotation site. Lack of Drake's face is not itself a breach of the brief.
- **Typography / artifacts:** VID-002: malformed words at 0–1.30 s and especially 3.40–5.20 s are visible; other shots demand reading dense annotations in under 2.3 s. Clear album overlays cannot make the surrounding pseudo-text trustworthy. No claim of precise lyric accuracy or rights clearance is made.
- **Motion / narrative:** static cursors/pages cannot show the scrolling, competing annotations and tab interactions in creative prompts. Eight holds give topic changes, but little observable dramatic progression. 13.60–15 s laptop/URL is a destination cue rather than a clear visual payoff.
- **Composition / lighting:** screen crops and diagonal views repeat; screen-white and dark windows alternate sharply. The 3.40–5.20 s frame has mean luma 226.65 and 65.76% above 235; at 5.20–7.50 s, 54.09% is below 16. These describe a strong brightness change, not a sensor-clipping diagnosis. A white web page can intentionally be bright.
- **Identity / sound:** recurring screen/UI identity is inconsistent; no authenticated performer/product reference is present, so artist likeness cannot be evaluated. VID-008: -27.69 LUFS / LRA 9.8, 18.67% near-silent windows; no judgment of music genre, vocal content or synchronization without hearing it.
- **Internal comparison:** renderer-only trace; no saved Core verdict or score. No fabricated Q or retrospective acceptance.

## What “good” means for this independent benchmark

Professional standards emphasize the connection between a creative idea, execution and audience impact. Cannes Film Lions explicitly judges those three areas and asks for brand storytelling; D&AD describes practitioner judgment spanning ideas, craft and impact. These sources support the *principles*, not numerical comparisons to these submissions: [Cannes Film criteria](https://www.canneslions.com/awards/lions/film), [D&AD judging](https://www.dandad.org/awards/judging) (accessed 1 December 2026).

The following is this audit's proposed operational rubric, not an official awards scoring formula. No current professional-ad comparisons, human ratings or preference data were collected.

| Dimension | Good advertising should demonstrate | Repeatable question / evidence |
|---|---|---|
| Originality | A purposeful, non-interchangeable idea, beyond novelty for its own sake | Could the same idea advertise an unrelated brand with only its logo swapped? Review actual reference set before claiming novelty |
| Brand specificity | Accurate recognizable product/brand identifiers and proposition | Identify the promoted brand/category/required facts without reading the brief; verify every mandatory fact |
| Narrative clarity | Hook, development and payoff comprehensible within duration | What changes, why does it matter, what is the final takeaway? Test at normal speed |
| Cinematography | Composition, lens/light/color serving the message | Hero visibility, intentional framing, consistent visual grammar; no automatic penalty for low-key images |
| Temporal consistency | Believable continuity and fulfilled action | Same product/person between scenes; action/end state visibly achieved; intentional stills permitted |
| Editing rhythm | Sufficient reading/action time and motivated transitions | Normal-speed comprehension, shot duration map, cut/action/audio relationship |
| Typography | Accurate, readable, correctly timed copy and marks | Mobile-size legibility, exact brand/prize spelling/currency, stable overlays, no deceptive UI text |
| Sound design | Appropriate, intelligible, intentional audio/silence and transitions | Actual listening at controlled playback level; mix/loudness/clipping checks plus perceptual fit |
| Emotional impact | Intended feeling that builds toward the proposition | Reviewer describes felt arc before seeing the intended emotion; no preference invented from a waveform |
| Overall creative effectiveness | A persuasive, memorable response to this specific brief | Unaided brand/message recall and qualified blind review; business effectiveness requires real outcome data |

### Professional reference acquisition plan

No professional reference video was acquired/decoded, so this report does **not** claim the six cuts score below specific professional films. Legally accessible web pages about awards are not decoded film evidence.

Acquire three short references through advertiser/agency official players or rights-holder-provided files: (1) luxury/travel product story with recurring identity, (2) event/software promotion with readable graphics, (3) music/artist promotion with sound-led editing. Select one excellent intentionally photographic/graphic treatment among them to avoid a motion-only bias. Prefer 10–30 s comparable delivery formats. Candidates must have an exact official source URL, advertiser/title, date, duration, permission/access status, streaming-versus-local restriction and any download prohibition recorded before viewing.

Use streaming when downloading is not authorized; request a review copy if reproducible local analysis is required. Do not bypass DRM/paywalls or redistribute media. Store only metadata, notes, authorized small excerpts/contact sheets where allowed, and hashes of permitted files. Three reviewers must actually watch/listen before scoring. Record unavailable dimensions as unassessed. Reference acquisition is future research, not permission to run generation or make paid requests.

## Repeatable before-and-after procedure and acceptance

1. **Lock inputs and evidence.** Use all six current outputs as the regression set; select LV #2, event #2 and Drake as a three-video pilot covering identity, factual UI/typography and artist storytelling. Pin the same briefs, intended modalities, required facts, aspect/duration and approved references. Hash source/output files and preserve every candidate, not just winners. Do not change the brief to make the new video easier.
2. **Run objective audit identically.** Decode integrity, technical streams, full low-resolution difference/cut analysis, labelled intended stillness, key fact/overlay checks, audio signals. Keep thresholds and tool versions fixed or reprocess both generations if changed. Add manual confirmation for any detector flag; dark footage and intentional silence are allowed.
3. **Blind audiovisual review.** Three reviewers with advertising/editing/product expertise, randomized labels/order, same device, controlled playback level and normal-speed viewing/listening. Evaluate each once without the brief for unaided brand/message recall, then with it for factual compliance and the ten rubric dimensions. Rate 1 unusable, 2 major weakness, 3 coherent but ordinary, 4 strong and brief-specific, 5 exceptional; allow N/A/unassessed and show disagreements. Do not substitute a model's self-score for viewers.
4. **Hard gates.** Zero critical factual/currency/brand errors; zero unapproved identity changes in a recurring hero; no invalid or unintentional black segments; every required action visibly achieved or explicitly redesigned into an approved still/graphic treatment. No universal maximum frozen ratio. For this product's delivery target, aim -14±1 LUFS and ≤-1 dBTP, with intentional alternatives documented; any decoded clipping requires review. For motion/graphic treatments, validate the actual intended movement rather than background pixel noise.
5. **Accept a recovery candidate.** All hard gates; median ≥4/5 on brand specificity, narrative clarity, typography and temporal consistency, and ≥1 point improvement on overall effectiveness against its paired original. No critical regression in the other assessed dimensions. Sound and emotional impact require actual playback/listening before final acceptance. Report per-video paired scores and each reviewer's votes, not a manufactured statistical claim from three people. A disagreement on identity/facts is reviewed before acceptance.

For objective facts, future regression acceptance is explicit: event prize is `$4,000`; LV hero identity matches the approved reference; camera-set/camera imagery cannot stand in for the fashion-house proposition without an explicit relevant concept; generated UI/text must be readable and factually correct or replaced by intentionally non-readable background texture with the message conveyed elsewhere. These gates target observed failure modes without prescribing one aesthetic.

## Verification, missing evidence and next owner actions

Delivered [audit script](evidence/03_audit.py), [machine baseline](video_baseline.json), [timestamped review](evidence/03_review.json) and six small JPEG contact sheets. The measured files are the exact baseline worktree binaries, not newly generated substitutes. No application test suite was needed for this report-only change; scripts and JSON were checked separately.

Missing: original source keyframes/clips, standalone competition manifests and effective provider/run lifecycle records; brand-approved product/character references; full audio listening and continuous audiovisual review; professional reference films and independent human-panel data. Consequently no provider root cause, real-world conversion effect, soundtrack quality score or global novelty ranking is claimed. Missing sources limit attribution, not the verified final-file observations.

Agent 01 can use observable identity/action/text defects as regression fixtures. Agent 02 can investigate lifecycle/resource causes using original journals if recovered. Vision/semantic owners should compare their findings against visible product/factual errors rather than treating geometry or a near-threshold Q as creative success. This branch stops at investigation and does not implement any of those changes.
