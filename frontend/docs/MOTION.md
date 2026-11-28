# Organic motion specification

| Token | Duration | Use |
|---|---|---|
| Fast | 150 ms | Press, hover contrast, control feedback |
| Reveal | 220 ms | Disclosure content and chevron |
| Transition | 320 ms | Stage content and shared selection |

Easing: `cubic-bezier(.2,0,0,1)`. Stage content rises 8 px while fading in. No
oscillation, large travel, animated background or persistent decoration.

The shared journey indicator uses sampled critically damped spring response
`1 - (1 + ωt) exp(-ωt)`, `ω = sqrt(520 / 0.9)`, 320 ms. This is the critical
damping equivalent of ZALU's stiffness 520 / damping about 44 / mass 0.9. It
settles without overshoot. Interrupted stage changes start a new state transition;
the selected state stays authoritative. The theme indicator uses the same slow
duration with CSS easing; it is not presented as a spring simulation.

Press is `scale(.98)` for controls, including native disclosure summaries. Motion
affects transform and opacity; it does not animate layout. Native details lays out
its content immediately; the content fades/rises inside it and the chevron turns.
This avoids height interpolation glitches and preserves natural document flow.

The only loop is a low-amplitude opacity pulse on “Reading artifacts”, and only
while actual asynchronous work is pending. There are no simulated percentages or
counting score animations. Backend scores render at their supplied final values.

`prefers-reduced-motion: reduce` disables all CSS animation/transition and skips
the JavaScript spring. Press uses a static inset tint. Native disclosure and
stage navigation continue to work, with all content immediately available.

Future live events should reveal each actual artifact as it arrives. Determinate
progress may animate a transform only after the backend provides a numerator and
denominator. Completion may use a single 320 ms check reveal after real acceptance;
do not add confetti, invented improvements or a timed scripted sequence.
