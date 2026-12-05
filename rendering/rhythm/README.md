# Final-cut visual progression

Opt in through the existing storyboard's visual_rhythm settings, Creative Plan.production_visual_rhythm, or visual_rhythm in the Creative runtime configuration. Set style to luxury, energetic, minimalist or cinematic. Each shot can carry a visual_intent phase and authored reasons for a hold, cut or motif. Motifs name an approved reference ID and a narrative reason. The optional music_analysis must be the existing Phase 2 report bound to the placed soundtrack. A beat or change in audio alone provides zero visual progression evidence.

The renderer writes visual-progression.json beside the MP4. Frame intervals are half-open output indices after trimming and dissolved overlaps. The report uses the actual decoded video stream, checks count against the canonical timeline, and binds to the delivered MP4 SHA-256. The 1.5-second limit applies to confirmed no-change intervals, with intentional holds kept separate. Observed motion/composition change and semantically verified progression are separate states. The renderer still delegates final acceptance to Core.

Agent C's 77538ae clip report uses event:<shot>:<stage> CheckResults with state PASS, a source-time time_s interval, and evidence. Supply the existing reports via progression_evidence. A report needs the exact final clip asset hash and one matching shot ID. Events whose sampled interval was cut away or blended into an incoming dissolve supply no progression credit. No dependency or chronology assessment is repeated here. For retimed source files, event evidence must bind to the actual retimed bytes and their timebase. The current canonical pipeline has no independent speed-ramp field.

Adaptive timing uses Creative's existing action-preserving interval selector. The rhythm target can only rank legal frame-aligned trims. Verified event intervals join the protection range. An unverified event disables rhythm-specific adjustment. Timed overlays, environmental text, protected regions and externally fixed trims skip rhythm adaptation. The report emits edit-scope suggestions for changes that need re-evaluation. It does not automatically re-time copy, swap products or alter accepted event intervals.

The visual tests use authored footage, physical frame thresholds and deliberately faulty local sources. Thresholds are engineering heuristics. A protected source region contributes visibility provenance, and the report still requires independent evidence to certify semantic identity. The report detects canonical treatment stacking and visual distractions, but cannot identify every effect baked into arbitrary footage. It also does not estimate audience preference.

~~~powershell
python -m pytest rendering/tests/test_visual_progression.py
python -m rendering.tests.rhythm_rehearsal --out .tmp/rhythm-comparison
~~~

The rehearsal renders two 18-second edits of the same dial footage and locally authored music, using the existing renderer and the same interval selection function as Creative production. Bun is needed for the existing local music analyzer. The adaptive cut varies shot length, places the approved action earlier, retains a dial callback, and preserves the CTA hold. No models or external services are needed. See UPSTREAM.json and the retained licenses for source attribution.
