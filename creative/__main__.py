"""python -m creative --brief ... --output ... (offline by default)."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

from .pipeline import run_pipeline
from .provider import GenerationError


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'prepare':
        from .handoff_cli import main as prepare_main
        return prepare_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--brief', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--provider', choices=('mock', 'fal'), default='mock')
    parser.add_argument('--profiles', type=Path, help='Endpoint-specific field mappings for fal')
    parser.add_argument('--allow-paid', action='store_true', help='Explicitly enable live billable requests')
    parser.add_argument('--kinds', nargs='+', choices=('image', 'video', 'audio'), default=['image', 'audio'])
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--concurrency', type=int, default=2)
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--retries', type=int, default=2)
    args = parser.parse_args()
    try:
        profiles = json.loads(args.profiles.read_text(encoding='utf-8-sig')) if args.profiles else None
        result = asyncio.run(run_pipeline(args.brief, args.output, provider=args.provider, profiles=profiles,
            allow_paid=args.allow_paid, kinds=tuple(args.kinds), seed=args.seed,
            concurrency=args.concurrency, timeout_s=args.timeout, retries=args.retries))
        print(json.dumps({'status': 'ok', 'assets': len(result['assets']),
                          'manifest': str((args.output / 'assets.json').resolve()), 'fixture': args.provider == 'mock'}))
        return 0
    except (ValueError, OSError, GenerationError, TimeoutError) as error:
        # Provider errors have pre-sanitised messages. Do not echo arbitrary SDK exceptions.
        print(json.dumps({'status': 'error', 'code': getattr(error, 'code', type(error).__name__),
                          'message': str(error)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
