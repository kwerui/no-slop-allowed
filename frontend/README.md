# UNFLAT

A simple consumer interface: describe an idea, then watch and download the video.

```powershell
cd K:\\no-slop-allowed\\frontend
npm start
# http://127.0.0.1:4173
```

The composer has a single primary action and optional reference attachments.
Format, length and product link are tucked inside **Video options**. Appearance
follows the device. There are no stage tabs, sample runs, artifact imports,
quality dashboards, technical reports or engineering terminology in the product.
The result screen contains the video, **Download video** and **New idea**.

Until a real creator is connected, the primary action is **Save idea**. Ideas
persist locally. Creation is not simulated. Reference files stay in memory and
are not uploaded or retained across reloads.

## Development

Runtime has no dependencies. `npm test` checks the internal contracts;
`npm run build` writes the static application to `dist/`.
Install development dependencies with `npm ci` before `npm run test:browser`.
The browser suite uses existing Windows Edge; override `BROWSER_PATH` if needed.
Use `TEST_PORT` to run browser verification on a separate preview port.

`src/product.js` owns the consumer experience. `src/product.css` owns its
responsive design. `src/contracts.js` is an internal read-only adapter.

Integration is explicit and separate from the UI:

- `connectCreator(handler)`: handler receives `{brief, references}` and returns
  a promise resolving to `{traces, files}`. Only then does the button become
  **Create video** and actual pending operations show a working state.
- `showResult({traces, files})`: accepts the existing core trace and a Map of
  media entries `{kind:'video', file, url}`. Final selection comes from the trace;
  no measurements or internal identifiers are rendered.

These are frontend integration functions, not a claim that a backend service is
connected. Media URL lifecycle belongs to the host. No backend modules changed.

See [design](docs/DESIGN.md), [motion](docs/MOTION.md) and
[verification](docs/VERIFICATION.md).
