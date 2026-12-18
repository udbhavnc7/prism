"""Plan -> parameterized SQL.

Two rules make this safe:

1. Identifiers are never taken from free text. The only identifiers that reach
   the SQL string are column ids that the plan already referenced and that the
   validator confirmed exist in the dataset version; they are mapped to the
   original column name and double-quoted.
2. Values are never interpolated. Every literal becomes a `?` placeholder bound
   through the driver, so a value cannot alter the query shape.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from .config import Settings
from .errors import PlanValidationError
from .schemas import (
    TEMPORAL_TYPES,
    Aggregation,
    AnalysisPlan,
    ColumnType,
    DatasetVersion,
    MetricAdjustment,
    MetricDefinition,
    Filter,
    PeriodSpec,
    aggregate_output_columns,
    aggregation_alias,
    comparison_sql_columns,
    period_column,
    PERIOD_A_SUFFIX,
    PERIOD_B_SUFFIX,
)

TABLE = "data"

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_AGG_SQL = {
    "sum": "SUM",
    "mean": "AVG",
    "median": "MEDIAN",
    "min": "MIN",
    "max": "MAX",
    "stddev": "STDDEV_SAMP",
}

_TIME_GRAINS = {"day", "week", "month", "quarter", "year"}


@dataclass
class CompiledQuery:
    sql: str
    params: list[Any]
    output_columns: list[str]
    operation: str
    filters_applied: list[str] = field(default_factory=list)


def plan_hash(plan: AnalysisPlan) -> str:
    """Stable hash over the semantic content of a plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


class _Scope:
    """Maps plan column ids to quoted source identifiers."""

    def __init__(self, dv: DatasetVersion, metric: MetricDefinition | None = None) -> None:
        self.metric = metric
        self.names = {c.id: c.name for c in dv.columns}
        self.types = {c.id: c.dtype for c in dv.columns}

    def source(self, column_id: str) -> str:
        """Quoted source column name for a validated column id."""
        name = self.names.get(column_id)
        if name is None:
            raise PlanValidationError(
                f"Column id '{column_id}' is not part of dataset version schema."
            )
        return '"' + name.replace('"', '""') + '"'

    def _term_expr(self, base_col: str, adjustments: list[MetricAdjustment]) -> str:
        parts = [self.source(base_col)]
        for term in adjustments:
            op = "+" if term.operation == "add" else "-"
            parts.extend([op, f"COALESCE({self.source(term.column)}, 0)"])
        return "(" + " ".join(parts) + ")"

    def measure(self, cid: str) -> str:
        if self.metric is None or cid != self.metric.id:
            return self.source(cid)
        return self._term_expr(self.metric.base_column, self.metric.adjustments)

    def denominator(self) -> str:
        if self.metric is None or not self.metric.denominator_column:
            raise PlanValidationError("Ratio metric denominator column is missing.")
        return self._term_expr(self.metric.denominator_column, self.metric.denominator_adjustments)

    def alias(self, name: str) -> str:
        if not _SAFE_IDENT_RE.match(name):
            raise PlanValidationError(f"Unsafe output alias '{name}'.")
        return f'"{name}"'

    def dtype(self, column_id: str) -> ColumnType | None:
        return self.types.get(column_id)

    def is_temporal(self, column_id: str) -> bool:
        return self.types.get(column_id) in TEMPORAL_TYPES


def _temporal_cast(dtype: ColumnType | None) -> str:
    return "TIMESTAMP" if dtype is ColumnType.DATETIME else "DATE"


def _filter_sql(f: Filter, scope: _Scope, params: list[Any]) -> str:
    col = scope.source(f.column)
    dtype = scope.dtype(f.column)

    if f.op == "is_null":
        return f"{col} IS NULL"
    if f.op == "not_null":
        return f"{col} IS NOT NULL"
    if f.op in {"in", "not_in"}:
        values = f.values or []
        if not values:
            raise PlanValidationError(f"Filter '{f.op}' on '{f.column}' has no values.")
        placeholders = ", ".join("?" for _ in values)
        params.extend(values)
        keyword = "IN" if f.op == "in" else "NOT IN"
        return f"{col} {keyword} ({placeholders})"
    if f.op == "between":
        values = f.values or []
        if len(values) != 2:
            raise PlanValidationError(f"Filter 'between' on '{f.column}' needs two values.")
        params.extend(values)
        return f"{col} BETWEEN ? AND ?"
    if f.op == "contains":
        params.append(f"%{f.value}%")
        return f"{col} ILIKE ?"

    # scalar comparisons; cast bound values for temporal columns
    params.append(f.value)
    if dtype in TEMPORAL_TYPES:
        return f"{col} {f.op} CAST(? AS {_temporal_cast(dtype)})"
    return f"{col} {f.op} ?"


def _where_clause(filters: list[Filter], scope: _Scope) -> tuple[str, list[Any], list[str]]:
    if not filters:
        return "", [], []
    params: list[Any] = []
    parts: list[str] = []
    described: list[str] = []
    for f in filters:
        parts.append(_filter_sql(f, scope, params))
        name = scope.names.get(f.column, f.column)
        if f.op in {"in", "not_in"}:
            described.append(f"{name} {'in' if f.op == 'in' else 'not in'} {f.values}")
        elif f.op == "between":
            described.append(f"{name} between {f.values[0]} and {f.values[1]}")
        elif f.op in {"is_null", "not_null"}:
            described.append(f"{name} is {'null' if f.op == 'is_null' else 'not null'}")
        elif f.op == "contains":
            described.append(f"{name} contains '{f.value}'")
        else:
            described.append(f"{name} {f.op} {f.value}")
    return " AND ".join(parts), params, described


def _aggregate_expr(agg: Aggregation, scope: _Scope) -> str:
    if scope.metric is not None and agg.column == scope.metric.id and scope.metric.kind == "ratio":
        num = scope.measure(agg.column)
        den = scope.denominator()
        scale = f" * {scope.metric.scale:g}" if scope.metric.scale != 1.0 else ""
        return f"(CAST(SUM({num}) AS DOUBLE) / NULLIF(SUM({den}), 0){scale})"
    column = scope.measure(agg.column)
    if agg.func == "count":
        return f"COUNT({column})"
    if agg.func == "count_distinct":
        return f"COUNT(DISTINCT {column})"
    func = _AGG_SQL.get(agg.func)
    if func is None:
        raise PlanValidationError(f"Unsupported aggregation function '{agg.func}'.")
    return f"{func}({column})"


def _period_expr(
    agg: Aggregation, cond: str, scope: _Scope, cond_den: str | None = None
) -> str:
    if scope.metric is not None and agg.column == scope.metric.id and scope.metric.kind == "ratio":
        num = scope.measure(agg.column)
        den = scope.denominator()
        den_cond = cond_den if cond_den is not None else cond
        scale = f" * {scope.metric.scale:g}" if scope.metric.scale != 1.0 else ""
        return (
            f"(CAST(SUM(CASE WHEN {cond} THEN {num} END) AS DOUBLE) / "
            f"NULLIF(SUM(CASE WHEN {den_cond} THEN {den} END), 0){scale})"
        )
    column = scope.measure(agg.column)
    if agg.func == "count":
        return f"COUNT(CASE WHEN {cond} THEN 1 END)"
    if agg.func == "count_distinct":
        return f"COUNT(DISTINCT CASE WHEN {cond} THEN {column} END)"
    func = _AGG_SQL.get(agg.func)
    if func is None:
        raise PlanValidationError(f"Unsupported aggregation function '{agg.func}'.")
    return f"{func}(CASE WHEN {cond} THEN {column} END)"


def _period_condition(
    temporal_sql: str, spec: PeriodSpec, params: list[Any]
) -> str:
    """Inclusive day-granular window, expressed on the CAST-to-DATE value."""
    parts: list[str] = []
    if spec.start:
        parts.append(f"CAST({temporal_sql} AS DATE) >= CAST(? AS DATE)")
        params.append(spec.start)
    if spec.end:
        parts.append(f"CAST({temporal_sql} AS DATE) <= CAST(? AS DATE)")
        params.append(spec.end)
    return " AND ".join(parts) if parts else "TRUE"


def _group_by_clause(group_exprs: list[str]) -> str:
    if not group_exprs:
        return ""
    return " GROUP BY " + ", ".join(str(i + 1) for i in range(len(group_exprs)))


def _order_by_clause(
    sorts: list, scope: _Scope, limit_present: bool, operation: str
) -> str:
    if sorts:
        terms = ", ".join(
            f"{scope.alias(s.column)} {'DESC' if s.direction == 'desc' else 'ASC'}" for s in sorts
        )
        return f" ORDER BY {terms}"
    if limit_present and operation == "aggregate":
        # A bounded result must be deterministic even without an explicit sort.
        return " ORDER BY 1 ASC"
    return ""


def _compile_aggregate(
    plan: AnalysisPlan, scope: _Scope, settings: Settings
) -> CompiledQuery:
    select_terms: list[str] = []
    group_exprs: list[str] = []

    for gid in plan.group_by:
        grain = plan.time_grain if scope.is_temporal(gid) else None
        if grain is None:
            expr = scope.source(gid)
        else:
            if grain not in _TIME_GRAINS:
                raise PlanValidationError(f"Unsupported time grain '{grain}'.")
            expr = f"DATE_TRUNC('{grain}', {scope.source(gid)})"
        group_exprs.append(expr)
        select_terms.append(f"{expr} AS {scope.alias(gid)}")

    for agg in plan.aggregations:
        select_terms.append(
            f"{_aggregate_expr(agg, scope)} AS {scope.alias(aggregation_alias(agg))}"
        )

    where_sql, where_params, described = _where_clause(plan.filters, scope)
    limit = plan.limit if plan.limit is not None else settings.default_limit

    sql = f"SELECT {', '.join(select_terms)} FROM {TABLE}"
    if where_sql:
        sql += f" WHERE {where_sql}"
    sql += _group_by_clause(group_exprs)
    sql += _order_by_clause(plan.sort, scope, True, plan.operation)
    sql += " LIMIT ?"

    return CompiledQuery(
        sql=sql,
        params=[*where_params, limit],
        output_columns=aggregate_output_columns(plan),
        operation=plan.operation,
        filters_applied=described,
    )


def _compile_compare_periods(
    plan: AnalysisPlan, scope: _Scope, settings: Settings
) -> CompiledQuery:
    cp = plan.comparison_period
    if cp is None:  # validator guarantees this, defensive
        raise PlanValidationError("compare_periods plan is missing comparison_period.")

    temporal_sql = scope.source(cp.temporal_column)
    select_terms: list[str] = []
    select_params: list[Any] = []

    for gid in cp.group_by:
        select_terms.append(f"{scope.source(gid)} AS {scope.alias(gid)}")

    for agg in cp.metric_aggregations:
        for spec, suffix in ((cp.period_a, PERIOD_A_SUFFIX), (cp.period_b, PERIOD_B_SUFFIX)):
            cond = _period_condition(temporal_sql, spec, select_params)
            is_ratio = scope.metric is not None and agg.column == scope.metric.id and scope.metric.kind == "ratio"
            cond_den = _period_condition(temporal_sql, spec, select_params) if is_ratio else None
            select_terms.append(
                f"{_period_expr(agg, cond, scope, cond_den)} AS "
                f"{scope.alias(period_column(agg, suffix))}"
            )

    where_sql, where_params, described = _where_clause(plan.filters, scope)

    sql = f"SELECT {', '.join(select_terms)} FROM {TABLE}"
    if where_sql:
        sql += f" WHERE {where_sql}"
    group_exprs = [scope.source(gid) for gid in cp.group_by]
    sql += _group_by_clause(group_exprs)
    # Rank in SQL only to bound the row set; the service re-ranks after deriving
    # changes so the user-visible order reflects the computed deltas.
    if cp.group_by and cp.metric_aggregations:
        sql += f" ORDER BY {scope.alias(period_column(cp.metric_aggregations[0], PERIOD_A_SUFFIX))} DESC"
    sql += " LIMIT ?"

    return CompiledQuery(
        sql=sql,
        # SELECT-clause placeholders appear before WHERE placeholders in the text.
        params=[*select_params, *where_params, settings.max_limit],
        output_columns=comparison_sql_columns(plan),
        operation=plan.operation,
        filters_applied=described,
    )


def _compile_distribution(
    plan: AnalysisPlan, scope: _Scope, settings: Settings
) -> CompiledQuery:
    column_sql = scope.source(plan.target_columns[0])
    bins = plan.histogram_bins or settings.default_histogram_bins

    where_sql, where_params, described = _where_clause(plan.filters, scope)
    inner_where = f"{where_sql} AND " if where_sql else "WHERE "

    sql = (
        f"WITH src AS (SELECT {column_sql} AS value FROM {TABLE} "
        f"{inner_where}{column_sql} IS NOT NULL), "
        "bounds AS (SELECT MIN(value) AS lo, MAX(value) AS hi FROM src) "
        "SELECT "
        "COALESCE(LEAST(CAST(FLOOR((value - lo) / NULLIF((hi - lo) / ?, 0)) AS INTEGER), ?), 0) "
        "AS bin_index, "
        "MIN(value) AS bin_start, MAX(value) AS bin_end, COUNT(*) AS count "
        "FROM src, bounds GROUP BY 1 ORDER BY 1"
    )
    return CompiledQuery(
        sql=sql,
        params=[*where_params, bins, bins - 1],
        output_columns=["bin_index", "bin_start", "bin_end", "count"],
        operation=plan.operation,
        filters_applied=described,
    )


def _compile_describe(
    plan: AnalysisPlan, scope: _Scope, settings: Settings
) -> CompiledQuery:
    targets = list(plan.target_columns)
    if not targets:
        raise PlanValidationError("describe plan is missing target columns.")

    where_sql, where_params, described = _where_clause(plan.filters, scope)
    cte_where = f" WHERE {where_sql}" if where_sql else ""

    branches: list[str] = []
    name_params: list[Any] = []
    for cid in targets:
        column_sql = scope.source(cid)
        name_params.append(scope.names.get(cid, cid))
        branches.append(
            "SELECT ? AS column_name, "
            f"COUNT({column_sql}) AS non_null_count, "
            f"COUNT(*) - COUNT({column_sql}) AS null_count, "
            f"AVG({column_sql}) AS mean, MEDIAN({column_sql}) AS median, "
            f"STDDEV_SAMP({column_sql}) AS stddev, MIN({column_sql}) AS min, "
            f"MAX({column_sql}) AS max "
            "FROM src"
        )

    sql = (
        f"WITH src AS (SELECT * FROM {TABLE}{cte_where}) "
        + " UNION ALL ".join(branches)
    )
    return CompiledQuery(
        sql=sql,
        params=[*where_params, *name_params],
        output_columns=[
            "column_name",
            "non_null_count",
            "null_count",
            "mean",
            "median",
            "stddev",
            "min",
            "max",
        ],
        operation=plan.operation,
        filters_applied=described,
    )


_COMPILERS = {
    "aggregate": _compile_aggregate,
    "compare_periods": _compile_compare_periods,
    "distribution": _compile_distribution,
    "describe": _compile_describe,
}


def compile_plan(plan: AnalysisPlan, dv: DatasetVersion, settings: Settings) -> CompiledQuery:
    """Compile a validated plan into a bounded, parameterized query."""
    if plan.dataset_version != dv.id:
        raise PlanValidationError(
            f"Plan targets '{plan.dataset_version}' but '{dv.id}' was provided."
        )
    compiler = _COMPILERS.get(plan.operation)
    if compiler is None:
        raise PlanValidationError(f"Unsupported operation '{plan.operation}'.")
    return compiler(plan, _Scope(dv, plan.metric), settings)
