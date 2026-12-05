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

## Synchronized foreground sound

Use a concrete `sound` or `voice` cue on a generated video shot for audible on-screen action or dialogue.
Keep other Veo shots on the explicit silent route. The approved instrumental score remains a separate track.
HAPE adds the foreground cue and asks Veo for diegetic sound without a score.

Enable a live audio route only with a separately approved Veo qualification for the exact
`generate_audio: true` arguments. Set `diegetic_audio_qualified: true` on the record after verifying the
route. Bind the actual latency, action, camera, reference and price evidence as for any other motion route.
The configuration builder supplies distinct public-priced entries `mo-veo31-4s-audio`,
`mo-veo31-6s-audio` and `mo-veo31-8s-audio`. It grants no audio qualification. At 1080p fal lists
$1.60, $2.40 and $3.20 per generated clip, respectively. Budget the premium on every admitted motion
attempt for that shot, including regeneration. Source reuse and soundtrack-only repair incur no video
generation requests. [Veo pricing](https://fal.ai/models/fal-ai/veo3.1/image-to-video)

Veo delivers one fused audio stream. Production assesses it automatically; no human review record exists or
is read. `creative/foreground_audio.py` runs for every shot with a foreground cue:

1. Decode the exact selected source interval of the accepted clip (SHA-256 checked before and after) to
   24 kHz mono PCM. Missing, truncated or silent audio fails before any paid call.
2. Listen to that excerpt with `openrouter/router/audio` through the Gateway. The structured verdict states
   the required cue (PRESENT/ABSENT), generated music, interference and, for `voice` cues, whether every
   spoken word is intelligible. It also gives the cue's onset and end in excerpt seconds and a confidence of
   at least 0.85. UNCERTAIN, malformed or contradictory answers are NOT_VERIFIED. The decoded samples inside
   the reported cue span must not be silent.
3. Repair audio only when the cue is present but music or interference is heard and
   `fal-ai/sam-audio/separate` is qualified. Isolate the cue, check the stem duration, listen again, and
   require a clean verdict with cue timing within 0.25 s. The video bytes stay unchanged; the stem is a new
   audio asset bound to the source SHA-256. A missing cue, unintelligible dialogue or a failed repair blocks
   delivery and lists the retained assets in `production-blocked.json`.
4. The evidence receipt `foreground-<key>.json` binds the source SHA-256, interval, verdicts, request IDs and
   the SHA-256 of the excerpt that was heard.

Core's complete-cut check `foreground_audio:<shot>` (mandatory) then decodes the delivered mix. It rejects
a render hash, source, interval or track that differs from the evidence. It locates the approved excerpt
inside the mix by correlation. It requires the cue within 20 ms of the source clock and at least 6 dB above
everything else (score and other tracks), with transition fades excluded. Without the delivered file it is
NOT_VERIFIED, never PASS.

Both routes need a `VERIFIED` qualification record (`stage` `foreground_evaluation` or
`foreground_separation`) and a price entry bound to the evaluator fingerprint. Admission adds one upload and
one listening call per foreground shot, plus one separation call and a second upload and listen when the
separator is qualified, to the request and spend exposure before generation.

The renderer uses the original embedded stream (or the verified stem), the clip's source interval and
transition handles. It ducks the score under foreground sound and limits peaks before final mix loudness QC.
Native export uses the same linked source, trims, fades and ducking.
