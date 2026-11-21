"""Tables recomputed from export rows only, per strategy x catalog size x k.

Scopes:
- `all_planned`: every planned attempt (row), including missing/invalid ones.
- `comparison_valid`: rows with comparison_valid=true only. Comparison tables
  (success rate among valid rows, latency, tokens, paired tests) use this scope;
  invalid rows are reported in `validity` and never silently dropped.
"""
from fractions import Fraction

from . import stats
from .load import COVERAGE_COLUMNS, LATENCY_COLUMNS, TOKEN_COLUMNS

NO_WINNER = ('No winner claim: these tables report measured differences with their uncertainty only. '
             'A difference whose confidence interval includes 0 is inconclusive; an interval excluding 0 '
             'is not by itself a ranking of strategies.')
MISSING_STATUS = ('missing', 'unreadable')
GROUP_COLUMNS = ('strategy', 'catalog_size', 'k')
PERCENTILES = (50, 90, 95)


def _order(protocol):
    rank = {s: i for i, s in enumerate(protocol['strategies'])}

    def dim(value):
        return (0, value, '') if isinstance(value, int) else (1, 0, value)

    return lambda key: (rank[key[0]], dim(key[1]), dim(key[2]))


def group_rows(ctx):
    groups = {}
    for r in ctx['rows']:
        groups.setdefault((r['strategy'], r['_catalog_size'], r['_k']), []).append(r)
    return [(key, groups[key]) for key in sorted(groups, key=_order(ctx['protocol']))]


def _g(key):
    return dict(zip(GROUP_COLUMNS, key))


def _rate(num, den):
    return None if den == 0 else stats.fmt_fraction(Fraction(num, den), 6)


def success_table(groups):
    out = []
    for key, rows in groups:
        valid = [r for r in rows if r['comparison_valid']]
        successes = sum(r['task_success'] is True for r in valid)
        missing = sum(r['record_status'] in MISSING_STATUS for r in rows)
        lo_p, hi_p = stats.wilson(successes, len(rows))
        lo_v, hi_v = stats.wilson(successes, len(valid))
        out.append(dict(
            _g(key), planned=len(rows), missing=missing,
            comparison_invalid=len(rows) - len(valid), comparison_valid=len(valid),
            valid_failures=len(valid) - successes,
            valid_context_overflow=sum(r['failure_code'] == 'context_overflow' for r in valid),
            valid_timeouts=sum(r['agent_status'] == 'timeout' for r in valid),
            successes=successes,
            denominator_planned=len(rows), success_rate_planned=_rate(successes, len(rows)),
            wilson95_low_planned=stats.fmt_float(lo_p), wilson95_high_planned=stats.fmt_float(hi_p),
            denominator_comparison_valid=len(valid), success_rate_comparison_valid=_rate(successes, len(valid)),
            wilson95_low_comparison_valid=stats.fmt_float(lo_v),
            wilson95_high_comparison_valid=stats.fmt_float(hi_v)))
    notes = ['successes counts only comparison-valid rows with task_success=true.',
             'denominator_planned is every planned attempt: failures, timeouts, context overflow, missing and '
             'comparison-invalid attempts all count as non-successes.',
             'denominator_comparison_valid excludes comparison-invalid rows (see validity) and missing rows '
             '(see missing); failures, timeouts and context overflow among valid rows count as failures.',
             'Wilson score interval, 95%, z=1.959963984540054, rendered to 6 places.']
    return out, notes


def missing_table(groups):
    out = []
    for key, rows in groups:
        counts = {}
        for r in rows:
            if r['record_status'] in MISSING_STATUS:
                reason = r['failure_code'] or r['comparison_invalid_reason'] or 'not_recorded'
                counts[(r['record_status'], reason)] = counts.get((r['record_status'], reason), 0) + 1
        for (status, reason), n in sorted(counts.items()):
            out.append(dict(_g(key), record_status=status, reason=reason, attempts=n, planned=len(rows)))
    return out, ['Missing/unreadable planned attempts. They remain in denominator_planned of success.']


def validity_table(groups):
    out = []
    for key, rows in groups:
        counts = {}
        for r in rows:
            reason = 'valid' if r['comparison_valid'] else r['comparison_invalid_reason']
            counts[reason] = counts.get(reason, 0) + 1
        for reason in sorted(counts, key=lambda x: (x != 'valid', x)):
            out.append(dict(_g(key), comparison_valid=reason == 'valid',
                            reason=None if reason == 'valid' else reason, attempts=counts[reason],
                            planned=len(rows)))
    return out, ['comparison_valid=false rows are excluded from comparison-scope tables and paired tests.']


def coverage_table(groups, columns, schema_version):
    available = all(c in columns for c in COVERAGE_COLUMNS)
    out = []
    for key, rows in groups:
        if not available:
            out.append(dict(_g(key), status='unavailable',
                            reason=f'export_schema_v{schema_version}_has_no_required_tool_exposure_columns',
                            rows=None, rows_reported=None, required_total=None, required_exposed=None,
                            recall=None, full_coverage_rows=None))
            continue
        valid = [r for r in rows if r['comparison_valid']]
        known = [r for r in valid if r['required_tools_total'] is not None and r['required_tools_exposed']
                 is not None and r['required_tools_total'] > 0]
        total = sum(r['required_tools_total'] for r in known)
        exposed = sum(r['required_tools_exposed'] for r in known)
        out.append(dict(_g(key), status='available' if known else 'unavailable',
                        reason=None if known else 'no_reported_required_tools', rows=len(valid),
                        rows_reported=len(known), required_total=total, required_exposed=exposed,
                        recall=_rate(exposed, total),
                        full_coverage_rows=sum(r['required_tools_exposed'] >= r['required_tools_total']
                                               for r in known)))
    return out, ['Required-tool recall: required authorized IDs exposed / required authorized IDs, pooled '
                 'over comparison-valid rows; null for an empty required set.']


def latency_table(groups):
    out = []
    for key, rows in groups:
        valid = [r for r in rows if r['comparison_valid']]
        for col in LATENCY_COLUMNS:
            values = sorted(r[col] for r in valid if r[col] is not None)
            reasons = {}
            for r in valid:
                if r[col] is None:
                    reason = r['null_reasons'].get(col, 'not_recorded')
                    reasons[reason] = reasons.get(reason, 0) + 1
            row = dict(_g(key), component=col, unit='ms', rows=len(valid), n=len(values),
                       null_count=len(valid) - len(values),
                       null_reasons=';'.join(f'{k}={v}' for k, v in sorted(reasons.items())) or None)
            for p in PERCENTILES:
                row[f'p{p}'] = stats.nearest_rank(values, p)
            out.append(row)
    return out, ['Nearest-rank percentiles (no interpolation) over comparison-valid rows; values are as exported.',
                 'Components are separate clocks and overlapping intervals; never sum them.']


def tokens_table(groups):
    out = []
    for key, rows in groups:
        valid = [r for r in rows if r['comparison_valid']]
        complete = sum(r['tokens_complete'] for r in valid)
        for col in TOKEN_COLUMNS:
            values = [r[col] for r in valid if r[col] is not None]
            all_reported = len(values) == len(valid)
            total = sum(values)
            out.append(dict(_g(key), metric=col, unit='tokens', rows=len(valid), rows_reported=len(values),
                            completeness=_rate(len(values), len(valid)),
                            tokens_complete_rows=complete,
                            total=total if all_reported and valid else None,
                            known_total=total,
                            mean_reported=stats.fmt_fraction(stats.mean(values), 3) if values else None))
    return out, ['total is null unless every comparison-valid row reported the column; known_total keeps the '
                 'reported subtotal. Reasoning/cache tokens are subsets of completion/prompt; do not add them.',
                 'mean_reported is over reporting rows only, exact to 3 places.']


def cost_table(groups):
    out = []
    for key, rows in groups:
        valid = [r for r in rows if r['comparison_valid']]
        for scope, subset in (('all_planned', rows), ('comparison_valid', valid)):
            costs = [r['cost_nano_usd'] for r in subset]
            reported = [c for c in costs if c is not None]
            total = sum(reported) if len(reported) == len(subset) and subset else None
            known = sum(r['known_cost_nano_usd'] or 0 for r in subset)
            basis = {}
            for r in subset:
                b = r['cost_basis'] or 'none'
                basis[b] = basis.get(b, 0) + 1
            out.append(dict(
                _g(key), scope=scope, rows=len(subset), rows_cost_reported=len(reported),
                completeness=_rate(len(reported), len(subset)),
                cost_total_nano_usd=total, cost_total_usd=None if total is None else stats.nano_to_usd(total),
                known_cost_nano_usd=known, known_cost_usd=stats.nano_to_usd(known),
                mean_cost_reported_nano_usd=stats.exact_str(stats.mean(reported)) if reported else None,
                cost_basis=';'.join(f'{k}={v}' for k, v in sorted(basis.items())) or None,
                energy_cost='unavailable', energy_cost_reason='no_measured_energy_or_declared_rate',
                currency='USD'))
    return out, ['Integer nanoUSD sums; USD columns are exact decimal strings formatted from the integer.',
                 'cost_total is null if any row in scope lacks cost_nano_usd (missing attempts are never free); '
                 'known_cost keeps the reported subtotal.',
                 'Hosted model charges only. Energy and local compute cost are unavailable (see unavailable).']


def reliability_table(groups):
    out = []
    for key, rows in groups:
        counts = {}
        for r in rows:
            k = (r['failure_stage'] or 'none', r['failure_code'] or 'no_failure_recorded')
            counts[k] = counts.get(k, 0) + 1
        for (stage, code), n in sorted(counts.items()):
            out.append(dict(_g(key), failure_stage=stage, failure_code=code, attempts=n, planned=len(rows),
                            comparison_valid_attempts=sum(
                                r['comparison_valid'] for r in rows
                                if (r['failure_stage'] or 'none', r['failure_code'] or 'no_failure_recorded')
                                == (stage, code))))
        out.append(dict(_g(key), failure_stage='all', failure_code='retries_total', attempts=sum(
            r['retries'] or 0 for r in rows), planned=len(rows), comparison_valid_attempts=None))
        out.append(dict(_g(key), failure_stage='all', failure_code='failed_model_calls_total', attempts=sum(
            r['failed_model_calls'] or 0 for r in rows), planned=len(rows), comparison_valid_attempts=None))
    return out, ['First terminal (else first) failure code per planned attempt, all rows; retries_total and '
                 'failed_model_calls_total are summed counts, not attempts.']


def unavailable_table(columns, schema_version):
    v = f'export_schema_v{schema_version}'
    items = [
        ('energy', 'unavailable', 'no_measured_energy'),
        ('energy_cost', 'unavailable', 'no_measured_energy_or_declared_rate'),
        ('local_compute_cost', 'unavailable', 'no_declared_defensible_rate'),
        ('compute_per_success', 'unavailable', f'{v}_has_no_lifecycle_cpu_time_column'),
        ('peak_memory', 'unavailable', f'{v}_has_no_memory_column'),
        ('index_build_time_memory', 'unavailable', f'{v}_has_no_index_build_columns'),
    ]
    if not all(c in columns for c in COVERAGE_COLUMNS):
        items.append(('required_tool_recall', 'unavailable', f'{v}_has_no_required_tool_exposure_columns'))
    if 'catalog_size' not in columns:
        items.append(('catalog_size', 'unavailable', f'{v}_has_no_catalog_size_column'))
    if 'k' not in columns:
        items.append(('k', 'unavailable', f'{v}_has_no_k_column'))
    if 'repetition_index' not in columns:
        items.append(('repetition_index', 'derived', 'planned_order_rank_within_plan_and_task'))
    return [dict(metric=m, status=s, reason=r) for m, s, r in sorted(items)], [
        'Unavailable means not measured; it is never zero.']
