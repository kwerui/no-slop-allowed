"""Build the approved creative-production configuration for an autonomous brief run (operator tool).

    python -m creative.experiments.production_config --assets DIR --out private/lv

Writes route-qualification records, prices bound to the exact route arguments and the current evaluator
fingerprint, the approved music catalog from an asset pack, and the 1920x1080 @ 30/1 delivery canvas.

Qualification is an OPERATOR WAIVER, recorded as such: the operator chose not to run separate paid Stage 0
experiments (2026-12-03). Every generated asset is still gated at run time by Core asset evaluation, and every
cut by the final-cut and artistic evaluators. The action vocabulary below bounds what the planner may ask the
motion model to perform; it is not evidence that the model performs it well.

Prices: fal model pages re-checked 2026-12-05 (generation), OpenRouter public per-token prices (planning, vision),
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
MOTION = [  # Veo 3.1, 1080p, native audio off: $0.20/s (fal page, re-read 2026-12-05); same rank, the cheapest fitting length wins
    {"key": f"mo-veo31-{s}s", "endpoint": "fal-ai/veo3.1/image-to-video", "reference_field": "image_url",
     "max_references": 1, "usd": round(0.20 * s, 2), "rank": 95, "max_duration_s": s,
     "arguments": {"duration": f"{s}s", "resolution": "1080p", "aspect_ratio": "16:9", "generate_audio": False,
                   "auto_fix": False}} for s in (4, 6, 8)]
# Conservative per-request bounds, x1.5 over the most expensive listed provider. OpenRouter endpoint prices read
# 2026-12-05 (/api/v1/models/<id>/endpoints and model pages): claude-sonnet-5.5 $2/M in, $10/M out, $2.20/$11 on
# Bedrock/Vertex/Azure; claude-haiku-5.5 $0.10/$0.50, $0.11/$0.55 on Vertex/Azure/Bedrock (prompts < 100k tokens).
PLANNING = {"model": "anthropic/claude-sonnet-5.5", "max_output_tokens": 16000, "max_input_bytes": 131072,
            # 131072 input tokens x $2.20/M + 16000 output (answer + mandatory reasoning) x $11/M = $0.464 -> x1.5
            "usd": 0.70}
# Staging-only HAPE judge (same approved model): 32768 input bytes (<= tokens) x $2.20/M + 1200 output x $11/M
# = $0.0853 -> x1.5 = $0.128. Used only to verify a declared same-intent execution staging.
STAGING_JUDGE = {"model": PLANNING["model"], "max_output_tokens": 1200, "max_input_bytes": 32768, "usd": 0.13}
VLM_USD = 0.017   # claude-haiku-5.5: (8 images x 2000 + 64000 chars as tokens) x $0.11/M + 4096 x $0.55/M = $0.0111 -> x1.5
OCR_USD = 0.005   # florence-2-large OCR: page lists $0 per compute second (read 2026-12-05); bounded above anyway
OPENROUTER = "https://openrouter.ai/api/v1/models/<id>/endpoints (checked 2026-12-05)"
# Foreground audio and surface localization (fal model pages read 2026-12-05):
# * Veo 3.1 1080p with audio: $0.40/s ("$0.20 without audio or $0.40 with audio for 720p or 1080p").
# * sam-audio/separate: $0.05 per 30 s of output audio (+$0.025 per extra reranking candidate; we use 1).
#   Excerpts are <= 8 s, so one 30 s block bounds a request; x1.5 margin for block rounding.
# * openrouter/router/audio: billed by the chosen model's tokens; no rate is published on the page.
#   Bound: an 8 s excerpt plus prompt is < 2,000 input tokens and the answer <= 512 tokens; even at
#   $5/M input and $20/M output that is < $0.021. $0.03 is used.
# * sam-3/video-rle: $0.005 per 16 frames; <= 8 s at 30 fps = 240 frames = 15 blocks = $0.075.
LISTEN_MODEL = "google/gemini-3.8-flash"
FOREGROUND = [
    {"key": "openrouter/router/audio", "stage": "foreground_evaluation", "model": LISTEN_MODEL, "usd": 0.03},
    {"key": "fal-ai/sam-audio/separate", "stage": "foreground_separation", "model": "fal-ai/sam-audio/separate",
     "usd": 0.08}]
SAM_VIDEO = {"endpoint": "fal-ai/sam-3/video-rle", "max_frames": 240, "max_mask_pixels": 240 * 1920 * 1080,
             "usd": 0.075}


def _record(spec, stage, *, actions=None, cameras=None):
    r = {"state": "VERIFIED", "qualification_method": WAIVER, "endpoint": spec["endpoint"], "stage": stage,
         "evidence_url": FAL + spec["endpoint"] + "/api", "arguments": spec["arguments"],
         "reference_field": spec["reference_field"], "max_references": spec["max_references"],
         "modalities": ["generated_video", "generated_still"], "aspect_ratios": ["16:9"],
         "identity_conditioning_qualified": True, "max_latency_s": 900, "pricing_key": spec["key"],
         "quality_rank": spec["rank"]}
    if stage == "motion":
        r.update(actions=actions or ACTIONS, camera_moves=cameras or CAMERA_MOVES, max_duration_s=spec["max_duration_s"])
        if spec["arguments"].get("generate_audio") is True:
            # Commercial (evaluated) production listens to every generated stream (creative.foreground_audio) and
            # measures the delivered mix (Core foreground_audio:<shot>). Single-pass runs no listening model: it
            # only checks locally that the stream covers the edited interval and is not silent, and otherwise lays
            # the planned procedural Foley cue (creative.single_pass). Neither path certifies what the sound is.
            r["diegetic_audio_qualified"] = True
    return r


def _write(qdir, name, record, entries):
    path = qdir / f"{name}.json"
    path.write_text(json.dumps(record, indent=1), encoding="utf-8")
    entries.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "approval": "approved", "provenance": WAIVER})


def build(assets_dir, out_dir) -> dict:
    from core.admission import evaluator_fingerprint
    from core.analyzers import OCR_ENDPOINT, VLM_ENDPOINT
    from creative.media import fingerprint
    assets_dir, out_dir = Path(assets_dir).resolve(), Path(out_dir).resolve()
    qdir = out_dir / "qualifications"
    qdir.mkdir(parents=True, exist_ok=True)
    entries, pricing = [], {}
    from creative.audio import VEO_AUDIO_USD_PER_SECOND
    audio_motion = [{**m, "key": m["key"] + "-audio", "usd": round(VEO_AUDIO_USD_PER_SECOND * m["max_duration_s"], 2),
                     "arguments": {**m["arguments"], "generate_audio": True}} for m in MOTION]
    for spec, stage in [*((k, "keyframe") for k in KEYFRAME), *((m, "motion") for m in [*MOTION, *audio_motion])]:
        _write(qdir, spec["key"], _record(spec, stage), entries)
        pricing[spec["key"]] = {"endpoint": spec["endpoint"], "unit": "request_upper_bound",
                                "source": FAL + spec["endpoint"] + " (checked 2026-12-05)", "usd": spec["usd"],
                                "basis": "conservative_request_upper_bound",
                                "arguments_sha256": fingerprint(spec["arguments"])}
    fp = evaluator_fingerprint()["fingerprint"]
    for spec in FOREGROUND:
        _write(qdir, spec["stage"], {"state": "VERIFIED", "qualification_method": WAIVER, "stage": spec["stage"],
                                     "endpoint": spec["key"], "model": spec["model"], "max_latency_s": 120,
                                     "max_duration_s": 8}, entries)
        pricing[spec["key"]] = {"endpoint": spec["key"], "unit": "request_upper_bound", "model": spec["model"],
                                "source": FAL + spec["key"] + " (checked 2026-12-05)", "usd": spec["usd"],
                                "basis": "conservative_request_upper_bound", "evaluator_fingerprint": fp}
    _write(qdir, "surface-sam3-video-rle", {"state": "VERIFIED", "qualification_method": WAIVER, "stage": "surface",
                                            "endpoint": SAM_VIDEO["endpoint"], "max_frames": SAM_VIDEO["max_frames"],
                                            "max_mask_pixels": SAM_VIDEO["max_mask_pixels"], "max_latency_s": 300},
           entries)
    pricing[SAM_VIDEO["endpoint"]] = {"endpoint": SAM_VIDEO["endpoint"], "unit": "request_upper_bound",
                                      "source": FAL + SAM_VIDEO["endpoint"] + " (checked 2026-12-05)",
                                      "usd": SAM_VIDEO["usd"], "basis": "conservative_request_upper_bound",
                                      "evaluator_fingerprint": fp}
    pricing["planning"] = {"endpoint": "openrouter/router", "unit": "request_upper_bound", "source": OPENROUTER,
                           "usd": PLANNING["usd"], "basis": "conservative_request_upper_bound",
                           "model": PLANNING["model"], "max_output_tokens": PLANNING["max_output_tokens"],
                           "max_input_bytes": PLANNING["max_input_bytes"]}
    from creative.route_selection import STAGING_JUDGE_KEY
    pricing[STAGING_JUDGE_KEY] = {"endpoint": "openrouter/router", "unit": "request_upper_bound", "source": OPENROUTER,
                                  "usd": STAGING_JUDGE["usd"], "basis": "conservative_request_upper_bound",
                                  "model": STAGING_JUDGE["model"],
                                  "max_output_tokens": STAGING_JUDGE["max_output_tokens"],
                                  "max_input_bytes": STAGING_JUDGE["max_input_bytes"]}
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


def assess(plan, config):
    """Read-only, cold whole-run upper bound for the actual CLI's structured HAPE configuration."""
    from agent.planner import PLANNING_MAX_TOKENS, PLANNING_OPERATIONS, _planning_request_cost
    from core.admission import admit_live, evaluator_fingerprint, exposure_bound
    from core.deadline import Deadline
    from creative.production import shot_recovery_scopes
    from creative.route_selection import catalog, select, validate_paid_routes

    fingerprint = evaluator_fingerprint()["fingerprint"]
    settings, qualifications = catalog()
    result = {"evaluator_fingerprint": fingerprint, "deadline_s": config.budget_s,
              "qualified_stages": sorted(r["stage"] for r, _ in qualifications if r.get("state")=="VERIFIED")}
    if not settings["_route_admission"]["path"]:
        return {**result,"admitted":False,"reasons":["No approved production configuration"],
                "requests_bound":None,"usd_bound":None,"max_call_usd":None}
    if "offline" in str(settings.get("note","")).casefold() or any(
            "offline" in str(r.get("qualification_method","")).casefold() for r, _ in qualifications):
        return {**result,"admitted":False,"reasons":["Offline fixture qualifications cannot authorize production"],
                "requests_bound":None,"usd_bound":None,"max_call_usd":None}
    try:
        deadline = Deadline.after(config.budget_s)
        routes = select(plan, deadline)
        generated = [s for s in plan.shots if s.modality in {"generated_video","generated_still"}]
        repair_shots, refresh_shots = shot_recovery_scopes(plan, generated)
        quote = validate_paid_routes(plan,routes,generated,deadline,repair_shots=repair_shots,
                                    refresh_shots=refresh_shots)
        planning = _planning_request_cost(endpoint=config.planning_endpoint,arguments={
            "model":config.planning_model,"max_tokens":PLANNING_MAX_TOKENS,
            "system_prompt":"No-call check of the approved planning envelope","prompt":"Validation only"})
        if config.max_rounds is None:
            raise ValueError("An explicit round bound is required for a whole-run quote")
        # Every additional round may need a full cold quote plus its final-cut
        # review. Structured HAPE uses local compilation and scoped prompt edits.
        counts = [{**item,"count":item["count"]*(config.max_rounds+1)} for item in quote["request_items"]]
        counts.append({"kind":"planning","route":config.planning_endpoint,"count":len(PLANNING_OPERATIONS)+2,
                       "usd_each":planning})
        # The staging-only judge: the fresh planner may declare one same-intent staging per generated motion shot,
        # so reserve the worst case (opening + motion verification) for every refreshable shot in every round.
        from creative.route_selection import staging_judge_route
        judge = staging_judge_route(config.planning_model)
        staging_calls = 2 * sum(1 for s in generated if s.shot_id in refresh_shots and s.modality == "generated_video")
        if judge is not None and staging_calls:
            counts.append({"kind":"evaluation","route":"hape.staging_verify",
                           "count":staging_calls*(config.max_rounds+1),"usd_each":judge.cost_estimate_usd})
        exposure = exposure_bound(counts)
        decision = admit_live(exposure, config)
        if not config.planning_model:
            decision["reasons"].append("No approved planning model is configured")
        if not config.uploads_authorized:
            decision["reasons"].append("External media transfers are not authorized")
        decision["admitted"] = not decision["reasons"]
        return {**result,**exposure,**decision,
                "endpoints":sorted({item["route"] for item in counts}),
                "hape":{"mode":"structured" if config.hape_enabled else "disabled",
                        "structured_provider_requests":0,
                        "staging_judge":None if judge is None else {"model":judge.model,
                            "usd_each":judge.cost_estimate_usd,"max_output_tokens":judge.max_output_tokens,
                            "max_input_bytes":judge.max_input_bytes,
                            "requests_reserved":staging_calls*(config.max_rounds+1)}}}
    except (ValueError,OSError,KeyError) as exc:
        return {**result,"admitted":False,"reasons":[str(exc)],
                "requests_bound":None,"usd_bound":None,"max_call_usd":None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--assets", type=Path)
    mode.add_argument("--plan", type=Path, help="Read-only quote for a saved production plan or plan checkpoint")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-rounds", type=int, default=3)
    # The no-call quote must admit routes against the same wall clock the launch will use (agent CLI --budget-min);
    # route latency admission depends on it. Default unchanged (20 min).
    ap.add_argument("--budget-min", type=float, default=20.0)
    a = ap.parse_args(argv)
    if a.assets:
        print(json.dumps(build(a.assets, a.out), indent=1))
        return 0
    from core.config import ExecutionConfig
    from core.schemas import Plan
    saved = json.loads(a.plan.read_text(encoding="utf-8"))
    cfg = ExecutionConfig.resolve(budget_s=a.budget_min * 60, max_rounds=a.max_rounds, hape_enabled=True)
    report = assess(Plan.model_validate(saved.get("plan",saved)),cfg)
    a.out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 0 if report["admitted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
