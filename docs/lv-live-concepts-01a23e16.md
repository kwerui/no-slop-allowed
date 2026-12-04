# Recovered live Louis Vuitton concepts (fal request 01a23e16, anthropic/claude-sonnet-5.5, 2026-12-03)

Verbatim model output, unedited. Usage: 4988 prompt / 13619 completion tokens, billed $0.146166.
Both concepts were rejected by validation only on machine-contract fields (identity keys, capability_id, fallback, verbatim year sentence); see tests/test_planner_live_contract.py. No quality claim is made.

## The Same Clasp

- **central_idea**: One brass clasp links a trunk maker's bench to a modern Paris street, showing that every object began with the same craft.
- **narrative_device**: A recurring brass clasp that is turned, fastened and echoed as the film moves from trunk to bag to shoe.
- **story_logic**: The film starts with leather being stitched. It moves to a trunk clasp locking, then a traveller loading the trunk. A hand then fastens a bag's brass clasp, a woman carries the bag along the Seine, and a shoe steps onto wet cobblestones. The clasp gesture rhymes across the founding trunk and the wider collection without any invented specifications.
- **message**: Louis Vuitton is a French fashion house founded in Paris in 1854 as a trunk maker, and its collections include luggage, handbags, clothing, shoes and accessories.
- **emotional_intent**: Curiosity that settles into quiet recognition as the craft thread becomes visible across the objects.
- **production_complexity**: 2

**Art direction**

- identity: Heritage craft meeting contemporary Paris, shown through tactile close detail and calm wide frames.
- palette: Warm tan leather, brass gold, deep espresso #2A1D14, soft ivory #F3EBDD, and cool dawn grey-blue for the street scenes.
- materials: Stitched leather, waxed thread, polished brass, tissue-soft canvas, wet stone.
- lighting: Low warm lamp light in the workshop shots, soft overcast morning light outdoors, and specular glints on brass.
- composition: Centred object-led frames with generous negative space, and a brass clasp near the frame centre in the clasp shots.
- camera_language: Slow, deliberate moves such as a push in, a pan or a hold. No handheld shake.
- typography: Small, light, widely tracked serif-style lettering in ivory, added deterministically as overlays only.
- continuity: The same tan leather and warm brass tone appear in every shot. The clasp is the visual rhyme between the trunk and bag shots.
- atmosphere: Quiet, confident and unhurried.
- rendering: {'background': '#2A1D14', 'text_color': '#F3EBDD', 'fit': 'cover', 'box_opacity': 0.0}

**Self-assessment (advisory)**: {"brand_specificity": 4, "originality": 3, "message_clarity": 5, "emotional_potential": 3, "visual_storytelling": 4, "technical_feasibility": 4}

**Storyboard**

| # | dur | modality | subject action | camera | keyframe (start) | end state | refs | audio |
|---|---|---|---|---|---|---|---|---|
| a1 | 5.0 | generative_motion | a needle draws waxed thread through the leather | slow push in | Close macro of tan leather panel on a worn workbench, a steel needle and waxed thread poised at the first stitch hole, warm lamp glow. | The thread is pulled taut and a completed stitch sits in the tan leather. | lv-leather | The score opens sparse and quiet, with a single sustained string line beginning the build. |
| a2 | 5.0 | generative_motion | the brass clasp is turned and locks | static | Brass clasp of a leather-bound travel trunk in tight close-up, key-light glinting off the metal, open and ready to turn. | The clasp sits closed and locked, with the brass glinting. | lv-trunk | The score builds gently as a second instrumental layer joins and a small rhythmic pulse begins. |
| a3 | 5.0 | generative_motion | a traveller lifts the trunk onto a luggage cart | pull out | Traveller in a long coat bending beside a tan leather trunk with brass fittings on a quiet station platform, soft haze, cart waiting beside them. | The trunk rests on the luggage cart in a wide platform view. | lv-trunk | The score swells slightly with warmer harmony as the scale widens. |
| a4 | 5.0 | generative_motion | a hand fastens the bag's brass clasp | static | A gloved-free hand above a structured leather handbag, brass clasp open, in a tight centred close-up against soft grey daylight. | The clasp is fastened and the bag sits closed. | lv-bag | A brief pause in the score, with a held chord and the pulse softening before the resolve begins. |
| a5 | 5.0 | generative_motion | a woman walks along the Seine carrying the bag | pan right | Woman in a neutral coat at the start of a riverside walkway beside the Seine, carrying a structured handbag, pale morning mist over the water. | The woman has walked across the frame and the bag is still visible on her arm. | lv-bag | The score resolves into a flowing melodic theme as the walk begins. |
| a6 | 5.0 | generative_motion | a shoe steps onto wet cobblestones | tilt down | Low angle on wet Paris cobblestones with a polished leather shoe lifted just above the stones, reflections of pale morning sky in the puddles. | The shoe is planted on the cobblestones and the frame holds still. | lv-shoe | The score resolves to a final warm chord and fades out as the name appears. |

**Per-shot detail**

### a1 — Establish the craft origin through hand stitching.

- subject: Tan leather panel with needle and waxed thread
- composition: Macro close-up with the stitch line running diagonally and shallow depth of field.
- lighting: Warm low workshop lamp from the left with soft falloff.
- overlays: [{"text": "founded in Paris in 1854 as a trunk maker", "role": "factual", "fact_id": "fact_fa2f18a4e20d8d1fcf96b9b235830926", "animation": {"type": "fade_in", "duration_s": 0.8}}]
- continuity: null
- rendering: null

### a2 — Show the trunk being secured and introduce the clasp motif.

- subject: Brass clasp on a leather travel trunk
- composition: Tight centred frame with the clasp at the middle and leather texture filling the sides.
- lighting: Warm key light skimming the brass to produce a clear glint.
- overlays: []
- continuity: {"mode": "same_identity", "expectation": "The trunk shows the same tan leather and warm brass tone as the stitched leather in the previous shot."}
- rendering: null

### a3 — Move the trunk out into the world as a traveller's object.

- subject: Traveller and leather trunk on a station platform
- composition: Medium shot pulling out to a wide platform view with the trunk in the lower-centre frame.
- lighting: Soft diffused daylight through a station roof with light haze.
- overlays: []
- continuity: {"mode": "same_identity", "expectation": "The trunk with its tan leather and brass hardware is clearly the same object as in the previous shot."}
- rendering: null

### a4 — Echo the clasp gesture on a handbag, jumping from founding trunk to present collection.

- subject: Hand fastening a handbag's brass clasp
- composition: Tight centred frame placing the clasp at the same position as in shot 2.
- lighting: Soft overcast morning light with a gentle brass glint.
- overlays: []
- continuity: {"mode": "intentional_discontinuity", "expectation": "The cut jumps from the platform to a modern bag, with the clasp framed in the same centred position as in the trunk clasp shot."}
- rendering: {"transition_in": {"type": "dissolve", "duration_s": 0.5}}

### a5 — Carry the bag into Paris life.

- subject: Woman walking with a handbag along the Seine
- composition: Wide-to-medium tracking frame with the river on one side and the bag clearly visible.
- lighting: Soft overcast morning light with a pale reflection on the water.
- overlays: [{"text": "luggage, handbags, clothing, shoes and accessories", "role": "factual", "fact_id": "fact_fa2f18a4e20d8d1fcf96b9b235830926", "animation": {"type": "fade_in", "duration_s": 0.8}}]
- continuity: {"mode": "same_identity", "expectation": "The handbag carried by the woman matches the bag whose clasp was fastened in the previous shot."}
- rendering: null

### a6 — Close on a shoe step and the brand name, completing the collection range.

- subject: Shoe stepping onto wet cobblestones
- composition: Low frame, with the shoe landing near the centre and ample empty cobblestone space below for the name.
- lighting: Soft morning light reflected in the wet stone.
- overlays: [{"text": "Louis Vuitton", "role": "brand", "fact_id": "fact_5f5f4c6224f7855913089900a00edfbc", "animation": {"type": "fade_in", "duration_s": 1.0}}]
- continuity: {"mode": "same_identity", "expectation": "The setting is the same wet Paris morning street light as the previous riverside shot."}
- rendering: null

## First Light

- **central_idea**: A single wave of morning light travels across Paris and wakes each Louis Vuitton object in turn, as if the city itself were opening the day's luggage.
- **narrative_device**: Morning light acts as the protagonist and moves from rooftops through the atelier to a bag, a trunk and a shoe.
- **story_logic**: Dawn gold first touches Paris rooftops, then enters an atelier where curtains stir. It sweeps over a bag, drifts past a trunk on a steam-filled platform and lands on a shoe on wet stone. The objects are shown only as the light reaches them, so the collections are revealed one after another without a human lead or a craft-lineage timeline.
- **message**: Louis Vuitton is a French fashion house founded in Paris in 1854 as a trunk maker, and its collections include luggage, handbags, clothing, shoes and accessories.
- **emotional_intent**: Curiosity and gentle anticipation, like the start of a journey.
- **production_complexity**: 2

**Art direction**

- identity: A Paris dawn in which light, not people, leads the story.
- palette: Cool blue shadow #2E3A4F, gold light #E8C27A, ivory #F3EBDD, and tan leather and brass accents.
- materials: Zinc roofs, linen curtains, leather, canvas, brass, steam and wet stone.
- lighting: A single directional gold light source that moves through each shot against cool ambient blue.
- composition: Frames begin in shadow and a band of light enters from one side, so the lit object is revealed progressively.
- camera_language: Slow pans, pushes and holds that follow the direction of the light.
- typography: Small ivory serif-style lettering, added deterministically as overlays only.
- continuity: The gold light travels left to right through every shot, and the same blue-to-gold colour progression recurs.
- atmosphere: Hushed, luminous and anticipatory.
- rendering: {'background': '#2E3A4F', 'text_color': '#F3EBDD', 'fit': 'cover', 'box_opacity': 0.0}

**Self-assessment (advisory)**: {"brand_specificity": 3, "originality": 4, "message_clarity": 4, "emotional_potential": 4, "visual_storytelling": 4, "technical_feasibility": 4}

**Storyboard**

| # | dur | modality | subject action | camera | keyframe (start) | end state | refs | audio |
|---|---|---|---|---|---|---|---|---|
| b1 | 6.0 | generative_motion | sunlight moves slowly across the Paris rooftops | pan right | Wide dawn view over Paris zinc rooftops, a thin band of gold sunlight touching the farthest chimney while the foreground is still blue shadow. | Gold light covers the middle of the rooftop view and the foreground remains in cool shadow. |  | The score begins with a soft sustained pad that swells as the light arrives. |
| b2 | 6.0 | generative_motion | curtains stir as light fills the atelier | slow push in | Atelier window with pale curtains hanging still, a line of gold light on the sill, worktable with leather pieces behind. | The curtains are lifted and the leather on the worktable is fully lit. | lv-leather | The score gains a gentle melodic line as the light enters the room. |
| b3 | 6.0 | generative_motion | morning light sweeps across the bag | static | Structured leather handbag centred on a pale surface in blue shadow, the first edge of gold light entering from the left side of frame. | The bag is fully lit with the brass clasp glinting. | lv-bag | The score swells as the bag is revealed. |
| b4 | 6.0 | generative_motion | steam drifts across the platform past the trunk | pan left | Tan leather trunk with brass fittings alone on a station platform in blue shadow, thick white steam beginning to drift across the floor. | The steam clears and the trunk sits lit in gold light. | lv-trunk | The score holds a warm sustained chord as the trunk is revealed. |
| b5 | 6.0 | generative_motion | a shoe steps onto wet cobblestones | tilt down | Low angle on wet Paris cobblestones in cool shadow with a polished leather shoe lifted just above the stones, a band of gold light arriving from the left. | The shoe is planted on the lit cobblestones and the frame holds still. | lv-shoe | The score resolves to a final warm chord and fades out as the name appears. |

**Per-shot detail**

### b1 — Open on dawn light reaching Paris.

- subject: Paris rooftops at dawn
- composition: Wide rooftop view with shadow in the foreground and light entering from the left.
- lighting: Cool blue ambient with a thin band of gold sunrise.
- overlays: [{"text": "A French fashion house", "role": "factual", "fact_id": "fact_fa2f18a4e20d8d1fcf96b9b235830926", "animation": {"type": "fade_in", "duration_s": 0.8}}]
- continuity: null
- rendering: null

### b2 — Carry the light indoors to the atelier.

- subject: Atelier window with curtains and leather pieces
- composition: Window on the left third with the worktable and leather in the background.
- lighting: Gold light entering through the window against cool room shadow.
- overlays: []
- continuity: {"mode": "continuous_action", "expectation": "The gold light entering the window continues the left-to-right movement of the rooftop light in the previous shot."}
- rendering: null

### b3 — Reveal a handbag as the light reaches it.

- subject: Handbag lit by sweeping light
- composition: Bag at the centre on a plain surface, with light crossing from left to right.
- lighting: Gold light crossing a cool shadowed scene and catching the brass.
- overlays: []
- continuity: {"mode": "continuous_action", "expectation": "Light continues to enter from the left and move rightward, as in the atelier."}
- rendering: null

### b4 — Reveal the trunk and tie it to the founding date.

- subject: Leather trunk on a steam-filled platform
- composition: Trunk in the lower centre with platform depth behind it and steam crossing the frame.
- lighting: Gold light diffused through steam against cool station shadow.
- overlays: [{"text": "founded in Paris in 1854 as a trunk maker", "role": "factual", "fact_id": "fact_fa2f18a4e20d8d1fcf96b9b235830926", "animation": {"type": "fade_in", "duration_s": 0.8}}]
- continuity: {"mode": "intentional_discontinuity", "expectation": "The scene moves from the interior bag to a station platform, while the same blue-shadow-to-gold light progression continues."}
- rendering: null

### b5 — Land the light on a shoe and close on the brand name and the collections.

- subject: Shoe stepping onto wet cobblestones
- composition: Low frame with the shoe landing near the centre and clear stone space below for the lettering.
- lighting: Gold light fully across the street with reflections in the wet stone.
- overlays: [{"text": "luggage, handbags, clothing, shoes and accessories", "role": "factual", "fact_id": "fact_fa2f18a4e20d8d1fcf96b9b235830926", "animation": {"type": "fade_in", "duration_s": 0.8}}, {"text": "Louis Vuitton", "role": "brand", "fact_id": "fact_5f5f4c6224f7855913089900a00edfbc", "animation": {"type": "fade_in", "duration_s": 1.0}}]
- continuity: {"mode": "intentional_discontinuity", "expectation": "The scene moves from the platform to a Paris street, while the gold light continues to enter from the left."}
- rendering: null

## Model pair review (advisory)

```json
[
 {
  "left_index": 0,
  "right_index": 1,
  "verdict": "distinct",
  "reason": "The first concept follows a recurring brass clasp gesture through a craft-to-collection object lineage. The second uses a travelling beam of morning light as the protagonist, revealing each object as it arrives. The visual progressions also differ: macro stitching and clasp rhymes versus rooftops and an atelier window that open into a light reveal.",
  "left_mechanism": "One brass clasp links a trunk maker's bench to a modern Paris street",
  "right_mechanism": "A single wave of morning light travels across Paris and wakes each Louis Vuitton object in turn",
  "left_visual": [
   {
    "shot_index": 0,
    "quote": "a steel needle and waxed thread poised at the first stitch hole"
   },
   {
    "shot_index": 1,
    "quote": "Brass clasp of a leather-bound travel trunk in tight close-up"
   }
  ],
  "right_visual": [
   {
    "shot_index": 0,
    "quote": "a thin band of gold sunlight touching the farthest chimney"
   },
   {
    "shot_index": 1,
    "quote": "Atelier window with pale curtains hanging still"
   }
  ]
 }
]
```
