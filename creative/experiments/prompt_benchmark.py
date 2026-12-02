"""HAPE offline benchmark dry run (HAPE-020, P0 only). Enumerates the planned workload per arm without
instantiating any transport; unknown prices/capabilities are BLOCKED. Fixture outputs are never quality evidence.

Arms (plan §12): A raw prompt; B native expander (N/A unless documented); C one-pass LLM expansion;
D HAPE structure + verification + compiler; E = D + bounded evidence-based repair.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from core.lineage import canonical_hash

from creative.prompt_engine.profiles import PROFILES

ARMS = ("A", "B", "C", "D", "E")


def plan_workload(*, shots: list[dict], profile_id: str, replicates: int, prices: dict, max_repairs: int = 2,
                  max_revisions: int = 1) -> dict:
    """shots: [{shot_id, stages:[keyframe|motion]}]; prices: {generation, expand, verify} USD or None (unknown)."""
    profile = PROFILES[profile_id]
    rows = []
    for arm in ARMS:
        if arm == "B" and not profile.expansion_off:
            rows.append({"arm": arm, "state": "NOT_APPLICABLE", "reason": "no documented native expander switch"})
            continue
        gens = sum(len(s["stages"]) for s in shots) * replicates
        llm = {"A": 0, "B": 0, "C": gens, "D": gens * (1 + max_revisions) * 2,
               "E": gens * (1 + max_revisions) * 2 + len(shots) * max_repairs * 2 * replicates}[arm]
        repair_gens = len(shots) * max_repairs * replicates if arm == "E" else 0
        need = {"generation": gens + repair_gens, "llm": llm}
        unknown = [k for k, n in (("generation", need["generation"]), ("expand", llm), ("verify", llm if arm in "DE" else 0))
                   if n and prices.get(k) is None]
        usd = None if unknown else round((gens + repair_gens) * prices["generation"] +
                                         (llm // 2 if arm in "DE" else llm) * (prices.get("expand") or 0) +
                                         (llm // 2 if arm in "DE" else 0) * (prices.get("verify") or 0), 6)
        rows.append({"arm": arm, "requests": need, "usd_bound": usd,
                     "state": "BLOCKED" if unknown else "READY_FOR_APPROVAL",
                     "reason": ("unknown price: " + ", ".join(unknown)) if unknown else "bounded; not authorized"})
    manifest = {"schema": "unflat.prompt-benchmark/1", "stage": "P0_offline_dry_run", "profile_id": profile_id,
                "profile_sha256": profile.sha256(), "schema_sha256": profile.schema_sha256(), "replicates": replicates,
                "shots": shots, "arms": rows, "transport_instantiated": False, "paid_requests": 0,
                "quality_evidence": "NONE: dry run; fixture outputs are not model quality",
                "limitations": list(profile.limitations)}
    manifest["manifest_sha256"] = canonical_hash(manifest)
    return manifest


def main():
    ap = argparse.ArgumentParser(description="HAPE benchmark dry run (no provider is instantiated)")
    ap.add_argument("--profile", default="kling25-i2v/1", choices=sorted(PROFILES))
    ap.add_argument("--shots", type=int, default=2)
    ap.add_argument("--replicates", type=int, default=3)
    ap.add_argument("--generation-usd", type=float)
    ap.add_argument("--expand-usd", type=float)
    ap.add_argument("--verify-usd", type=float)
    ap.add_argument("--out")
    a = ap.parse_args()
    shots = [{"shot_id": f"s{i + 1}", "stages": ["keyframe", "motion"]} for i in range(a.shots)]
    m = plan_workload(shots=shots, profile_id=a.profile, replicates=a.replicates,
                      prices={"generation": a.generation_usd, "expand": a.expand_usd, "verify": a.verify_usd})
    text = json.dumps(m, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
