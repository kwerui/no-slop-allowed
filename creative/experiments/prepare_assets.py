"""Generate a brief's shared production assets once, before the film run (spec schema unflat.asset-pack/1).

    python -m creative.experiments.prepare_assets --spec SPEC --out DIR --authorize-paid --max-spend-usd 2.5

1. Live vision probe: one tiny request to the configured evaluator model, so a model the router no longer
   serves stops the launch here (cents) instead of failing every evaluation of the film (dollars).
2. Shared reference images (text-to-image), one per spec entry: every scene then edits from the SAME objects.
3. Original instrumental scores, one per spec entry, tagged for the existing deterministic music selection.

Everything goes through the shared ProviderGateway (journal, request and USD caps, no retries). Outputs are
local, hash-bound and written in the CLI formats: references.json (--references) and audio-sources.json
(approved_audio_sources). Provenance records the endpoint, request id and the price evidence. Generated assets
are approved for production by the operator's standing instruction recorded in the report; nothing here claims
artistic quality.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def plan_requests(spec) -> list[dict]:
    from creative.provider_schema import validate_arguments
    reqs = []
    for r in spec["references"]:
        args = {**spec["reference_route"]["arguments"], "prompt": r["prompt"]}
        validate_arguments(spec["reference_route"]["endpoint"], args, required=True)
        reqs.append({"kind": "reference", "id": r["id"], "endpoint": spec["reference_route"]["endpoint"],
                     "arguments": args, "usd": spec["reference_route"]["usd"]})
    for m in spec["music"]:
        args = {**spec["music_route"]["arguments"], "prompt": m["prompt"]}
        validate_arguments(spec["music_route"]["endpoint"], args, required=True)
        reqs.append({"kind": "music", "id": m["id"], "endpoint": spec["music_route"]["endpoint"],
                     "arguments": args, "usd": spec["music_route"]["usd"], "tags": m["tags"]})
    return reqs


def bound(spec) -> dict:
    reqs = plan_requests(spec)
    usd = sum(r["usd"] for r in reqs) + spec["vision_probe"]["usd"]
    return {"generation_requests": len(reqs), "uploads": 1, "vision_requests": 1,
            "requests_bound": len(reqs) + 2, "usd_bound": round(usd, 4)}


async def run(spec_path, out, *, max_spend_usd, env=None, transport=None) -> dict:
    from core.deadline import Deadline
    from core.execution import RunContext, bind
    from core.fetch import DEFAULT_ALLOWED_HOSTS, fetch
    from core.providers import ProviderGateway, RetryPolicy, SpendingPolicy, redact
    from core.vlm_contract import VLM_ENDPOINT, VLM_MODEL, vision_arguments, vision_output
    from creative.media import inspect_media
    env = os.environ if env is None else env
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    if spec.get("schema") != "unflat.asset-pack/1":
        raise ValueError("spec must be schema unflat.asset-pack/1")
    from .brief_stage0 import brief_sha256
    if brief_sha256(REPO / spec["brief_path"]) != spec["brief_sha256"]:
        raise ValueError("brief bytes differ from brief_sha256")
    b = bound(spec)
    if b["usd_bound"] > max_spend_usd:
        raise ValueError(f"asset bound ${b['usd_bound']} exceeds the authorized ${max_spend_usd}")
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("use a new output directory; existing assets are preserved")
    if transport is None:
        if not env.get("FAL_KEY"):
            raise ValueError("FAL_KEY not present in the environment")
        from core.providers import FalTransport
        transport = FalTransport()
    for d in ("refs", "audio", "probe"):
        (out / d).mkdir(parents=True, exist_ok=True)
    deadline = Deadline.after(1800)
    gateway = ProviderGateway(transport, journal=out / "attempts.jsonl", spending=SpendingPolicy(
        paid_authorized=True, uploads_authorized=True, max_total_usd=max_spend_usd,
        max_call_usd=max(r["usd"] for r in plan_requests(spec)), max_requests=b["requests_bound"]))
    report = {"schema": "unflat.asset-pack-report/1", "spec": str(Path(spec_path).name), "bound": b,
              "authorization": {"max_spend_usd": max_spend_usd,
                                "approval": "operator instruction: source or generate references and an original "
                                            "soundtrack automatically, no manual intervention (2026-12-03)"},
              "vision_probe": None, "references": [], "music": [], "errors": []}
    hosts = DEFAULT_ALLOWED_HOSTS + ("v3.fal.media", "v3b.fal.media")
    with bind(RunContext(run_id="asset-pack", deadline=deadline, gateway=gateway, loop=asyncio.get_running_loop())):
        # 1. live evaluator probe
        from PIL import Image
        probe = out / "probe" / "probe.png"
        Image.new("RGB", (64, 64), (200, 30, 30)).save(probe)
        up = await gateway.upload(probe, operation="assets.probe.upload", deadline=deadline)
        if not up.ok:
            raise RuntimeError(f"probe upload {up.status}: {redact(str(up.error))}")
        args = vision_arguments(prompt=spec["vision_probe"]["prompt"], image_urls=[up.output["url"]], max_tokens=64)
        res = await gateway.call(VLM_ENDPOINT, args, operation="assets.probe.vlm", endpoint_class="vlm",
                                 requested_model=VLM_MODEL, cost_estimate_usd=spec["vision_probe"]["usd"],
                                 deadline=deadline, timeout_s=90, retry=RetryPolicy(max_attempts=1))
        try:
            answer = vision_output(res.output) if res.ok else None
        except ValueError:
            answer = None
        report["vision_probe"] = {"model": VLM_MODEL, "status": res.status, "actual_model": res.actual_model,
                                  "answer": (answer or "")[:200], "error": redact(str(res.error))[:300] if res.error else None}
        if not answer:
            report["errors"].append("vision probe failed: the evaluator model is not served; nothing else generated")
            (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            return report

        # 2 + 3. references and scores, concurrently (gateway limits apply)
        async def one(req):
            res = await gateway.call(req["endpoint"], req["arguments"], operation=f"assets.{req['kind']}",
                                     endpoint_class="image" if req["kind"] == "reference" else "audio",
                                     cost_estimate_usd=req["usd"], deadline=deadline, timeout_s=600,
                                     retry=RetryPolicy(max_attempts=1))
            if not res.ok:
                report["errors"].append(f"{req['id']}: {res.status} {redact(str(res.error))[:200]}")
                return
            url = (res.output["images"][0]["url"] if req["kind"] == "reference" else res.output["audio"]["url"])
            dst = out / ("refs" if req["kind"] == "reference" else "audio") / (
                req["id"] + (".png" if req["kind"] == "reference" else ".mp3"))
            await asyncio.to_thread(fetch, url, dst, deadline=deadline, allowed_hosts=hosts)
            entry = {"id": req["id"], "path": str(dst.relative_to(out)).replace("\\", "/"), "sha256": _sha(dst),
                     "approval": "approved", "allowed_uses": ["production"],
                     "license": (f"Original output generated for this project on fal ({req['endpoint']}); "
                                 "the fal model page marks the model for commercial use"),
                     "provenance": (f"generated {time.strftime('%Y-%m-%d')} via fal {req['endpoint']}, request "
                                    f"{res.request_id}, prompt sha256 "
                                    f"{hashlib.sha256(req['arguments']['prompt'].encode()).hexdigest()[:16]}")}
            if req["kind"] == "reference":
                report["references"].append(entry)
            else:
                meta = await inspect_media(str(dst), "audio", deadline=deadline)
                entry.update(kind="music", tags=req["tags"], duration_s=meta.get("duration_s"),
                             gain_db=-6, fade_in_s=0.5, fade_out_s=1.5)
                report["music"].append(entry)
        await asyncio.gather(*(one(r) for r in plan_requests(spec)))
    report["spend"] = gateway.spend_breakdown()
    report["attempts"] = len(gateway.attempts)
    order = {r["id"]: i for i, r in enumerate(spec["references"] + spec["music"])}
    report["references"].sort(key=lambda e: order[e["id"]])
    report["music"].sort(key=lambda e: order[e["id"]])
    (out / "references.json").write_text(json.dumps(report["references"], indent=1), encoding="utf-8")
    (out / "audio-sources.json").write_text(json.dumps(report["music"], indent=1), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--authorize-paid", action="store_true")
    ap.add_argument("--max-spend-usd", type=float, required=True)
    ap.add_argument("--bound-only", action="store_true")
    a = ap.parse_args(argv)
    if a.bound_only:
        print(json.dumps(bound(json.loads(a.spec.read_text(encoding="utf-8"))), indent=1))
        return 0
    if not a.authorize_paid:
        print("BLOCKED: --authorize-paid is required")
        return 2
    try:
        r = asyncio.run(run(a.spec, a.out, max_spend_usd=a.max_spend_usd))
    except (ValueError, RuntimeError, OSError) as e:
        print(f"BLOCKED: {e}")
        return 2
    print(json.dumps({"probe": r["vision_probe"], "references": [e["id"] for e in r["references"]],
                      "music": [(e["id"], e.get("duration_s")) for e in r["music"]], "errors": r["errors"],
                      "spend": r.get("spend")}, indent=1, default=str))
    return 0 if not r["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
