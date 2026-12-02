# Flower pilot

Run from the repository root with the project environment and local FFmpeg installed:

```text
python -m creative.experiments.run_flower_pilot --dry-run --out <report.json>
python -m creative.experiments.run_flower_pilot --offline --out <new-output-directory>
python -m creative.experiments.prepare_flower_pilot --out <new-reference-directory>
python -m creative.reference_edit --out <separate-filmed-reference-edit-directory>
```

The dry run verifies the exact brief/reference/source hashes and enumerates two shared keyframes and two matched shots on each motion route. Its reference strings are unresolved placeholders, never uploads. It reserves 24 evaluation request slots, for a total request cap of 30; the exact priced evaluation graph remains unverified. No complete advertisement is requested from real models.

Offline mode uses one Core `ExecutionConfig`, `ProviderGateway`, deadline and journal with an explicit local fake transport. Its mock transfer permissions apply only to that transport. It creates two real 14-second local edits through the production executor and existing renderer. The two model labels return the same filmed CC0 fixture. Mock identity/action gates exercise control flow and cache reuse; they establish no model capability, artistic quality, preference or final acceptance. Both comparison cuts are retained independently. Existing output directories are refused.

The separate reference edit uses filmed source intervals and authored local audio. It is not an AI generation result. Fixture rights and source attribution are documented in [the fixture README](../../frontend/tests/fixtures/README.md).

The runner has no live mode. Currently authorized spend is **$0** and no external transfer is authorized. The historical $3 proposal is not a verified maximum cost or approval. Current [fal pricing guidance](https://fal.ai/learn/tools/how-to-generate-ai-videos-with-an-api) lists H3 Max at $0.08 per output second for 768P; the stored $0.15 bound for a five-second clip was stale and has been removed. Output overruns, account billing and evaluator request prices need verified upper bounds before requesting authorization.

The public schemas were retrieved on 2026-12-01, without authentication or job submission. [The reduced snapshot](../fixtures/provider-schema-snapshot.json) records the hashes of the complete public responses and retains functional input/output type constraints. The adapter rejects missing fields, wrong types/enums/ranges and unverified paid routes. This validates API inputs, not model performance. Sources: [FLUX edit](https://fal.ai/models/fal-ai/flux-2/edit/api), [Kling 2.5](https://fal.ai/models/fal-ai/kling-video/v2.5-turbo/pro/image-to-video/api), [H3 Max](https://fal.ai/models/minimax/h3-max/image-to-video/api).

Live prerequisites remain explicit in the specification: user authorization, verified total exposure, approved transfer destinations, actual keyframe identity evaluation, and complete subject/camera action ranges before cropping. Sampled `CheckResult.time_s` values cannot establish a complete action interval. Missing evidence blocks the pilot; no still substitution, frozen tails, automatic paid retries or additional full-ad requests are permitted.
