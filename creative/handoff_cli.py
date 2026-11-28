"""CLI for offline starter packet preparation; no batch video rendering here."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

from .handoff_packages import prepare_starters
from .provider import GenerationError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--briefs-dir', type=Path)
    parser.add_argument('--plans-dir', type=Path)
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(prepare_starters(out_dir=args.out, config=args.config,
                              briefs_dir=args.briefs_dir, plans_dir=args.plans_dir))
        ready = sum(job['status'] == 'ready' for job in result['jobs'])
        print(json.dumps({'ready': ready, 'total': len(result['jobs']), 'index': str((args.out / 'handoff-index.json').resolve())}))
        return 0 if ready == len(result['jobs']) else 2
    except (GenerationError, ValueError, OSError) as error:
        print(json.dumps({'status': 'error', 'code': getattr(error, 'code', type(error).__name__), 'message': str(error)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
