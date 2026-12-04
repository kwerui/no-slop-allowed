"""Attributed, condensed MIT instructions. See UPSTREAM.md for the original sections."""

MARKETING = """Choose only techniques that serve the supplied objective, audience, and delivery context.
Creative Strategy Engine: Choose a relevant pain or desire as the anchor. Find a messaging angle at
the intersection of that anchor and the persona; use desire first for an aspirational luxury film.
Creative Mechanics: Decide how the audience arrives at the angle. With The Implied Answer, the
opening raises a question and the imagery answers it without stating the conclusion. With The Reframe,
start with a familiar perspective and let the story reveal a different one.
Hook Tactics: Curiosity opens a loop and withholds just enough for the viewer to want an answer.
It may be a visual hook. Pick a hook suited to the emotion and premise.
Visual Formats: Cinematic B-Roll builds a premium brand world through aesthetic desire;
Behind the Scenes gives access to the process when the brief supports it. Choose a format that delivers
the idea. Paid-social tactics, funnel mechanics and calls to action are optional and brief-dependent."""

SHOT_DIRECTION = """Shot Director: Build each shot in six layers: subject and action; shot size; angle and
height; lens and focus; camera move; pace and limits. Use the existing shot fields. Define the start
and end framing, direction, speed, and what stays fixed. Stage depth through foreground, midground,
and background where useful. Ask what the viewer learns or feels in each shot. Give a reveal time to
land and vary holds and moves with the story. Review screen direction, geography, scale and rhythm.
Prefer hard cuts. A shape, motion or composition match can connect two places; cut on action only
when the ending and next opening visibly share the same action. In the incoming continuity expectation
describe both the outgoing ending and incoming opening, including the matched detail or screen relation."""

CAMERA_FIELD = """Optional camera_dsl is one line of Camera DSL commands, supplemental to the exact approved
camera_movement. Use only for FLUX keyframes or Veo motion when it improves composition or defines an edit.
Use /DOLLYIN:SLOW for slow push in, /DOLLYOUT for pull out, /PAN:L or /PAN:R for the approved pan,
/TILT:UP or /TILT:DOWN for the approved tilt, and /STATIC for static or hold. One in-shot time window is optional.
Useful commands are /ECU, /HIGHANGLE, /INSERT:DETAIL, /CUTAWAY:DETAIL, /SCREEN:L2R, /AXIS:A-B,
/MATCHCUT:SHAPE and /MATCHACTION:LABEL. Use MATCHACTION only with continuous_action. Describe
the relevant subjects and visible boundary cues in ordinary storyboard fields; do not assume the model
knows a prior shot. Angle and height are distinct. Time windows are prompt guidance only."""
