"""Deterministic statistics on exact values (stdlib only).

Exact arithmetic (int, Fraction) wherever the result is a count, a sum or a
median; floats only where a square root is unavoidable (Wilson interval), and
every float is rendered at a fixed precision before it reaches an output.
"""
from fractions import Fraction
import hashlib
import math
import random

Z95 = 1.959963984540054  # two-sided 95% normal quantile


def fmt_fraction(value, places):
    """Fraction/int to a fixed-place decimal string, half-even rounding."""
    value = Fraction(value)
    scaled = round(value * 10 ** places)  # Fraction.__round__ is exact half-even
    sign = '-' if scaled < 0 else ''
    scaled = abs(scaled)
    if places == 0:
        return f'{sign}{scaled}'
    whole, frac = divmod(scaled, 10 ** places)
    return f'{sign}{whole}.{frac:0{places}d}'


def fmt_float(value, places=6):
    return None if value is None else f'{value:.{places}f}'


def nano_to_usd(nano):
    """Exact nanoUSD (int or Fraction, may be negative) to a USD decimal string."""
    value = Fraction(nano)
    if value.denominator == 1:
        sign = '-' if value < 0 else ''
        n = abs(value.numerator)
        return f'{sign}{n // 1_000_000_000}.{n % 1_000_000_000:09d}'
    return fmt_fraction(value / 1_000_000_000, 10)


def exact_str(value):
    """Integer as-is; otherwise a fixed 3-place decimal (exact for halves, e.g. an even-count median)."""
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return fmt_fraction(value, 3)


def wilson(successes, n, z=Z95):
    """Wilson score interval; (None, None) for n == 0."""
    if n == 0:
        return None, None
    if not 0 <= successes <= n:
        raise ValueError('wilson_domain')
    p = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    # The bounds are exactly 0 / 1 at x = 0 / x = n; avoid float residue there.
    low = 0.0 if successes == 0 else max(0.0, center - half)
    high = 1.0 if successes == n else min(1.0, center + half)
    return low, high


def mcnemar_exact(b, c):
    """Exact two-sided McNemar (binomial sign test on discordant pairs), as a Fraction."""
    n = b + c
    if n == 0:
        return Fraction(1)
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(Fraction(1), Fraction(2 * tail, 2 ** n))


def nearest_rank(sorted_values, percent):
    """Nearest-rank percentile (no interpolation): value at ceil(p*n/100)."""
    n = len(sorted_values)
    if n == 0:
        return None
    index = max(1, -(-percent * n // 100))
    return sorted_values[index - 1]


def median(sorted_values):
    """Exact median of sorted int/float values as a Fraction."""
    n = len(sorted_values)
    if n == 0:
        return None
    mid = n // 2
    if n % 2:
        return Fraction(sorted_values[mid])
    return (Fraction(sorted_values[mid - 1]) + Fraction(sorted_values[mid])) / 2


def mean(values):
    return Fraction(sum(Fraction(v) for v in values), len(values)) if values else None


def cell_seed(seed, key):
    """Per-comparison seed derived from the recorded base seed and a stable key."""
    digest = hashlib.sha256(f'{seed}:{key}'.encode('utf-8')).hexdigest()
    return int(digest[:16], 16)


def _below(rng, n):
    """Uniform integer in [0, n) from getrandbits only (stable across Python versions)."""
    bits = n.bit_length()
    while True:
        r = rng.getrandbits(bits)
        if r < n:
            return r


def bootstrap_ci(diffs, statistic, seed, resamples, confidence_milli=950):
    """Paired percentile bootstrap CI of `statistic` ('median' or 'mean') over diffs.

    Draws are made on ranks of the sorted differences, so every statistic is
    exact (Fraction); the interval endpoints are nearest-rank percentiles of
    the bootstrap distribution. Returns (estimate, low, high) as Fractions.
    """
    n = len(diffs)
    if n == 0:
        return None, None, None
    ordered = sorted(Fraction(d) for d in diffs)
    stat = median if statistic == 'median' else mean
    estimate = stat(ordered)
    rng = random.Random(seed)
    results = []
    for _ in range(resamples):
        ranks = sorted(_below(rng, n) for _ in range(n))
        results.append(stat([ordered[r] for r in ranks]))
    results.sort()
    tail = (1000 - confidence_milli) // 2
    lo = max(1, -(-resamples * tail // 1000))
    hi = max(1, -(-resamples * (1000 - tail) // 1000))
    return estimate, results[lo - 1], results[hi - 1]
