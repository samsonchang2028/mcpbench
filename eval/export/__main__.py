"""CLI: python -m eval.export {validate-plan,export,schema}. Offline only."""
import argparse
import json
import sys

from contracts.validate import ContractError, load_file

from .export import ExportError, build_rows, export_schema, unplanned_directories, write_export
from .plan import PlanError, check_plan_against_ledger, load_plan


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m eval.export')
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('validate-plan', help='validate a frozen run plan')
    check.add_argument('plan')
    check.add_argument('--ledger', help='HostedLedger JSON snapshot; bound must fit its remaining tranche')
    run = sub.add_parser('export', help='export one row per planned attempt')
    run.add_argument('--plan', required=True)
    run.add_argument('--artifacts', required=True, help='owner-only parent holding <run_id>/ attempt directories')
    run.add_argument('--out', required=True, help='output directory; existing exports are never overwritten')
    run.add_argument('--ledger')
    sub.add_parser('schema', help='print the column schema JSON')
    args = parser.parse_args(argv)
    try:
        if args.command == 'schema':
            print(json.dumps(export_schema(), indent=2, sort_keys=True))
            return 0
        plan, plan_hash = load_plan(args.plan)
        if args.ledger:
            check_plan_against_ledger(plan, load_file(args.ledger))
        if args.command == 'validate-plan':
            print(json.dumps(dict(plan_id=plan['plan_id'], plan_hash=plan_hash, attempts=plan['attempt_count'],
                                  spend_upper_bound_nano_usd=plan['spend_upper_bound_nano_usd'])))
            return 0
        rows = build_rows(plan, plan_hash, args.artifacts)
        paths = write_export(args.out, rows, plan, plan_hash, unplanned_directories(args.artifacts, plan))
        print(json.dumps(dict(plan_hash=plan_hash, rows=len(rows), files=[str(p) for p in paths])))
        return 0
    except (PlanError, ExportError) as exc:
        print('error: ' + str(exc), file=sys.stderr)
    except (ContractError, OSError, ValueError):
        # Sanitized: never echo artifact or ledger content.
        print('error: input_rejected', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
