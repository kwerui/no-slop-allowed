"""HAPE end-to-end offline CLI (HAPE-029): original plan -> HAPE -> render -> evidence -> scoped child -> Core
selection, through the existing Core pipeline (`core.pipeline.run_brief`, `core.policy.decide`, rollback).

Explicitly fake provider and fixture evaluator (see hape_offline.py): media bytes, renders, hashes, prompt history
and decisions are real; verdicts are scripted fixture states. A run never claims creative quality; `success` stays
whatever Core decides (with no visual/semantic measurement it cannot accept).

    python -m creative.experiments.hape_offline_e2e --out outputs/hape-e2e [--evidence docs/research/hape/evidence]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from pathlib import Path

from .hape_offline import EVAL_VERSION, FAKE_LABEL, FakeMediaTransport, FixtureEvaluator, cut_report, fixture

SCENARIOS = {
    # round 0 cut evaluation, round 1 cut evaluation (fixture states)
    # the same mandatory inventory every round, as a real evaluator reports it
    "improved": ({"action:s1": "FAIL", "identity@s1": "PASS"}, {"action:s1": "PASS", "identity@s1": "PASS"}),
    "regressed": ({"action:s1": "FAIL", "identity@s1": "PASS"}, {"action:s1": "FAIL", "identity@s1": "FAIL"}),
}


async def run_scenario(out: Path, name: str, fx: dict | None = None, *, with_soundtrack=False) -> dict:
    import core.pipeline as pipeline
    from core.config import ExecutionConfig
    from core.evaluation import compare_candidates
    from core.modules import Modules
    from core.policy import Policy
    from core.providers import ProviderGateway, SpendingPolicy
    from creative.media import digest
    from creative.production import render
    from creative.prompt_engine import history
    from creative.prompt_engine.preferences import export_pairs, record_preference
    from creative.prompt_engine.session import HISTORY_DIR, HapeSession

    root = out / name
    root.mkdir(parents=True,exist_ok=False)
    fx = fx or fixture(root / "in")
    plan, brief, routes = fx["plan"], fx["brief"], fx["routes"]
    if with_soundtrack:
        from creative.reference_edit import compose_audio
        score=root/'authored-score.wav'
        compose_audio(score)
        plan=plan.model_copy(update={'production_audio':{
            'path':str(score.resolve()),'sha256':digest(score),'approval':'approved'}})
    transport = FakeMediaTransport(root / "provider")
    gateway = ProviderGateway(transport, spending=SpendingPolicy(uploads_authorized=True))
    session = HapeSession.open(config=ExecutionConfig(hape_enabled=True), brief=brief, plan=plan,
                               run_id=f"e2e-{name}")
    work = {}
    evaluations = {}

    async def hape_render(*, plan, brief, workdir, feedback=None, parent=None, deadline=None, evidence=None, **kw):
        work["dir"] = Path(workdir)
        return await render(plan=plan, brief=brief, workdir=workdir, feedback=feedback, parent=parent,
                            deadline=deadline, gateway=gateway, routes=routes, provider_authorized=True,
                            allow_reference_upload=True, evaluate_asset=FixtureEvaluator(),
                            local_result_roots=(root,), hape=session, evidence=evidence)

    async def evaluate(*, candidate, plan, **kw):
        rep = cut_report(candidate, plan, states=SCENARIOS[name][min(candidate.round, 1)])
        evaluations[candidate.candidate_id] = rep
        return rep
    evaluate.version = EVAL_VERSION        # the offline fixture evaluator's own identity, never the core one

    def plan_fn(**kw):
        return plan

    modules = Modules(render=hape_render, measure_visual=None, apply_visual=None, measure_semantic=None,
                      sources={"creative.render": "creative.production.render+HAPE"}, evaluate=evaluate)
    saved_textcheck, pipeline.textcheck = pipeline.textcheck, None        # no OCR model in the offline harness
    try:
        result = await pipeline.run_brief(brief, plan_fn, modules, root / "core", Policy(max_rounds=1),
                                          budget_s=600, gateway=gateway)
    finally:
        pipeline.textcheck = saved_textcheck
    trace = json.loads(Path(result.trace_path).read_text(encoding="utf-8"))
    store = work["dir"].resolve() / HISTORY_DIR
    cands = {}
    for step in trace.get("steps", []):
        c = (step.get("result") or step.get("data") or {}).get("candidate") if isinstance(step, dict) else None
        if isinstance(c, dict) and c.get("candidate_id"):
            cands[c["candidate_id"]] = c
    versions = [e for e in history.index(store) if e["kind"] == "version" and e["stage"] == "motion"]
    child_v = next((history.load_version(e["content_hash"], workdir=store) for e in versions if e.get("parent_hash")), None)
    preference = None
    if child_v is not None and len(evaluations) == 2:
        parent_v = history.load_version(child_v.parent_hash, workdir=store)
        (pid, prep), (cid, crep) = list(evaluations.items())
        comparison = compare_candidates([prep, crep])
        preference = record_preference(parent_v, child_v, comparison=comparison, evidence=(prep, crep),
                                       experiment_context={
                                           "parent_media_sha256": prep.subject_sha256,
                                           "child_media_sha256": crep.subject_sha256,
                                           "brief_sha256": digest_text(brief.text), "profile_id": "kling25-i2v/1",
                                           "experiment_id": f"hape-e2e-{name}", "replicate_id": "r1",
                                           "targeted_defect_ids": ["action:s1"]})
        history.save(preference, workdir=store)
    final_id = (trace.get("final") or {}).get("candidate_id")
    return {"scenario": name, "state": result.state, "success": result.success, "verdict": result.verdict,
            "final_candidate": final_id, "final_video_sha256": digest(result.final_video) if result.final_video else None,
            "candidates": list(evaluations),
            "cut_evaluations": {k: {c.check_id: c.state for c in v.checks} for k, v in evaluations.items()},
            "generation_calls": transport.generation_calls(), "attempts": len(gateway.attempts),
            "paid_transport": transport.paid, "spend_usd": gateway.spent_usd(),
            "prompt_versions": [{**{k: e.get(k) for k in ("content_hash", "shot_id", "stage", "parent_hash")},
                                 "text_sha256": digest_text(history.load_version(e["content_hash"], workdir=store).text())}
                                for e in history.index(store) if e["kind"] == "version"],
            "preference": preference.model_dump(mode="json", include={
                "decision", "correctness", "artistic", "marketing", "reason"}) if preference else None,
            "correctness_pairs": len(export_pairs([preference])) if preference else 0,
            "final_video": str(result.final_video) if result.final_video else None,
            "candidate_videos": {k: v.subject_uri for k, v in evaluations.items()},
            "label": FAKE_LABEL, "evaluator": EVAL_VERSION}


def digest_text(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def contact_sheet(videos: list[str], dest: Path, at_s: float = 1.5) -> Path:
    """One real decoded frame of shot s1 from each cut, side by side (local media evidence)."""
    frames = []
    for i, v in enumerate(videos):
        f = dest.parent / f".frame{i}.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at_s), "-i", v, "-frames:v", "1",
                        "-vf", "scale=320:-2", str(f)], check=True, timeout=60)
        frames.append(f)
    from PIL import Image
    imgs = [Image.open(f) for f in frames]
    sheet = Image.new("RGB", (sum(i.width for i in imgs), max(i.height for i in imgs)))
    x = 0
    for im in imgs:
        sheet.paste(im, (x, 0))
        x += im.width
    sheet.save(dest)
    for f in frames:
        f.unlink()
    return dest


async def main_async(out: Path, evidence: Path | None, tested_sha: str | None, *, with_soundtrack=False) -> dict:
    out.mkdir(parents=True,exist_ok=False)
    results = {name: await run_scenario(out, name, with_soundtrack=with_soundtrack) for name in SCENARIOS}
    doc = {"schema": "unflat.hape-e2e/1", "tested_sha": tested_sha, "label": FAKE_LABEL,
           "claim": "integration evidence only: real local media, scripted fixture verdicts, no quality claim",
           "scenarios": results}
    (out/'comparison.json').write_text(json.dumps(doc,indent=2)+'\n',encoding='utf-8')
    if evidence is not None:
        evidence.mkdir(parents=True, exist_ok=True)
        imp = results["improved"]
        vids = list(imp["candidate_videos"].values())
        if len(vids) == 2:
            contact_sheet(vids, evidence / "HAPE_E2E_PARENT_CHILD_S1.png")
        slim = json.loads(json.dumps(doc))
        for r in slim["scenarios"].values():
            r.pop("final_video", None)
            r.pop("candidate_videos", None)
        (evidence / "HAPE_E2E.json").write_text(json.dumps(slim, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--tested-sha")
    ap.add_argument("--with-soundtrack", action="store_true",help="include the locally authored flower score")
    a = ap.parse_args(argv)
    doc = asyncio.run(main_async(a.out, a.evidence, a.tested_sha,with_soundtrack=a.with_soundtrack))
    for name, r in doc["scenarios"].items():
        print(f"{name}: state={r['state']} success={r['success']} final={r['final_candidate']} "
              f"calls={r['generation_calls']} preference={(r['preference'] or {}).get('decision')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
