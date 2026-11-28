# Verification / consumer interface

Verified on 28 November 2026:

- 11 contract-adapter tests pass, including actual renderer compiler output.
- 4 browser scenarios pass in Microsoft Edge.
- Static build passes.

Browser checks cover light/dark at 1440, 390 and 320 px, horizontal overflow,
absence of engineering controls and terminology, exactly two default buttons,
idea persistence, optional fields, reference removal, actual video playback and
download, new-idea focus, creator failure and system reduced motion.

Result tests use a repository semantic-demo clip with explicitly test-only trace
association. No generated result or score is invented in the production UI.

Current screenshots:

- [Desktop](screenshots/1440-composer-light.png)
- [Mobile dark](screenshots/390-composer-dark.png)
- [Minimum width](screenshots/320-composer-light.png)
- [Video result](screenshots/result.png)

No live creator service is connected. The default action saves an idea. The
integration seam is tested with a supplied handler, including an actual pending
promise and a failure. This does not claim an end-to-end generation service.
