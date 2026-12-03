"""HAPE P0 fixture benchmark (HAPE-020, H6): executes the matched arms that can run offline through the integrated
production path and writes complete per-request records. It is a reproducibility and bookkeeping harness, not a
quality experiment: the fake provider ignores prompts, so every arm's media are fixtures and no arm can be preferred.

Arms (plan section 12):
  A  recovery baseline: canonical plan instructions through the unchanged production path (HAPE off).
     Raw-brief prompting is not a production path and is not invented here.
  B  native expander: provider-side behaviour; a fake provider cannot exercise it -> BLOCKED_OFFLINE.
  C  one-pass unverified LLM expansion: needs a priced LLM route and is not admitted to production -> BLOCKED_OFFLINE.
  D  HAPE structure + deterministic verification + compiler (no LLM).
  E  D + one Core-authorized, evidence-bound scoped repair through core.pipeline (fixture verdicts).

    python -m creative.experiments.hape_fixture_benchmark --out outputs/hape-benchmark
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import shutil
from pathlib import Path

from .hape_offline import EVAL_VERSION, FAKE_LABEL, FakeMediaTransport, FixtureEvaluator, fixture, reset_media_counter

BLOCKED = {
    "B": "native prompt expansion happens provider-side; an offline fake provider cannot exercise it (P1 only)",
    "C": "one-pass LLM expansion needs a priced LLM route; unverified expansion is not admitted to production",
}
STABLE = ("arm", "replicate_id", "stage", "endpoint", "prompt_sha256", "prompt_version", "compiled_fingerprint",
          "profile_sha256", "schema_sha256", "media_sha256", "reference_hashes", "native_expansion", "decision")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _records(arm, rep, cand, transport, gateway, fx, decision="fixture_only"):
    from core.evaluation import plan_hash
    attempts = {a.provider_request_id: a for a in gateway.attempts}
    out = []
    for a in cand.assets:
        if a.stage not in ("keyframe", "motion") or not a.provider_request_id:
            continue
        prov = dict(getattr(a, "prompt_provenance", None) or {})
        attempt = attempts.get(a.provider_request_id)
        sent = next((x for e, x in transport.calls if e == a.requested_model), {})   # one request per endpoint here
        ev = a.evaluation or {}
        out.append({
            "arm": arm, "replicate_id": rep, "run_id": cand.candidate_id, "label": FAKE_LABEL, "quality_claim": None,
            "brief_sha256": _sha(fx["brief"].text), "plan_sha256": plan_hash(fx["plan"]), "stage": a.stage,
            "shot_id": a.shot_id, "method": {"A": "recovery_canonical_instructions", "D": "hape_structured_verified",
                                             "E": "hape_structured_verified+scoped_repair"}[arm],
            "endpoint": a.requested_model, "actual_model": a.actual_model,
            "profile_sha256": prov.get("profile"), "schema_sha256": a.provider_schema_sha256 or prov.get("schema"),
            "reference_hashes": list(a.reference_hashes), "seed_supported": False, "seed": None,
            "prompt_sha256": _sha(sent.get("prompt", "")),
            "prompt_version": prov.get("prompt"), "compiled_fingerprint": prov.get("compiled"),
            "prompt_mode": prov.get("mode", "legacy"),
            "native_expansion": {k: sent[k] for k in ("enable_prompt_expansion", "prompt_expansion_mode") if k in sent},
            "request_ids": [a.provider_request_id], "attempt_ids": list(a.attempt_ids),
            "cost_bound_usd": attempt.cost_estimate_usd if attempt else None, "cost_confirmed_usd": None,
            "media_sha256": a.sha256, "evaluation_ids": [ev.get("report_id")] if ev else [],
            "evaluator_version": ev.get("evaluator_version"),
            "gate_states": {c["check_id"]: c["state"] for c in ev.get("checks", [])},
            "human_review": "none", "decision": decision, "failure_reason": None})
    return out


async def _arm(arm: str, root: Path, rep: str, fx: dict) -> list[dict]:
    from core.config import ExecutionConfig
    from core.deadline import Deadline
    from core.providers import ProviderGateway, SpendingPolicy
    from creative.production import render
    from creative.prompt_engine.session import HapeSession
    reset_media_counter()
    transport = FakeMediaTransport(root / "provider")
    gateway = ProviderGateway(transport, spending=SpendingPolicy(uploads_authorized=True))
    hape = None if arm == "A" else HapeSession.open(config=ExecutionConfig(hape_enabled=True), brief=fx["brief"],
                                                     plan=fx["plan"], run_id=f"bench-{arm}-{rep}")
    cand = await render(plan=fx["plan"], brief=fx["brief"], workdir=root / "work", deadline=Deadline.after(300),
                        gateway=gateway, routes=fx["routes"], provider_authorized=True, allow_reference_upload=True,
                        evaluate_asset=FixtureEvaluator(), local_result_roots=(root,), hape=hape,replicate_id=rep)
    return _records(arm, rep, cand, transport, gateway, fx)


async def _arm_e(root: Path, rep: str, fx: dict) -> list[dict]:
    from .hape_offline_e2e import run_scenario
    reset_media_counter()
    r = await run_scenario(root, "improved", fx)
    return [{"arm": "E", "replicate_id": rep, "label": FAKE_LABEL, "quality_claim": None, "stage": v["stage"],
             "endpoint": None, "prompt_sha256": None, "prompt_version": v["content_hash"],
             "parent_prompt_version": v["parent_hash"], "prompt_text_sha256": v["text_sha256"], "compiled_fingerprint": None, "profile_sha256": None,
             "schema_sha256": None, "media_sha256": None, "reference_hashes": [], "native_expansion": {},
             "decision": "core_final" if v["parent_hash"] else "parent", "core_state": r["state"],
             "final_candidate_is_child": r["final_candidate"] == r["candidates"][-1],
             "generation_calls": r["generation_calls"], "preference": r["preference"], "human_review": "none",
             "evaluator_version": EVAL_VERSION, "failure_reason": None}
            for v in r["prompt_versions"]]


async def run(out: Path, replicates: int = 1, fx: dict | None = None) -> dict:
    """All arms and replicates share ONE plan (matched); pass `fx` to repeat a run on the same plan."""
    out = Path(out)
    shutil.rmtree(out, ignore_errors=True)
    fx = fx or fixture(out / "fixture")
    records = []
    for i in range(replicates):
        rep = f"r{i + 1}"
        for arm in ("A", "D"):
            records += await _arm(arm, out / arm / rep, rep, fx)
        records += await _arm_e(out / "E" / rep, rep, fx)
    arms = {a: {"state": "BLOCKED_OFFLINE", "reason": why} for a, why in BLOCKED.items()}
    for a in ("A", "D", "E"):
        arms[a] = {"state": "EXECUTED_FIXTURE", "records": sum(r["arm"] == a for r in records)}
    doc = {"schema": "unflat.hape-benchmark/P0", "label": FAKE_LABEL, "replicates": replicates, "arms": arms,
           "matched": {"plan": "same fixture plan, references, routes, evaluator version per arm",
                       "seed": "not supported by the fixture routes; not sent"},
           "conclusion": "no quality comparison is possible: fake media ignore prompts; P1 needs authorization",
           "records": records}
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark.json").write_text(json.dumps(doc, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
    cols = sorted({k for r in records for k in r})
    with open(out / "benchmark.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in records:
            w.writerow({k: json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v for k, v in r.items()})
    return doc


def stable_view(doc: dict) -> list[dict]:
    """Fields that must reproduce for the same plan. A repaired version binds Core's evaluation report by hash,
    and Core report/candidate ids are random per run, so for repaired versions the prompt text hash and the
    lineage shape are compared instead of the version hash."""
    out = []
    for r in doc["records"]:
        v = {k: r.get(k) for k in STABLE}
        if r.get("parent_prompt_version"):
            v.pop("prompt_version")
            v.update(prompt_text_sha256=r["prompt_text_sha256"], repaired=True)
        out.append(v)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--replicates", type=int, default=1)
    a = ap.parse_args(argv)
    doc = asyncio.run(run(a.out, a.replicates))
    print(json.dumps(doc["arms"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
