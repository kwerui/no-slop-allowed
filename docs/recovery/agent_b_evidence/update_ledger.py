"""Render Agent B's Markdown ledger from its complete per-observation JSON records."""
import collections
import json
from pathlib import Path


def main():
    root=Path(__file__).resolve().parents[3]
    folder=root/'docs/recovery'
    data=json.loads((folder/'AGENT_B_RECOVERY.json').read_text(encoding='utf-8'))
    rows=data['observations']
    assert len(rows)==110 and len({r['id'] for r in rows})==110
    counts=collections.Counter(r['status'] for r in rows)
    lines=['# Agent B recovery ledger','',f"W0 tested SHA: `{data['w0_tested_sha']}`. Audit baseline: `{data['audit_baseline']}`.",
        f"Master source SHA256: `{data['master_sha256']}`. Entire source read before changes.",
        'All 110 assigned observations are retained. The [JSON ledger](AGENT_B_RECOVERY.json) stores every required field for each ID.',
        'OPEN entries remain audit hypotheses. An unverified current line or unimplemented commit is null, not an invented anchor. No paid inference, uploads or live GX10 transfer has been executed.','',
        'Status totals: '+', '.join(f'{key}={value}' for key,value in sorted(counts.items()))+'.','',
        '## Checkpoints','']
    for item in data.get('checkpoints',[]):
        lines += [f"### {item['package']}",'',f"Tested source SHA: `{item['tested_sha']}`. Result: **{item['result']}**."]
        lines += ['- '+note for note in item['evidence']]
        lines += ['']
    lines += ['## Assigned observation status','', '| ID | Status | Current location | Limitation / next action |','|---|---|---|---|']
    for row in rows:
        location=f"`{row['current_file']}:{row['current_line']}`" if row['current_line'] else f"`{row['current_file']}` (line unverified)"
        lines.append(f"| {row['id']} | {row['status']} | {location} | {row['remaining_limitation'].replace('|','/')} |")
    lines += ['', '## Reviewed observation evidence','']
    for row in rows:
        if row['status']=='OPEN':continue
        lines += [f"### {row['id']} — {row['status']}",'',
            f"Current source: `{row['current_file']}:{row['current_line']}`. Implementation commit: `{row['commit_sha'] or 'not implemented'}`.",
            '- Reproduction: '+'; '.join(row['reproduction_evidence']),
            '- Root cause: '+row['root_cause'],
            '- Implementation: '+str(row['implementation'] or 'none'),
            '- Regression: '+(', '.join('`'+p+'`' for p in row['regression_test_paths']) or 'No current regression.'),
            '- Actual result: '+row['actual_test_result'],
            '- Remaining: '+row['remaining_limitation'],'']
    if data.get('new_findings'):
        lines += ['## Additional findings (original 110 IDs unchanged)','']
        for item in data['new_findings']:
            lines += [f"### {item['id']} — {item['status']}",'',
                f"Current source: `{item['current_file']}:{item['current_line']}`. Commit: `{item.get('commit_sha')}`.",
                '- Root cause: '+item['root_cause'],'- Implementation: '+item['implementation'],
                '- Regression: `'+item['regression_test_path']+'`',
                '- Actual result: '+item['actual_result'],'- Remaining: '+item['remaining_limitation'],'']
    (folder/'AGENT_B_RECOVERY.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


if __name__=='__main__':main()
