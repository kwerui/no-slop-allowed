"""brief -> plan -> [render -> measure (vision || semantic) -> decide]* -> final.mp4 + traces.json

One authoritative deadline (core.deadline.Deadline, monotonic) bounds the whole run. Every controlled
operation computes its allowance from it *immediately before* starting, holding back what must still
happen afterwards (measurement, packaging). An operation that is not admissible is not started; the run
records why and packages what it has. Nothing reuses an earlier timeout (EXE-001..004, EXE-011).

The trace exists from the first moment (EXE-005) and is rewritten atomically after every stage. Every
run ends in an explicit state (schemas.RunState); an exported final.mp4 is not, by itself, success.
Whatever happens, a run with candidates ends with the best one (rollback to the best ancestor).
"""
from __future__ import annotations

import asyncio
import importlib.metadata
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import execution
from . import policy as pol
from .deadline import Deadline, StageBudgets
from .modules import Modules, call
from .providers import ProviderGateway, redact
from .schemas import CONTRACT_VERSION, Brief, Candidate, Decision, NextAction, Plan, SemanticReport, VisualReport
from .trace import Step, Tracer

try:
    import textcheck                 # optional: GX10 OCR, only reachable from nikopi5's network
except ImportError:
    textcheck = None

log = logging.getLogger("core.pipeline")
PACKAGE_MARGIN_S = 30                                                        # legacy name; see StageBudgets
MEASURE_TIMEOUT_S = float(os.environ.get("SLON_MEASURE_TIMEOUT", "150"))     # cap for one candidate's measurement
CANCEL_OPEN_TIMEOUT_S = 10.0
DOWNLOAD_TIMEOUT_S = 60.0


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
    verdict: str                       # legacy: why this video was chosen ("accepted", "rollback ...")
    score: float | None
    rounds: int
    state: str = "RUNNING"             # schemas.RunState
    success: bool = False              # True only for ACCEPTED
    degraded: list[str] = field(default_factory=list)


@dataclass
class _Outcome:
    state: str | None = None
    failure: dict | None = None
    stage: str = "init"
    exc: BaseException | None = None


_RUN_ENV: dict | None = None


def run_env(modules: Modules | None = None) -> dict:
    """Basic execution provenance (EXE-012). No secrets, no host name."""
    global _RUN_ENV
    if _RUN_ENV is None:
        root = Path(__file__).resolve().parents[1]
        sha, dirty = os.environ.get("SLON_GIT_SHA"), None
        if not sha:
            try:
                sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                                     timeout=3).stdout.strip() or None
                dirty = bool(subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root,
                                            capture_output=True, text=True, timeout=3).stdout.strip())
            except Exception:
                sha = None
        pkgs = {}
        for p in ("pydantic", "fal-client", "numpy", "opencv-python"):
            try:
                pkgs[p] = importlib.metadata.version(p)
            except importlib.metadata.PackageNotFoundError:
                pkgs[p] = None
        _RUN_ENV = {"git_sha": sha, "git_dirty": dirty, "python": sys.version.split()[0],
                    "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
                    "cpu_count": os.cpu_count(), "packages": pkgs, "contract_version": CONTRACT_VERSION,
                    "ffmpeg_on_path": shutil.which("ffmpeg") is not None,
                    "deadline_epoch_env": bool(os.environ.get("SLON_DEADLINE_EPOCH"))}
    env = dict(_RUN_ENV, pid=os.getpid())
    if modules is not None:
        env["modules"] = modules.sources
    return env


# ── measurement ─────────────────────────────────────────────────────────────────────────────────
def _status(e: BaseException) -> str:
    return "timeout" if isinstance(e, asyncio.TimeoutError) else "failed"


async def _measure(fn: Callable | None, name: str, tracer: Tracer, entry: Entry, *, timeout_s: float | None = None,
                   **kw):
    if fn is None:
        return None
    timeout_s = MEASURE_TIMEOUT_S if timeout_s is None else timeout_s
    with tracer.step(f"measure_{name}", {"candidate_id": entry.candidate.candidate_id,
                                          "allowance_s": round(timeout_s, 3)}) as s:
        try:
            rep = await asyncio.wait_for(call(fn, **kw), timeout_s)
        except Exception as e:                     # a broken evaluator must not kill the run
            entry.errors.append(f"{name}: {type(e).__name__}: {e}")
            s.fail(redact(f"{type(e).__name__}: {e}"), _status(e))
            tracer.degrade(f"unmeasured:{name}:r{entry.candidate.round}")
            log.warning("measure %s failed: %s", name, e)
            return None
        if rep.candidate_id != entry.candidate.candidate_id:
            entry.errors.append(f"{name}: report for wrong candidate {rep.candidate_id}, ignored")
            s.fail("wrong candidate_id")
            tracer.degrade(f"unmeasured:{name}:r{entry.candidate.round}")
            return None
        for tc in rep.tool_calls:
            s.tool(tc)
        s.set(report=rep, producer=rep.producer)
        return rep


async def _text(tracer: Tracer, cand: Candidate, plan: Plan, work: Path, timeout_s: float | None = None,
                deadline: Deadline | None = None) -> list:
    if textcheck is None or not any(s.on_screen_text.strip() for s in plan.shots):
        return []
    timeout_s = MEASURE_TIMEOUT_S if timeout_s is None else timeout_s
    with tracer.step("measure_text_ocr", {"candidate_id": cand.candidate_id, "allowance_s": round(timeout_s, 3)}) as s:
        try:
            checks = await asyncio.wait_for(call(textcheck.measure, candidate=cand, plan=plan, workdir=work,
                                                 deadline=deadline), timeout_s)
        except Exception as e:
            s.fail(redact(f"{type(e).__name__}: {e}"), _status(e))
            tracer.degrade(f"unmeasured:ocr:r{cand.round}")
            return []
        for c in checks:
            for tc in getattr(c, "tool_calls", None) or []:
                s.tool(tc)
        s.set(checks=checks)
        return checks


# ── stages ──────────────────────────────────────────────────────────────────────────────────────
async def _plan_stage(brief: Brief, plan_fn: Callable, fallback_plan_fn: Callable | None, seed: int | None,
                      deadline: Deadline, b: StageBudgets, tracer: Tracer) -> Plan | None:
    plan: Plan | None = None
    reserve = b.render_min + b.measure_reserve + b.package_reserve
    allowance = deadline.clip(b.plan_cap, reserve)
    with tracer.step("plan", {"brief": brief, "allowance_s": round(allowance, 3)}) as s:
        if allowance <= 0:
            s.fail(f"not started: no admissible time ({deadline.remaining():.1f}s left, {reserve:.1f}s reserved)",
                   "skipped_no_time")
            tracer.degrade("plan:skipped_no_time")
        else:
            try:
                plan = await asyncio.wait_for(call(plan_fn, brief=brief, seed=seed, tracer_step=s, deadline=deadline),
                                              allowance)
                s.set(plan=plan)
            except asyncio.TimeoutError:
                s.fail(f"timed out after {allowance:.1f}s", "timeout")
                tracer.degrade("plan:timeout")
            except Exception as e:
                s.fail(redact(f"{type(e).__name__}: {e}"))
                tracer.degrade("plan:error")
                log.warning("planner failed: %s", e)
    tracer.checkpoint()
    if plan is not None or fallback_plan_fn is None:
        return plan
    fb = deadline.clip(b.plan_fallback_cap, b.package_reserve)
    with tracer.step("plan_fallback", {"allowance_s": round(fb, 3)}) as s:
        if fb <= 0:
            s.fail("not started: no admissible time", "skipped_no_time")
            return None
        try:
            plan = await asyncio.wait_for(call(fallback_plan_fn, brief=brief, seed=seed if seed is not None else 0,
                                               deadline=deadline), fb)
        except Exception as e:
            s.fail(redact(f"{type(e).__name__}: {e}"), _status(e))
            return None
        s.set(plan=plan)
        tracer.degrade("plan:template_fallback")
    tracer.checkpoint()
    return plan


async def _bounded(s: Step, tracer: Tracer, out: _Outcome, op: str, rnd: int, fn: Callable, allowance: float,
                   minimum: float, deadline: Deadline, **kw) -> tuple[Candidate | None, str | None]:
    """Run one production operation within its allowance. Returns (candidate, problem) where problem is
    None | "deadline" | "error". Exceptions (other than cancellation) are recorded, not raised."""
    s.set(**{f"{op}.allowance_s": round(allowance, 3), f"{op}.min_s": round(minimum, 3)})
    if allowance <= 0 or allowance < minimum:
        s.fail(f"{op} not started: allowance {allowance:.1f}s < minimum {minimum:.1f}s "
               f"({deadline.remaining():.1f}s left)", "skipped_no_time")
        tracer.degrade(f"{op}:not_admitted:r{rnd}")
        return None, "deadline"
    try:
        return await asyncio.wait_for(call(fn, deadline=deadline, **kw), allowance), None
    except asyncio.TimeoutError:
        s.fail(f"{op} timed out after {allowance:.1f}s", "timeout")
        tracer.degrade(f"{op}:timeout:r{rnd}")
        return None, "deadline"
    except Exception as e:
        s.fail(redact(f"{op}: {type(e).__name__}: {e}"))
        tracer.degrade(f"{op}:error:r{rnd}")
        log.warning("%s failed in round %s: %s", op, rnd, e)
        out.exc = e
        return None, "error"


async def run_brief(brief: Brief, plan_fn: Callable, modules: Modules, out_root: Path,
                    policy: pol.Policy = pol.Policy(), budget_s: float = 15 * 60, seed: int | None = None, *,
                    deadline: Deadline | None = None, budgets: StageBudgets | None = None,
                    fallback_plan_fn: Callable | None = None, gateway: ProviderGateway | None = None) -> RunResult:
    env = run_env(modules)                                # git/package probes run before the clock starts
    deadline = deadline or Deadline.from_env(budget_s, clock=time.monotonic)
    b = (budgets or StageBudgets(measure_cap=MEASURE_TIMEOUT_S)).scaled(budget_s)
    out_dir = out_root / brief.brief_id
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    tracer = Tracer(brief.path, path=out_dir / "traces.json")
    ctx = execution.RunContext(run_id=tracer.run_id, deadline=deadline, gateway=gateway,
                               on_attempt=tracer.record_attempt)
    tracer.note(modules=modules.sources, policy=policy.__dict__, budget_s=budget_s, budgets=b.as_dict(),
                deadline=deadline.snapshot(), run_env=env)
    tracer.checkpoint()                                   # EXE-005: a trace exists before anything can fail

    lineage: list[Entry] = []
    final: list[Entry | None] = [None]
    out = _Outcome()
    try:
        with execution.bind(ctx):
            await _loop(brief, plan_fn, fallback_plan_fn, modules, policy, seed, deadline, b, tracer, work,
                        out_dir, lineage, final, out)
    except asyncio.CancelledError:
        out.state = "INTERRUPTED"
        out.failure = {"stage": out.stage, "error": "cancelled (interrupted)"}
        await _cancel_open(gateway, tracer.run_id)
        _finish(brief, out_dir, tracer, lineage, final[0], out, ctx, deadline)
        raise
    except BaseException as e:
        out.failure = out.failure or {"stage": out.stage, "error": redact(f"{type(e).__name__}: {e}")}
        if not lineage:
            out.state = out.state or "FAILED_NO_CANDIDATE"
        await _cancel_open(gateway, tracer.run_id)
        _finish(brief, out_dir, tracer, lineage, final[0], out, ctx, deadline)
        raise
    await _cancel_open(gateway, tracer.run_id)
    return _finish(brief, out_dir, tracer, lineage, final[0], out, ctx, deadline)


async def _loop(brief, plan_fn, fallback_plan_fn, modules: Modules, policy: pol.Policy, seed, deadline: Deadline,
                b: StageBudgets, tracer: Tracer, work: Path, out_dir: Path, lineage: list[Entry],
                final: list, out: _Outcome):
    if textcheck is not None:
        asyncio.get_running_loop().run_in_executor(None, textcheck.warmup)   # GX10 OCR cold load overlaps planning

    out.stage = "plan"
    plan = await _plan_stage(brief, plan_fn, fallback_plan_fn, seed, deadline, b, tracer)
    if plan is None:
        timed = any(f in tracer.doc["degraded"] for f in ("plan:timeout", "plan:skipped_no_time"))
        out.state = "DEADLINE_EXCEEDED" if timed else "FAILED_PLAN"
        out.failure = {"stage": "plan", "error": "no plan produced" + (" within the deadline" if timed else "")}
        return
    if plan.is_legacy:
        tracer.note(plan_intent="legacy: no declared shot intent or brief facts; intent unknown, not verified")

    action: NextAction | None = None
    parent: Candidate | None = None
    slowest = 0.0
    no_gain = 0
    production_reserve = b.measure_reserve + b.package_reserve

    for rnd in range(policy.max_rounds + 1):
        t0 = time.monotonic()
        use_vision_edit = action is not None and action.route_to == "vision" and modules.apply_visual
        use_sem_repair = action is not None and action.route_to == "semantic" and modules.repair_semantic is not None
        step_name = "apply_visual" if use_vision_edit else ("repair_semantic" if use_sem_repair else "render")
        out.stage = step_name
        out.exc = None
        cand: Candidate | None = None
        problem: str | None = None
        with tracer.step(step_name, {"round": rnd, "feedback": action,
                                     "parent_id": parent.candidate_id if parent else None,
                                     "remaining_s": round(deadline.remaining(), 3)}) as s:
            render_kw = dict(plan=plan, brief=brief, feedback=action, parent=parent, workdir=work)
            if use_vision_edit:
                op = "vision.apply"
                cand, problem = await _bounded(
                    s, tracer, out, op, rnd, modules.apply_visual,
                    deadline.clip(b.repair_caps[op], production_reserve), b.repair_min[op], deadline,
                    candidate=parent, report=lineage[-1].visual, action=action, plan=plan, workdir=work)
            elif use_sem_repair:
                op = "semantic.repair"
                cand, problem = await _bounded(
                    s, tracer, out, op, rnd, modules.repair_semantic,
                    deadline.clip(b.repair_caps[op], production_reserve), b.repair_min[op], deadline,
                    candidate=parent, report=lineage[-1].semantic, action=action, plan=plan, brief=brief,
                    workdir=work, parent=parent)
                if cand is None:
                    # fall back to a fresh render with a FRESH allowance from the deadline (EXE-004)
                    s.set(repair_failed=s.d.get("error") or problem)
                    op = "creative.render"
                    cand, problem = await _bounded(
                        s, tracer, out, op, rnd, modules.render,
                        deadline.clip(b.repair_caps[op], production_reserve), b.repair_min[op], deadline, **render_kw)
            else:
                op = "creative.render"
                cap, minimum = (b.render_cap, b.render_min) if rnd == 0 else (b.repair_caps[op], b.repair_min[op])
                cand, problem = await _bounded(s, tracer, out, op, rnd, modules.render,
                                               deadline.clip(cap, production_reserve), minimum, deadline, **render_kw)
            if cand is not None:
                for tc in cand.tool_calls:
                    s.tool(tc)
                s.set(candidate=cand, model=cand.model, prompt=cand.prompt)
        tracer.checkpoint()
        if cand is None:
            if not lineage:
                out.state = "DEADLINE_EXCEEDED" if problem == "deadline" else "FAILED_NO_CANDIDATE"
                out.failure = {"stage": step_name, "error": s.d.get("error")}
                if problem == "error" and out.exc is not None:
                    raise out.exc                     # legacy contract: a crashing first render raises
            break                                     # keep the parent; package what we have
        entry = Entry(cand)
        lineage.append(entry)
        for d in cand.degradations():
            tracer.degrade(f"media:{d}")
        qc = ((cand.params or {}).get("render") or {}).get("qc") or {}
        if isinstance(qc, dict) and qc.get("technical_pass") is False:
            tracer.degrade(f"render_qc:technical_fail:r{cand.round}")

        # 2. measure in parallel within ONE shared allowance (vision, semantic, OCR if reachable)
        out.stage = "measure"
        m_allow = deadline.clip(b.measure_cap, b.package_reserve)
        text_checks: list = []
        if m_allow <= 0 or m_allow < b.measure_min:
            entry.errors.append(f"not measured: {m_allow:.1f}s admissible < {b.measure_min:.1f}s minimum")
            tracer.degrade(f"measure:skipped_no_time:r{rnd}")
        else:
            entry.visual, entry.semantic, text_checks = await asyncio.gather(
                _measure(modules.measure_visual, "visual", tracer, entry, timeout_s=m_allow, candidate=cand,
                         plan=plan, workdir=work, parent=parent, deadline=deadline),
                _measure(modules.measure_semantic, "semantic", tracer, entry, timeout_s=m_allow, candidate=cand,
                         plan=plan, brief=brief, workdir=work, parent=parent, deadline=deadline),
                _text(tracer, cand, plan, work, m_allow, deadline))
        if text_checks:
            base = entry.visual or VisualReport(candidate_id=cand.candidate_id, checks=[], producer="textcheck")
            entry.visual = base.model_copy(update={"checks": list(base.checks) + text_checks})

        # 3. decide
        out.stage = "decide"
        slowest = max(slowest, time.monotonic() - t0)
        left = deadline.remaining()
        prev_best = max((e.decision.score for e in lineage[:-1] if e.decision), default=None)
        can_revise = (rnd < policy.max_rounds and left > slowest * b.round_margin + b.package_reserve
                      and no_gain < policy.patience)
        with tracer.step("decide", {"candidate_id": cand.candidate_id, "round": rnd, "time_left_s": round(left),
                                    "slowest_round_s": round(slowest)}) as s:
            d = pol.decide(policy, plan, cand.candidate_id, entry.visual, entry.semantic, can_revise=can_revise)
            extra = list(entry.errors) + [f"degraded media: {x}" for x in cand.degradations()]
            if extra:
                d = d.model_copy(update={"reasons": d.reasons + extra})
            entry.decision = d
            s.set(decision=d)
        tracer.doc["lineage"].append({"candidate": cand, "visual": entry.visual, "semantic": entry.semantic,
                                      "decision": d, "errors": entry.errors})
        if prev_best is not None and d.score < prev_best + policy.min_gain:
            no_gain += 1
        else:
            no_gain = 0
        out.stage = "checkpoint"
        _package(out_dir, tracer, lineage, entry if d.verdict == "accept" else None)   # checkpoint every round
        tracer.checkpoint()
        if d.verdict == "accept":
            final[0] = entry
            break
        if d.verdict == "reject":
            break
        action, parent = d.next_action, cand


async def _cancel_open(gateway: ProviderGateway | None, run_id: str):
    if gateway is None:
        return
    try:
        await asyncio.wait_for(asyncio.shield(gateway.cancel_open(run_id)), CANCEL_OPEN_TIMEOUT_S)
    except BaseException:                             # never mask the run's own outcome
        pass


def _finish(brief: Brief, out_dir: Path, tracer: Tracer, lineage: list[Entry], final: Entry | None,
            out: _Outcome, ctx: execution.RunContext, deadline: Deadline) -> RunResult:
    chosen, why, dst = None, out.state or "no candidate", None
    if lineage:
        try:
            chosen, why, dst = _package(out_dir, tracer, lineage, final, step=True)
        except Exception as e:
            tracer.degrade("package:failed")
            out.failure = out.failure or {"stage": "package", "error": redact(f"{type(e).__name__}: {e}")}
            dst = None
    state = out.state
    if state is None:
        if not lineage or dst is None:
            state = "FAILED_NO_CANDIDATE"
        elif final is not None:
            state = "ACCEPTED"
        elif chosen is not lineage[-1]:
            state = "ROLLBACK_BEST_MEASURED"
        else:
            state = "REJECTED_BEST_AVAILABLE"
    tracer.doc["resources"]["unterminated_operations"] = list(ctx.unterminated)
    if ctx.unterminated:
        tracer.degrade("unterminated_operations")
    if ctx.gateway is not None:
        tracer.doc["resources"]["open_provider_requests"] = [
            a.attempt_id for a in ctx.gateway.open_requests.values() if a.run_id == ctx.run_id]
    tracer.finish(state, out.failure, deadline={**deadline.snapshot(), "exceeded": deadline.expired()})
    trace_path = tracer.checkpoint()
    d = chosen.decision if chosen else None
    return RunResult(brief_id=brief.brief_id, final_video=dst, trace_path=trace_path, verdict=why,
                     score=d.score if d else None, rounds=len(lineage), state=state,
                     success=tracer.doc["success"], degraded=list(tracer.doc["degraded"]))


def _download(src: str, dst: Path, timeout_s: float):
    with urllib.request.urlopen(src, timeout=timeout_s) as r, open(dst, "wb") as f:   # noqa: S310 - our own asset
        shutil.copyfileobj(r, f)


def _package(out_dir: Path, tracer: Tracer, lineage: list[Entry], final: Entry | None, step: bool = False):
    """Choose (accepted one, else best measured ancestor = rollback) and write final.mp4 atomically.
    Called after every round too, so a run killed at the deadline still leaves a valid output.
    Exporting a file says nothing about success: the trace's `state` does."""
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
            _download(src, tmp, DOWNLOAD_TIMEOUT_S)
        else:
            shutil.copyfile(src, tmp)
        os.replace(tmp, dst)                          # atomic: never a half-written final.mp4
        if s is not None:
            s.set(path=str(dst), bytes=dst.stat().st_size)
    tracer.doc["output_video"] = str(dst)
    tracer.note(final={"candidate_id": chosen.candidate.candidate_id, "why": why,
                       "verdict": chosen.decision.verdict if chosen.decision else None,
                       "score": chosen.decision.score if chosen.decision else None,
                       "rounds": len(lineage), "complete": step, "state": tracer.doc.get("state"),
                       "success": False, "degraded": list(tracer.doc["degraded"]),
                       "total_cost_usd": tracer.costs()["estimated_usd"]})
    return chosen, why, dst
