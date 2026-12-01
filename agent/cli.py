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
import functools
import json
import logging
import os
import sys
from pathlib import Path

from core.deadline import Deadline
from core.modules import load
from core.pipeline import run_brief, run_env
from core.policy import Policy
from core.providers import FalTransport, ProviderGateway, SpendingPolicy

from .planner import plan, read_brief, template_plan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("briefs", nargs="+")
    r.add_argument("--out", default="outputs")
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
    a = ap.parse_args(argv)
    spending = SpendingPolicy.from_env(paid_authorized=a.authorize_paid, uploads_authorized=a.authorize_uploads,
                                       max_total_usd=a.max_spend_usd, max_call_usd=a.max_call_usd)
    if spending.paid_authorized and spending.max_total_usd is None:
        ap.error("--authorize-paid needs --max-spend-usd (or SLON_MAX_SPEND_USD): no unbounded spending")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    mods = load(stub={s for s in a.stub.split(",") if s})
    pol = Policy(max_rounds=a.max_rounds) if a.max_rounds is not None else Policy()
    planner = functools.partial(plan, offline=a.offline_planner)

    def fallback_plan(*, brief, seed=0, **kw):        # deterministic, no provider call (EXE-001)
        return template_plan(brief, seed)

    async def go():
        # One deadline for every brief of this invocation (SLON_DEADLINE_EPOCH can make it earlier), one
        # gateway so provider concurrency is bounded process-wide. Adapters migrate to it in Round 2.
        run_env(mods)                                 # provenance probes (git) before the clock starts
        deadline = Deadline.from_env(a.budget_min * 60)
        gateway = ProviderGateway(FalTransport(), limits=_limits(), default_limit=4, spending=spending)
        jobs = [asyncio.ensure_future(run_brief(read_brief(b), planner, mods, Path(a.out), pol, a.budget_min * 60,
                                                a.seed, deadline=deadline, fallback_plan_fn=fallback_plan,
                                                gateway=gateway)) for b in a.briefs]
        try:
            return await asyncio.gather(*jobs, return_exceptions=True)
        finally:
            for j in jobs:                            # on interruption: each run writes an INTERRUPTED trace
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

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
    code = exit_code(results)
    for b, res in zip(a.briefs, results):
        if isinstance(res, BaseException):
            print(json.dumps({"brief": b, "error": f"{type(res).__name__}: {res}"}))
        else:
            print(json.dumps({"brief": b, "video": str(res.final_video) if res.final_video else None,
                              "trace": str(res.trace_path), "state": res.state, "success": res.success,
                              "certified": res.state == "ACCEPTED", "degraded": res.degraded,
                              "result": res.verdict, "score": res.score, "rounds": res.rounds}))
    print(json.dumps({"exit_code": code, "meaning": {0: "all accepted", 2: "delivered, not all certified",
                                                     1: "failure"}[code]}))
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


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
