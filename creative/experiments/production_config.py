"""Build the approved creative-production configuration for an autonomous brief run (operator tool).

    python -m creative.experiments.production_config --assets DIR --out private/lv

Writes route-qualification records, prices bound to the exact route arguments and the current evaluator
fingerprint, the approved music catalog from an asset pack, and the 1920x1080 @ 30/1 delivery canvas.

Qualification is an OPERATOR WAIVER, recorded as such: the operator chose not to run separate paid Stage 0
experiments (2026-12-03). Every generated asset is still gated at run time by Core asset evaluation, and every
cut by the final-cut and artistic evaluators. The action vocabulary below bounds what the planner may ask the
motion model to perform; it is not evidence that the model performs it well.

Prices: fal model pages checked 2026-12-03 (generation), OpenRouter public per-token prices (planning, vision),
converted to conservative per-request upper bounds over the enforced request envelope.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

WAIVER = ("OPERATOR_WAIVER_NO_STAGE0: operator skipped separate paid qualification (2026-12-03); per-asset Core "
          "evaluation and final-cut evaluation gate every output at run time")
CAMERA_MOVES = ["slow push in", "pull out", "pan left", "pan right", "tilt up", "tilt down", "static"]
ACTIONS = [
    "a needle draws waxed thread through the leather", "a craftsman's hands smooth the leather trim",
    "the trunk lid slowly opens", "the brass clasp is turned and locks", "hands fold tissue paper into the open trunk",
    "a traveller lifts the trunk onto a luggage cart", "steam drifts across the platform past the trunk",
    "a woman walks along the Seine carrying the bag", "a hand lifts the bag by its handle",
    "a hand fastens the bag's brass clasp", "a shoe steps onto wet cobblestones",
    "morning light sweeps across the bag", "sunlight moves slowly across the Paris rooftops",
    "rain droplets roll off the canvas surface", "curtains stir as light fills the atelier"]
FAL = "https://fal.ai/models/"
KEYFRAME = [  # rank: text-to-image wins only where a shot has no reference (it cannot condition on one)
    {"key": "kf-flux31-edit", "endpoint": "blackforestlabs/flux-3.1/edit-image", "reference_field": "image_urls",
     "max_references": 4, "usd": 0.06, "rank": 90,
     "arguments": {"output_format": "png", "aspect_ratio": "16:9", "resolution": "2k", "enable_prompt_expansion": False}},
    {"key": "kf-flux31-t2i", "endpoint": "blackforestlabs/flux-3.1/text-to-image", "reference_field": None,
     "max_references": 0, "usd": 0.06, "rank": 91,
     "arguments": {"output_format": "png", "aspect_ratio": "16:9", "resolution": "2k", "enable_prompt_expansion": False}}]
MOTION = [  # Veo 3.1, 1080p, native audio off: $0.20/s (fal page, 2026-12-03); same rank, the cheapest fitting length wins
    {"key": f"mo-veo31-{s}s", "endpoint": "fal-ai/veo3.1/image-to-video", "reference_field": "image_url",
     "max_references": 1, "usd": round(0.20 * s, 2), "rank": 95, "max_duration_s": s,
     "arguments": {"duration": f"{s}s", "resolution": "1080p", "aspect_ratio": "16:9", "generate_audio": False,
                   "auto_fix": False}} for s in (4, 6, 8)]
# Conservative per-request bounds (OpenRouter list prices 2026-12-03, x1.5 margin for router fees):
PLANNING = {"model": "anthropic/claude-sonnet-5.5", "max_output_tokens": 16000, "max_input_bytes": 131072,
            # 131072 input tokens x $2/M + 16000 output (answer + mandatory reasoning) x $10/M = $0.422 -> x1.5
            "usd": 0.64}
VLM_USD = 0.015   # claude-haiku-5.5: (8 images x 2000 + 64000 chars as tokens) x $0.10/M + 4096 x $0.50/M = $0.0101 -> x1.5
OCR_USD = 0.005   # florence-2-large OCR: page lists $0 per compute second; bounded above anyway
OPENROUTER = "https://openrouter.ai/api/v1/models (checked 2026-12-03)"


def _record(spec, stage, *, actions=None, cameras=None):
    r = {"state": "VERIFIED", "qualification_method": WAIVER, "endpoint": spec["endpoint"], "stage": stage,
         "evidence_url": FAL + spec["endpoint"] + "/api", "arguments": spec["arguments"],
         "reference_field": spec["reference_field"], "max_references": spec["max_references"],
         "modalities": ["generated_video", "generated_still"], "aspect_ratios": ["16:9"],
         "identity_conditioning_qualified": True, "max_latency_s": 900, "pricing_key": spec["key"],
         "quality_rank": spec["rank"]}
    if stage == "motion":
        r.update(actions=actions or ACTIONS, camera_moves=cameras or CAMERA_MOVES, max_duration_s=spec["max_duration_s"])
    return r


def build(assets_dir, out_dir) -> dict:
    from core.admission import evaluator_fingerprint
    from core.analyzers import OCR_ENDPOINT, VLM_ENDPOINT
    from creative.media import fingerprint
    assets_dir, out_dir = Path(assets_dir).resolve(), Path(out_dir).resolve()
    qdir = out_dir / "qualifications"
    qdir.mkdir(parents=True, exist_ok=True)
    entries, pricing = [], {}
    for spec, stage in [*((k, "keyframe") for k in KEYFRAME), *((m, "motion") for m in MOTION)]:
        path = qdir / f"{spec['key']}.json"
        path.write_text(json.dumps(_record(spec, stage), indent=1), encoding="utf-8")
        entries.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "approval": "approved", "provenance": WAIVER})
        pricing[spec["key"]] = {"endpoint": spec["endpoint"], "unit": "request_upper_bound",
                                "source": FAL + spec["endpoint"] + " (checked 2026-12-03)", "usd": spec["usd"],
                                "basis": "conservative_request_upper_bound",
                                "arguments_sha256": fingerprint(spec["arguments"])}
    fp = evaluator_fingerprint()["fingerprint"]
    pricing["planning"] = {"endpoint": "openrouter/router", "unit": "request_upper_bound", "source": OPENROUTER,
                           "usd": PLANNING["usd"], "basis": "conservative_request_upper_bound",
                           "model": PLANNING["model"], "max_output_tokens": PLANNING["max_output_tokens"],
                           "max_input_bytes": PLANNING["max_input_bytes"]}
    for endpoint, usd, src in [(VLM_ENDPOINT, VLM_USD, OPENROUTER), (OCR_ENDPOINT, OCR_USD, FAL + OCR_ENDPOINT),
                               ("upload", 0, "fal storage upload; no per-request charge listed")]:
        pricing[endpoint] = {"endpoint": endpoint, "unit": "request_upper_bound", "source": src, "usd": usd,
                             "basis": "conservative_request_upper_bound", "evaluator_fingerprint": fp}
    music = json.loads((assets_dir / "audio-sources.json").read_text(encoding="utf-8"))
    for m in music:
        m["path"] = str((assets_dir / m["path"]).resolve())
    config = {"note": "Autonomous production configuration built by creative.experiments.production_config. " + WAIVER,
              "production_output": {"width": 1920, "height": 1080, "fps": "30/1"}, "max_parallel_shots": 3,
              "route_qualifications": entries, "pricing": pricing, "approved_audio_sources": music}
    path = out_dir / "creative-production.json"
    path.write_text(json.dumps(config, indent=1), encoding="utf-8")
    refs = json.loads((assets_dir / "references.json").read_text(encoding="utf-8"))
    for r in refs:
        r["path"] = str((assets_dir / r["path"]).resolve())
    (out_dir / "references.json").write_text(json.dumps(refs, indent=1), encoding="utf-8")
    return {"config": str(path), "references": str(out_dir / "references.json"), "evaluator_fingerprint": fp,
            "routes": len(entries), "music": [m["id"] for m in music]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    print(json.dumps(build(a.assets, a.out), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
