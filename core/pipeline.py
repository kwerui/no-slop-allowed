"""brief -> plan -> [render -> measure (vision || semantic) -> decide]* -> final.mp4 + traces.json

Deadline-aware: hidden briefs arrive 20 minutes before the deadline, so every run has a time budget.
A revision only starts if the time left covers the slowest round so far plus packaging. Whatever
happens, the run ends with the best candidate it has (rollback to the best ancestor, never to nothing).
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import policy as pol
from .modules import Modules, call
from .schemas import Brief, Candidate, Decision, NextAction, Plan, SemanticReport, VisualReport
from .trace import Tracer

try:
    import textcheck                 # optional: GX10 OCR, only reachable from nikopi5's network
except ImportError:
    textcheck = None

log = logging.getLogger("core.pipeline")
PACKAGE_MARGIN_S = 30
MEASURE_TIMEOUT_S = float(os.environ.get("SLON_MEASURE_TIMEOUT", "150"))   # 14:20 run: a VLM measure hung 8+ min


@dataclass
class Entry:
    candidate: Candidate
    visual: VisualReport | None = None
    semantic: SemanticReport | None = None
    decision: Decision | None = None
    errors: list[str] = field(default_factory=list)

    def rank(self):
        """Rollback order: fully measured first (an evaluator that crashed must not make a candidate
        look better than one that was really measured), then score, then gates passed, then newer."""
        d = self.decision
        measured = (self.visual is not None) + (self.semantic is not None)
        if d is None:
            return (measured, -1, -1, self.candidate.round)
        return (measured, d.score, sum(d.gates.values()), self.candidate.round)


@dataclass
class RunResult:
    brief_id: str
    final_video: Path | None
    trace_path: Path
    verdict: str
    score: float | None
    rounds: int


async def _measure(fn: Callable | None, name: str, tracer: Tracer, entry: Entry, **kw):
    if fn is None:
        return None
    with tracer.step(f"measure_{name}", {"candidate_id": entry.candidate.candidate_id}) as s:
        try:
            rep = await asyncio.wait_for(call(fn, **kw), MEASURE_TIMEOUT_S)
        except Exception as e:                     # a broken evaluator must not kill the run
            entry.errors.append(f"{name}: {type(e).__name__}: {e}")
            s.set(error=f"{type(e).__name__}: {e}")
            log.exception("measure %s failed", name)
            return None
        if rep.candidate_id != entry.candidate.candidate_id:
            entry.errors.append(f"{name}: report for wrong candidate {rep.candidate_id}, ignored")
            s.set(error="wrong candidate_id")
            return None
        for tc in rep.tool_calls:
            s.tool(tc)
        s.set(report=rep, producer=rep.producer)
        return rep


async def _text(tracer: Tracer, cand: Candidate, plan: Plan, work: Path) -> list:
    if textcheck is None or not any(s.on_screen_text.strip() for s in plan.shots):
        return []
    with tracer.step("measure_text_ocr", {"candidate_id": cand.candidate_id}) as s:
        try:
            checks = await asyncio.wait_for(asyncio.to_thread(textcheck.measure, candidate=cand, plan=plan, workdir=work),
                                            MEASURE_TIMEOUT_S)
        except (Exception, asyncio.TimeoutError) as e:
            s.set(error=f"{type(e).__name__}: {e}")
            return []
        for c in checks:
            for tc in getattr(c, "tool_calls", None) or []:
                s.tool(tc)
        s.set(checks=checks)
        return checks


async def run_brief(brief: Brief, plan_fn: Callable, modules: Modules, out_root: Path,
                    policy: pol.Policy = pol.Policy(), budget_s: float = 15 * 60, seed: int | None = None) -> RunResult:
    t_end = time.monotonic() + budget_s
    out_dir = out_root / brief.brief_id
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    tracer = Tracer(brief.path)
    tracer.note(modules=modules.sources, policy=policy.__dict__, budget_s=budget_s)

    if textcheck is not None:
        asyncio.get_running_loop().run_in_executor(None, textcheck.warmup)   # GX10 OCR cold load overlaps planning
    with tracer.step("plan", {"brief": brief}) as s:
        plan: Plan = await call(plan_fn, brief=brief, seed=seed, tracer_step=s)
        s.set(plan=plan)

    lineage: list[Entry] = []
    action: NextAction | None = None
    parent: Candidate | None = None
    slowest = 0.0
    no_gain = 0
    final: Entry | None = None

    for rnd in range(policy.max_rounds + 1):
        t0 = time.monotonic()
        # 1. produce a candidate: fresh render, revision, or vision's own small edit
        use_vision_edit = action is not None and action.route_to == "vision" and modules.apply_visual
        use_sem_repair = action is not None and action.route_to == "semantic" and modules.repair_semantic is not None
        step_name = "apply_visual" if use_vision_edit else ("repair_semantic" if use_sem_repair else "render")
        with tracer.step(step_name, {"round": rnd, "feedback": action, "parent_id": parent.candidate_id if parent else None}) as s:
            try:
                # hard deadline: a step may not eat the time needed to package what we already have
                limit = max(30.0, t_end - time.monotonic() - PACKAGE_MARGIN_S) if lineage else None
                if use_vision_edit:
                    prev = lineage[-1]
                    job = call(modules.apply_visual, candidate=parent, report=prev.visual, action=action, plan=plan,
                               workdir=work)
                elif use_sem_repair:
                    job = None
                    try:
                        cand = await asyncio.wait_for(call(modules.repair_semantic, candidate=parent,
                                                           report=lineage[-1].semantic, action=action, plan=plan,
                                                           brief=brief, workdir=work, parent=parent),
                                                      min(limit or 240.0, 240.0))
                    except (Exception, asyncio.TimeoutError) as e:      # fall back to a fresh render
                        s.set(repair_failed=f"{type(e).__name__}: {e}")
                        job = call(modules.render, plan=plan, brief=brief, feedback=action, parent=parent, workdir=work)
                else:
                    job = call(modules.render, plan=plan, brief=brief, feedback=action, parent=parent, workdir=work)
                if job is not None:
                    cand = await asyncio.wait_for(job, limit)
            except (Exception, asyncio.TimeoutError) as e:
                s.set(error=f"{type(e).__name__}: {e}")
                log.exception("render failed in round %s", rnd)
                if not lineage:
                    raise
                break
            for tc in cand.tool_calls:
                s.tool(tc)
            s.set(candidate=cand, model=cand.model, prompt=cand.prompt)
        entry = Entry(cand)
        lineage.append(entry)

        # 2. measure in parallel (vision, semantic, and the GX10 on-screen-text check if reachable)
        entry.visual, entry.semantic, text_checks = await asyncio.gather(
            _measure(modules.measure_visual, "visual", tracer, entry, candidate=cand, plan=plan, workdir=work,
                     parent=parent),
            _measure(modules.measure_semantic, "semantic", tracer, entry, candidate=cand, plan=plan, brief=brief,
                     workdir=work, parent=parent),
            _text(tracer, cand, plan, work))
        if text_checks:
            base = entry.visual or VisualReport(candidate_id=cand.candidate_id, checks=[], producer="textcheck")
            entry.visual = base.model_copy(update={"checks": list(base.checks) + text_checks})

        # 3. decide
        slowest = max(slowest, time.monotonic() - t0)
        left = t_end - time.monotonic()
        prev_best = max((e.decision.score for e in lineage[:-1] if e.decision), default=None)
        can_revise = (rnd < policy.max_rounds and left > slowest * 1.2 + PACKAGE_MARGIN_S and no_gain < policy.patience)
        with tracer.step("decide", {"candidate_id": cand.candidate_id, "round": rnd, "time_left_s": round(left),
                                    "slowest_round_s": round(slowest)}) as s:
            d = pol.decide(policy, plan, cand.candidate_id, entry.visual, entry.semantic, can_revise=can_revise)
            if entry.errors:
                d = d.model_copy(update={"reasons": d.reasons + entry.errors})
            entry.decision = d
            s.set(decision=d)
        tracer.doc["lineage"].append({"candidate": cand, "visual": entry.visual, "semantic": entry.semantic,
                                      "decision": d, "errors": entry.errors})
        if prev_best is not None and d.score < prev_best + policy.min_gain:
            no_gain += 1
        else:
            no_gain = 0
        _package(out_dir, tracer, lineage, entry if d.verdict == "accept" else None)   # checkpoint every round
        if d.verdict == "accept":
            final = entry
            break
        if d.verdict == "reject":
            break
        action, parent = d.next_action, cand

    chosen, why, dst, trace_path = _package(out_dir, tracer, lineage, final, step=True)
    return RunResult(brief.brief_id, dst, trace_path, why, chosen.decision.score if chosen.decision else None, len(lineage))


def _package(out_dir: Path, tracer: Tracer, lineage: list[Entry], final: Entry | None, step: bool = False):
    """Choose (accepted one, else best measured ancestor = rollback) and write final.mp4 + traces.json.
    Called after every round too, so a run killed at the deadline still leaves a valid submission."""
    chosen = final or max(lineage, key=Entry.rank)
    why = "accepted" if final else ("rollback to best candidate" if chosen is not lineage[-1] else "best available (not accepted)")
    dst = out_dir / "final.mp4"
    src = chosen.candidate.asset_uri
    tmp = out_dir / "final.mp4.part"
    if step:
        ctx = tracer.step("package", {"candidate_id": chosen.candidate.candidate_id, "why": why})
    else:
        from contextlib import nullcontext
        ctx = nullcontext()
    with ctx as s:
        if src.startswith(("http://", "https://")):
            urllib.request.urlretrieve(src, tmp)
        else:
            shutil.copyfile(src, tmp)
        os.replace(tmp, dst)                          # atomic: never a half-written final.mp4
        if s is not None:
            s.set(path=str(dst), bytes=dst.stat().st_size)
    tracer.doc["output_video"] = str(dst)
    tracer.note(final={"candidate_id": chosen.candidate.candidate_id, "why": why,
                       "verdict": chosen.decision.verdict if chosen.decision else None,
                       "score": chosen.decision.score if chosen.decision else None,
                       "rounds": len(lineage), "complete": step,
                       "total_cost_usd": round(sum(e.candidate.cost_usd for e in lineage), 4)})
    trace_path = out_dir / "traces.json"
    tracer.write(trace_path)
    return chosen, why, dst, trace_path
