"""CLI.

  python -m reframe stabilise SRC OUT [--strength 1] [--smoothness 1] [--fill none|crop]
  python -m reframe expand    SRC OUT --aspect 9:16 [--expand 0.2] [--provider ltx|luma|flux] --prompt "..." [--approve-paid ENDPOINT]
  python -m reframe expand-stabilise SRC OUT [--provider ltx] --prompt "..." [--approve-paid ENDPOINT]
  python -m reframe plan      SRC --aspect 16:9 [--provider ltx]      # offline: print the exact fal request, no call

Paid fal inference runs only with --approve-paid naming the endpoint AND inside an authorized Core run whose
provider gateway admits the call (paid authorization + spending limit). Standalone, the CLI never calls a provider.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api import intelligent_stabilise
from .combined import expand_stabilise
from .expand import ai_expand, resolve_canvas
from .io import read_full
from .providers import PROVIDERS, OutpaintRequest, PaidApproval, ProviderUnavailable, PaidInferenceNotApproved, validate_arguments


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="reframe")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("stabilise", "expand", "expand-stabilise", "plan"):
        p = sub.add_parser(name)
        p.add_argument("src")
        if name != "plan":
            p.add_argument("out")
        p.add_argument("--aspect")
        p.add_argument("--expand", type=float, default=0.0)
        p.add_argument("--provider", default="ltx", choices=sorted(PROVIDERS))
        p.add_argument("--prompt", default="")
        p.add_argument("--approve-paid", action="append", default=[], metavar="ENDPOINT")
        p.add_argument("--strength", type=float, default=1.0)
        p.add_argument("--smoothness", type=float, default=1.0)
        p.add_argument("--fill", default="none", choices=["none", "crop"])
    a = ap.parse_args(argv)
    approval = PaidApproval(frozenset(a.approve_paid)) if a.approve_paid else None
    try:
        if a.cmd == "stabilise":
            rep = intelligent_stabilise(a.src, a.out, strength=a.strength, smoothness=a.smoothness, fill=a.fill)["report"]
        elif a.cmd == "expand":
            rep = ai_expand(a.src, a.out, aspect=a.aspect, expand=a.expand, provider=a.provider, prompt=a.prompt,
                            approval=approval).report
        elif a.cmd == "expand-stabilise":
            rep = expand_stabilise(a.src, a.out, provider=a.provider, prompt=a.prompt, approval=approval,
                                   strength=a.strength, smoothness=a.smoothness)["report"]
        else:
            src, info = read_full(Path(a.src), max_frames=None)
            c = resolve_canvas(info.width, info.height, aspect=a.aspect, expand=a.expand)
            plan = PROVIDERS[a.provider]().plan(OutpaintRequest(Path(a.src), c, info.fps, src.shape[0], a.prompt))
            validate_arguments(plan.endpoint, plan.arguments)
            rep = {"endpoint": plan.endpoint, "arguments": plan.arguments, "placement": plan.placement.as_dict(),
                   "canvas": c.as_dict(), "notes": plan.notes}
    except (PaidInferenceNotApproved, ProviderUnavailable) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(json.dumps(rep, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
