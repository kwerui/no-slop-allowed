# Louis Vuitton — offline storyboard comparison

This uses the unchanged Louis Vuitton brief and the existing scripted **A Detail Travels** fixture. The annotations are manually authored to exercise the upstream integrations. The two variants went through the same production planner and HAPE preparation with fixture transport. There was no generation or audience assessment.

| Time | Original fixture | With adopted notes |
|---|---|---|
| 0–8 s | Stitch and brass rivet in extreme close-up. Slow push in to an ivory stitch. | `/ECU /INSERT:STITCH 0-6s: /DOLLYIN:SLOW`. FLUX receives the opening composition. Veo receives the timed forward path and existing ending. The outgoing cue locates the brass circle at frame center. |
| 8–16 s | Three-quarter closed trunk. Slow push in toward its clasp. | `/HIGHANGLE /MATCHCUT:SHAPE /DOLLYIN:SLOW`. The trunk opens the shot at an oblique camera angle. Its clasp carries the brass circle into the same frame position across a hard cut. |
| 16–24 s | The bag carries the material motif into the present. Slow push in to the handle and trim. | Same shot and approved reference. |
| 24–30 s | Louis Vuitton signature on a tobacco field. | Same exact title and duration. |

The visual detail opens a curiosity loop and the trunk reveal supplies its context. The match is an editorial intention on the left ending and right opening. The current evaluator has no dedicated verification for this cross-object graphic match. Timestamps in the Veo text are guidance and provide no frame-level guarantee.

Run the comparison with `python -m pytest -q tests/test_upstream_direction.py`. It checks the actual planner request, schema-checked HAPE compilation, both sides of the cut, rejection of invalid commands, and equality of the canonical shots, facts, mandatory copy and reference hashes.
