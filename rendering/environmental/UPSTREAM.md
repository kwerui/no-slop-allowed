# Environmental typography upstream sources

Sources are pinned and scoped to this package. Both licenses are MIT. No upstream project dependencies were installed.

| Source at pinned commit | Selected source file | SHA-256 of original bytes |
| --- | --- | --- |
| [SynthTiger c00cc7b](https://github.com/clovaai/synthtiger/tree/c00cc7bfa07f8178009ebaa41b64680b0e392701) | `synthtiger/layers/text_layer.py` | `3c0e77dd0d2871b7fa21d39640c4a9275d51baa9a208ab1c11b65331aa670b59` |
| SynthTiger | `synthtiger/utils/image_util.py` | `ec043df8038b257e73365b8dfe3d5a1e6280564ec77befbf38ecf42d4d8afa2b` |
| SynthTiger | `synthtiger/components/texture/base_texture.py` | `608b3f19663ea0114b329250ebc05092dfb3e09e8baa287da19e1611eb680e8d` |
| SynthTiger | `synthtiger/components/text_effect/text_border.py` | `f8587ecc4ae37f4383dbabeff0e81a517a8868ece33ae0d5a898e1e9262845a7` |
| SynthTiger | `synthtiger/components/text_effect/text_shadow.py` | `686f9ca2f299ce151aa3d38114ac9132bcd43157df177814e3ea8c334759270c` |
| [Planar AR dd63cd2](https://github.com/Nir-David-Duani/augmented-reality-planar/tree/dd63cd255cb61bd2d8df9997457c4550b31498ac) | `tracker.py` | `09e2062d283dbadd8aaa6c5478c9e5c359e78e302710b338939d8b67a3c01176` |
| Planar AR | `occlusion.py` | `4b5d54e6749ec522ce202c2a0e6e6f05f5cad301b7f46c9910312bf875f9addc` |
| Planar AR | `config.py` | `8dfb8928ef97e9fcad2e7fde27b54a23d632daaa900028ed47776559b04f0d43` |

The horizontal SynthTiger draw path uses Pillow bounds, preserves literal characters, and uses explicit font, size and alignment. Perspective warping uses premultiplied glyph alpha. The material, border and shadow adaptations use explicit parameters and sample the original frame for texture. Planar AR supplies SIFT matching, ratio filtering, homography refinement, and optional corner stabilization. UNFLAT disables pose hold and validates geometry and match support before drawing. Occlusion uses the copied composite operation with UNFLAT's source-bound semantic RLE.

## Integration

Use a video shot with a hash-verified source and the configured renderer font. The author supplies one specification per shot in `Plan.production_environmental_text`, keyed by the existing shot ID. A directly authored storyboard uses `shots[].environmental_text`. The canonical timeline carries the specification to the editor on its source video layer. There is no runtime dependency on either upstream checkout.

Required fields are `text`, `source_sha256`, `font_sha256`, `reference_frame`, `quad`, `plane`, `visibility`, `color`, and `font_size`. The two SHA-256 values identify the exact source and approved font. Coordinates are in original source pixels, clockwise from the top left. `plane` is the glyph raster width and height. `visibility` uses half-open, zero-based source-frame indices, independent of delivery FPS. Optional `tracking` maps every visible source frame to a quad or null for lost tracking. Omit it for local planar tracking. Optional `occlusion` includes the same `source_sha256` and a `frames` map of source-sized uncompressed semantic RLEs for the visible frames.

```powershell
python -m pytest rendering/tests/test_environmental_text.py
node --test frontend/tests/environmental-text.test.mjs
python -m rendering.tests.environmental_demo --out .tmp/environmental-demo
python -m rendering.tests.environmental_editor_demo .tmp/environmental-demo .tmp/environmental-editor
```

The first demo writes matching generic-overlay and surface-text MP4s from the Creative production adapter. The second imports the resulting canonical timeline into the local Backend editor, changes a text value, saves and reopens the project and runs native export. Use new output directories for each run. Both demos use locally authored footage and the installed local font. The editor needs Node, local loopback access, FFmpeg and FFprobe.

The current path supports bounded, square-pixel CFR planar video and a single configured font. Source trims and timeline frame-rate conversion use the existing renderer. Per-frame tracking loss leaves the frame unchanged and is recorded in `environmental-text.json`. The standard text checker and its provider authorization rules are unchanged. When environmental copy is a mandatory Core requirement, retain an authored mandatory overlay until Agent A wires the surface sampling contract into Core. The editor currently previews the source media and shows changed lettering in native export. A text edit re-renders the affected video source locally during export.
