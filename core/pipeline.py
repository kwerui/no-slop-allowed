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
import inspect
import contextlib
import hashlib
import json
import importlib.metadata
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import execution
from . import final_cut
from . import policy as pol
from . import analyzers as an          # imported here, not inside a run: its cold import would spend the deadline
from .deadline import Deadline, DeadlineExceeded, StageBudgets
from .modules import Modules, call
from .providers import ProviderGateway, redact
from .schemas import (CONTRACT_VERSION, Brief, Candidate, Decision, EvaluationReport, NextAction, Plan,
                      SemanticReport, VisualCheck, VisualReport, new_id)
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
    evaluation: EvaluationReport | None = None
    remeasures: int = 0
    publication: tuple[Path, str, str | None, os.stat_result] | None = None

    def rank(self):
        """Rollback order: mandatory-eligible first (no score rescues a FAIL), then fewer mandatory FAILs,
        then fully measured (a crashed evaluator must not make a candidate look better), then Q, gates, newer."""
        d = self.decision
        ev = self.evaluation
        eligible = ev is not None and ev.verdict == "PASS"
        fails = -sum(c.state == "FAIL" for c in ev.blocking) if ev is not None else -1000
        measured = (self.visual is not None) + (self.semantic is not None)
        if d is None:
            return (eligible, fails, measured, -1, -1, self.candidate.round)
        return (eligible, fails, measured, d.score, sum(d.gates.values()), self.candidate.round)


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
    commercial_status: str = "not_assessed"
    debug_report: Path | None = None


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
    return "timeout" if isinstance(e, (asyncio.TimeoutError, DeadlineExceeded)) else "failed"


async def _measure(fn: Callable | None, name: str, tracer: Tracer, entry: Entry, *, timeout_s: float | None = None,
                   **kw):
    if fn is None:
        return None
    timeout_s = MEASURE_TIMEOUT_S if timeout_s is None else timeout_s
    with tracer.step(f"measure_{name}", {"candidate_id": entry.candidate.candidate_id,
                                          "allowance_s": round(timeout_s, 3)}) as s:
        try:
            rep = await asyncio.wait_for(call(fn, **kw), timeout_s)
            expected = VisualReport if name == "visual" else SemanticReport
            if not isinstance(rep, expected):
                raise ValueError(f"invalid {name} report type: {type(rep).__name__}")
            if rep.candidate_id != entry.candidate.candidate_id:
                raise ValueError(f"{name} report belongs to a different candidate")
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
            if not isinstance(checks, list) or not all(isinstance(c, VisualCheck) for c in checks):
                raise ValueError("invalid OCR check list")
        except Exception as e:
            s.fail(redact(f"{type(e).__name__}: {e}"), _status(e))
            tracer.degrade(f"unmeasured:ocr:r{cand.round}")
            return []
        for c in checks:
            for tc in getattr(c, "tool_calls", None) or []:
                s.tool(tc)
        s.set(checks=checks)
        return checks


# ── plan checkpoint ─────────────────────────────────────────────────────────────────────────────
PLAN_CHECKPOINT = "plan-checkpoint.json"


def _keep_plan_checkpoint(tracer: Tracer, plan) -> None:
    """Write-once copy of the first validated creative plan of a workspace (BUG-14). traces.json is rewritten
    by every (resumed) run; this file never is, so a further interruption cannot lose the validated plan."""
    if tracer.path is None or not isinstance(plan, Plan):
        return
    if (getattr(plan, "creative_planning", None) or {}).get("planner_mode") == "grounded_fallback":
        return
    path = tracer.path.with_name(PLAN_CHECKPOINT)
    if path.exists():
        return
    from .trace import atomic_write_text
    atomic_write_text(path, json.dumps({"run_id": tracer.run_id, "resume_binding": tracer.doc.get("resume_binding"),
                                        "plan": plan.model_dump(mode="json")}, ensure_ascii=False))


def _resume_plan(out_dir: Path, binding: dict, scope: str):
    """The validated plan to resume from: the immutable checkpoint, else the current trace, else the trace
    backups each earlier resume kept (newest first). Each source must carry the same run and binding."""
    sources = [out_dir / PLAN_CHECKPOINT, out_dir / "traces.json",
               *sorted(out_dir.glob("trace-before-run_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)]
    for path in sources:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if doc.get("run_id") != scope or doc.get("resume_binding") != binding:
            continue
        saved = doc.get("plan") or next((st.get("outputs", {}).get("plan") for st in doc.get("steps", [])
                                         if st.get("name") == "plan" and st.get("outputs", {}).get("plan")), None)
        if saved is not None:
            return saved
    return None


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
                plan = await asyncio.wait_for(call(plan_fn, brief=brief, seed=seed, tracer_step=s,
                                                   deadline=deadline.child(allowance, name="plan")), allowance)
                s.set(plan=plan)
                _keep_plan_checkpoint(tracer, plan)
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
                                               deadline=deadline.child(fb, name="plan_fallback")), fb)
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
        # the module gets a CHILD deadline ending with its allowance, never the global one (Round 2)
        return await asyncio.wait_for(call(fn, deadline=deadline.child(allowance, name=op), **kw), allowance), None
    except (asyncio.TimeoutError, DeadlineExceeded) as e:
        reason = redact(str(e)) if isinstance(e, DeadlineExceeded) else f"{op} timed out after {allowance:.1f}s"
        s.fail(reason, "timeout")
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
                    fallback_plan_fn: Callable | None = None, gateway: ProviderGateway | None = None,
                    config: dict | None = None, resume: bool = False, resume_binding: dict | None = None,
                    resume_migration: Path | None = None, resume_preparation=None) -> RunResult:
    if resume_migration is not None and not (resume and gateway is not None and gateway.paid and gateway.journal):
        raise ValueError("Configuration migration requires the original paid journal")
    if resume_preparation is not None and resume_migration is None:
        raise ValueError("Resume preparation requires an audited migration")
    env = run_env(modules)                                # git/package probes run before the clock starts
    deadline = deadline or Deadline.from_env(budget_s, clock=time.monotonic)
    b = (budgets or StageBudgets(measure_cap=MEASURE_TIMEOUT_S)).scaled(budget_s)
    run_id = new_id("run")
    out_dir, lock = _claim_output(out_root / brief.brief_id, run_id)
    try:
        if gateway is not None and gateway.paid and gateway.journal is not None and lock is None:
            raise ValueError("Another process owns this paid brief workspace")
        binding = {"brief": hashlib.sha256(brief.text.encode("utf-8")).hexdigest(),
                   "config": config, "production_inputs": resume_binding}
        if resume:
            from creative.planning import ensure_generation_ready
            trace_path = out_dir / "traces.json"
            previous = json.loads(trace_path.read_text(encoding="utf-8"))
            retained, saved = {}, None
            if resume_migration is not None:
                from .resume_migration import validate
                saved, retained = validate(resume_migration,out_dir,binding,previous)
            elif previous.get("resume_binding") != binding:
                raise ValueError("Resume requires the original brief and admitted production configuration")
            if previous["state"] == "ACCEPTED":
                raise ValueError("This workspace already has an accepted cut")
            scope = previous["run_id"]
            if not re.fullmatch(r"run_[a-zA-Z0-9]+", scope):
                raise ValueError("Invalid saved run ID")
            from .trace import atomic_write_text
            atomic_write_text(out_dir / f"trace-before-{run_id}.json", trace_path.read_text(encoding="utf-8"))
            if saved is None:
                saved = _resume_plan(out_dir, binding, scope)
            if saved is None:
                # BUG-11: the paid planner answer may be persisted although no plan was saved. Re-plan in the
                # original scope with planning replay-only: persisted answers are reused, nothing is resubmitted.
                if gateway is None or not any(a.run_id == scope and a.operation == "plan.concepts"
                                              and a.state == "succeeded" for a in gateway.attempts):
                    raise ValueError("No validated creative plan checkpoint to resume")
                gateway.replay_only = ("plan.",)
                return await _run_claimed(brief, _validated_replay(plan_fn), modules, policy, budget_s, seed,
                                          deadline, b, None, gateway, config, env, scope, out_dir, binding)
            plan = Plan.model_validate(saved)
            if (getattr(plan, "creative_planning", None) or {}).get("planner_mode") == "grounded_fallback":
                raise ValueError("No validated creative plan checkpoint to resume")
            ensure_generation_ready(plan, executor="modality-aware-v2")
            if resume_preparation is not None:
                plan, retained = await resume_preparation(plan=plan,retained=retained,run_id=scope,
                                                          deadline=deadline,gateway=gateway)
                ensure_generation_ready(plan, executor="modality-aware-v2")
            migration = ({"retained_resume_assets":retained,"resume_migration":resume_migration}
                         if resume_migration is not None else {})
            return await _run_claimed(brief, lambda **_: plan, modules, policy, budget_s, seed, deadline, b,
                                      None, gateway, config, env, scope, out_dir, binding, **migration)
        return await _run_claimed(brief, plan_fn, modules, policy, budget_s, seed, deadline, b, fallback_plan_fn,
                                  gateway, config, env, run_id, out_dir, binding)
    finally:
        _release_output(lock, run_id)


def _validated_replay(plan_fn: Callable) -> Callable:
    """A replayed plan must still be a validated, generation-ready creative plan (never the fallback)."""
    async def replay(**kw):
        from creative.planning import ensure_generation_ready
        plan = await call(plan_fn, **kw)
        if (getattr(plan, "creative_planning", None) or {}).get("planner_mode") == "grounded_fallback":
            raise ValueError("Persisted planner answer did not yield a validated creative plan")
        ensure_generation_ready(plan, executor="modality-aware-v2")
        return plan
    return replay


def _claim_output(brief_dir: Path, run_id: str) -> tuple[Path, Path | None]:
    """One run owns <out>/<brief>/ at a time (CORE-018). A concurrent run of the same brief writes to
    <out>/<brief>/runs/<run_id>/ instead of overwriting the owner's final.mp4 / traces.json. A lock left by
    a dead process is taken over. Work files are always per run."""
    brief_dir.mkdir(parents=True, exist_ok=True)
    lock = brief_dir / ".run.lock"
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                owner = json.loads(lock.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                owner = {}
            if owner.get("pid") and not _pid_alive(int(owner["pid"])):
                with contextlib.suppress(OSError):
                    lock.unlink()
                continue
            alt = brief_dir / "runs" / run_id
            alt.mkdir(parents=True, exist_ok=True)
            return alt, None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"run_id": run_id, "pid": os.getpid()}, f)
        return brief_dir, lock
    alt = brief_dir / "runs" / run_id
    alt.mkdir(parents=True, exist_ok=True)
    return alt, None


def _pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    try:
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return code.value == 259                                      # STILL_ACTIVE
        os.kill(pid, 0)
        return True
    except (OSError, AttributeError):
        return False


def _release_output(lock: Path | None, run_id: str) -> None:
    if lock is None:
        return
    with contextlib.suppress(OSError, ValueError):
        if json.loads(lock.read_text(encoding="utf-8")).get("run_id") == run_id:
            lock.unlink()


async def _run_claimed(brief, plan_fn, modules, policy, budget_s, seed, deadline, b, fallback_plan_fn, gateway,
                       config, env, run_id, out_dir: Path, resume_binding=None, *, retained_resume_assets=None,
                       resume_migration=None) -> RunResult:
    work = out_dir / "work" / run_id
    work.mkdir(parents=True, exist_ok=True)
    tracer = Tracer(brief.path, run_id=run_id, path=out_dir / "traces.json")
    ctx = execution.RunContext(run_id=tracer.run_id, deadline=deadline, gateway=gateway,
                               on_attempt=tracer.record_attempt, loop=asyncio.get_running_loop(),
                               retained_resume_assets=retained_resume_assets or {})
    tracer.note(modules=modules.sources, policy=policy.__dict__, budget_s=budget_s, budgets=b.as_dict(),
                deadline=deadline.snapshot(), run_env=env,
                spending=gateway.spending.as_dict() if gateway is not None else {"provider_gateway": None},
                config=config or {"source": "caller defaults"}, out_dir=str(out_dir))
    if resume_binding is not None:
        tracer.note(resume_binding=resume_binding)
    if resume_migration is not None:
        from .fileops import sha256_file
        tracer.note(resume_migration_sha256=sha256_file(resume_migration))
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
        await _cancel_open(gateway, tracer.run_id, deadline)
        _finish(brief, out_dir, tracer, lineage, final[0], out, ctx, deadline)
        raise
    except BaseException as e:
        out.failure = out.failure or {"stage": out.stage, "error": redact(f"{type(e).__name__}: {e}")}
        if not lineage:
            out.state = out.state or "FAILED_NO_CANDIDATE"
        await _cancel_open(gateway, tracer.run_id, deadline)
        _finish(brief, out_dir, tracer, lineage, final[0], out, ctx, deadline)
        raise
    await _cancel_open(gateway, tracer.run_id, deadline)
    return _finish(brief, out_dir, tracer, lineage, final[0], out, ctx, deadline)


LIGHT_STAGES = ("overlay", "audio", "grade", "edit")


EDITED_TIMING_FIELDS = ("duration_s", "overlays")


def adopt_edited_timing(plan: Plan, cand: Candidate) -> Plan:
    """Return the plan whose shot timing matches what ``cand`` actually rendered.

    Production rhythm editing (creative.rhythm_production) may move cut points and retime overlays. Measurement,
    text checks and every later targeted repair must reason about that edited timeline, not the pre-edit plan.
    Only shot lengths and overlay timing are adopted; any other difference (ids, order, copy, actions, total
    duration) is refused rather than silently absorbed. Runs without production editing are returned unchanged.
    """
    params = cand.params or {}
    editing = params.get("editing")
    snapshot = params.get("plan_snapshot")
    if not isinstance(editing, dict) or not editing.get("plan") or not isinstance(snapshot, dict):
        return plan
    edited = snapshot.get("shots") or []
    if [s.get("shot_id") for s in edited] != [s.shot_id for s in plan.shots]:
        raise ValueError("Edited timeline does not preserve the planned shot ids/order")
    shots = []
    for shot, new in zip(plan.shots, edited):
        old = shot.model_dump(mode="json")
        if {k: v for k, v in old.items() if k not in EDITED_TIMING_FIELDS} != {
                k: v for k, v in new.items() if k not in EDITED_TIMING_FIELDS}:
            raise ValueError(f"Edited timeline changed more than timing for shot {shot.shot_id}")
        if [o.get("text") for o in old.get("overlays") or []] != [o.get("text") for o in new.get("overlays") or []]:
            raise ValueError(f"Edited timeline changed overlay copy for shot {shot.shot_id}")
        shots.append(type(shot).model_validate({**old, **{k: new[k] for k in EDITED_TIMING_FIELDS if k in new}}))
    if abs(sum(s.duration_s for s in shots) - sum(s.duration_s for s in plan.shots)) > 1e-6:
        raise ValueError("Edited timeline changed the total programme duration")
    return plan.model_copy(update={"shots": shots})


def op_key(action: NextAction | None, rnd: int) -> str:
    """Operation class of the next round (CORE-020): its duration is estimated from the same class only."""
    if action is None or rnd == 0:
        return "creative.render"
    if action.route_to == "remeasure":
        return "remeasure"
    if action.route_to == "vision":
        return "vision.apply"
    if action.route_to == "semantic":
        return "semantic.repair"
    stages = {t.stage for t in action.repair_targets}
    if stages and stages <= set(LIGHT_STAGES) and not any(t.full_cut for t in action.repair_targets):
        return "creative.edit"
    return "creative.render"


def round_estimate(action: NextAction | None, op_time: dict[str, float], measure_s: float,
                   b: StageBudgets) -> float:
    """Seconds the next round needs: its own operation (observed, else its minimum) plus verification.
    A cheap text edit is not priced as the expensive initial render (CORE-020)."""
    key = op_key(action, 1)
    if key == "remeasure":
        prod = 0.0
    else:
        prod = op_time.get(key, b.repair_min.get(key, b.repair_min["creative.render"]))
    return prod + max(measure_s, b.measure_min)


def admit_round(action: NextAction | None, left_s: float, op_time: dict[str, float], measure_s: float,
                b: StageBudgets) -> tuple[bool, float]:
    """Operation-specific admission (CORE-011/CORE-020): the next round starts only if ITS operation plus
    verification, with margin, fits before the export/trace reserve. Returns (admitted, seconds needed)."""
    need = round_estimate(action, op_time, measure_s, b) * b.round_margin + b.package_reserve
    return left_s > need, need


def _declares(fn, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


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
    ctx = execution.current()
    if (ctx and ctx.gateway and ctx.gateway.paid
            and (getattr(plan, "creative_planning", None) or {}).get("planner_mode") == "grounded_fallback"):
        out.state = "FAILED_PLAN"
        out.failure = {"stage": "plan", "error": "Production needs a validated creative concept"}
        return
    if plan.is_legacy:
        tracer.note(plan_intent="legacy: no declared shot intent or brief facts; intent unknown, not verified")
    # Production always receives the admitted plan; a rhythm edit is re-derived from it (and inherited by repairs).
    # Measurement, local repairs and policy use the edit that was actually rendered (see adopt_edited_timing).
    planned = plan

    action: NextAction | None = None
    parent: Candidate | None = None
    op_time: dict[str, float] = {}        # CORE-020: slowest observed duration per operation class
    measure_s = 0.0
    no_gain = 0
    production_reserve = b.measure_reserve + b.package_reserve
    accepted: list[Entry] = []             # quality-first: every eligible accepted cut, compared at the end
    replicate: str | None = None

    for rnd in range(policy.max_rounds + 1):
        t0 = time.monotonic()
        rep_id, replicate = replicate, None
        remeasure = action is not None and action.route_to == "remeasure" and parent is not None and lineage
        if remeasure and lineage[-1].evaluation:
            terminal = {c.check_id for c in lineage[-1].evaluation.blocking if pol.terminal_measurement(c)}
            if action.targets and set(action.targets) <= terminal:
                break
        use_vision_edit = action is not None and action.route_to == "vision" and modules.apply_visual
        use_sem_repair = action is not None and action.route_to == "semantic" and modules.repair_semantic is not None
        step_name = ("remeasure" if remeasure else "apply_visual" if use_vision_edit else
                     "repair_semantic" if use_sem_repair else "render")
        out.stage = step_name
        out.exc = None
        cand: Candidate | None = None
        problem: str | None = None
        with tracer.step(step_name, {"round": rnd, "feedback": action,
                                     "parent_id": parent.candidate_id if parent else None,
                                     "remaining_s": round(deadline.remaining(), 3)}) as s:
            render_kw = dict(plan=planned, brief=brief, feedback=action, parent=parent, workdir=work)
            if rep_id is not None and _declares(modules.render, "replicate_id"):
                render_kw["replicate_id"] = rep_id       # a fresh, deliberately distinct full cut (HAPE-017)
            if parent is not None and lineage and lineage[-1].evaluation is not None and _declares(modules.render, "evidence"):
                # HAPE: the exact report that produced the repair targets (bound to the parent's bytes). Only
                # renderers that declare `evidence` receive it; every existing renderer is called unchanged.
                render_kw["evidence"] = lineage[-1].evaluation
            if remeasure:
                # missing evidence -> measure the SAME candidate again; never regenerate for it (QUA-001)
                cand = parent
                s.set(remeasure_of=parent.candidate_id, targets=action.targets)
            elif use_vision_edit:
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
                    # CORE-019: a failed/unsupported local repair keeps the parent; it never escalates to a
                    # broad re-render of unrelated shots
                    s.set(repair_failed=s.d.get("error") or problem, retained_parent=parent.candidate_id)
                    tracer.degrade(f"semantic.repair:failed_parent_retained:r{rnd}")
            else:
                op = "creative.render"
                cap, minimum = ((b.render_cap, b.render_min) if rnd == 0 or rep_id is not None
                                else (b.repair_caps[op], b.repair_min[op]))
                cand, problem = await _bounded(s, tracer, out, op, rnd, modules.render,
                                               deadline.clip(cap, production_reserve), minimum, deadline, **render_kw)
            if cand is not None and not remeasure:      # a remeasured candidate's calls are already counted
                for tc in cand.tool_calls:
                    s.tool(tc)
                s.set(candidate=cand, model=cand.model, prompt=cand.prompt)
        tracer.checkpoint()
        produced_at = time.monotonic()
        if not remeasure:
            k = op_key(action, rnd)
            op_time[k] = max(op_time.get(k, 0.0), produced_at - t0)
        if cand is None:
            if not lineage:
                out.state = "DEADLINE_EXCEEDED" if problem == "deadline" else "FAILED_NO_CANDIDATE"
                out.failure = {"stage": step_name, "error": s.d.get("error")}
                if problem == "error" and out.exc is not None:
                    raise out.exc                     # legacy contract: a crashing first render raises
            break                                     # keep the parent; package what we have
        entry = Entry(cand, remeasures=(lineage[-1].remeasures + 1) if remeasure else 0)
        lineage.append(entry)
        if not remeasure:
            # Rhythm editing moved cut points inside production: measure and repair against the edit that was
            # actually rendered (one canonical timeline), never against the pre-edit shot lengths.
            edited = adopt_edited_timing(planned, cand)
            if edited is not planned:          # local visual/semantic repairs keep the parent's edited timing
                plan = edited
            for d in cand.degradations():
                tracer.degrade(f"media:{d}")
            qc = ((cand.params or {}).get("render") or {}).get("qc") or {}
            if isinstance(qc, dict) and qc.get("technical_pass") is False:
                tracer.degrade(f"render_qc:technical_fail:r{cand.round}")

        # 2. measure in parallel within ONE shared allowance (vision, semantic, OCR if reachable)
        out.stage = "measure"
        m_deadline = deadline.child(b.measure_cap, reserve_s=b.package_reserve, name="measure")
        # CR-031: a paid run prices and admits this round's final-cut evaluation before any evaluator starts
        allowance = await _final_cut_allowance(tracer, plan, cand, rnd, m_deadline)
        gateway = execution.current_gateway()
        paid_evaluation = gateway is not None and gateway.paid and gateway.spending.paid_authorized
        evaluation_admitted = not paid_evaluation or allowance is not None
        m_allow = m_deadline.clip()
        with final_cut.stage(allowance):
            text_checks: list = []
            if not evaluation_admitted:
                entry.errors.append("not measured: paid final-cut evaluation was not admitted")
            elif m_allow <= 0 or m_allow < b.measure_min:
                entry.errors.append(f"not measured: {m_allow:.1f}s admissible < {b.measure_min:.1f}s minimum")
                tracer.degrade(f"measure:skipped_no_time:r{rnd}")
            else:
                entry.visual, entry.semantic, text_checks = await asyncio.gather(
                    _measure(modules.measure_visual, "visual", tracer, entry, timeout_s=m_allow, candidate=cand,
                             plan=plan, workdir=work, parent=parent, deadline=m_deadline),
                    _measure(modules.measure_semantic, "semantic", tracer, entry, timeout_s=m_allow, candidate=cand,
                             plan=plan, brief=brief, workdir=work, parent=parent, deadline=m_deadline),
                    _text(tracer, cand, plan, work, m_allow, m_deadline))
            if text_checks:
                base = entry.visual or VisualReport(candidate_id=cand.candidate_id, checks=[], producer="textcheck")
                entry.visual = base.model_copy(update={"checks": list(base.checks) + text_checks})
            # 2b. mandatory evaluation of the exact candidate bytes (contract 2.1)
            if policy.require_evaluation and evaluation_admitted:
                entry.evaluation = await _evaluate(modules, tracer, entry, plan, brief, work, m_deadline, b)
        if allowance is not None and allowance.refused:
            tracer.degrade(f"final_cut:refused:r{rnd}")
            tracer.note(**{f"final_cut_refused_r{rnd}": allowance.refused[:8]})

        # 3. decide
        out.stage = "decide"
        measure_s = max(measure_s, time.monotonic() - produced_at)
        left = deadline.remaining()
        prev_best = max((e.decision.score for e in lineage[:-1] if e.decision), default=None)
        can_revise = rnd < policy.max_rounds and no_gain < policy.patience and left > b.package_reserve
        with tracer.step("decide", {"candidate_id": cand.candidate_id, "round": rnd, "time_left_s": round(left),
                                    "op_time_s": {k: round(v, 1) for k, v in op_time.items()},
                                    "measure_s": round(measure_s, 1)}) as s:
            d = pol.decide(policy, plan, cand.candidate_id, entry.visual, entry.semantic, can_revise=can_revise,
                           evaluation=entry.evaluation, can_remeasure=entry.remeasures < policy.max_remeasure)
            if d.verdict == "revise":
                # CORE-020: admit the round by what THIS operation needs, not by the slowest past round
                admitted, need = admit_round(d.next_action, left, op_time, measure_s, b)
                s.set(next_op=op_key(d.next_action, 1), next_round_need_s=round(need, 1))
                if not admitted:
                    d = d.model_copy(update={"verdict": "reject", "next_action": None, "reasons": d.reasons + [
                        f"next {op_key(d.next_action, 1)} needs ~{need:.0f}s, {left:.0f}s left: keeping the "
                        "current candidate"]})
            extra = list(entry.errors) + [f"degraded media: {x}" for x in cand.degradations()]
            if extra:
                d = d.model_copy(update={"reasons": d.reasons + extra})
            entry.decision = d
            s.set(decision=d)
        tracer.doc["lineage"].append({"candidate": cand, "visual": entry.visual, "semantic": entry.semantic,
                                      "evaluation": entry.evaluation, "decision": d, "errors": entry.errors})
        if prev_best is not None and d.score < prev_best + policy.min_gain and not blockers_resolved(lineage):
            no_gain += 1
        else:
            no_gain = 0
        if d.verdict == "accept":
            accepted.append(entry)
            final[0] = _select_final(tracer, accepted)
        # On a terminal decision with no in-flight provider work, _finish publishes
        # the same cut and trace immediately. Leave the finalization reserve to that
        # single publication, especially on slow workspaces near the deadline.
        if d.verdict == "reject" and (gateway is None or not gateway.open_requests):
            break
        out.stage = "checkpoint"
        try:                                          # checkpoint before another round or provider cleanup
            _package(out_dir, tracer, lineage, final[0], deadline=deadline)
        except Exception as e:                        # a failed checkpoint must not end the run
            tracer.degrade(f"package_checkpoint:failed:r{rnd}")
            log.warning("checkpoint packaging failed: %s", e)
        tracer.checkpoint()
        if d.verdict == "accept":
            if len(accepted) < policy.min_candidates and rnd < policy.max_rounds:
                admitted, need = admit_round(None, deadline.remaining(), op_time, measure_s, b)
                if admitted:                          # quality-first: do not settle for the first eligible cut
                    replicate, action, parent = f"c{len(accepted) + 1}", None, None
                    tracer.note(**{f"candidate_search_r{rnd}": {"accepted": len(accepted),
                                                                "wanted": policy.min_candidates,
                                                                "next_replicate": replicate}})
                    continue
                tracer.degrade(f"candidates:skipped_no_time:{len(accepted)}of{policy.min_candidates}")
            elif len(accepted) < policy.min_candidates:
                tracer.degrade(f"candidates:rounds_exhausted:{len(accepted)}of{policy.min_candidates}")
            break
        if d.verdict == "reject":
            break
        action, parent = d.next_action, cand


def _select_final(tracer: Tracer, accepted: list[Entry]) -> Entry:
    """The strongest ELIGIBLE accepted cut. Every entry here passed the mandatory checks; among them the shared
    advisory artistic rubric orders them (core.evaluation.compare_candidates, comparable evidence only), else
    the existing rank (Q). Artistic scores never reach an ineligible candidate: it is never in `accepted`."""
    if len(accepted) == 1:
        return accepted[0]
    from .evaluation import compare_candidates
    reports = [e.evaluation for e in accepted if e.evaluation is not None]
    chosen, basis = None, "rank (Q): no comparable artistic basis across the accepted candidates"
    if len(reports) == len(accepted):
        cmp = compare_candidates(reports)
        by_id = {e.candidate.candidate_id: e for e in accepted}
        if cmp.comparable and cmp.artistic_basis and cmp.winner_id in by_id:
            chosen, basis = by_id[cmp.winner_id], cmp.basis
    if chosen is None:
        chosen = max(accepted, key=Entry.rank)
    tracer.note(selection={"chosen": chosen.candidate.candidate_id, "basis": basis,
                           "candidates": [e.candidate.candidate_id for e in accepted]})
    return chosen


async def _final_cut_allowance(tracer: Tracer, plan: Plan, cand: Candidate, rnd: int, deadline: Deadline | None = None):
    """Admit this round's final-cut evaluation (Vision, Semantic, OCR, artistic, clip checks) against what is
    left of the run caps, priced from the admitted fingerprint-bound configuration. Only for a paid Gateway; a
    refusal leaves the evaluators unpriced, so production refuses them and the round stays NOT_VERIFIED."""
    ctx = execution.current()
    gateway = getattr(ctx, "gateway", None) if ctx is not None else None
    if gateway is None or not gateway.paid or not gateway.spending.paid_authorized:
        return None
    deadline = deadline or ctx.deadline
    with tracer.step("final_cut_admission", {"candidate_id": cand.candidate_id, "round": rnd}) as s:
        try:
            remaining = deadline.admit("final_cut.admission", min_s=.01)
            allowance = await asyncio.wait_for(call(lambda: final_cut.admit(
                plan, gateway, final_cut.admitted_prices(), candidate=cand)), remaining)
        except (final_cut.FinalCutNotAdmitted, DeadlineExceeded, asyncio.TimeoutError) as e:
            s.fail(redact(str(e)), "skipped_budget")
            tracer.degrade(f"final_cut:not_admitted:r{rnd}")
            return None
        except Exception as e:
            # Unreadable or malformed pricing/configuration is a refusal, not a
            # reason to abandon an already rendered candidate.
            s.fail(redact(f"{type(e).__name__}: {e}"))
            tracer.degrade(f"final_cut:not_admitted:r{rnd}")
            return None
        s.set(requests_bound=allowance.exposure["requests_bound"], usd_bound=allowance.exposure["usd_bound"],
              prices=allowance.prices)
        return allowance


def blockers_resolved(lineage) -> bool:
    """C2: progress that the score cannot show. A cut with blocking mandatory checks scores the same (Q=0) whether
    it has one blocker or five, so patience also counts a round as progress when the latest evaluation blocks on
    a strict subset of the previous candidate's blockers (some resolved, none new). Round, time, cost and request
    bounds are unchanged."""
    if len(lineage) < 2:
        return False
    prev, cur = lineage[-2].evaluation, lineage[-1].evaluation
    if prev is None or cur is None:
        return False
    before, after = {c.check_id for c in prev.blocking}, {c.check_id for c in cur.blocking}
    return bool(before) and after < before


async def _evaluate(modules: Modules, tracer: Tracer, entry: Entry, plan: Plan, brief: Brief, work: Path,
                    deadline: Deadline, b: StageBudgets) -> EvaluationReport | None:
    """Mandatory-check evaluation within what is left of the measure allowance. Failure = None, which the
    policy treats as NOT_VERIFIED (never as a pass)."""
    fn = modules.evaluate or an.default_evaluate
    allow = deadline.clip()
    cand = entry.candidate
    with tracer.step("evaluate", {"candidate_id": cand.candidate_id, "allowance_s": round(allow, 3)}) as s:
        if allow <= 1.0:
            s.fail(f"not started: {allow:.1f}s admissible", "skipped_no_time")
            tracer.degrade(f"unevaluated:skipped_no_time:r{cand.round}")
            return None
        try:
            from contextlib import nullcontext
            from .providers import fresh_measurement
            # A3: a remeasure round is an admitted round; its evaluator requests get a deterministic identity of
            # their own (candidate + remeasure count) instead of replaying the inconclusive first answers
            scope = (fresh_measurement(f"{cand.candidate_id}:{entry.remeasures}") if entry.remeasures
                     else nullcontext())
            with scope:
                rep = await asyncio.wait_for(call(fn, candidate=cand, plan=plan, brief=brief, visual=entry.visual,
                                                  semantic=entry.semantic, workdir=work, analyzers=modules.analyzers,
                                                  deadline=deadline.child(allow, name="evaluate")), allow)
            if not isinstance(rep, EvaluationReport):
                raise ValueError(f"invalid mandatory evaluation report type: {type(rep).__name__}")
            from .evaluation import EVALUATOR_VERSION, validate_advertisement_report
            unusable = validate_advertisement_report(rep, cand, plan, brief=brief,
                                                     evaluator_version=getattr(fn, "version", None) or EVALUATOR_VERSION)
        except Exception as e:                        # evaluator failure is missing evidence, not a pass
            entry.errors.append(f"evaluate: {type(e).__name__}: {e}")
            s.fail(redact(f"{type(e).__name__}: {e}"), _status(e))
            tracer.degrade(f"unevaluated:r{cand.round}")
            return None
        if rep is None or (rep.candidate_id not in (None, cand.candidate_id)):
            s.fail("evaluation missing or for another candidate")
            return None
        if unusable:
            s.fail("evaluation not accepted: " + unusable)
            tracer.degrade(f"unevaluated:invalid_report:r{cand.round}")
            return None
        s.set(verdict=rep.verdict, subject_sha256=rep.subject_sha256,
              blocking=[{"check_id": c.check_id, "state": c.state, "reason": c.reason, "defects": c.defects[:3]}
                        for c in rep.blocking], checks=len(rep.checks))
        return rep


async def _cancel_open(gateway: ProviderGateway | None, run_id: str, deadline: Deadline):
    limit = deadline.clip(CANCEL_OPEN_TIMEOUT_S)
    if gateway is None or not limit:
        return
    try:
        await asyncio.wait_for(gateway.cancel_open(run_id), limit)
    except BaseException:                             # never mask the run's own outcome
        pass


def _finish(brief: Brief, out_dir: Path, tracer: Tracer, lineage: list[Entry], final: Entry | None,
            out: _Outcome, ctx: execution.RunContext, deadline: Deadline) -> RunResult:
    chosen, why, dst = None, out.state or "no candidate", None
    if lineage:
        try:
            chosen, why, dst = _package(out_dir, tracer, lineage, final, step=True, deadline=deadline)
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
        # gateway-wide (approval scope) cost ledger: confirmed / estimated / unknown / reserved, blocked = $0
        tracer.doc["spend"] = ctx.gateway.spend_breakdown()
    tracer.finish(state, out.failure, deadline={**deadline.snapshot(), "exceeded": deadline.expired()})
    trace_path = tracer.checkpoint()
    d = chosen.decision if chosen else None
    return RunResult(brief_id=brief.brief_id, final_video=dst, trace_path=trace_path, verdict=why,
                     score=d.score if d else None, rounds=len(lineage), state=state,
                     success=tracer.doc["success"], degraded=list(tracer.doc["degraded"]),
                     commercial_status=d.commercial_status if d else "not_assessed")


class PackageNotAdmitted(RuntimeError):
    pass


def _verify_export(tmp: Path, chosen: Entry, *, accepted: bool, deadline: Deadline | None = None) -> None:
    """BUG-17: the bytes about to be published must be the bytes that were evaluated. An accepted cut needs
    its evaluation's subject hash; any other export is checked against the candidate's recorded hash."""
    expected = chosen.evaluation.subject_sha256 if chosen.evaluation is not None else None
    if accepted and not expected:
        tmp.unlink(missing_ok=True)
        raise PackageNotAdmitted("accepted cut has no evaluated subject hash; final.mp4 not published")
    expected = expected or chosen.candidate.sha256
    if expected is None:
        return
    h = hashlib.sha256()
    with open(tmp, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            if deadline is not None:
                deadline.admit("package.integrity", min_s=0)
            h.update(block)
    if h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise PackageNotAdmitted("exported bytes differ from the evaluated candidate; final.mp4 not published")


def _download(src: str, dst: Path, timeout_s: float, *, clock=time.monotonic, chunk: int = 1 << 16):
    """Download with a TOTAL time bound (urlopen's timeout is per socket operation only)."""
    if timeout_s <= 0:
        raise PackageNotAdmitted("no time left to download the final asset")
    end = clock() + timeout_s
    with urllib.request.urlopen(src, timeout=min(timeout_s, DOWNLOAD_TIMEOUT_S)) as r, open(dst, "wb") as f:  # noqa: S310
        while True:
            if clock() > end:
                raise TimeoutError(f"download exceeded its {timeout_s:.1f}s allowance")
            buf = r.read(chunk)
            if not buf:
                break
            f.write(buf)


def _package(out_dir: Path, tracer: Tracer, lineage: list[Entry], final: Entry | None, step: bool = False,
             deadline: Deadline | None = None):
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
        expected = chosen.evaluation.subject_sha256 if chosen.evaluation else chosen.candidate.sha256
        current = dst.stat() if dst.is_file() else None
        previous = chosen.publication
        reused = (previous is not None and previous[:3] == (dst, why, expected)
                  and current is not None and os.path.samestat(current, previous[3])
                  and (current.st_size, current.st_mtime_ns, current.st_ctime_ns) ==
                      (previous[3].st_size, previous[3].st_mtime_ns, previous[3].st_ctime_ns))
        if not reused:
            try:
                if deadline is not None:
                    deadline.admit("package", min_s=0)
                if src.startswith(("http://", "https://")):
                    allow = DOWNLOAD_TIMEOUT_S if deadline is None else deadline.clip(DOWNLOAD_TIMEOUT_S)
                    if s is not None:
                        s.set(download_allowance_s=round(allow, 3))
                    _download(src, tmp, allow)
                else:
                    with open(src, "rb") as media, open(tmp, "wb") as export:
                        for block in iter(lambda: media.read(1 << 20), b""):
                            if deadline is not None:
                                deadline.admit("package.copy", min_s=0)
                            export.write(block)
                _verify_export(tmp, chosen, accepted=final is not None, deadline=deadline)
                if deadline is not None:
                    deadline.admit("package.publish", min_s=0)
                os.replace(tmp, dst)
                current = dst.stat()
                chosen.publication = (dst, why, expected, current)
            finally:
                tmp.unlink(missing_ok=True)
        if s is not None:
            s.set(path=str(dst), bytes=current.st_size, reused_verified_publication=bool(reused))
    tracer.doc["output_video"] = str(dst)
    tracer.note(final={"candidate_id": chosen.candidate.candidate_id, "why": why,
                       "verdict": chosen.decision.verdict if chosen.decision else None,
                       "commercial_status": chosen.decision.commercial_status if chosen.decision else "not_assessed",
                       "score": chosen.decision.score if chosen.decision else None,
                       "rounds": len(lineage), "complete": step, "state": tracer.doc.get("state"),
                       "success": False, "degraded": list(tracer.doc["degraded"]),
                       "total_cost_usd": tracer.costs()["estimated_usd"]})
    return chosen, why, dst
