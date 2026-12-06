"""One Core entry point for every caller (CLI and Backend): AG-002, BE-001, BE-002.

`prepare(cfg)` turns one validated ExecutionConfig into everything a run needs - loaded modules (no silent
stubs in production), the planner bound to the authorized route, the deterministic fallback planner, the
acceptance policy and one ProviderGateway carrying the approved spending/request limits. `execute` runs one
brief with that setup. The CLI and the Backend worker both call these, so an API run uses exactly the same
approved limits, routes and modules as a command-line run.
"""
from __future__ import annotations

import dataclasses
import functools
import os
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import ExecutionConfig
from .deadline import Deadline
from .modules import Modules, load
from .policy import Policy
from .providers import FalTransport, ProviderGateway


class PlannerUnconfigured(RuntimeError):
    """Live (paid) planning was required but no authorized planning model is configured."""


class PaidJournalAlreadyExists(ValueError):
    """A fresh paid run cannot safely use an existing approval journal."""


@contextmanager
def exclusive_pilot(journal: Path):
    """An OS-held lease on the paid workspace, including journal recovery, released on process exit."""
    journal = journal.resolve()
    path = journal.with_name(journal.name + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as guard:
        if path.stat().st_size == 0:
            guard.write(b"\0")
            guard.flush()
        guard.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Another process owns this paid production journal") from exc
        yield


@dataclass
class RunSetup:
    config: ExecutionConfig
    modules: Modules
    planner: Callable
    fallback_plan: Callable
    policy: Policy
    gateway: ProviderGateway


def prepare(cfg: ExecutionConfig, *, allow_stubs: bool = False, journal: str | Path | None = None,
            modules: Modules | None = None, transport: Any = None,
            require_live_planner: bool = False) -> RunSetup:
    """Build the run setup from one configuration. `require_live_planner` (Backend paid generation) refuses
    to fall back silently to the offline template when no planning model is configured (BE-002)."""
    from agent.planner import plan, template_plan

    if require_live_planner and cfg.paid_authorized and not cfg.offline_planner and not cfg.planning_model:
        raise PlannerUnconfigured("paid generation needs an authorized planning model (planning_model / "
                                  "SLON_PLANNING_MODEL); refusing to plan with the offline template silently")
    mods = modules if modules is not None else load(stub=set(cfg.stub), allow_fallback=allow_stubs)
    planner = functools.partial(plan, offline=cfg.offline_planner,
                                planning_model=cfg.planning_model, planning_endpoint=cfg.planning_endpoint)

    def fallback_plan(*, brief, seed=0, duration_s=None, **kw):   # deterministic, no provider call (EXE-001)
        return template_plan(brief, seed, duration_s=duration_s)  # an operator-set length binds the fallback too

    pol = Policy(max_rounds=cfg.max_rounds) if cfg.max_rounds is not None else Policy()
    pol = dataclasses.replace(pol, min_candidates=cfg.candidates)
    gateway = ProviderGateway(transport if transport is not None else FalTransport(), limits=cfg.provider_limits,
                              default_limit=4, spending=cfg.spending(),
                              journal=Path(journal) if journal is not None else None, defer_journal=True,
                              enforce_evaluator_admission=cfg.purpose == "production")
    return RunSetup(config=cfg, modules=mods, planner=planner, fallback_plan=fallback_plan, policy=pol,
                    gateway=gateway)


async def execute(brief, setup: RunSetup, out_root: str | Path, *, deadline: Deadline | None = None,
                  planner: Callable | None = None, resume: bool = False, resume_binding: dict | None = None,
                  require_new_journal: bool = False, resume_migration: Path | None = None,
                  resume_preparation: Callable | None = None, editorial_profile=None, local_result_roots=(),
                  stop_before_generation=False, authorize_replacement: str | None = None):
    """Run one brief with `setup` (same pipeline, policy, gateway and recorded configuration everywhere)."""
    from .pipeline import run_brief
    cfg = setup.config
    deadline = deadline or cfg.deadline()
    gateway = setup.gateway
    paid = gateway.paid and cfg.paid_authorized
    if paid and gateway.journal is None:
        raise ValueError("Paid production requires a durable journal")
    single_checkpoint = (Path(out_root) / brief.brief_id / 'single-pass-checkpoint.json').is_file() if resume else False
    if editorial_profile is None and (stop_before_generation or single_checkpoint or (paid and cfg.purpose == 'production' and not resume)):
        from creative.single_pass import EditorialProfile
        editorial_profile = EditorialProfile.configured()
    if authorize_replacement and not (resume and paid and editorial_profile is not None):
        raise ValueError("--authorize-replacement applies only to a paid single-pass resume")
    if resume_migration is not None and not (resume and paid):
        raise ValueError("Configuration migration requires a locked paid resume")
    if resume_preparation is not None and resume_migration is None:
        raise ValueError("Resume preparation requires an audited migration")
    recover_journal = paid or (single_checkpoint and gateway.journal is not None)
    with exclusive_pilot(gateway.journal) if recover_journal else nullcontext():
        if paid:
            deadline.admit("provider.journal.recovery", min_s=0)
            if require_new_journal and gateway.has_journal():
                raise PaidJournalAlreadyExists("Paid production journal already exists; use the configured resume path")
        if recover_journal:
            gateway.load_journal_if_present()
        if editorial_profile is not None:
            if resume_migration is not None or resume_preparation is not None:
                raise ValueError('Single-pass recovery uses its original approved configuration')
            from creative.single_pass import run
            return await run(brief, setup, planner or setup.planner, Path(out_root), deadline, editorial_profile,
                             local_result_roots=local_result_roots, resume=resume, resume_binding=resume_binding,
                             stop_before_generation=stop_before_generation,
                             authorize_replacement=authorize_replacement)
        recovery = {"resume_preparation":resume_preparation} if resume_preparation is not None else {}
        return await run_brief(brief, planner or setup.planner, setup.modules, Path(out_root), setup.policy,
                               cfg.budget_s, cfg.seed, deadline=deadline,
                               fallback_plan_fn=setup.fallback_plan, gateway=gateway, config=cfg.manifest(),
                               resume=resume, resume_binding=resume_binding, resume_migration=resume_migration, **recovery)
