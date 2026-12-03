"""Stage 0 route qualification for a real brief's own shots (spec schema unflat.stage0-brief/1).

    python -m creative.experiments.brief_stage0 manifest --spec SPEC [--phase A|B] [--items ..] [--routes ..] [--prices P]
    python -m creative.experiments.brief_stage0 run --spec SPEC --references REFS.json --out DIR --phase A --offline
    python -m creative.experiments.brief_stage0 run --spec SPEC --references REFS.json --out DIR --phase A --prices P

For every selected item: ONE keyframe on the spec's keyframe route from the item's approved reference, then ONE
motion clip per selected motion route from that keyframe, all through production's `_generate` (same Gateway,
download, hash binding and Core asset evaluation as the flower Stage 0). One negative control (a flat image) is
evaluated against the first item; it must be rejected. Nothing is retried or regenerated; every asset is kept.

Live mode runs only when Core `admit_live` admits the complete exposure under SLON_PAID_AUTHORIZED /
SLON_UPLOADS_AUTHORIZED / SLON_MAX_SPEND_USD / SLON_MAX_REQUESTS (+ SLON_MAX_CALL_USD) with FAL_KEY present and
every route priced; otherwise it stops before any transport exists.

Output: evidence plus per-(item, route) qualification DRAFTS in state CANDIDATE_REQUIRES_HUMAN_REVIEW with a null
quality_rank. Nothing here marks a route VERIFIED or claims quality: a person watches the clips and decides.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path

from creative.routes import route_duration_s

from .quality_pilot import (FRAME_SAMPLES, PilotBlocked, RehearsalTransport, UPLOAD, _authorization, _negative_image,
                            _states, load_prices)

REPO = Path(__file__).resolve().parents[2]
SCHEMA = "unflat.stage0-brief/1"
NEGATIVE = "negative-control-flat.png"


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def brief_sha256(path) -> str:
    """Hash of the brief text with LF line endings, so a CRLF checkout binds to the same brief."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_spec(path):
    from core.clip_checks import intended_camera
    from core.schemas import Shot
    path = Path(path).resolve()
    spec = json.loads(path.read_text(encoding="utf-8"))
    if spec.get("schema") != SCHEMA:
        raise ValueError(f"spec must be schema {SCHEMA}")
    brief = (REPO / spec["brief_path"]).resolve()
    if not brief.is_relative_to(REPO) or not brief.is_file() or brief_sha256(brief) != spec["brief_sha256"]:
        raise ValueError("brief missing or its bytes differ from brief_sha256")
    ids = [i["item_id"] for i in spec["items"]]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate item_id")
    for item in spec["items"]:
        if item["reference_id"] not in spec["required_references"]:
            raise ValueError(f"{item['item_id']}: reference {item['reference_id']} is not a required reference")
        probe = Shot(shot_id=item["item_id"], duration_s=item["duration_s"], modality="generated_video",
                     description=item["description"], camera=item["camera"],
                     motion_requirement=item["motion_requirement"], action=item["action"])
        if intended_camera(probe) is None:
            raise ValueError(f"{item['item_id']}: camera {item['camera']!r} is not a measurable move")
    for label, route in spec["motion_routes"].items():
        if route["stage"] != "motion":
            raise ValueError(f"{label}: not a motion route")
        longest = max(i["duration_s"] for i in spec["items"])
        if route_duration_s(route["arguments"]) < longest:
            raise ValueError(f"{label}: clip shorter than the longest shot")
    if spec["keyframe_route"]["stage"] != "keyframe":
        raise ValueError("keyframe_route must be a keyframe route")
    return spec


def select(spec, *, phase=None, items=None, routes=None):
    """(items, route labels) for a phase or an explicit list; phase B routes must be named after review."""
    by_id = {i["item_id"]: i for i in spec["items"]}
    p = spec["phases"].get(phase, {}) if phase else {}
    item_ids = items or p.get("items") or list(by_id)
    labels = routes or p.get("routes")
    if not isinstance(labels, list):
        raise ValueError("name the motion routes (--routes) chosen after phase A review")
    unknown = [i for i in item_ids if i not in by_id] + [r for r in labels if r not in spec["motion_routes"]]
    if unknown or not item_ids or not labels:
        raise ValueError(f"unknown or empty selection: {unknown}")
    return [by_id[i] for i in item_ids], list(labels)


def load_references(path, needed, *, purpose="production"):
    """CLI references.json format: [{id, path, sha256, approval, allowed_uses, license, provenance}]."""
    from creative.planning import reference_state
    manifest = Path(path).resolve()
    values = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(values, list):
        raise ValueError("references file must be a JSON list")
    refs = {}
    for v in values:
        if not isinstance(v, dict) or not isinstance(v.get("id"), str) or not isinstance(v.get("path"), str):
            raise ValueError("each reference needs a string id and a local path")
        if v["id"] in refs:
            raise ValueError(f"duplicate reference id {v['id']}")
        ref = {**v, "path": str((manifest.parent / v["path"]).resolve())}
        state, message = reference_state(ref, purpose=purpose)
        if state != "PASS":
            raise ValueError(f"{v['id']}: {message}")
        if not ref.get("license") or not ref.get("provenance"):
            raise ValueError(f"{v['id']}: license and provenance are required")
        refs[v["id"]] = ref
    missing = sorted(set(needed) - set(refs))
    if missing:
        raise ValueError("approved references missing: " + ", ".join(missing))
    return refs


def endpoints(spec, labels):
    from core.analyzers import OCR_ENDPOINT, VLM_ENDPOINT
    return {"keyframe": spec["keyframe_route"]["endpoint"],
            "motion": {lb: spec["motion_routes"][lb]["endpoint"] for lb in labels},
            "vlm": VLM_ENDPOINT, "ocr": OCR_ENDPOINT, "upload": UPLOAD}


def exposure_items(spec, n_items, labels, *, negative_controls=1):
    from core.clip_checks import IDENTITY_MAX_SAMPLES
    from .pilot_exposure import asset_items
    ep = endpoints(spec, labels)
    rows = [{"kind": "generation", "route": ep["keyframe"], "count": n_items, "max_attempts": 1}]
    rows += [{"kind": "generation", "route": e, "count": n_items, "max_attempts": 1} for e in ep["motion"].values()]
    rows += asset_items(keyframes=[1] * (n_items + negative_controls), motions=[1] * (n_items * len(labels)),
                        identity_samples=IDENTITY_MAX_SAMPLES, frame_samples=FRAME_SAMPLES,
                        vlm_endpoint=ep["vlm"], ocr_endpoint=ep["ocr"])
    return [r for r in rows if r["count"]]


def manifest(spec_path, *, phase=None, items=None, routes=None, prices_path=None, env=None, _prices=None) -> dict:
    from core.admission import exposure_bound
    env = os.environ if env is None else env
    spec = load_spec(spec_path)
    chosen, labels = select(spec, phase=phase, items=items, routes=routes)
    prices = load_prices(prices_path) if _prices is None else _prices
    bound = exposure_bound(exposure_items(spec, len(chosen), labels), prices=prices)
    blockers = [*("unverified price: " + r for r in bound["unknown_price_routes"]), *_authorization(env)]
    if prices.get(UPLOAD, {}).get("usd", 0) > 0:
        blockers.append("Positive upload pricing requires monetary accounting in the shared Gateway")
    return {"schema": "unflat.stage0-brief-manifest/1", "spec": Path(spec_path).name,
            "brief_sha256": spec["brief_sha256"], "phase": phase, "items": [i["item_id"] for i in chosen],
            "routes": endpoints(spec, labels), "motion_labels": labels,
            "scope": f"{len(chosen)} keyframes, {len(chosen) * len(labels)} motion clips, 1 negative control",
            "exposure": bound, "blockers": blockers, "state": "BLOCKED" if blockers else "ADMISSIBLE",
            "excluded_from_bounds": ["final-cut evaluators (Stage 0 makes no cut)", "retries (max_attempts=1)"],
            "claims": "none: an admissible manifest is not a quality or capability statement"}


def _plan(spec, item, ref):
    from core.schemas import Plan, ReferenceAsset, Shot
    shot = Shot(shot_id=item["item_id"], duration_s=item["duration_s"], modality="generated_video",
                description=item["description"], camera=item["camera"],
                motion_requirement=item["motion_requirement"], action=item["action"], end_state=item["end_state"],
                reference_ids=[ref["id"]], identity_ids=[ref["id"]], audio_intent="silence")
    plan = Plan(brief_id="stage0:" + spec["brief_sha256"][:12], concept="Stage 0 route qualification",
                format="16:9 shot", aspect_ratio=spec["delivery"]["aspect_ratio"], duration_s=shot.duration_s,
                shots=[shot], references=[ReferenceAsset(reference_id=ref["id"], uri=ref["path"], sha256=ref["sha256"],
                                                         kind="product", approved=True,
                                                         provenance=f"{ref['provenance']}; licence: {ref['license']}")])
    return plan, shot


async def run(out, *, spec_path, references_path, phase=None, items=None, routes=None, prices_path=None,
              offline=False, env=None, transport=None) -> dict:
    from core.admission import admit_live
    from core.config import ExecutionConfig
    from core.evaluation import evaluate_keyframe
    from core.execution import RunContext, bind
    from core.fetch import DEFAULT_ALLOWED_HOSTS
    from core.providers import ProviderGateway, redact
    from creative.evaluation_adapter import admitted_analyzers, asset_evaluator
    from creative.media import offload, write_json
    from creative.production import ModelRoute, _generate
    env = os.environ if env is None else env
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("use a new output directory; existing evidence is preserved")
    spec = load_spec(spec_path)
    chosen, labels = select(spec, phase=phase, items=items, routes=routes)
    refs = load_references(references_path, {i["reference_id"] for i in chosen},
                           purpose="rehearsal" if offline else "production")
    price_snapshot = load_prices(prices_path)
    man = manifest(spec_path, phase=phase, items=items, routes=routes, env=env, _prices=price_snapshot)
    ep = man["routes"]
    all_routes = [ep["keyframe"], *ep["motion"].values(), ep["vlm"], ep["ocr"], ep["upload"]]
    if offline:
        prices = {r: {"usd": 0.0} for r in all_routes}
        cfg = ExecutionConfig.resolve(env={}, purpose="test", budget_s=3600, paid_authorized=False,
                                      uploads_authorized=True, max_spend_usd=0,
                                      max_requests=man["exposure"]["requests_bound"])
        transport = transport or RehearsalTransport(out / "rehearsal-provider")
        if transport.paid:
            raise ValueError("offline rehearsal requires a paid=False transport")
        admission = {"admitted": None, "reasons": ["offline rehearsal: no paid admission applies"]}
    else:
        if man["blockers"]:
            raise PilotBlocked("Stage 0 blocked before any provider object exists: " + "; ".join(man["blockers"]))
        prices = price_snapshot
        cfg = ExecutionConfig.resolve(env=dict(env), budget_s=7200)
        admission = admit_live(man["exposure"], cfg)
        if not admission["admitted"]:
            raise PilotBlocked("Core live admission refused Stage 0: " + "; ".join(admission["reasons"]))
        if cfg.max_call_usd is not None and any(prices[r]["usd"] > cfg.max_call_usd for r in all_routes):
            raise PilotBlocked("Core live admission refused Stage 0: a per-call price exceeds the configured cap")
        if transport is None:
            from core.providers import FalTransport
            transport = FalTransport()
    out.mkdir(parents=True, exist_ok=True)
    usd = lambda route: prices[route]["usd"]
    k = spec["keyframe_route"]
    keyframe_route = ModelRoute(**{**k, "cost_estimate_usd": usd(k["endpoint"])})
    motion_routes = {lb: ModelRoute(**{**spec["motion_routes"][lb],
                                       "cost_estimate_usd": usd(spec["motion_routes"][lb]["endpoint"])})
                     for lb in labels}
    deadline = cfg.deadline()
    gateway = ProviderGateway(transport, spending=cfg.spending(), limits=cfg.provider_limits,
                              journal=out / "attempts.jsonl")
    report = {"schema": "unflat.stage0-brief-report/1", "mode": "OFFLINE_REHEARSAL" if offline else "LIVE",
              "manifest": man, "admission": admission, "config": cfg.manifest(),
              "transport": getattr(transport, "label", type(transport).__name__), "paid_transport": transport.paid,
              "references": {r["id"]: {"sha256": r["sha256"], "license": r["license"], "provenance": r["provenance"]}
                             for r in refs.values()},
              "items": {}}
    with bind(RunContext(run_id="stage0-brief", deadline=deadline, gateway=gateway, loop=asyncio.get_running_loop())):
        analyzers = admitted_analyzers(gateway, {"evaluation_prices": {ep["vlm"]: usd(ep["vlm"]),
                                                                       ep["ocr"]: usd(ep["ocr"])}})
        base_evaluate = asset_evaluator(analyzers)
        for item in chosen:
            ref = refs[item["reference_id"]]
            plan, shot = _plan(spec, item, ref)
            root = out / "media" / item["item_id"]
            root.mkdir(parents=True, exist_ok=True)
            measured = {}                      # every evaluated asset is kept, failures included

            async def evaluate_asset(*, asset, _m=measured, **kw):
                r = await base_evaluate(asset=asset, **kw)
                _m[asset.asset_id] = {"stage": asset.stage, "sha256": asset.sha256, "uri": asset.uri,
                                      "actual_model": asset.actual_model,
                                      "provider_request_id": asset.provider_request_id, "states": _states(r)}
                return r
            evaluate_asset.version = base_evaluate.version
            common = dict(shot=shot, gateway=gateway, deadline=deadline, provider_authorized=True,
                          allow_reference_upload=cfg.uploads_authorized, evaluate_asset=evaluate_asset, plan=plan,
                          download_hosts=DEFAULT_ALLOWED_HOSTS, local_result_roots=(out,) if offline else ())
            entry = {"reference_id": ref["id"], "keyframe": None, "keyframe_error": None, "motion": {}}
            report["items"][item["item_id"]] = entry
            refs_ = list(plan.references)
            try:
                key = await _generate(stage="keyframe", prompt=item["keyframe"], route=keyframe_route, refs=refs_,
                                      source=None, root=root / "keyframe", **common)
                entry["keyframe"] = measured.get(key.asset_id)
            except Exception as e:                                  # noqa: BLE001 - recorded, never retried
                entry["keyframe_error"] = redact(f"{type(e).__name__}: {e}")
                entry["keyframe"] = next((m for m in measured.values() if m["stage"] == "keyframe"), None)
                continue
            for lb, route in motion_routes.items():
                before = set(measured)
                error = None
                try:
                    await _generate(stage="motion", prompt=item["motion"], route=route, refs=refs_,
                                    source=key, root=root / lb, **common)
                except Exception as e:                              # noqa: BLE001 - recorded, never retried
                    error = redact(f"{type(e).__name__}: {e}")
                # a clip rejected by a required check is still evidence: keep its hash and every state
                new = [measured[a] for a in measured if a not in before and measured[a]["stage"] == "motion"]
                states = new[-1]["states"] if new else {}
                entry["motion"][lb] = {**(new[-1] if new else {}), "error": error, "generated": bool(new),
                                       "machine_pass": not error and bool(states)
                                       and all(v == "PASS" for v in states.values())}
        first = chosen[0]
        plan, shot = _plan(spec, first, refs[first["reference_id"]])
        if isinstance(transport, RehearsalTransport):
            transport.negative_name = NEGATIVE
        try:
            negative = _negative_image(out / NEGATIVE, Path(plan.references[0].uri))
            neg = await offload(evaluate_keyframe, deadline=deadline, operation="stage0.negative_control",
                                pass_deadline=True, image_uri=str(negative), shot=shot, plan=plan, analyzers=analyzers)
            neg_states = _states(neg)
            report["negative_control"] = {"item_id": first["item_id"], "sha256": neg.subject_sha256,
                                          "states": neg_states,
                                          "rejected": neg_states.get(f"identity@{shot.shot_id}") == "FAIL"}
        except Exception as error:                                  # noqa: BLE001
            report["negative_control"] = {"rejected": False, "state": "NOT_VERIFIED", "error_type": type(error).__name__}
    report.update(attempts=len(gateway.attempts), spend=gateway.spend_breakdown(),
                  admitted_requests=gateway.admitted_requests)
    produced = [(i, lb, m) for i, e in report["items"].items() for lb, m in e["motion"].items() if m["generated"]]
    report["status"] = ("FAILED" if not report["negative_control"]["rejected"] or not produced else
                        "OFFLINE_REHEARSAL_PASSED" if offline else "REVIEW_REQUIRED")
    report["qualification_drafts"] = []
    if report["negative_control"]["rejected"] and not offline and gateway.paid:
        for item_id, lb, media in produced:
            item = next(i for i in chosen if i["item_id"] == item_id)
            route = motion_routes[lb]
            report["qualification_drafts"].append({
                "state": "CANDIDATE_REQUIRES_HUMAN_REVIEW", "endpoint": route.endpoint, "stage": "motion",
                "route_label": lb, "item_id": item_id, "arguments": route.arguments,
                "evidence_url": route.evidence_url, "reference_field": route.reference_field,
                "max_references": route.max_references, "modalities": ["generated_video"],
                "aspect_ratios": [spec["delivery"]["aspect_ratio"]], "actions": [item["action"]],
                "camera_moves": [item["camera"]], "max_duration_s": route_duration_s(route.arguments),
                "machine_pass": media["machine_pass"], "quality_rank": None,
                "qualification_method": "Stage 0 machine checks and negative control; human review required",
                "evidence": {"stage0_report": "stage0-report.json", "media_sha256": media["sha256"],
                             "keyframe_sha256": report["items"][item_id]["keyframe"]["sha256"],
                             "negative_control_sha256": report["negative_control"]["sha256"]},
                "note": "Reviewer watches the clip, sets quality_rank 0..100, confirms the capability, and binds "
                        "verified latency and pricing before this record may become VERIFIED."})
    report["claims"] = ("none" if offline else
                        "API execution evidence only; a successful response is not quality certification")
    write_json(out / "stage0-report.json", report)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("manifest", "run"):
        p = sub.add_parser(name)
        p.add_argument("--spec", type=Path, required=True)
        p.add_argument("--phase")
        p.add_argument("--items", nargs="+")
        p.add_argument("--routes", nargs="+")
        p.add_argument("--prices", type=Path)
    sub.choices["manifest"].add_argument("--out", type=Path)
    r = sub.choices["run"]
    r.add_argument("--references", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--offline", action="store_true", help="local rehearsal with a paid=False fake provider")
    a = ap.parse_args(argv)
    sel = dict(phase=a.phase, items=a.items, routes=a.routes)
    try:
        if a.cmd == "manifest":
            doc = manifest(a.spec, prices_path=a.prices, **sel)
            text = json.dumps(doc, indent=1, sort_keys=True)
            a.out.write_text(text + "\n", encoding="utf-8") if a.out else print(text)
            return 0 if doc["state"] == "ADMISSIBLE" else 2
        rep = asyncio.run(run(a.out, spec_path=a.spec, references_path=a.references, prices_path=a.prices,
                              offline=a.offline, **sel))
    except (PilotBlocked, ValueError, OSError) as e:
        print(f"BLOCKED: {e}")
        return 2
    print(json.dumps({k: rep.get(k) for k in ("mode", "status", "attempts", "admitted_requests", "spend")}
                     | {"negative_control_rejected": rep["negative_control"]["rejected"],
                        "pairs": {i: {lb: m.get("machine_pass") for lb, m in e["motion"].items()}
                                  for i, e in rep["items"].items()},
                        "report": str(a.out / "stage0-report.json")}, indent=1, default=str))
    return 2 if rep["status"] == "FAILED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
