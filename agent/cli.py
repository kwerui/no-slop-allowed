"""python -m agent run briefs/02-nike.md [more briefs...] [--out outputs] [--budget-min 15] [--stub creative,vision,semantic]
                       [--authorize-paid --max-spend-usd 20] [--authorize-uploads]

Runs every brief given in parallel, each within the budget, and writes outputs/<brief>/final.mp4 +
outputs/<brief>/traces.json. Non-interactive: no questions asked, ever (challenge rule).

Paid provider calls and asset uploads are refused unless explicitly authorized (flags or
SLON_PAID_AUTHORIZED / SLON_UPLOADS_AUTHORIZED / SLON_MAX_SPEND_USD). Spending is enforced by the gateway.

Exit status: 0 = every brief ACCEPTED (certified); 2 = videos delivered but at least one not certified
(rejected / unverified / best available); 1 = at least one brief produced no video or crashed."""
from __future__ import annotations

import argparse
import asyncio
from functools import partial
import json
import logging
import os
import sys
from pathlib import Path

from core.config import ConfigError, ExecutionConfig
from core.deadline import Deadline
from core.entry import execute, prepare
from core.modules import ModuleUnavailable
from core.pipeline import run_env

from .planner import read_brief


def approved_score():
    """True when the creative configuration lists an approved production music source."""
    if not os.environ.get('SLON_CREATIVE_CONFIG'):return False
    from creative.audio import configured_sources
    return any(s.get('kind')=='music' and s.get('approval')=='approved' and 'production' in s.get('allowed_uses',[])
               for s in configured_sources())


def scored(fn):
    """Planner wrapper: the approved score runs under every shot (agent.planner.score_whole_film)."""
    import inspect
    from .planner import score_whole_film
    if inspect.iscoroutinefunction(fn):
        async def run(**kw):
            return score_whole_film(await fn(**kw))
    else:
        def run(**kw):
            return score_whole_film(fn(**kw))
    return run


def production_inputs(path):
    """Read only approved, hash-bound references and reviewed motion capabilities."""
    from creative.media import read_json
    from creative.planning import reference_state
    from creative.route_selection import catalog
    manifest=Path(path).resolve()
    values=read_json(manifest,max_bytes=65536)
    if not isinstance(values,list) or len(values)>8:
        raise ValueError('Reference manifest must contain at most eight reference objects')
    references=[]
    ids=set()
    for value in values:
        if not isinstance(value,dict) or not isinstance(value.get('path'),str) or not value.get('id'):
            raise ValueError('Each reference requires a stable id and a local path')
        ref={**value,'path':str((manifest.parent/value['path']).resolve())}
        if not isinstance(ref['id'],str) or ref['id'] in ids:
            raise ValueError('Reference IDs must be unique strings')
        state,message=reference_state(ref)
        if state!='PASS':raise ValueError(message)
        ids.add(ref['id']);references.append(ref)
    from creative.audio import VEO_AUDIO_ENDPOINT
    _,records=catalog()
    capabilities={'graphics-fade-in':{'state':'VERIFIED','evidence_ref':'rendering/production_intent.py',
        'modalities':['deterministic_graphics'],'actions':['fade_in'],'camera_moves':['hold']}}
    for record,sha in records:
        if (record.get('state')=='VERIFIED' and record.get('qualification_method')
            and record.get('stage')=='motion' and 'generated_video' in record.get('modalities',[])):
            from creative.routes import route_duration_s
            try:seconds=route_duration_s(record.get('arguments'))
            except (KeyError,TypeError,ValueError):seconds=None
            # Route evidence lets the planner settle an ambiguous capability by what the route can deliver.
            capabilities['route-'+sha]={'state':'VERIFIED','evidence_ref':sha,
                'modalities':['generative_motion'],'actions':record.get('actions',[]),
                'camera_moves':record.get('camera_moves',[]),
                'route':{'duration_s':seconds,'max_duration_s':record.get('max_duration_s'),
                         'aspect_ratios':record.get('aspect_ratios',[]),
                         'diegetic_audio':record.get('endpoint') == VEO_AUDIO_ENDPOINT
                         and (record.get('arguments') or {}).get('generate_audio') is True
                         and record.get('diegetic_audio_qualified') is True}}
    return references,capabilities


def configure_structured_hape(setup):
    from core.execution import current
    from creative.production import render
    from creative.prompt_engine.session import HapeSession

    if setup.modules.render is not render:
        raise ValueError('Structured HAPE requires the real Creative renderer')

    # Accepts every keyword the Core pipeline passes a renderer (deadline included) and forwards it unchanged.
    async def with_hape(*,plan,brief,workdir,feedback=None,parent=None,evidence=None,replicate_id=None,
                        deadline=None,**kw):
        run=current()
        if run is None:raise ValueError('Structured HAPE requires the shared Core run context')
        # Structured preparation stays deterministic; the admitted semantic judge (if priced in the creative
        # configuration) is used only to verify a declared same-intent execution staging.
        from creative.route_selection import staging_judge_route
        session=HapeSession.open(config=setup.config,brief=brief,plan=plan,run_id=run.run_id,
                                 staging_judge_route=staging_judge_route(getattr(setup.config,"planning_model",None)))
        return await render(plan=plan,brief=brief,workdir=workdir,feedback=feedback,parent=parent,
                            evidence=evidence,hape=session,replicate_id=replicate_id,deadline=deadline,**kw)
    setup.modules.render=with_hape
    setup.modules.sources['creative.render']='creative.production.render+structured-HAPE'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("briefs", nargs="+")
    r.add_argument("--out", default="outputs")
    r.add_argument("--resume", action="store_true", help="resume a validated single-brief checkpoint in the same paid workspace")
    r.add_argument("--budget-min", type=float, default=15.0, help="wall-clock budget per brief (all run in parallel)")
    r.add_argument("--stub", default="", help="comma list of modules to force to the stub")
    r.add_argument("--offline-planner", action="store_true", help="template plan, no LLM call")
    r.add_argument("--seed", type=int)
    r.add_argument("--max-rounds", type=int)
    r.add_argument("--authorize-paid", action="store_true", default=None,
                   help="allow paid provider calls (otherwise every paid call is skipped_unauthorized)")
    r.add_argument("--max-spend-usd", type=float, help="hard limit for all paid calls of this invocation")
    r.add_argument("--max-call-usd", type=float, help="refuse any single call estimated above this")
    r.add_argument("--authorize-uploads", action="store_true", default=None,
                   help="allow uploading local reference/candidate assets to the provider")
    r.add_argument("--max-requests", type=int, help="hard limit on billable requests + uploads (needed with paid)")
    r.add_argument("--allow-unpriced", action="store_true", default=None,
                   help="diagnostic only (needs --diagnostic): admit paid calls without a verified price "
                        "at SLON_UNKNOWN_COST_USD each")
    r.add_argument("--diagnostic", action="store_true", default=None,
                   help="mark the run as diagnostic (not production); required for --allow-unpriced")
    r.add_argument("--planning-model", help="authorized live planning model (else SLON_PLANNING_MODEL)")
    r.add_argument("--single-pass", action="store_true", help="one directed storyboard and one submission per asset stage")
    r.add_argument("--authorize-replacement", metavar="OPERATION",
                   help="on a paid single-pass resume, allow one replacement of OPERATION (e.g. plan.master) whose "
                        "journaled attempts all failed before submission (connection/TLS, no provider request ID)")
    r.add_argument("--stop-before-generation", action="store_true",
                   help="run Single-Pass stages 01–06 and write a local planning-inspection HTML report")
    r.add_argument("--hape", action="store_true", help="use structured HAPE through the existing Creative renderer")
    r.add_argument("--candidates", type=int, default=None,
                   help="eligible full-cut candidates to generate and compare before choosing (default 1)")
    r.add_argument("--references", type=Path, help="approved local reference JSON list for one brief")
    r.add_argument("--resume-migration", type=Path, help="audited configuration migration for this existing paid run")
    r.add_argument("--duration", type=float, default=None,
                   help="delivery length in seconds (6..30) when the brief states none; the brief text is unchanged")
    r.add_argument("--max-concurrent-runs", type=int, default=None, help="briefs running at once (default 4)")
    r.add_argument("--allow-stubs", action="store_true",
                   help="allow stub modules when a real module cannot be imported (diagnostic runs only)")
    a = ap.parse_args(argv)
    try:                                              # one validated configuration before any work (AG-004)
        cfg = ExecutionConfig.resolve(
            budget_s=a.budget_min * 60, max_rounds=a.max_rounds, paid_authorized=a.authorize_paid,
            uploads_authorized=a.authorize_uploads, max_spend_usd=a.max_spend_usd, max_call_usd=a.max_call_usd,
            max_requests=a.max_requests, allow_unpriced=a.allow_unpriced, planning_model=a.planning_model,
            purpose="diagnostic" if a.diagnostic else None,
            offline_planner=a.offline_planner or None, stub=a.stub, seed=a.seed,
            max_concurrent_runs=a.max_concurrent_runs,hape_enabled=a.hape,candidates=a.candidates)
        single = a.stop_before_generation or a.single_pass or (cfg.paid_authorized and cfg.purpose == 'production' and not a.resume)
        profile = None
        if single:
            from creative.single_pass import EditorialProfile
            profile = EditorialProfile.configured()
            if a.offline_planner or a.stub or a.allow_stubs or len(a.briefs) != 1:
                raise ValueError('Single-pass requires one brief and real modules')
            if a.duration is not None and a.duration != profile.duration:
                raise ValueError('--duration must match the configured single-pass profile')
        if a.stop_before_generation and (profile.shots != 12 or not a.authorize_paid or not a.authorize_uploads
                                         or cfg.purpose != 'production'):
            raise ValueError('--stop-before-generation requires a 12-shot production profile, explicit paid planning '
                             'authorization and the upload authorization intended for a later resume')
        if a.references and len(a.briefs)!=1:raise ValueError('--references binds to exactly one brief')
        if cfg.paid_authorized and len(a.briefs) != 1:
            raise ValueError('Paid pilot execution binds one process and journal to exactly one brief')
        inputs=production_inputs(a.references) if a.references else None
        if a.duration is not None and not 6<=a.duration<=30:raise ValueError('--duration must be within 6..30 seconds')
    except (ConfigError, ValueError, OSError) as e:
        ap.error(str(e))
    spending = cfg.spending()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    # journal: submissions of this approval scope survive a restart and are never resubmitted (CORE-025)
    journal = Path(a.out) / ".provider-journal.jsonl" if spending.paid_authorized else None
    has_journal = journal is not None and (journal.is_file() or
        journal.with_name(journal.name + ".emergency").is_file())
    if a.resume and (not has_journal or len(a.briefs) != 1):
        ap.error("--resume requires the original single-brief paid workspace and its journal")
    if a.resume_migration and not a.resume:
        ap.error("--resume-migration requires --resume")
    if not a.resume and has_journal:
        ap.error("Paid workspace already has a journal; use the verified checkpoint with --resume")
    try:                                              # one Core entry point (AG-002): no silent production stub
        from core.fileops import sha256_file
        config_path=os.environ.get('SLON_CREATIVE_CONFIG')
        binding = {"creative_config": sha256_file(config_path) if config_path else None,
                   "reference_manifest": sha256_file(a.references) if a.references else None,
                   "duration_s": a.duration} if journal is not None else None
        setup = prepare(cfg, allow_stubs=a.allow_stubs, journal=journal,require_live_planner=cfg.paid_authorized and not a.resume)
        if inputs is not None:
            setup.planner=partial(setup.planner,references=inputs[0],capabilities=inputs[1])
        if a.duration is not None:
            setup.planner=partial(setup.planner,duration_s=a.duration)
            setup.fallback_plan=partial(setup.fallback_plan,duration_s=a.duration)
        if approved_score():
            setup.planner,setup.fallback_plan=scored(partial(setup.planner,soundtrack=True)),scored(setup.fallback_plan)
        if cfg.hape_enabled and profile is None:configure_structured_hape(setup)
    except ModuleUnavailable as e:
        print(json.dumps({"error": str(e), "hint": "install the module dependencies, or --allow-stubs for a "
                                                     "diagnostic run"}))
        return 1
    except (RuntimeError,ValueError,OSError) as e:
        ap.error(str(e))
    mods = setup.modules

    async def go():
        run_env(mods)                                 # provenance probes (git) before the clock starts
        executor=partial(execute,resume=a.resume,resume_binding=binding,require_new_journal=not a.resume,
                         resume_migration=a.resume_migration, editorial_profile=profile,
                         stop_before_generation=a.stop_before_generation,
                         **({'authorize_replacement': a.authorize_replacement} if a.authorize_replacement else {}))
        return await run_briefs(a.briefs, setup, Path(a.out), deadline=cfg.deadline(), executor=executor)

    # Not asyncio.run(): it waits for worker threads at shutdown, and a hung provider call in a thread
    # would hold the process past the deadline even though every result is already written. Abandoned
    # threads are listed in each trace under resources.unterminated_operations.
    loop = asyncio.new_event_loop()
    main_task = loop.create_task(go())
    try:
        results = loop.run_until_complete(main_task)
    except KeyboardInterrupt:
        main_task.cancel()
        try:
            loop.run_until_complete(asyncio.wait_for(main_task, 20))
        except BaseException:
            pass
        print(json.dumps({"interrupted": True, "note": "traces written with state INTERRUPTED"}))
        sys.stdout.flush()
        os._exit(130)
    debug_complete = a.stop_before_generation and all(getattr(result,"debug_report",None) for result in results)
    code = 0 if debug_complete else exit_code(results)
    for b, res in zip(a.briefs, results):
        if isinstance(res, BaseException):
            print(json.dumps({"brief": b, "error": f"{type(res).__name__}: {res}"}))
        else:
            print(json.dumps({"brief": b, "video": str(res.final_video) if res.final_video else None,
                              "trace": str(res.trace_path), "state": res.state, "success": res.success,
                              **({"debug_report": str(res.debug_report)} if res.debug_report else {}),
                              "certified": res.state == "ACCEPTED", "commercial_status": res.commercial_status,
                              "degraded": res.degraded,
                              "result": res.verdict, "score": res.score, "rounds": res.rounds}))
    print(json.dumps({"exit_code": code, "meaning": "paused before generation" if debug_complete else
                      {0: "all accepted", 2: "delivered, not all certified", 1: "failure"}[code]}))
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


async def run_briefs(briefs, setup, out: Path, *, deadline: Deadline, reader=read_brief, executor=execute):
    """Run every brief with ONE setup (one gateway, ledger and request cap shared by all briefs) under ONE
    deadline, at most `setup.config.max_concurrent_runs` at a time (AG-003). Results keep the input order;
    a brief's exception is returned in its slot."""
    gate = asyncio.Semaphore(setup.config.max_concurrent_runs)

    async def one(b):
        async with gate:
            return await executor(reader(b), setup, out, deadline=deadline)
    jobs = [asyncio.ensure_future(one(b)) for b in briefs]
    try:
        return await asyncio.gather(*jobs, return_exceptions=True)
    finally:
        for j in jobs:                                # on interruption: each run writes an INTERRUPTED trace
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


def exit_code(results) -> int:
    """0 only when every brief is ACCEPTED; 1 when any brief crashed or delivered no video; else 2."""
    if any(isinstance(r, BaseException) or r.final_video is None for r in results):
        return 1
    return 0 if all(r.state == "ACCEPTED" and r.success for r in results) else 2


def _limits() -> dict[str, int]:
    """SLON_PROVIDER_LIMITS="video=2,image=4,llm=2" overrides the per-class concurrency defaults."""
    limits = {"video": 2, "image": 4, "audio": 2, "llm": 2, "vlm": 2, "ocr": 2}
    for part in os.environ.get("SLON_PROVIDER_LIMITS", "").split(","):
        k, _, v = part.partition("=")
        if k.strip() and v.strip().isdigit():
            limits[k.strip()] = max(1, int(v))
    return limits


if __name__ == "__main__":
    sys.exit(main())
