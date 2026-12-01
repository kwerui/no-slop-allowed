"""Generate docs/recovery/AGENT_A_RECOVERY.md's registry table from the Master Recovery Plan + status data.

    python docs/recovery/agent_a_ledger.py K:/Claude/UNFLAT_Master_Recovery_Plan.md

Status data lives in docs/recovery/agent_a_status.json (one entry per ID). IDs without an entry are OPEN.
The table is written between the LEDGER markers of AGENT_A_RECOVERY.md; nothing else is touched.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREFIXES = ("AG-00", "CORE-", "SEM-", "VIS-", "TXT-", "BE-")
A_AG = {"AG-001", "AG-002", "AG-003", "AG-004"}
A_BE_EXCLUDE = {"BE-040", "BE-041", "BE-042", "BE-043"}


def rows(plan_text: str):
    for line in plan_text.splitlines():
        m = re.match(r"\|\s*((?:AG|CORE|SEM|VIS|TXT|BE)-\d{3})\s*\|\s*(P\d)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|", line)
        if not m:
            continue
        rid = m.group(1)
        if rid.startswith("AG-") and rid not in A_AG:
            continue
        if rid in A_BE_EXCLUDE:
            continue
        yield rid, m.group(2), m.group(3), m.group(4)


def main(plan_path: str):
    status = json.loads((HERE / "agent_a_status.json").read_text(encoding="utf-8"))
    out = ["| ID | P | Baseline source | Finding | Status | Implementation / evidence | Test | Commit | Limitation |",
           "|---|---|---|---|---|---|---|---|---|"]
    n = 0
    counts: dict[str, int] = {}
    for rid, pri, src, finding in rows(Path(plan_path).read_text(encoding="utf-8")):
        n += 1
        s = status.get(rid, {})
        st = s.get("status", "OPEN")
        counts[st] = counts.get(st, 0) + 1
        out.append(f"| {rid} | {pri} | {src} | {finding} | **{st}** | {s.get('note', '')} | "
                   f"{s.get('test', '')} | {s.get('commit', '')} | {s.get('limitation', '')} |")
    assert n == 135, f"expected 135 assigned IDs, found {n}"
    summary = "Status counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f" (total {n})"
    doc = HERE / "AGENT_A_RECOVERY.md"
    text = doc.read_text(encoding="utf-8")
    start, end = "<!-- LEDGER:START -->", "<!-- LEDGER:END -->"
    new = f"{start}\n{summary}\n\n" + "\n".join(out) + f"\n{end}"
    text = re.sub(re.escape(start) + ".*?" + re.escape(end), lambda _: new, text, flags=re.S)
    doc.write_text(text, encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main(sys.argv[1])
