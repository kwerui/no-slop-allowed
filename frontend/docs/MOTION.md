# Organic motion

- 150 ms for hover and subtle press feedback, scale 0.98.
- 220 ms for revealing optional settings.
- 320 ms for the supplied result appearing.
- Easing: cubic-bezier(0.2, 0, 0, 1).
- Reveals move 6 px and fade in. No bounce, perpetual animation, artificial
  progress bar or animated quality score.
- System reduced motion disables transition, animation and press movement.

There is no selection indicator because there are no stage tabs. The pending
label only appears while a connected creator operation is actually running.
