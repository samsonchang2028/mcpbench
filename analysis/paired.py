"""Paired strategy comparisons on the same task and repetition index.

Pairs are formed within one catalog size. Ranked strategies are compared at the
same k; full_context (no k) is compared against each k of a ranked strategy.
Only comparison-valid rows on both sides form a pair. Differences are A - B.
"""
from fractions import Fraction

from . import stats

INCONCLUSIVE = 'inconclusive_ci_includes_0'
EXCLUDES = 'ci_excludes_0_not_a_winner_claim'
NO_PAIRS = 'no_pairs'


def _cells(groups, protocol):
    by_key = {key: rows for key, rows in groups}
    strategies = protocol['strategies']
    cells = []
    keys = list(by_key)
    for i, first in enumerate(keys):
        for second in keys[i + 1:]:
            if first[0] == second[0] or first[1] != second[1]:
                continue
            a, b = first, second
            if strategies.index(a[0]) > strategies.index(b[0]):
                a, b = b, a
            if a[2] != 'not_applicable' and b[2] != 'not_applicable' and a[2] != b[2]:
                continue
            cells.append((a, b))
    order = {k: n for n, k in enumerate(keys)}
    cells.sort(key=lambda ab: (order[ab[0]], order[ab[1]]))
    return [(a, b, by_key[a], by_key[b]) for a, b in cells]


def _pairs(rows_a, rows_b):
    def index(rows):
        return {(r['task_id'], r['_repetition']): r for r in rows}
    ia, ib = index(rows_a), index(rows_b)
    shared = sorted(set(ia) & set(ib))
    pairs = [(ia[k], ib[k]) for k in shared if ia[k]['comparison_valid'] and ib[k]['comparison_valid']]
    return pairs, len(ia) - len(pairs), len(ib) - len(pairs)


def _label(n, low, high):
    if n == 0:
        return NO_PAIRS
    return INCONCLUSIVE if low <= 0 <= high else EXCLUDES


def _cell_columns(a, b):
    return dict(catalog_size=a[1], strategy_a=a[0], k_a=a[2], strategy_b=b[0], k_b=b[2])


def _key(a, b, metric):
    return f'{metric}|{a[0]}|{a[1]}|{a[2]}|{b[0]}|{b[1]}|{b[2]}'


def paired_success(groups, protocol, seed, resamples):
    out = []
    for a, b, rows_a, rows_b in _cells(groups, protocol):
        pairs, ua, ub = _pairs(rows_a, rows_b)
        both = sum(x['task_success'] and y['task_success'] for x, y in pairs)
        only_a = sum(x['task_success'] and not y['task_success'] for x, y in pairs)
        only_b = sum(y['task_success'] and not x['task_success'] for x, y in pairs)
        neither = len(pairs) - both - only_a - only_b
        diffs = [int(x['task_success']) - int(y['task_success']) for x, y in pairs]
        cs = stats.cell_seed(seed, _key(a, b, 'success'))
        est, lo, hi = stats.bootstrap_ci(diffs, 'mean', cs, resamples)
        out.append(dict(
            _cell_columns(a, b), n_pairs=len(pairs), unpaired_or_invalid_a=ua, unpaired_or_invalid_b=ub,
            both_success=both, only_a_success=only_a, only_b_success=only_b, neither_success=neither,
            success_diff_a_minus_b=None if est is None else stats.fmt_fraction(est, 6),
            bootstrap95_low=None if lo is None else stats.fmt_fraction(lo, 6),
            bootstrap95_high=None if hi is None else stats.fmt_fraction(hi, 6),
            mcnemar_exact_p=stats.fmt_fraction(stats.mcnemar_exact(only_a, only_b), 6),
            test='exact_mcnemar_binomial_sign_test_on_discordant_pairs',
            label=_label(len(pairs), lo, hi), cell_seed=cs, resamples=resamples))
    return out, ['success_diff is the mean paired difference (A - B) in task success; percentile bootstrap '
                 'over pairs, seeded per cell (cell_seed = sha256(seed:key)[:16]).',
                 'Exact McNemar two-sided p = min(1, 2 * P[Binomial(b+c, 1/2) <= min(b, c)]); this is the '
                 'sign test on discordant pairs. p is reported, not thresholded into a verdict.']


def _paired_metric(groups, protocol, seed, resamples, metric, column, unit, render):
    out = []
    for a, b, rows_a, rows_b in _cells(groups, protocol):
        pairs, ua, ub = _pairs(rows_a, rows_b)
        usable = [(x[column], y[column]) for x, y in pairs if x[column] is not None and y[column] is not None]
        diffs = [Fraction(x) - Fraction(y) for x, y in usable]
        cs = stats.cell_seed(seed, _key(a, b, metric))
        est, lo, hi = stats.bootstrap_ci(diffs, 'median', cs, resamples)
        row = dict(_cell_columns(a, b), metric=column, unit=unit, n_pairs=len(pairs),
                   n_pairs_metric=len(usable), pairs_metric_null=len(pairs) - len(usable),
                   unpaired_or_invalid_a=ua, unpaired_or_invalid_b=ub)
        row.update(render(est, lo, hi))
        row.update(label=_label(len(usable), lo, hi), cell_seed=cs, resamples=resamples)
        out.append(row)
    return out


def paired_latency(groups, protocol, seed, resamples, columns):
    def render(est, lo, hi):
        f = (lambda v: None if v is None else stats.fmt_fraction(v, 3))
        return dict(median_diff_a_minus_b=f(est), bootstrap95_low=f(lo), bootstrap95_high=f(hi))
    out = []
    for column in columns:
        out.extend(_paired_metric(groups, protocol, seed, resamples, 'latency:' + column, column, 'ms', render))
    return out, ['Median of paired differences (A - B), percentile bootstrap 95% CI over pairs; pairs with a '
                 'null on either side are dropped for that component and counted in pairs_metric_null.']


def paired_cost(groups, protocol, seed, resamples):
    def render(est, lo, hi):
        f = (lambda v: None if v is None else stats.exact_str(v))
        u = (lambda v: None if v is None else stats.nano_to_usd(v))
        return dict(median_diff_nano_usd=f(est), bootstrap95_low_nano_usd=f(lo), bootstrap95_high_nano_usd=f(hi),
                    median_diff_usd=u(est), bootstrap95_low_usd=u(lo), bootstrap95_high_usd=u(hi))
    out = _paired_metric(groups, protocol, seed, resamples, 'cost', 'cost_nano_usd', 'nanoUSD', render)
    return out, ['Median paired cost difference (A - B) from integer nanoUSD; a median of an even count may be '
                 'a half nanoUSD and is rendered exactly. Energy/local compute cost is unavailable.']
