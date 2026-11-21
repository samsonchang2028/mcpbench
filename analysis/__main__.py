"""CLI: python -m analysis run --export E.json [--export ...] --protocol P.json --out DIR."""
import argparse
import json
import sys

from .load import AnalysisError, load_inputs
from .output import DEFAULT_RESAMPLES, DEFAULT_SEED, analyze, render, write_outputs


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m analysis')
    sub = parser.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run', help='recompute tables from attempt exports (never overwrites)')
    run.add_argument('--export', action='append', required=True, help='attempts.v1.json (repeatable)')
    run.add_argument('--protocol', required=True, help='frozen contracts/retrieval/v1/protocol.json')
    run.add_argument('--plan', action='append', default=[], help='optional frozen plan to re-verify plan_hash')
    run.add_argument('--out', required=True, help='new output directory (must not exist)')
    run.add_argument('--seed', type=int, default=DEFAULT_SEED)
    run.add_argument('--resamples', type=int, default=DEFAULT_RESAMPLES)
    args = parser.parse_args(argv)
    try:
        ctx = load_inputs(args.export, args.protocol, args.plan)
        files = render(ctx, analyze(ctx, args.seed, args.resamples), args.seed, args.resamples)
        paths = write_outputs(args.out, files)
    except AnalysisError as error:
        print(json.dumps(dict(error=str(error))), file=sys.stderr)
        return 2
    print(json.dumps(dict(files=len(paths), rows=len(ctx['rows']), seed=args.seed, resamples=args.resamples)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
