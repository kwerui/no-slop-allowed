"""python -m agent run briefs/02-nike.md [more briefs...] [--out outputs] [--budget-min 15] [--stub creative,vision,semantic]

Runs every brief given in parallel, each within the budget, and writes outputs/<brief>/final.mp4 +
outputs/<brief>/traces.json. Non-interactive: no questions asked, ever (challenge rule)."""
from __future__ import annotations

import argparse
import asyncio
import functools
import json
import logging
import os
import sys
from pathlib import Path

from core.modules import load
from core.pipeline import run_brief
from core.policy import Policy

from .planner import plan, read_brief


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
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    mods = load(stub={s for s in a.stub.split(",") if s})
    pol = Policy(max_rounds=a.max_rounds) if a.max_rounds is not None else Policy()
    planner = functools.partial(plan, offline=a.offline_planner)

    async def go():
        jobs = [run_brief(read_brief(b), planner, mods, Path(a.out), pol, a.budget_min * 60, a.seed) for b in a.briefs]
        return await asyncio.gather(*jobs, return_exceptions=True)

    # Not asyncio.run(): it waits for worker threads at shutdown, and a hung provider call in a thread
    # would hold the process past the deadline even though every result is already written.
    loop = asyncio.new_event_loop()
    results = loop.run_until_complete(go())
    bad = 0
    for b, res in zip(a.briefs, results):
        if isinstance(res, Exception):
            bad += 1
            print(json.dumps({"brief": b, "error": f"{type(res).__name__}: {res}"}))
        else:
            print(json.dumps({"brief": b, "video": str(res.final_video), "trace": str(res.trace_path),
                              "result": res.verdict, "score": res.score, "rounds": res.rounds}))
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1 if bad else 0)


if __name__ == "__main__":
    sys.exit(main())
