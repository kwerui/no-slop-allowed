# Blind before/after review: rubric and procedure

This is the human check of artistic quality. It is kept apart from mandatory correctness: a film that fails a
mandatory check (wrong price, wrong product, broken file) is not certified, whatever its reviewers' scores.
Model-generated artistic scores (`source="model_prediction"`) are predictions. They are never reported as
human responses.

## Packet

```python
from core.artistic import blind_packet, ingest_blind_review
info = blind_packet({"before": "outputs/baseline/final.mp4", "after": "outputs/v2/final.mp4"}, "review/02-nike")
# give reviewers ONLY review/02-nike/packet/ (A.mp4, B.mp4, RUBRIC.md, responses.csv)
# keep review/02-nike/KEY_DO_NOT_SHARE.json away from reviewers until all responses are in
scores = ingest_blind_review("review/02-nike/responses-merged.csv", info["key"])   # source="human_review"
```

The labels are shuffled. Pass a `seed` to make the order reproducible.

## Procedure

1. Recruit at least 3 reviewers who did not work on the films. Record who reviewed, but not which label is
   which version.
2. Each reviewer watches every video twice, with sound, in the given order. For the next brief, alternate
   which version is shown first.
3. Each reviewer scores the eight dimensions independently, from 1 to 5. A dimension they cannot judge
   stays blank. They then name the video they prefer overall.
4. No discussion before submission, and no access to traces, prompts or scores.
5. Merge the CSVs, then call `ingest_blind_review`. Report:
   - the per-dimension mean and the number of ratings;
   - the preference count;
   - the spread of the ratings.

   Do not report a single blended number.

## Dimensions (1 = weak, 5 = exceptional)

| Dimension | Question |
|---|---|
| brand_specificity | Could this film only be for this brand or product? |
| originality | Is the idea or execution fresh, rather than AI-ad clichés? |
| narrative_clarity | Is the message clear on one viewing? |
| visual_composition | Framing, staging, light and colour |
| emotional_impact | Did it make you feel something? |
| editing_rhythm | Do the cuts and pacing serve the idea? |
| typography | Is the on-screen text legible, well placed and on-brand? |
| audiovisual_cohesion | Do sound and picture work together? |

## Interpretation limits

- With 3 to 5 reviewers, only large and consistent differences mean anything. Treat a difference in the
  means of less than 1 point as inconclusive.
- `deterministic_heuristic` observations (cut times, reading speed) carry no score. They explain the human
  ratings and do not replace them.
