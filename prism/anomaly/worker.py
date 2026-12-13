"""The bounded anomaly worker.

The scanned rows are produced by one parameterized SQL query run through the
same bounded executor the rest of PRISM uses: a fresh in-memory DuckDB that
holds one immutable dataset version, with external access disabled and memory,
thread, time and output-row caps enforced. Everything the worker reports after
that - each group's robust centre and spread, and every flagged value and score
- is computed in Python from those executed rows, never from a guessed one.

Flagging is deliberately honest about its limits. A flagged row is unusual
relative to this dataset version under one robust method and threshold; it is
not necessarily erroneous, and it is not a causal claim. Where the robust spread
collapses to zero the method flags nothing rather than dividing by zero.
"""

from __future__ import annotations

import math
import platform
import statistics
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

from ..compiler import CompiledQuery, _Scope, _where_clause
from ..config import Settings
from ..executor import ExecutionResult, execute_compiled
from ..schemas import DatasetVersion
from .schemas import (
    METHOD_DEFAULT_THRESHOLDS,
    AnomalyGroupStat,
    AnomalyManifest,
    AnomalyPlan,
    AnomalyPoint,
    AnomalyRun,
    plan_hash,
)

# The fixed relationship between the MAD and a standard-deviation-equivalent
# scale, used to express the MAD threshold as an equivalent modified z-score.
_MAD_SCALE = 0.6745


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


def _round(value: float | None, places: int = 4) -> float | None:
    return None if value is None else round(value, places)


def _label(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _quantile(values: list[float], q: float) -> float:
    """Linear-interpolation quantile (the same definition numpy uses by default)."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    fraction = position - low
    return ordered[low] * (1.0 - fraction) + ordered[high] * fraction


@dataclass
class AnomalyOutcome:
    run: AnomalyRun


@dataclass
class _GroupModel:
    """One group's robust summary plus its flag and score rules."""

    center: float
    spread: float
    lower: float
    upper: float
    flag: Callable[[float], bool]
    score: Callable[[float], float]


class _Sink:
    """Collects the SQL that produced the rows, for the audit trail."""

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
            sql=sql, params=params, output_columns=columns, operation="anomaly"
        )
        return execute_compiled(parquet_path, compiled, settings)


# --------------------------------------------------------------------------
# robust methods
# --------------------------------------------------------------------------


def _model(values: list[float], method: str, threshold: float) -> _GroupModel:
    """Build the robust summary and flag/score rules for one group."""
    if method == "iqr":
        q1 = _quantile(values, 0.25)
        q3 = _quantile(values, 0.75)
        iqr = q3 - q1
        center = _quantile(values, 0.5)
        lower = q1 - threshold * iqr
        upper = q3 + threshold * iqr

        def score(x: float) -> float:
            if x < lower:
                distance = lower - x
            elif x > upper:
                distance = x - upper
            else:
                return 0.0
            # When the IQR collapses to zero the bounds still flag, but the
            # normalized score would divide by zero; fall back to the raw gap.
            return distance / iqr if iqr > 0 else distance

        def flag(x: float) -> bool:
            return x < lower or x > upper

        return _GroupModel(center, iqr, lower, upper, flag, score)

    if method == "mad":
        center = _quantile(values, 0.5)
        deviations = [abs(x - center) for x in values]
        mad = _quantile(deviations, 0.5)
        if mad == 0:
            # Fall back to the mean absolute deviation when the MAD is zero.
            mad = sum(deviations) / len(deviations) if deviations else 0.0
        if mad == 0:
            # A perfectly degenerate spread flags nothing rather than dividing by
            # zero.
            return _GroupModel(center, 0.0, center, center, lambda x: False, lambda x: 0.0)
        lower = center - threshold * mad / _MAD_SCALE
        upper = center + threshold * mad / _MAD_SCALE

        def score(x: float) -> float:
            return _MAD_SCALE * abs(x - center) / mad

        def flag(x: float) -> bool:
            return x < lower or x > upper

        return _GroupModel(center, mad, lower, upper, flag, score)

    # zscore
    n = len(values)
    if n < 2:
        center = values[0] if values else 0.0
        return _GroupModel(center, 0.0, center, center, lambda x: False, lambda x: 0.0)
    mean = sum(values) / n
    std = statistics.stdev(values)
    if std == 0:
        return _GroupModel(mean, 0.0, mean, mean, lambda x: False, lambda x: 0.0)
    lower = mean - threshold * std
    upper = mean + threshold * std

    def score(x: float) -> float:
        return abs(x - mean) / std

    def flag(x: float) -> bool:
        return x < lower or x > upper

    return _GroupModel(mean, std, lower, upper, flag, score)


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def detect_anomalies(
    plan: AnomalyPlan,
    dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str,
) -> AnomalyOutcome:
    """Load the bounded rows, then flag anomalies per group in Python."""
    scope = _Scope(dv)
    sink = _Sink()
    value_column = dv.column(plan.column)
    column_name = value_column.name if value_column else plan.column
    group_id = plan.group_by[0] if plan.group_by else None
    group_column = dv.column(group_id) if group_id else None
    group_name = group_column.name if group_column else None

    method = plan.method
    threshold = (
        plan.threshold
        if plan.threshold is not None
        else METHOD_DEFAULT_THRESHOLDS.get(method, 3.0)
    )

    warnings: list[str] = []
    assumptions = [
        "Robust statistics are computed from the same rows that were scanned; a "
        "flagged row is unusual relative to this dataset version, not necessarily "
        "erroneous, and this is not a causal claim.",
        _method_note(method, threshold),
    ]

    groups = _load_rows(plan, dv, scope, sink, settings)
    rows_scanned = sum(len(values) for values in groups.values())

    group_stats: list[AnomalyGroupStat] = []
    points: list[AnomalyPoint] = []

    for label in sorted(groups.keys(), key=lambda g: (g is None, g or "")):
        values = groups[label]
        if not values:
            continue
        model = _model(values, method, threshold)
        flagged = 0
        for x in values:
            if model.flag(x):
                flagged += 1
                direction = "high" if x > model.upper else "low"
                points.append(
                    AnomalyPoint(
                        group=label,
                        value=_round(x) or 0.0,
                        score=_round(model.score(x)) or 0.0,
                        direction=direction,
                    )
                )
        group_stats.append(
            AnomalyGroupStat(
                group=label,
                count=len(values),
                center=_round(model.center) or 0.0,
                spread=_round(model.spread) or 0.0,
                lower=_round(model.lower) or 0.0,
                upper=_round(model.upper) or 0.0,
                flagged=flagged,
            )
        )

    anomalies_found = len(points)
    # Rank by descending score; ties break on the value so the order is stable.
    points.sort(key=lambda p: (-p.score, p.value))
    cap = settings.anomaly_max_results
    wanted = min(plan.limit if plan.limit is not None else cap, cap)
    reported = points[:wanted]

    manifest = AnomalyManifest(
        column=plan.column,
        column_name=column_name,
        method=method,
        threshold=threshold,
        group_column=group_name,
        rows_scanned=rows_scanned,
        groups_analyzed=len(group_stats),
        anomalies_found=anomalies_found,
        anomalies_reported=len(reported),
        assumptions=assumptions,
        warnings=warnings,
    )

    from .narrate import explain_anomalies

    run = AnomalyRun(
        id=run_id,
        job_id=job_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan=plan,
        plan_hash=plan_hash(plan),
        column_name=column_name,
        method=method,
        threshold=threshold,
        rows_scanned=rows_scanned,
        groups=group_stats,
        anomalies=reported,
        manifest=manifest,
        queries=sink.queries,
        warnings=warnings,
        explanation=explain_anomalies(manifest, group_stats, reported),
        library_versions=_library_versions(),
        created_at=_now(),
    )
    return AnomalyOutcome(run=run)


def _method_note(method: str, threshold: float) -> str:
    if method == "iqr":
        return (
            f"The IQR method flags values outside Q1-{threshold:g}*IQR and "
            f"Q3+{threshold:g}*IQR, using linearly interpolated quartiles."
        )
    if method == "mad":
        return (
            "The MAD method flags values outside m \u00b1 "
            f"{threshold:g}*MAD/{_MAD_SCALE}, using the median absolute deviation "
            "with a fallback to the mean absolute deviation when the MAD is zero."
        )
    return (
        "The z-score method flags values whose |z| exceeds "
        f"{threshold:g}, using the sample mean and sample standard deviation."
    )


# --------------------------------------------------------------------------
# row execution
# --------------------------------------------------------------------------


def _load_rows(
    plan: AnomalyPlan,
    dv: DatasetVersion,
    scope: _Scope,
    sink: _Sink,
    settings: Settings,
) -> dict[str | None, list[float]]:
    """Execute one bounded load of (group, value) rows, capped by the settings."""
    value_sql = scope.source(plan.column)
    group_id = plan.group_by[0] if plan.group_by else None
    group_expr = scope.source(group_id) if group_id else "NULL"

    where_sql, where_params, _described = _where_clause(plan.filters, scope)
    conditions: list[str] = []
    if where_sql:
        conditions.append(where_sql)
    conditions.append(f"{value_sql} IS NOT NULL")
    if group_id:
        conditions.append(f"{scope.source(group_id)} IS NOT NULL")
    combined = " AND ".join(conditions)

    sql = (
        f"SELECT {group_expr} AS group_key, {value_sql} AS value FROM data "
        f"WHERE {combined} LIMIT ?"
    )
    result = sink.run(
        dv.parquet_path,
        sql,
        [*where_params, settings.anomaly_max_rows],
        ["group_key", "value"],
        settings,
    )
    position = {name: i for i, name in enumerate(result.columns)}
    groups: dict[str | None, list[float]] = {}
    for row in result.rows:
        label = _label(row[position["group_key"]])
        value = _f(row[position["value"]])
        if value is None:
            continue
        groups.setdefault(label, []).append(value)
    return groups


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {"python": platform.python_version()}
    try:
        import duckdb

        versions["duckdb"] = duckdb.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    return versions
