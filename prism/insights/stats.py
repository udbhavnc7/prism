"""Small, dependency-light statistics for the insight scan.

Only two things happen here, and neither invents a number: a two-sided p-value
is computed from sample statistics that were read out of a bounded execution,
and a Benjamini-Hochberg correction turns a family of p-values into q-values so
the scan does not treat "one of eighty tests was below 0.05" as a discovery.

scipy is used for the t distribution only. If it were unavailable the scan still
runs; p-values are then reported as `None` and hypotheses are dropped rather
than guessed, which keeps the evidence-first rule intact.
"""

from __future__ import annotations

import math

try:  # pragma: no cover - exercised by the import guard test
    from scipy import stats as _scipy_stats
except Exception:  # pragma: no cover - scipy ships with the project
    _scipy_stats = None


def _t_sf(value: float, df: float) -> float | None:
    """Upper-tail probability of the t distribution."""
    if _scipy_stats is None or df <= 0:
        return None
    return float(_scipy_stats.t.sf(abs(value), df))


def welch_ttest(
    mean_a: float | None,
    var_a: float | None,
    n_a: int | None,
    mean_b: float | None,
    var_b: float | None,
    n_b: int | None,
) -> tuple[float | None, float | None, float | None]:
    """Two-sided Welch t-test from summary statistics.

    Returns (t, df, p). Any missing input, a non-positive sample variance or a
    degenerate denominator yields (None, None, None) rather than a fabricated
    value.
    """
    if None in (mean_a, var_a, n_a, mean_b, var_b, n_b):
        return None, None, None
    assert mean_a is not None and var_a is not None and n_a is not None
    assert mean_b is not None and var_b is not None and n_b is not None
    if n_a < 2 or n_b < 2:
        return None, None, None

    se_a = var_a / n_a
    se_b = var_b / n_b
    denom = se_a + se_b
    if denom <= 0:
        return None, None, None

    t = (mean_a - mean_b) / math.sqrt(denom)
    df = (denom * denom) / (
        (se_a * se_a) / (n_a - 1) + (se_b * se_b) / (n_b - 1)
    ) if ((se_a * se_a) / (n_a - 1) + (se_b * se_b) / (n_b - 1)) > 0 else None
    if df is None:
        return t, None, None
    p = _t_sf(t, df)
    return t, df, (None if p is None else min(1.0, 2.0 * p))


def cohens_d(
    mean_a: float | None,
    var_a: float | None,
    n_a: int | None,
    mean_b: float | None,
    var_b: float | None,
    n_b: int | None,
) -> float | None:
    """Standardized mean difference using the pooled standard deviation."""
    if None in (mean_a, var_a, n_a, mean_b, var_b, n_b):
        return None
    assert mean_a is not None and var_a is not None and n_a is not None
    assert mean_b is not None and var_b is not None and n_b is not None
    if n_a < 2 or n_b < 2 or (n_a + n_b - 2) <= 0:
        return None
    pooled_var = ((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2)
    if pooled_var <= 0:
        return None
    return (mean_a - mean_b) / math.sqrt(pooled_var)


def correlation_pvalue(r: float | None, n: int | None) -> float | None:
    """Two-sided p-value for a Pearson correlation via the t transform."""
    if r is None or n is None or n < 3:
        return None
    r = max(-0.999999, min(0.999999, r))
    denominator = 1.0 - r * r
    if denominator <= 0:
        return 0.0
    t = r * math.sqrt((n - 2) / denominator)
    p = _t_sf(t, n - 2)
    return None if p is None else min(1.0, 2.0 * p)


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Benjamini-Hochberg q-values, positionally aligned with the input.

    Entries that are None or out of range are returned untouched as None so a
    caller can keep two parallel lists aligned.
    """
    indexed = [(i, p) for i, p in enumerate(p_values) if p is not None]
    m = len(indexed)
    if m == 0:
        return [None for _ in p_values]  # type: ignore[list-item]

    indexed.sort(key=lambda pair: pair[1])
    adjusted: dict[int, float] = {}
    running_min = 1.0
    for rank in range(m, 0, -1):
        index, p = indexed[rank - 1]
        q = min(1.0, p * m / rank)
        running_min = min(running_min, q)
        adjusted[index] = running_min

    return [adjusted.get(i) for i in range(len(p_values))]
