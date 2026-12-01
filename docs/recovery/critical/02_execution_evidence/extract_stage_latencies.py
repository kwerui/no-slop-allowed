"""Print recorded stage latencies from the committed hidden-brief traces (read-only, no network).

    python -I docs/recovery/critical/02_execution_evidence/extract_stage_latencies.py outputs
"""
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "outputs")
for f in sorted(root.glob("*/traces.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    fin = d.get("final") or {}
    print(f"== {f.parent.name}: source_kind={d.get('source_kind')!r} budget_s={d.get('budget_s')} "
          f"started={d.get('started_at')} finished={d.get('finished_at')} score={fin.get('score')} rounds={fin.get('rounds')}")
    for s in d.get("steps", []):
        tcs = s.get("tool_calls", [])
        fal = [t for t in tcs if str(t.get("tool", "")).startswith("fal-ai/")]
        by_app: dict[str, list[int]] = {}
        for t in fal:
            by_app.setdefault(t["tool"], []).append(t.get("duration_ms") or 0)
        apps = ", ".join(f"{a} n={len(v)} max={max(v) / 1000:.0f}s" for a, v in by_app.items())
        ff = [t.get("duration_ms") or 0 for t in tcs if not str(t.get("tool", "")).startswith("fal-ai/")]
        extra = ""
        if s.get("name") == "decide":
            extra = f" time_left_s={s['inputs'].get('time_left_s')} slowest_round_s={s['inputs'].get('slowest_round_s')}"
        err = (s.get("outputs") or {}).get("error")
        inputs = set(re.findall(r"(?<![A-Za-z0-9_])(s\d+\.(?:jpg|mp4)|music\.wav)", json.dumps(tcs)))
        media = f" render_inputs={sorted(inputs)}" if s.get("name") == "render" else ""
        dur = s.get("duration_ms")
        print(f"   {s.get('name'):18} wall={'n/a' if dur is None else f'{dur / 1000:.0f}s':>6} "
              f"fal[{apps}] local_tools n={len(ff)} max={max(ff, default=0) / 1000:.0f}s"
              f"{extra}{' error=' + repr(err) if err else ''}{media}")
