"""The bounded insight worker.

Every candidate statistic in this module is produced by a parameterized SQL
query run through the same bounded executor the AI Analyst uses: a fresh
in-memory DuckDB that holds one immutable dataset version, with external access
disabled before the query runs and memory, thread, time and output-row caps
enforced. The scan's own arithmetic only ever *derives* from executed values
(percent change, standardized differences, q-values); it never invents one.

The enumeration is bounded in every direction by the plan and re-checked here:
the number of measures, dimensions, group levels and correlated pairs is fixed
before the first query runs, and the number of reported findings is capped after
a Benjamini-Hochberg correction - so a scan cannot manufacture a discovery by
trying more hypotheses.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from ..compiler import CompiledQuery, _Scope, _where_clause
from ..config import Settings
from ..executor import ExecutionResult, execute_compiled
from ..schemas import NUMERIC_TYPES, DatasetVersion
from . import stats
from .schemas import (
    Insight,
    InsightKind,
    InsightRun,
    InsightScanPlan,
    ScanManifest,
    plan_hash,
)

# --- notability filters -------------------------------------------------
# A distribution is only reported when its shape departs from symmetric by at
# least this much (|mean - median| / stddev), and a categorical dimension only
# when its top level departs from an even split by at least this share.
_SKEW_THRESHOLD = 0.25
_CONCENTRATION_THRESHOLD = 0.1
# A pair of measures is only reported when |r| is at least this large.
_CORRELATION_THRESHOLD = 0.1
# A descriptive finding is kept when its normalized effect clears this bar.
_DESCRIPTIVE_EFFECT_GATE = 0.2
# Correlating more measures than this would explode the pair count.
_CORRELATION_MAX_MEASURES = 8

# --- scoring weights (documented, fixed) --------------------------------
_W_EVIDENCE = 0.4
_W_EFFECT = 0.3
_W_NOVELTY = 0.2
_W_RELEVANCE = 0.1
_RELEVANCE = {
    "period_change": 1.0,
    "outlier_group": 0.9,
    "correlation": 0.7,
    "distribution": 0.5,
}


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    else:
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
    if math.isnan(result) or math.isinf(result):
        return None
    return result


def _i(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _label(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _round(value: float | None, places: int = 6) -> float | None:
    return None if value is None else round(value, places)


@dataclass
class _Candidate:
    """One executed statistic, before scoring and selection."""

    kind: InsightKind
    evidence_class: str
    measure: str | None
    dimension: str | None
    group_value: str | None
    columns: list[str]
    n_a: int | None = None
    n_b: int | None = None
    value_a: float | None = None
    value_b: float | None = None
    delta: float | None = None
    pct_change: float | None = None
    effect_size: float | None = None
    effect_label: str | None = None
    p_value: float | None = None
    q_value: float | None = None
    metrics: dict[str, float | None] = field(default_factory=dict)
    caveats: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    effect_score: float = 0.0
    evidence_score: float = 0.0
    novelty_score: float = 1.0
    relevance_score: float = 1.0
    base_score: float = 0.0
    score: float = 0.0

    @property
    def key(self) -> str:
        return "|".join(
            [
                self.kind,
                self.measure or "",
                self.dimension or "",
                self.group_value or "",
            ]
        )


@dataclass
class ScanOutcome:
    run: InsightRun


class _Sink:
    """Collects the SQL that produced the findings, for the audit trail."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def run(
        self,
        parquet_path: str,
        sql: str,
        params: list[Any],
        columns: list[str],
        settings: Settings,
    ) -> ExecutionResult:
        self.queries.append(sql)
        compiled = CompiledQuery(
            sql=sql, params=params, output_columns=columns, operation="insight"
        )
        return execute_compiled(parquet_path, compiled, settings)


def scan(
    plan: InsightScanPlan,
    dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str,
) -> ScanOutcome:
    """Enumerate, execute, correct, score and rank candidate insights."""
    scope = _Scope(dv)
    sink = _Sink()
    where_sql, where_params, described = _where_clause(plan.filters, scope)

    kinds = list(plan.kinds)
    measures = [cid for cid in plan.measure_columns if dv.column(cid) is not None]
    dimensions = [cid for cid in plan.dimension_columns if dv.column(cid) is not None]
    min_group = plan.min_group_size or settings.insight_default_min_group_size
    alpha = plan.alpha if plan.alpha is not None else settings.insight_default_alpha
    max_insights = plan.max_insights or settings.insight_max_results
    max_groups = plan.max_groups or settings.insight_max_groups

    warnings: list[str] = []
    candidates: list[_Candidate] = []
    periods: list[str] = []

    temporal = plan.temporal_column
    temporal_column = dv.column(temporal) if temporal else None

    # -- 1. period changes (overall) -------------------------------------
    period_totals: dict[str, dict[str, float | None]] = {}
    if "period_change" in kinds and temporal_column is not None and measures:
        sql, params, columns = _period_overall_sql(
            scope, where_sql, where_params, temporal_column.id, measures
        )
        result = sink.run(dv.parquet_path, sql, params, columns, settings)
        period_totals = _collect_period_overall(
            result, dv, measures, min_group, candidates, periods, warnings
        )

    # -- 2. period changes within each dimension -------------------------
    if "period_change" in kinds and temporal_column is not None and measures:
        for dimension in dimensions:
            sql, params, columns = _period_group_sql(
                scope, where_sql, where_params, temporal_column.id, dimension, measures
            )
            result = sink.run(dv.parquet_path, sql, params, columns, settings)
            _collect_period_groups(
                result,
                dv,
                dimension,
                measures,
                min_group,
                period_totals,
                candidates,
            )

    # -- 3. outlier groups ----------------------------------------------
    if "outlier_group" in kinds:
        for dimension in dimensions:
            for measure in measures:
                # Grouping a measure by itself is a tautology ("price where
                # price = 10 is 10"), not a finding.
                if dimension == measure:
                    continue
                sql, params, columns = _outlier_sql(scope, where_sql, where_params, dimension, measure)
                result = sink.run(dv.parquet_path, sql, params, columns, settings)
                _collect_outliers(result, dv, dimension, measure, min_group, candidates)

    # -- 4. distributions -----------------------------------------------
    if "distribution" in kinds and measures:
        sql, params, columns = _describe_sql(scope, where_sql, where_params, measures)
        result = sink.run(dv.parquet_path, sql, params, columns, settings)
        _collect_distributions(result, dv, measures, candidates)

    if "distribution" in kinds:
        for dimension in dimensions:
            sql, params, columns = _concentration_sql(
                scope, where_sql, where_params, dimension, max_groups
            )
            result = sink.run(dv.parquet_path, sql, params, columns, settings)
            _collect_concentration(result, dv, dimension, max_groups, candidates, warnings)

    # -- 5. correlations -------------------------------------------------
    if "correlation" in kinds and len(measures) >= 2:
        pair_measures = measures[:_CORRELATION_MAX_MEASURES]
        sql, params, columns = _correlation_sql(scope, where_sql, where_params, pair_measures)
        result = sink.run(dv.parquet_path, sql, params, columns, settings)
        _collect_correlations(result, dv, pair_measures, min_group, candidates)

    # -- 6. correct, score and select ------------------------------------
    selected, tested, significant_before = _select(
        candidates, alpha=alpha, max_insights=max_insights
    )

    insights = [_to_insight(candidate, dv) for candidate in selected]

    # Grounded statements and the run-level explanation are rendered from the
    # values that were just executed, in a separate module.
    from .narrate import describe_insight, explain_scan

    for insight in insights:
        insight.statement = describe_insight(insight)

    cutoff_q = max(
        (i.q_value for i in insights if i.q_value is not None), default=None
    )
    manifest = ScanManifest(
        kinds=kinds,
        measures=[dv.column(c).name if dv.column(c) else c for c in measures],
        dimensions=[dv.column(c).name if dv.column(c) else c for c in dimensions],
        temporal_column=(
            temporal_column.name if temporal_column is not None else None
        ),
        periods=periods,
        candidates_tested=len(candidates),
        tests_corrected=tested,
        significant_before=significant_before,
        reported=len(insights),
        alpha=alpha,
        min_group_size=min_group,
        cutoff_q=_round(cutoff_q, 6),
        withheld=[],
        warnings=warnings,
    )

    run = InsightRun(
        id=run_id,
        job_id=job_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan=plan,
        plan_hash=plan_hash(plan),
        kinds=kinds,
        insights=insights,
        manifest=manifest,
        queries=sink.queries,
        warnings=warnings + described_warning(described),
        explanation=explain_scan(manifest, insights),
        library_versions=_library_versions(),
        created_at=_now(),
    )
    return ScanOutcome(run=run)


def described_warning(described: list[str]) -> list[str]:
    if not described:
        return []
    return ["Filters applied to the scan: " + "; ".join(described) + "."]


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    try:
        import duckdb

        versions["duckdb"] = duckdb.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    try:
        import scipy

        versions["scipy"] = scipy.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    return versions


# --------------------------------------------------------------------------
# SQL builders
# --------------------------------------------------------------------------


def _period_overall_sql(
    scope: _Scope,
    where_sql: str,
    where_params: list[Any],
    temporal_id: str,
    measures: list[str],
) -> tuple[str, list[Any], list[str]]:
    temporal = scope.source(temporal_id)
    select_src = ", ".join([f"{temporal} AS t"] + [f"{scope.source(m)} AS m{i}" for i, m in enumerate(measures)])
    agg = ", ".join(
        f"AVG(m{i}) AS m{i}_mean, STDDEV_SAMP(m{i}) AS m{i}_std, "
        f"SUM(m{i}) AS m{i}_sum, MEDIAN(m{i}) AS m{i}_median"
        for i in range(len(measures))
    )
    where = combined(where_sql, f"{temporal} IS NOT NULL")
    sql = (
        f"WITH src AS (SELECT {select_src} FROM data WHERE {where}), "
        f"ranked AS (SELECT t, "
        + ", ".join(f"m{i}" for i in range(len(measures)))
        + ", PERCENT_RANK() OVER (ORDER BY t) AS pr FROM src) "
        f"SELECT CASE WHEN pr < 0.5 THEN 0 ELSE 1 END AS period, COUNT(*) AS n, "
        f"MIN(t) AS period_start, MAX(t) AS period_end, {agg} "
        "FROM ranked GROUP BY 1 ORDER BY 1"
    )
    columns = ["period", "n", "period_start", "period_end"]
    for i in range(len(measures)):
        columns += [f"m{i}_mean", f"m{i}_std", f"m{i}_sum", f"m{i}_median"]
    return sql, list(where_params), columns


def _period_group_sql(
    scope: _Scope,
    where_sql: str,
    where_params: list[Any],
    temporal_id: str,
    dimension_id: str,
    measures: list[str],
) -> tuple[str, list[Any], list[str]]:
    temporal = scope.source(temporal_id)
    dimension = scope.source(dimension_id)
    select_src = ", ".join(
        [f"{dimension} AS grp", f"{temporal} AS t"]
        + [f"{scope.source(m)} AS m{i}" for i, m in enumerate(measures)]
    )
    agg = ", ".join(
        f"AVG(m{i}) AS m{i}_mean, STDDEV_SAMP(m{i}) AS m{i}_std, SUM(m{i}) AS m{i}_sum"
        for i in range(len(measures))
    )
    where = combined(where_sql, f"{dimension} IS NOT NULL AND {temporal} IS NOT NULL")
    sql = (
        f"WITH src AS (SELECT {select_src} FROM data WHERE {where}), "
        f"ranked AS (SELECT grp, "
        + ", ".join(f"m{i}" for i in range(len(measures)))
        + ", CASE WHEN PERCENT_RANK() OVER (ORDER BY t) < 0.5 THEN 0 ELSE 1 END AS period "
        "FROM src) "
        f"SELECT grp, period, COUNT(*) AS n, {agg} FROM ranked GROUP BY 1, 2 ORDER BY 1, 2"
    )
    columns = ["grp", "period", "n"]
    for i in range(len(measures)):
        columns += [f"m{i}_mean", f"m{i}_std", f"m{i}_sum"]
    return sql, list(where_params), columns


def _outlier_sql(
    scope: _Scope,
    where_sql: str,
    where_params: list[Any],
    dimension_id: str,
    measure_id: str,
) -> tuple[str, list[Any], list[str]]:
    dimension = scope.source(dimension_id)
    measure = scope.source(measure_id)
    where = combined(where_sql, f"{dimension} IS NOT NULL AND {measure} IS NOT NULL")
    sql = (
        f"WITH g AS (SELECT {dimension} AS grp, COUNT({measure}) AS n, "
        f"AVG({measure}) AS mean, STDDEV_SAMP({measure}) AS std, "
        f"SUM({measure}) AS total, SUM({measure} * {measure}) AS sumsq "
        f"FROM data WHERE {where} GROUP BY 1) "
        "SELECT grp, n, mean, std, total, sumsq, "
        "SUM(n) OVER () AS all_n, SUM(total) OVER () AS all_sum, "
        "SUM(sumsq) OVER () AS all_sumsq FROM g ORDER BY n DESC"
    )
    columns = ["grp", "n", "mean", "std", "total", "sumsq", "all_n", "all_sum", "all_sumsq"]
    return sql, list(where_params), columns


def _describe_sql(
    scope: _Scope,
    where_sql: str,
    where_params: list[Any],
    measures: list[str],
) -> tuple[str, list[Any], list[str]]:
    cte_where = f"WHERE {where_sql}" if where_sql else ""
    branches: list[str] = []
    name_params: list[Any] = []
    for measure_id in measures:
        measure = scope.source(measure_id)
        name_params.append(scope.names.get(measure_id, measure_id))
        branches.append(
            "SELECT ? AS column_id, "
            f"COUNT({measure}) AS n, AVG({measure}) AS mean, MEDIAN({measure}) AS median, "
            f"STDDEV_SAMP({measure}) AS stddev, MIN({measure}) AS min_value, "
            f"MAX({measure}) AS max_value, QUANTILE_CONT({measure}, 0.25) AS q1, "
            f"QUANTILE_CONT({measure}, 0.75) AS q3 FROM src"
        )
    sql = (
        f"WITH src AS (SELECT * FROM data {cte_where}) " + " UNION ALL ".join(branches)
    )
    columns = ["column_id", "n", "mean", "median", "stddev", "min_value", "max_value", "q1", "q3"]
    return sql, [*where_params, *name_params], columns


def _concentration_sql(
    scope: _Scope,
    where_sql: str,
    where_params: list[Any],
    dimension_id: str,
    max_groups: int,
) -> tuple[str, list[Any], list[str]]:
    dimension = scope.source(dimension_id)
    where = combined(where_sql, f"{dimension} IS NOT NULL")
    sql = (
        f"SELECT {dimension} AS value, COUNT(*) AS n FROM data WHERE {where} "
        "GROUP BY 1 ORDER BY n DESC, 1 ASC LIMIT ?"
    )
    return sql, [*where_params, max_groups + 1], ["value", "n"]


def _correlation_sql(
    scope: _Scope,
    where_sql: str,
    where_params: list[Any],
    measures: list[str],
) -> tuple[str, list[Any], list[str]]:
    terms: list[str] = []
    columns: list[str] = []
    for i in range(len(measures)):
        for j in range(i + 1, len(measures)):
            a = scope.source(measures[i])
            b = scope.source(measures[j])
            terms.append(f"CORR({a}, {b}) AS r_{i}_{j}")
            terms.append(
                f"COUNT(*) FILTER (WHERE {a} IS NOT NULL AND {b} IS NOT NULL) AS n_{i}_{j}"
            )
            columns += [f"r_{i}_{j}", f"n_{i}_{j}"]
    where = f" WHERE {where_sql}" if where_sql else ""
    sql = f"SELECT {', '.join(terms)} FROM data{where}"
    return sql, list(where_params), columns


def combined(where_sql: str, extra: str) -> str:
    parts = [p for p in (where_sql, extra) if p]
    return " AND ".join(parts) if parts else "TRUE"


# --------------------------------------------------------------------------
# collectors
# --------------------------------------------------------------------------


def _collect_period_overall(
    result: ExecutionResult,
    dv: DatasetVersion,
    measures: list[str],
    min_group: int,
    candidates: list[_Candidate],
    periods: list[str],
    warnings: list[str],
) -> dict[str, dict[str, float | None]]:
    position = {name: i for i, name in enumerate(result.columns)}
    by_period: dict[int, list[Any]] = {}
    for row in result.rows:
        by_period[_i(row[position["period"]]) or 0] = row

    if len(by_period) < 2:
        warnings.append(
            "Period-change scanning found only one period; the temporal column may "
            "hold a single distinct value."
        )
        return {}

    for period in sorted(by_period):
        row = by_period[period]
        n = _i(row[position["n"]]) or 0
        periods.append(
            f"period {period + 1}: {_label(row[position['period_start']])} → "
            f"{_label(row[position['period_end']])} (n={n})"
        )

    totals: dict[str, dict[str, float | None]] = {}
    for index, measure_id in enumerate(measures):
        a = by_period.get(0)
        b = by_period.get(1)
        if a is None or b is None:
            continue
        mean_a = _f(a[position[f"m{index}_mean"]])
        mean_b = _f(b[position[f"m{index}_mean"]])
        var_a = _pow2(_f(a[position[f"m{index}_std"]]))
        var_b = _pow2(_f(b[position[f"m{index}_std"]]))
        n_a = _i(a[position["n"]])
        n_b = _i(b[position["n"]])
        totals[measure_id] = {
            "value_a": mean_a,
            "value_b": mean_b,
            "n_a": n_a,
            "n_b": n_b,
            "sum_a": _f(a[position[f"m{index}_sum"]]),
            "sum_b": _f(b[position[f"m{index}_sum"]]),
            "delta": _difference(mean_a, mean_b),
            "pct_change": _pct(mean_a, mean_b),
        }
        if n_a is None or n_b is None or min(n_a, n_b) < min_group:
            continue
        effect = stats.cohens_d(mean_a, var_a, n_a, mean_b, var_b, n_b)
        candidates.append(
            _Candidate(
                kind="period_change",
                evidence_class="descriptive",
                measure=measure_id,
                dimension=None,
                group_value=None,
                columns=[measure_id],
                n_a=n_a,
                n_b=n_b,
                value_a=mean_a,
                value_b=mean_b,
                delta=_difference(mean_a, mean_b),
                pct_change=_pct(mean_a, mean_b),
                effect_size=effect,
                effect_label="Cohen's d",
                metrics={
                    "mean_earlier": mean_a,
                    "mean_later": mean_b,
                    "sum_earlier": _f(a[position[f"m{index}_sum"]]),
                    "sum_later": _f(b[position[f"m{index}_sum"]]),
                },
                notes=["overall"],
            )
        )
    return totals


def _collect_period_groups(
    result: ExecutionResult,
    dv: DatasetVersion,
    dimension_id: str,
    measures: list[str],
    min_group: int,
    period_totals: dict[str, dict[str, float | None]],
    candidates: list[_Candidate],
) -> None:
    position = {name: i for i, name in enumerate(result.columns)}
    grouped: dict[str, dict[int, list[Any]]] = {}
    for row in result.rows:
        group = _label(row[position["grp"]])
        if group is None:
            continue
        grouped.setdefault(group, {})[_i(row[position["period"]]) or 0] = row

    for group, by_period in grouped.items():
        if 0 not in by_period or 1 not in by_period:
            continue
        a, b = by_period[0], by_period[1]
        n_a = _i(a[position["n"]])
        n_b = _i(b[position["n"]])
        if n_a is None or n_b is None or min(n_a, n_b) < min_group:
            continue
        for index, measure_id in enumerate(measures):
            mean_a = _f(a[position[f"m{index}_mean"]])
            mean_b = _f(b[position[f"m{index}_mean"]])
            var_a = _pow2(_f(a[position[f"m{index}_std"]]))
            var_b = _pow2(_f(b[position[f"m{index}_std"]]))
            effect = stats.cohens_d(mean_a, var_a, n_a, mean_b, var_b, n_b)
            overall = period_totals.get(measure_id, {})
            overall_delta = overall.get("delta")
            delta = _difference(mean_a, mean_b)
            share = None
            if (
                delta is not None
                and overall_delta not in (None, 0)
                and _same_sign(delta, overall_delta)
            ):
                share = delta / overall_delta * 100.0
            candidates.append(
                _Candidate(
                    kind="period_change",
                    evidence_class="descriptive",
                    measure=measure_id,
                    dimension=dimension_id,
                    group_value=group,
                    columns=[measure_id, dimension_id],
                    n_a=n_a,
                    n_b=n_b,
                    value_a=mean_a,
                    value_b=mean_b,
                    delta=delta,
                    pct_change=_pct(mean_a, mean_b),
                    effect_size=effect,
                    effect_label="Cohen's d",
                    metrics={
                        "mean_earlier": mean_a,
                        "mean_later": mean_b,
                        "share_of_overall_change": _round(share, 4),
                    },
                    notes=["group"],
                )
            )


def _collect_outliers(
    result: ExecutionResult,
    dv: DatasetVersion,
    dimension_id: str,
    measure_id: str,
    min_group: int,
    candidates: list[_Candidate],
) -> None:
    if not result.rows:
        return
    position = {name: i for i, name in enumerate(result.columns)}
    first = result.rows[0]
    all_n = _i(first[position["all_n"]])
    all_sum = _f(first[position["all_sum"]])
    all_sumsq = _f(first[position["all_sumsq"]])
    if not all_n or all_sum is None or all_sumsq is None:
        return

    for row in result.rows:
        group = _label(row[position["grp"]])
        n_g = _i(row[position["n"]])
        mean_g = _f(row[position["mean"]])
        std_g = _f(row[position["std"]])
        sum_g = _f(row[position["total"]])
        sumsq_g = _f(row[position["sumsq"]])
        if group is None or n_g is None or mean_g is None:
            continue
        rest_n = all_n - n_g
        if rest_n < max(2, min_group) or n_g < min_group:
            continue
        if sum_g is None or sumsq_g is None:
            continue
        rest_mean = (all_sum - sum_g) / rest_n
        rest_sumsq = all_sumsq - sumsq_g
        rest_var = (rest_sumsq - rest_n * rest_mean * rest_mean) / (rest_n - 1)
        if rest_var < 0:
            rest_var = 0.0
        var_g = _pow2(std_g) or 0.0
        _, _, p_value = stats.welch_ttest(
            mean_g, var_g, n_g, rest_mean, rest_var, rest_n
        )
        effect = stats.cohens_d(mean_g, var_g, n_g, rest_mean, rest_var, rest_n)
        if p_value is None or effect is None:
            continue
        candidates.append(
            _Candidate(
                kind="outlier_group",
                evidence_class="hypothesis",
                measure=measure_id,
                dimension=dimension_id,
                group_value=group,
                columns=[measure_id, dimension_id],
                n_a=n_g,
                n_b=rest_n,
                value_a=mean_g,
                value_b=rest_mean,
                delta=_difference(mean_g, rest_mean),
                pct_change=_pct(rest_mean, mean_g),
                effect_size=effect,
                effect_label="Cohen's d",
                p_value=p_value,
                metrics={
                    "group_mean": mean_g,
                    "rest_mean": rest_mean,
                    "group_share": None if not all_n else n_g / all_n * 100.0,
                },
                caveats=[
                    "Group members are compared with all other rows; this is an "
                    "association, not a cause."
                ],
            )
        )


def _collect_distributions(
    result: ExecutionResult,
    dv: DatasetVersion,
    measures: list[str],
    candidates: list[_Candidate],
) -> None:
    position = {name: i for i, name in enumerate(result.columns)}
    valid_ids = set(measures)
    for row in result.rows:
        column_id = row[position["column_id"]]
        if column_id not in valid_ids:
            continue
        n = _i(row[position["n"]])
        mean = _f(row[position["mean"]])
        median = _f(row[position["median"]])
        stddev = _f(row[position["stddev"]])
        q1 = _f(row[position["q1"]])
        q3 = _f(row[position["q3"]])
        if not n or mean is None or stddev is None or stddev == 0:
            continue
        skew = (mean - median) / stddev if median is not None else None
        if skew is None or abs(skew) < _SKEW_THRESHOLD:
            continue
        candidates.append(
            _Candidate(
                kind="distribution",
                evidence_class="descriptive",
                measure=column_id,
                dimension=None,
                group_value=None,
                columns=[column_id],
                n_a=n,
                n_b=None,
                value_a=mean,
                value_b=median,
                delta=_difference(median, mean),
                pct_change=None,
                effect_size=skew,
                effect_label="skew (mean−median)/sd",
                metrics={
                    "mean": mean,
                    "median": median,
                    "stddev": stddev,
                    "iqr": _difference(q1, q3),
                    "min": _f(row[position["min_value"]]),
                    "max": _f(row[position["max_value"]]),
                },
                caveats=[
                    "A single summary of shape; it does not test a hypothesis about "
                    "the underlying distribution."
                ],
            )
        )


def _collect_concentration(
    result: ExecutionResult,
    dv: DatasetVersion,
    dimension_id: str,
    max_groups: int,
    candidates: list[_Candidate],
    warnings: list[str],
) -> None:
    if not result.rows:
        return
    position = {name: i for i, name in enumerate(result.columns)}
    truncated = len(result.rows) > max_groups
    rows = result.rows[:max_groups]
    counts: list[tuple[str, int]] = []
    for row in rows:
        value = _label(row[position["value"]])
        n = _i(row[position["n"]])
        if value is None or n is None:
            continue
        counts.append((value, n))
    total = sum(n for _, n in counts)
    if not counts or total <= 0:
        return
    if truncated:
        warnings.append(
            f"Dimension '{dv.column(dimension_id).name if dv.column(dimension_id) else dimension_id}' "
            f"has more than {max_groups} levels; the distribution covers only the "
            f"{max_groups} largest, so shares are lower bounds."
        )
    levels = len(counts)
    top_value, top_n = counts[0]
    share = top_n / total
    uniform = 1.0 / levels
    effect = share - uniform
    if abs(effect) < _CONCENTRATION_THRESHOLD:
        return
    candidates.append(
        _Candidate(
            kind="distribution",
            evidence_class="descriptive",
            measure=None,
            dimension=dimension_id,
            group_value=top_value,
            columns=[dimension_id],
            n_a=total,
            n_b=None,
            value_a=share,
            value_b=uniform,
            delta=effect,
            pct_change=None,
            effect_size=effect,
            effect_label="share − uniform share",
            metrics={
                "levels_observed": float(levels),
                "top_share": share,
                "uniform_share": uniform,
            },
            caveats=(
                ["Counts are over the reported levels only; the dimension was truncated."]
                if truncated
                else []
            ),
        )
    )


def _collect_correlations(
    result: ExecutionResult,
    dv: DatasetVersion,
    measures: list[str],
    min_group: int,
    candidates: list[_Candidate],
) -> None:
    if not result.rows:
        return
    position = {name: i for i, name in enumerate(result.columns)}
    row = result.rows[0]
    for i in range(len(measures)):
        for j in range(i + 1, len(measures)):
            r = _f(row[position[f"r_{i}_{j}"]])
            n = _i(row[position[f"n_{i}_{j}"]])
            if r is None or n is None or n < max(3, min_group):
                continue
            if abs(r) < _CORRELATION_THRESHOLD:
                continue
            p_value = stats.correlation_pvalue(r, n)
            candidates.append(
                _Candidate(
                    kind="correlation",
                    evidence_class="hypothesis",
                    measure=measures[i],
                    dimension=None,
                    group_value=measures[j],
                    columns=[measures[i], measures[j]],
                    n_a=n,
                    n_b=None,
                    value_a=r,
                    value_b=None,
                    delta=None,
                    pct_change=None,
                    effect_size=r,
                    effect_label="Pearson r",
                    p_value=p_value,
                    metrics={"r": r, "n": float(n)},
                    caveats=[
                        "Correlation measures co-movement only; it is not evidence "
                        "that one column causes the other."
                    ],
                    notes=["pair"],
                )
            )


# --------------------------------------------------------------------------
# scoring and selection
# --------------------------------------------------------------------------


def _base_score(candidate: _Candidate) -> float:
    return (
        _W_EVIDENCE * candidate.evidence_score
        + _W_EFFECT * candidate.effect_score
        + _W_RELEVANCE * candidate.relevance_score
    )


def _final_score(candidate: _Candidate) -> float:
    return (
        _W_EVIDENCE * candidate.evidence_score
        + _W_EFFECT * candidate.effect_score
        + _W_NOVELTY * candidate.novelty_score
        + _W_RELEVANCE * candidate.relevance_score
    )


def _effect_score(effect_size: float | None, kind: str, pct_change: float | None) -> float:
    if kind in {"period_change", "outlier_group"}:
        if effect_size is not None:
            return _clamp(abs(effect_size) / 2.0)
        if pct_change is not None:
            return _clamp(abs(pct_change) / 50.0)
        return 0.0
    if kind == "correlation":
        return _clamp(abs(effect_size)) if effect_size is not None else 0.0
    if kind == "distribution":
        return _clamp(abs(effect_size) / 0.5) if effect_size is not None else 0.0
    return 0.0


def _select(
    candidates: list[_Candidate], *, alpha: float, max_insights: int
) -> tuple[list[_Candidate], int, int]:
    """Correct, gate, score and rank. Returns (selected, tests_corrected, sig_before)."""
    # Only genuine hypothesis tests join the multiple-testing family; a
    # descriptive change is gated on effect size instead of significance.
    p_values = [
        c.p_value if c.evidence_class == "hypothesis" else None for c in candidates
    ]
    q_values = stats.benjamini_hochberg(p_values)
    tests_corrected = sum(1 for p in p_values if p is not None)
    significant_before = sum(1 for p in p_values if p is not None and p <= alpha)

    for candidate, q in zip(candidates, q_values):
        candidate.q_value = q
        candidate.effect_score = _effect_score(
            candidate.effect_size, candidate.kind, candidate.pct_change
        )
        candidate.relevance_score = _RELEVANCE.get(candidate.kind, 0.5)
        if candidate.evidence_class == "hypothesis":
            candidate.evidence_score = (
                _clamp(1.0 - q) if q is not None else 0.0
            )
        else:
            candidate.evidence_score = 1.0

    kept: list[_Candidate] = []
    for candidate in candidates:
        if candidate.evidence_class == "hypothesis":
            if candidate.q_value is not None and candidate.q_value <= alpha:
                kept.append(candidate)
        elif candidate.effect_score >= _DESCRIPTIVE_EFFECT_GATE:
            kept.append(candidate)

    for candidate in kept:
        candidate.base_score = _base_score(candidate)
    kept.sort(key=lambda c: (-c.base_score, c.key))

    selected: list[_Candidate] = []
    for candidate in kept:
        novelty = 1.0
        for chosen in selected:
            if _covers(chosen, candidate):
                novelty = min(novelty, 0.5)
        candidate.novelty_score = novelty
        candidate.score = _final_score(candidate)
        selected.append(candidate)
    selected.sort(key=lambda c: (-c.score, c.key))
    return selected[:max_insights], tests_corrected, significant_before


def _covers(broader: _Candidate, narrower: _Candidate) -> bool:
    """True when `broader` already states the same story as `narrower`."""
    if broader.kind != narrower.kind or broader.measure != narrower.measure:
        return False
    if narrower.dimension is None:
        return False
    if broader.dimension is None:
        return True
    return broader.dimension == narrower.dimension


def _to_insight(candidate: _Candidate, dv: DatasetVersion) -> Insight:
    return Insight(
        id=_new_id("ins"),
        kind=candidate.kind,
        evidence_class=candidate.evidence_class,  # type: ignore[arg-type]
        title=_title(candidate, dv),
        statement="",
        measure=candidate.measure,
        measure_name=_name_of(dv, candidate.measure),
        dimension=candidate.dimension,
        dimension_name=_name_of(dv, candidate.dimension),
        group_value=candidate.group_value,
        columns=list(candidate.columns),
        n_a=candidate.n_a,
        n_b=candidate.n_b,
        value_a=_round(candidate.value_a),
        value_b=_round(candidate.value_b),
        delta=_round(candidate.delta),
        pct_change=_round(candidate.pct_change),
        effect_size=_round(candidate.effect_size),
        effect_label=candidate.effect_label,
        p_value=_round(candidate.p_value),
        q_value=_round(candidate.q_value),
        score=_round(candidate.score, 4) or 0.0,
        effect_score=_round(candidate.effect_score, 4) or 0.0,
        evidence_score=_round(candidate.evidence_score, 4) or 0.0,
        novelty_score=_round(candidate.novelty_score, 4) or 0.0,
        relevance_score=_round(candidate.relevance_score, 4) or 0.0,
        metrics={k: _round(v) for k, v in candidate.metrics.items()},
        caveats=list(candidate.caveats),
    )


def _name_of(dv: DatasetVersion, column_id: str | None) -> str | None:
    if column_id is None:
        return None
    column = dv.column(column_id)
    return column.name if column else column_id


_KIND_TITLES = {
    "period_change": "Period change",
    "outlier_group": "Outlier group",
    "distribution": "Distribution",
    "correlation": "Correlation",
}


def _title(candidate: _Candidate, dv: DatasetVersion) -> str:
    base = _KIND_TITLES.get(candidate.kind, candidate.kind)
    measure = _name_of(dv, candidate.measure)
    dimension = _name_of(dv, candidate.dimension)
    if candidate.kind == "correlation":
        other = _name_of(dv, candidate.group_value)
        return f"{base}: {measure} vs {other}"
    if candidate.kind == "outlier_group" and dimension and candidate.group_value:
        return f"{base}: {measure} for {dimension} = {candidate.group_value}"
    if candidate.kind == "period_change" and dimension and candidate.group_value:
        return f"{base}: {measure} within {dimension} = {candidate.group_value}"
    if candidate.kind == "distribution" and dimension and candidate.group_value:
        return f"{base}: {dimension} concentrated on {candidate.group_value}"
    return f"{base}: {measure}" if measure else base


def _pow2(value: float | None) -> float | None:
    return None if value is None else value * value


def _difference(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return b - a


def _pct(reference: float | None, value: float | None) -> float | None:
    if reference is None or value is None or reference == 0:
        return None
    return (value - reference) / abs(reference) * 100.0


def _same_sign(a: float, b: float) -> bool:
    return (a >= 0) == (b >= 0)
