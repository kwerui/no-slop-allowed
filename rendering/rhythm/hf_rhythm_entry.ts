// UNFLAT bridge: runs the vendored HyperFrames rhythm analysis (unmodified) on interleaved f32le PCM.
// argv: <pcm_path> <sample_rate> <channels>. Prints one JSON object. No network, no telemetry.
import { readFileSync } from "node:fs";
import { rhythm, tempoOf, STEADY_BEAT_CONFIDENCE } from "./vendor/hyperframes/audioRhythm";

const [path, rateArg, channelsArg] = process.argv.slice(2);
const rate = Number(rateArg), n = Number(channelsArg);
if (!path || !(rate > 0) || !(n >= 1)) throw new Error("usage: hf_rhythm_entry.ts <pcm> <rate> <channels>");
const raw = readFileSync(path);
const all = new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length - (raw.length % 4)));
const len = Math.floor(all.length / n);
const channels = Array.from({ length: n }, (_, c) => {
  const a = new Float32Array(len);
  for (let i = 0; i < len; i++) a[i] = all[i * n + c];
  return a;
});
const r = rhythm({ sampleRate: rate, channels });
const t = tempoOf(r.beats.times);
process.stdout.write(JSON.stringify({
  beats: r.beats.times, confidence: r.beats.confidence ?? null, reason: r.beats.reason ?? null,
  downbeats: r.downbeats.times, meter: r.downbeats.meter, downbeat_confidence: r.downbeats.confidence ?? null,
  tempo_bpm: t.value, tempo_curve: t.curve, steady_threshold: STEADY_BEAT_CONFIDENCE,
  samples: len, sample_rate: rate, channels: n,
}));
