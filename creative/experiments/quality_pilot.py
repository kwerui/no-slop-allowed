"""UNFLAT quality-first pilot launcher (docs/recovery/QUALITY_FIRST_EXPERIMENTS.md).

    python -m creative.experiments.quality_pilot manifest [--prices PRICES.json]
    python -m creative.experiments.quality_pilot stage0 --offline --out DIR        # local rehearsal, fake provider
    python -m creative.experiments.quality_pilot stage0 --prices PRICES.json --out DIR   # LIVE, see below

`manifest` makes no provider object at all: it enumerates the Stage 0 and Stage 1 request graphs (generation,
uploads, VLM, OCR; HAPE structured mode adds no LLM request), bounds them with Core `exposure_bound`, and lists
every blocker. Prices are never defaulted: each route needs an operator-verified conservative upper bound.

Stage 0 (real perception qualification) generates ONE keyframe and ONE motion clip for shot s2 of the existing
Flower pilot spec through production's own `_generate` (same Gateway call, download, hash binding and Core asset
evaluation), then evaluates an unmistakable negative control (a flat image without the flower) with the same
evaluator. It does not go through production `render`, whose route admission requires the VERIFIED route
qualification that Stage 0 exists to produce. Live mode runs only when Core `admit_live` admits the complete
Stage 0 exposure under SLON_PAID_AUTHORIZED / SLON_UPLOADS_AUTHORIZED / SLON_MAX_SPEND_USD / SLON_MAX_REQUESTS
and FAL_KEY is present; otherwise it stops before any transport exists. No retry, no regeneration.

The output is evidence plus a route-qualification DRAFT whose state is CANDIDATE_REQUIRES_HUMAN_REVIEW. Nothing
here marks a route VERIFIED or claims quality: a person reviews the media and the reports and decides.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
from pathlib import Path

from creative.routes import route_duration_s

from .run_flower_pilot import DEFAULT_SPEC, load_spec

KEYFRAME_ROUTE = "keyframe_route"
MOTION_LABEL = "kling-2.5-turbo"          # the only motion route with public per-request pricing evidence
UPLOAD = "upload"
FRAME_SAMPLES = 6                         # core.evaluation clip inspection samples
PRICE_BASIS = "conservative_request_upper_bound"
NEGATIVE = "negative-control-no-flower.png"


class PilotBlocked(RuntimeError):
    pass


def _endpoints(spec):
    from core.analyzers import OCR_ENDPOINT, VLM_ENDPOINT
    return {"keyframe": spec[KEYFRAME_ROUTE]["endpoint"], "motion": spec["motion_routes"][MOTION_LABEL]["endpoint"],
            "vlm": VLM_ENDPOINT, "ocr": OCR_ENDPOINT, "upload": UPLOAD}


def load_prices(path) -> dict:
    """{route: {"usd": float}} from an operator file; every entry must state basis, evidence and check date."""
    if path is None:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != "unflat.pilot-prices/1" or not isinstance(data.get("routes"), dict):
        raise ValueError("price file must be schema unflat.pilot-prices/1 with a routes object")
    out = {}
    for route, e in data["routes"].items():
        usd = e.get("usd") if isinstance(e, dict) else None
        if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or usd < 0:
            raise ValueError(f"{route}: usd must be a finite non-negative number")
        if e.get("basis") != PRICE_BASIS or not e.get("evidence") or not e.get("checked_on"):
            raise ValueError(f"{route}: needs basis={PRICE_BASIS}, evidence and checked_on")
        out[route] = {"usd": float(usd)}
    return out


def _items(spec, *, keyframes: int, motions: int, negative_controls: int) -> list[dict]:
    from core.clip_checks import IDENTITY_MAX_SAMPLES
    from .pilot_exposure import asset_items
    ep = _endpoints(spec)
    rows = [{"kind": "generation", "route": ep["keyframe"], "count": keyframes, "max_attempts": 1},
            {"kind": "generation", "route": ep["motion"], "count": motions, "max_attempts": 1}]
    rows += asset_items(keyframes=[1] * (keyframes + negative_controls), motions=[1] * motions,
                        identity_samples=IDENTITY_MAX_SAMPLES, frame_samples=FRAME_SAMPLES,
                        vlm_endpoint=ep["vlm"], ocr_endpoint=ep["ocr"])
    return [r for r in rows if r["count"]]


def _authorization(env) -> list[str]:
    missing = [f"{k}=1 not set" for k in ("SLON_PAID_AUTHORIZED", "SLON_UPLOADS_AUTHORIZED")
               if env.get(k, "").strip().lower() not in ("1", "true", "yes")]
    missing += [f"{k} not set" for k in ("SLON_MAX_SPEND_USD", "SLON_MAX_REQUESTS") if not env.get(k)]
    if not env.get("FAL_KEY"):                                   # presence only; the value is never read here
        missing.append("FAL_KEY not present in the environment")
    return missing


def manifest(prices_path=None, *, spec_path=DEFAULT_SPEC, env=None, _prices=None) -> dict:
    from core.admission import exposure_bound
    env = os.environ if env is None else env
    spec, _ = load_spec(spec_path)
    prices = load_prices(prices_path) if _prices is None else _prices
    s0 = exposure_bound(_items(spec, keyframes=1, motions=1, negative_controls=1), prices=prices)
    # Stage 1 smoke: arms A (expert raw prompts, HAPE off) and B (HAPE structured), 2 shots, 1 replicate each.
    s1 = exposure_bound(_items(spec, keyframes=4, motions=4, negative_controls=0), prices=prices)
    auth = _authorization(env)
    s0_block = [*("unverified price: " + r for r in s0["unknown_price_routes"]), *auth]
    if prices.get(UPLOAD,{}).get('usd',0)>0:
        s0_block.append('Positive upload pricing requires monetary accounting in the shared Gateway')
    s1_block = [*("unverified price: " + r for r in s1["unknown_price_routes"]), *auth,
                "Stage 0 not reviewed: route qualification records must be approved and admitted via "
                "SLON_CREATIVE_CONFIG (creative.route_selection.qualified)",
                "Stage 1 requires separate full production admission through validate_paid_routes; "
                "this manifest only prices the narrower pilot subgraph."]
    return {"schema": "unflat.quality-pilot-manifest/1", "spec": str(Path(spec_path).name),
            "brief_sha256": spec["brief_sha256"], "routes": _endpoints(spec),
            "stage0": {"scope": "1 keyframe + 1 Kling clip for s2, plus 1 negative-control keyframe evaluation",
                       "exposure": s0, "blockers": s0_block, "state": "BLOCKED" if s0_block else "ADMISSIBLE"},
            "stage1": {"scope": "arms A (raw, HAPE off) and B (HAPE structured), s2+s3, Kling only, 1 replicate; "
                                "arm C (HAPE + Core repair) is reported separately and needs its own admission",
                       "exposure": s1, "blockers": s1_block, "state": "BLOCKED" if s1_block else "ADMISSIBLE"},
            "excluded_from_bounds": ["final-cut OCR and semantic/vision critics (Stage 0/1 make no final cut)",
                                     "retries (max_attempts=1; the Gateway never resubmits an unknown result)"],
            "claims": "none: an admissible manifest is not a quality or capability statement"}


# ── Stage 0 ─────────────────────────────────────────────────────────────────────────────────────

def _stage0_plan(spec, refs):
    from core.schemas import Plan, ReferenceAsset, Shot
    own = next(s for s in spec["shots"] if s["shot_id"] == "s2")
    ref = refs[own["reference_id"]]
    shot = Shot(shot_id="s2", duration_s=own["edit_duration_s"], modality="generated_video",
                description="Red flower bud uncurling among purple-edged green leaves", camera="hold",
                motion_requirement="subject", action="red bud gently begins to uncurl",
                end_state="small open cup of the same flower", reference_ids=[own["reference_id"]],
                identity_ids=[own["reference_id"]], audio_intent="silence")
    plan = Plan(brief_id="quality-pilot-stage0", concept="Stage 0 perception qualification", format="16:9 shot",
                aspect_ratio="16:9", duration_s=shot.duration_s, shots=[shot],
                references=[ReferenceAsset(reference_id=own["reference_id"], uri=ref["local_path"],
                                           sha256=ref["sha256"], kind="product", approved=True,
                                           provenance="local CC0 reference; " + ref["rights_evidence"])])
    return plan, shot, own


def _negative_image(path: Path, like: Path) -> Path:
    from PIL import Image
    with Image.open(like) as im:
        size = im.size
    Image.new("RGB", size, (128, 128, 128)).save(path)
    return path


class RehearsalTransport:
    """paid=False LOCAL REHEARSAL. Generation returns local fixture bytes; the VLM answers every statement as
    holding unless an image is the negative control. Scripted; never evidence of model behaviour."""
    paid = False
    supports_cancel = True
    label = "LOCAL_REHEARSAL_FAKE_PROVIDER"
    negative_name = NEGATIVE

    def __init__(self, root: Path):
        from .hape_offline import FakeMediaTransport
        self.media = FakeMediaTransport(root)
        self.calls, self.uploads, self._urls = self.media.calls, [], {}

    async def upload(self, path):
        self.uploads.append(str(path))
        url = f"https://rehearsal.invalid/{len(self.uploads)}/{Path(path).name}"
        self._urls[url] = Path(path).name
        return url

    async def submit(self, endpoint, arguments):
        return await self.media.submit(endpoint, arguments)

    async def result(self, endpoint, rid):
        from core.analyzers import OCR_ENDPOINT, VLM_ENDPOINT
        from core.providers import TransportResult
        if endpoint == OCR_ENDPOINT:
            return TransportResult({"results": ""}, actual_model="rehearsal:ocr")
        if endpoint == VLM_ENDPOINT:
            args = next(a for e, a in reversed(self.calls) if e == endpoint)
            negative = any(self._urls.get(u) == self.negative_name for u in args["image_urls"])
            ids = re.findall(r"^(\d+)\. ", args["prompt"], re.M)
            return TransportResult({"output": json.dumps({"answers": [
                {"id": i, "holds": not negative, "confidence": 0.9, "evidence": "REHEARSAL scripted answer"}
                for i in ids]})}, actual_model="rehearsal:vlm")
        return await self.media.result(endpoint, rid)

    async def cancel(self, endpoint, rid):
        return True


def _states(report) -> dict:
    return {c.check_id: c.state for c in report.checks}


async def stage0(out, *, prices_path=None, offline=False, spec_path=DEFAULT_SPEC, env=None, transport=None) -> dict:
    from core.admission import admit_live
    from core.config import ExecutionConfig
    from core.evaluation import evaluate_keyframe
    from core.execution import RunContext, bind
    from core.fetch import DEFAULT_ALLOWED_HOSTS
    from core.providers import ProviderGateway
    from creative.evaluation_adapter import asset_evaluator
    from creative.media import offload, write_json
    from creative.production import ModelRoute, _generate
    env = os.environ if env is None else env
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("use a new output directory; existing evidence is preserved")
    spec, refs = load_spec(spec_path)
    price_snapshot=load_prices(prices_path)
    man = manifest(spec_path=spec_path, env=env, _prices=price_snapshot)
    ep = man["routes"]
    if offline:
        prices = {k: {"usd": 0.0} for k in ep.values()}
        cfg = ExecutionConfig.resolve(env={}, purpose="test", budget_s=600, paid_authorized=False,
                                      uploads_authorized=True, max_spend_usd=0,
                                      max_requests=man["stage0"]["exposure"]["requests_bound"])
        transport = transport or RehearsalTransport(out / "rehearsal-provider")
        if transport.paid:
            raise ValueError("offline rehearsal requires a paid=False transport")
        admission = {"admitted": None, "reasons": ["offline rehearsal: no paid admission applies"]}
    else:
        if man["stage0"]["blockers"]:
            raise PilotBlocked("Stage 0 blocked before any provider object exists: " + "; ".join(man["stage0"]["blockers"]))
        prices = price_snapshot
        cfg = ExecutionConfig.resolve(env=dict(env), budget_s=1800)
        admission = admit_live(man["stage0"]["exposure"], cfg)
        if not admission["admitted"]:
            raise PilotBlocked("Core live admission refused Stage 0: " + "; ".join(admission["reasons"]))
        if cfg.max_call_usd is not None and any(p['usd']>cfg.max_call_usd for p in prices.values()):
            raise PilotBlocked('Core live admission refused Stage 0: per-call price exceeds the configured cap')
        if transport is None:
            from core.providers import FalTransport
            transport = FalTransport()
    out.mkdir(parents=True, exist_ok=True)
    plan, shot, own = _stage0_plan(spec, refs)
    usd = lambda route: prices[route]["usd"]
    k = spec[KEYFRAME_ROUTE]
    m = spec["motion_routes"][MOTION_LABEL]
    keyframe_route = ModelRoute(**{**k, "cost_estimate_usd": usd(ep["keyframe"])})
    motion_route = ModelRoute(**{**m, "cost_estimate_usd": usd(ep["motion"])})
    deadline = cfg.deadline()
    gateway = ProviderGateway(transport, spending=cfg.spending(), limits=cfg.provider_limits,
                              journal=out / "attempts.jsonl")
    report = {"schema": "unflat.quality-pilot-stage0/1", "mode": "OFFLINE_REHEARSAL" if offline else "LIVE",
              "manifest": man, "admission": admission, "config": cfg.manifest(),
              "transport": getattr(transport, "label", type(transport).__name__), "paid_transport": transport.paid}
    with bind(RunContext(run_id="quality-pilot-stage0", deadline=deadline, gateway=gateway,
                         loop=asyncio.get_running_loop())):
        from creative.evaluation_adapter import admitted_analyzers
        analyzers=admitted_analyzers(gateway,{'evaluation_prices':{ep['vlm']:usd(ep['vlm']),ep['ocr']:usd(ep['ocr'])}})
        measured = {}                    # every evaluated asset is kept, including failures (no ex-post selection)
        base_evaluate = asset_evaluator(analyzers)

        async def evaluate_asset(*, asset, **kw):
            r = await base_evaluate(asset=asset, **kw)
            measured[asset.stage] = {"sha256": asset.sha256, "uri": asset.uri, "actual_model": asset.actual_model,
                                     "provider_request_id": asset.provider_request_id, "states": _states(r)}
            return r
        evaluate_asset.version = base_evaluate.version
        common = dict(shot=shot, root=out / "media", gateway=gateway, deadline=deadline, provider_authorized=True,
                      allow_reference_upload=cfg.uploads_authorized, evaluate_asset=evaluate_asset, plan=plan,
                      download_hosts=DEFAULT_ALLOWED_HOSTS,
                      local_result_roots=(out,) if offline else ())
        (out / "media").mkdir(exist_ok=True)
        refs_ = [r for r in plan.references]
        stopped = None
        try:
            key = await _generate(stage="keyframe", prompt=own["keyframe"], route=keyframe_route, refs=refs_,
                                  source=None, **common)
            await _generate(stage="motion", prompt=own["motion"], route=motion_route, refs=refs_,
                            source=key, **common)
        except Exception as e:                                  # noqa: BLE001 - recorded, never retried
            from core.providers import redact
            stopped = redact(f"{type(e).__name__}: {e}")
        report["keyframe"], report["clip"] = measured.get("keyframe"), measured.get("motion")
        try:
            negative = _negative_image(out / NEGATIVE, Path(plan.references[0].uri))
            neg = await offload(evaluate_keyframe, deadline=deadline, operation="pilot.negative_control",
                                pass_deadline=True, image_uri=str(negative), shot=shot, plan=plan, analyzers=analyzers)
            neg_states = _states(neg)
            report["negative_control"] = {"sha256": neg.subject_sha256, "states": neg_states,
                                          "rejected": neg_states.get("identity@s2") == "FAIL"}
        except Exception as error:
            report["negative_control"] = {"rejected": False, "state": "NOT_VERIFIED",
                                          "error_type": type(error).__name__}
    report.update(stopped=stopped, attempts=len(gateway.attempts), spend=gateway.spend_breakdown(),
                  admitted_requests=gateway.admitted_requests)
    gates_passed = bool(not stopped and report["keyframe"] and report["clip"]
                        and report["negative_control"]["rejected"])
    report["status"] = ("OFFLINE_REHEARSAL_PASSED" if offline else "REVIEW_REQUIRED") if gates_passed else "FAILED"
    report["qualification_drafts"] = {}
    if gates_passed and not offline and gateway.paid:
        for stage, route, media in (("keyframe", keyframe_route, report["keyframe"]),
                                    ("motion", motion_route, report["clip"])):
            draft = {
                "state": "CANDIDATE_REQUIRES_HUMAN_REVIEW", "endpoint": route.endpoint, "stage": stage,
                "arguments": route.arguments, "evidence_url": route.evidence_url,
                "reference_field": route.reference_field, "max_references": route.max_references,
                "modalities": ["generated_video"], "aspect_ratios": [plan.aspect_ratio],
                "qualification_method": "Stage 0 machine checks and negative control; human review required",
                "evidence": {"stage0_report": "stage0-report.json", "media_sha256": media["sha256"],
                             "negative_control_sha256": report["negative_control"]["sha256"]},
                "note": "Reviewer must confirm the precise capability and provide verified latency and pricing bindings."
            }
            if stage == "motion":
                draft.update(actions=[shot.action], camera_moves=[shot.camera],
                             max_duration_s=route_duration_s(route.arguments))
            report["qualification_drafts"][stage] = draft
    report["qualification_draft"] = report["qualification_drafts"].get("motion")
    report["claims"] = ("none" if offline else
                        "API execution evidence only; a successful response is not quality certification")
    write_json(out / "stage0-report.json", report)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--prices", type=Path)
    m.add_argument("--out", type=Path)
    s = sub.add_parser("stage0")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--prices", type=Path)
    s.add_argument("--offline", action="store_true", help="local rehearsal with a paid=False fake provider")
    a = ap.parse_args(argv)
    if a.cmd == "manifest":
        try:
            doc = manifest(a.prices)
        except (ValueError, OSError) as e:
            print(f"BLOCKED: {e}")
            return 2
        text = json.dumps(doc, indent=1, sort_keys=True)
        a.out.write_text(text + "\n", encoding="utf-8") if a.out else print(text)
        return 0 if doc["stage0"]["state"] == "ADMISSIBLE" else 2
    try:
        r = asyncio.run(stage0(a.out, prices_path=a.prices, offline=a.offline))
    except (PilotBlocked, ValueError, OSError) as e:
        print(f"BLOCKED: {e}")
        return 2
    print(json.dumps({k: r.get(k) for k in ("mode", "status", "stopped", "attempts", "admitted_requests", "spend")}
                     | {"negative_control_rejected": r["negative_control"]["rejected"],
                        "report": str(a.out / "stage0-report.json")}, indent=1, default=str))
    return 2 if r["status"] == "FAILED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
