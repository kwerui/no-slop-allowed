# Approved local music selection

The existing `SLON_CREATIVE_CONFIG` file (also passed by Backend `creative_config`)
may contain `approved_audio_sources`. It does not authorize inference or uploads.
Each entry requires a stable `id`, local `path`, exact `sha256`, `kind: "music"`,
`approval: "approved"`, `allowed_uses: ["production"]`, `license` and `provenance`.
Optional `tags` describe the source; optional `gain_db`, `fade_in_s`, `fade_out_s`
use the existing renderer's validated mixer settings. Paths resolve relative to
the configuration file. Catalogs are capped at 32 entries and configuration at 512 KiB.

For a plan requiring music, production selects the eligible source with the most
declared tags matching the creative/audio intent, breaking ties by stable ID.
This is a reproducible metadata choice, not measured artistic suitability. The
selection, provenance and measured duration are recorded in the immutable candidate.
The selected file is hashed and decoded before visual generation; a short, changed,
unapproved or missing source blocks instead of causing implicit silence or looping.
An explicit `production_audio` source remains supported and hash-verified.

Intentional silence does not consult the catalog. A music catalog cannot satisfy
voice, timed sound effects or mixed music/silence requirements; those unsupported
automatic combinations remain blocked. No new audio-generation provider is added.
Visual repairs retain the original selected source and evidence even when the
catalog changes. Audio-only replacement/remix uses the existing scoped child operation.

Current regression evidence includes mock-provider selection and a real local
six-second flower render from an authored score through the configuration channel.
No paid request, external transfer, listening assessment or music quality score is claimed.
