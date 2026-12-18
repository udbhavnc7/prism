"""Independent plan validation.

This module is intentionally separate from the planner and from the compiler.
A plan is only executed when this validator reports zero errors, so a buggy or
adversarial planner cannot cause an invalid plan to run. Every issue carries a
stable code so the API and the UI can react to it.
"""

from __future__ import annotations

from datetime import date, datetime

from .metrics import binding_issues
from .config import Settings
from .schemas import (
    NUMERIC_TYPES,
    TEMPORAL_TYPES,
    Aggregation,
    AnalysisPlan,
    ColumnRole,
    ColumnType,
    DatasetVersion,
    Filter,
    ValidationIssue,
    aggregate_output_columns,
    comparison_output_columns,
)

# Aggregations that only make sense over numeric (or temporal) values.
NUMERIC_ONLY_FUNCS = {"sum", "mean", "median", "stddev"}
ORDERED_FUNCS = NUMERIC_ONLY_FUNCS | {"min", "max"}

COMPARISON_OPS = {">", ">=", "<", "<=", "between"}
SET_OPS = {"in", "not_in"}
NULL_OPS = {"is_null", "not_null"}
TEXT_OPS = {"contains"}
EQUALITY_OPS = {"=", "!="}

DESCRIBE_COLUMNS = [
    "column_name",
    "non_null_count",
    "null_count",
    "mean",
    "median",
    "stddev",
    "min",
    "max",
]
DISTRIBUTION_COLUMNS = ["bin_index", "bin_start", "bin_end", "count"]


class _Issues:
    def __init__(self) -> None:
        self.items: list[ValidationIssue] = []

    def error(self, code: str, message: str, location: str | None = None) -> None:
        self.items.append(
            ValidationIssue(severity="error", code=code, message=message, location=location)
        )

    def warn(self, code: str, message: str, location: str | None = None) -> None:
        self.items.append(
            ValidationIssue(severity="warning", code=code, message=message, location=location)
        )


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def _check_columns_known(
    ids: list[str], dv: DatasetVersion, issues: _Issues, location: str
) -> list[str]:
    known = []
    for cid in ids:
        if dv.column(cid) is None:
            issues.error(
                "UNKNOWN_COLUMN",
                f"Column '{cid}' does not exist in dataset version {dv.id}.",
                location,
            )
        else:
            known.append(cid)
    return known


def _check_aggregation(
    agg: Aggregation, dv: DatasetVersion, issues: _Issues, location: str
) -> None:
    column = dv.column(agg.column)
    if column is None:
        issues.error(
            "UNKNOWN_COLUMN", f"Column '{agg.column}' does not exist.", location
        )
        return
    if agg.func in NUMERIC_ONLY_FUNCS and column.dtype not in NUMERIC_TYPES:
        issues.error(
            "TYPE_MISMATCH",
            f"{agg.func.upper()} requires a numeric column; "
            f"'{column.name}' is {column.dtype.value}.",
            location,
        )
    if agg.func in {"min", "max"} and column.dtype not in NUMERIC_TYPES | TEMPORAL_TYPES:
        issues.error(
            "TYPE_MISMATCH",
            f"{agg.func.upper()} requires a numeric or date column; "
            f"'{column.name}' is {column.dtype.value}.",
            location,
        )
    if agg.alias and not agg.alias.replace("_", "").isalnum():
        issues.error(
            "INVALID_ALIAS",
            f"Alias '{agg.alias}' must be alphanumeric with underscores.",
            location,
        )


def _check_filter(f: Filter, dv: DatasetVersion, issues: _Issues, idx: int) -> None:
    location = f"filters[{idx}]"
    column = dv.column(f.column)
    if column is None:
        issues.error("UNKNOWN_COLUMN", f"Column '{f.column}' does not exist.", location)
        return

    is_temporal = column.dtype in TEMPORAL_TYPES
    is_numeric = column.dtype in NUMERIC_TYPES

    if f.op in NULL_OPS:
        return
    if f.op in SET_OPS:
        if not f.values:
            issues.error(
                "MISSING_VALUES", f"Filter '{f.op}' requires a non-empty 'values' list.", location
            )
        return
    if f.op == "between":
        if not f.values or len(f.values) != 2:
            issues.error(
                "MISSING_VALUES", "Filter 'between' requires exactly two values.", location
            )
            return
        if not (is_numeric or is_temporal):
            issues.error(
                "TYPE_MISMATCH",
                f"'between' requires a numeric or date column; '{column.name}' is "
                f"{column.dtype.value}.",
                location,
            )
        return
    if f.op in TEXT_OPS:
        if column.dtype is not ColumnType.STRING:
            issues.error(
                "TYPE_MISMATCH",
                f"'contains' requires a text column; '{column.name}' is {column.dtype.value}.",
                location,
            )
        if f.value is None:
            issues.error("MISSING_VALUES", "Filter 'contains' requires a value.", location)
        return
    if f.op in COMPARISON_OPS:
        if not (is_numeric or is_temporal):
            issues.error(
                "TYPE_MISMATCH",
                f"Operator '{f.op}' requires a numeric or date column; "
                f"'{column.name}' is {column.dtype.value}.",
                location,
            )
        if f.value is None:
            issues.error("MISSING_VALUES", f"Filter '{f.op}' requires a value.", location)
        return
    if f.op in EQUALITY_OPS:
        if f.value is None:
            issues.error("MISSING_VALUES", f"Filter '{f.op}' requires a value.", location)
        return
    issues.error("UNKNOWN_OPERATOR", f"Unsupported filter operator '{f.op}'.", location)


def estimate_output_cardinality(plan: AnalysisPlan, dv: DatasetVersion) -> int | None:
    """Conservative upper bound on grouped rows, or None when unknown."""
    groups = plan.comparison_period.group_by if plan.comparison_period else plan.group_by
    if not groups:
        return 1
    total = 1
    for cid in groups:
        column = dv.column(cid)
        if column is None or column.distinct_count is None:
            return None
        total *= max(1, column.distinct_count)
    return total


def validate_plan(
    plan: AnalysisPlan, dv: DatasetVersion, settings: Settings
) -> list[ValidationIssue]:
    """Return all validation issues for `plan`. Execution requires zero errors."""
    issues = _Issues()

    if metric := plan.metric:
        issues.items.extend(binding_issues(metric, dv))
        cp = plan.comparison_period
        aggregates = cp.metric_aggregations if cp and plan.operation == "compare_periods" else plan.aggregations
        expected_func = metric.expected_aggregation()
        if (plan.operation not in {"aggregate", "compare_periods"} or len(aggregates) != 1
                or aggregates[0].column != metric.id or aggregates[0].func != expected_func):
            issues.error(
                "METRIC_AGGREGATION",
                f"Use the saved metric's {expected_func.upper()} aggregation without changing its formula.",
            )
        group_ids = plan.group_by + (cp.group_by if cp else [])
        if metric.id in group_ids + plan.target_columns or any(f.column == metric.id for f in plan.filters):
            issues.error("METRIC_SCOPE", "Use dataset columns for filters and grouping.")
        if metric.date_column and cp and cp.temporal_column != metric.date_column:
            issues.error("METRIC_DATE", "The comparison must use the metric's reporting date.")
        if metric.date_column and plan.time_grain and any(
                dv.column(cid) and dv.column(cid).is_temporal and cid != metric.date_column for cid in group_ids):
            issues.error("METRIC_DATE", "Time buckets must use the metric's reporting date.")
        dv = dv.model_copy(update={"columns": [*dv.columns, metric.measure()]})

    if plan.dataset_version != dv.id:
        issues.error(
            "DATASET_MISMATCH",
            f"Plan targets dataset version '{plan.dataset_version}' but "
            f"'{dv.id}' was requested.",
            location="dataset_version",
        )

    for idx, f in enumerate(plan.filters):
        _check_filter(f, dv, issues, idx)

    if plan.operation == "aggregate":
        _validate_aggregate(plan, dv, issues, settings)
    elif plan.operation == "compare_periods":
        _validate_compare_periods(plan, dv, issues, settings)
    elif plan.operation == "distribution":
        _validate_distribution(plan, dv, issues, settings)
    elif plan.operation == "describe":
        _validate_describe(plan, dv, issues, settings)

    _validate_limit(plan, settings, issues)
    _validate_sort(plan, issues)
    _validate_cardinality(plan, dv, settings, issues)
    return issues.items


def _validate_aggregate(
    plan: AnalysisPlan, dv: DatasetVersion, issues: _Issues, settings: Settings
) -> None:
    if not plan.aggregations:
        issues.error(
            "NO_AGGREGATION",
            "Operation 'aggregate' requires at least one aggregation.",
            location="aggregations",
        )
    _check_columns_known(plan.group_by, dv, issues, "group_by")
    for idx, agg in enumerate(plan.aggregations):
        _check_aggregation(agg, dv, issues, f"aggregations[{idx}]")

    if plan.time_grain is not None:
        temporal_groups = [
            g for g in plan.group_by if (c := dv.column(g)) and c.dtype in TEMPORAL_TYPES
        ]
        if not temporal_groups:
            issues.error(
                "TIME_GRAIN_WITHOUT_TEMPORAL_GROUP",
                "time_grain requires a date/datetime column in group_by.",
                location="time_grain",
            )
        elif len(temporal_groups) > 1:
            issues.warn(
                "MULTIPLE_TEMPORAL_GROUPS",
                "time_grain is applied to every date column in group_by.",
                location="time_grain",
            )
    for gid in plan.group_by:
        column = dv.column(gid)
        if column and column.role is ColumnRole.IDENTIFIER:
            issues.warn(
                "GROUP_BY_IDENTIFIER",
                f"Grouping by identifier '{column.name}' produces one row per entity.",
                location="group_by",
            )
    if plan.target_columns:
        issues.warn(
            "TARGET_COLUMNS_IGNORED",
            "target_columns is ignored for operation 'aggregate'.",
            location="target_columns",
        )


def _validate_compare_periods(
    plan: AnalysisPlan, dv: DatasetVersion, issues: _Issues, settings: Settings
) -> None:
    cp = plan.comparison_period
    if cp is None:
        issues.error(
            "MISSING_COMPARISON",
            "Operation 'compare_periods' requires 'comparison_period'.",
            location="comparison_period",
        )
        return

    temporal = dv.column(cp.temporal_column)
    if temporal is None:
        issues.error(
            "UNKNOWN_COLUMN",
            f"Temporal column '{cp.temporal_column}' does not exist.",
            location="comparison_period.temporal_column",
        )
    elif temporal.dtype not in TEMPORAL_TYPES:
        issues.error(
            "TYPE_MISMATCH",
            f"Column '{temporal.name}' is {temporal.dtype.value}; a date/datetime column "
            "is required for period comparison.",
            location="comparison_period.temporal_column",
        )

    _check_columns_known(cp.group_by, dv, issues, "comparison_period.group_by")
    if not cp.metric_aggregations:
        issues.error(
            "NO_AGGREGATION",
            "Period comparison requires at least one metric aggregation.",
            location="comparison_period.metric_aggregations",
        )
    for idx, agg in enumerate(cp.metric_aggregations):
        _check_aggregation(agg, dv, issues, f"comparison_period.metric_aggregations[{idx}]")

    if plan.group_by and set(plan.group_by) != set(cp.group_by):
        issues.warn(
            "GROUP_BY_MISMATCH",
            "plan.group_by differs from comparison_period.group_by; the comparison "
            "period grouping is used.",
            location="group_by",
        )

    windows = {}
    for label, spec in (("period_a", cp.period_a), ("period_b", cp.period_b)):
        start = _parse_date(spec.start)
        end = _parse_date(spec.end)
        if start is None and end is None:
            issues.error(
                "EMPTY_PERIOD",
                f"{label} needs a start and/or end date.",
                location=f"comparison_period.{label}",
            )
            continue
        if start is not None and end is not None and start > end:
            issues.error(
                "INVALID_PERIOD",
                f"{label} start {start} is after end {end}.",
                location=f"comparison_period.{label}",
            )
            continue
        if spec.start and start is None:
            issues.error(
                "UNPARSABLE_DATE",
                f"{label} start '{spec.start}' is not a valid date.",
                location=f"comparison_period.{label}.start",
            )
        if spec.end and end is None:
            issues.error(
                "UNPARSABLE_DATE",
                f"{label} end '{spec.end}' is not a valid date.",
                location=f"comparison_period.{label}.end",
            )
        windows[label] = (start, end)

    if len(windows) == 2:
        (a_start, a_end), (b_start, b_end) = windows["period_a"], windows["period_b"]
        if a_start and a_end and b_start and b_end:
            if max(a_start, b_start) <= min(a_end, b_end):
                issues.warn(
                    "OVERLAPPING_PERIODS",
                    f"Periods A ({a_start}..{a_end}) and B ({b_start}..{b_end}) overlap; "
                    "the comparison double-counts overlapping rows.",
                    location="comparison_period",
                )

    if temporal is not None and cp.metric_aggregations:
        metric_ids = {a.column for a in cp.metric_aggregations}
        if cp.temporal_column in metric_ids:
            issues.warn(
                "PERIOD_METRIC_IS_TEMPORAL",
                "A metric aggregation targets the period column itself.",
                location="comparison_period.metric_aggregations",
            )


def _validate_distribution(
    plan: AnalysisPlan, dv: DatasetVersion, issues: _Issues, settings: Settings
) -> None:
    if len(plan.target_columns) != 1:
        issues.error(
            "TARGET_COLUMN_COUNT",
            "Operation 'distribution' requires exactly one column in target_columns.",
            location="target_columns",
        )
        return
    if plan.group_by:
        issues.warn(
            "GROUP_BY_IGNORED",
            "group_by is ignored for operation 'distribution'.",
            location="group_by",
        )
    if plan.aggregations:
        issues.warn(
            "AGGREGATIONS_IGNORED",
            "aggregations is ignored for operation 'distribution'.",
            location="aggregations",
        )
    column = dv.column(plan.target_columns[0])
    if column is None:
        issues.error(
            "UNKNOWN_COLUMN",
            f"Column '{plan.target_columns[0]}' does not exist.",
            location="target_columns",
        )
        return
    if column.dtype not in NUMERIC_TYPES:
        issues.error(
            "TYPE_MISMATCH",
            f"Distribution requires a numeric column; '{column.name}' is "
            f"{column.dtype.value}.",
            location="target_columns",
        )
    if plan.histogram_bins is not None and not (
        2 <= plan.histogram_bins <= settings.max_histogram_bins
    ):
        issues.error(
            "INVALID_BINS",
            f"histogram_bins must be between 2 and {settings.max_histogram_bins}.",
            location="histogram_bins",
        )


def _validate_describe(
    plan: AnalysisPlan, dv: DatasetVersion, issues: _Issues, settings: Settings
) -> None:
    if plan.target_columns:
        _check_columns_known(plan.target_columns, dv, issues, "target_columns")
        for cid in plan.target_columns:
            column = dv.column(cid)
            if column and column.dtype not in NUMERIC_TYPES:
                issues.error(
                    "TYPE_MISMATCH",
                    f"Describe requires numeric columns; '{column.name}' is "
                    f"{column.dtype.value}.",
                    location="target_columns",
                )
    else:
        measures = [c for c in dv.columns if c.role is ColumnRole.MEASURE]
        if not measures:
            issues.error(
                "NO_TARGET_COLUMNS",
                "No numeric measure columns available to describe.",
                location="target_columns",
            )
    if plan.group_by:
        issues.warn(
            "GROUP_BY_IGNORED", "group_by is ignored for operation 'describe'.", "group_by"
        )


def _validate_limit(plan: AnalysisPlan, settings: Settings, issues: _Issues) -> None:
    if plan.limit is None:
        if plan.operation in {"aggregate", "compare_periods"}:
            issues.warn(
                "NO_LIMIT",
                f"No limit specified; defaulting to {settings.default_limit} rows.",
                location="limit",
            )
        return
    if plan.limit < 1:
        issues.error("INVALID_LIMIT", "limit must be >= 1.", location="limit")
    elif plan.limit > settings.max_limit:
        issues.error(
            "INVALID_LIMIT",
            f"limit {plan.limit} exceeds the maximum of {settings.max_limit}.",
            location="limit",
        )


def _validate_sort(plan: AnalysisPlan, issues: _Issues) -> None:
    if plan.operation == "aggregate":
        allowed = set(aggregate_output_columns(plan))
    elif plan.operation == "compare_periods":
        allowed = set(comparison_output_columns(plan))
    elif plan.operation == "distribution":
        allowed = set(DISTRIBUTION_COLUMNS)
    else:
        allowed = set()

    if plan.sort and not allowed:
        issues.warn(
            "SORT_IGNORED", f"sort is ignored for operation '{plan.operation}'.", "sort"
        )
        return
    for idx, s in enumerate(plan.sort):
        if s.column not in allowed:
            issues.error(
                "SORT_COLUMN_NOT_IN_OUTPUT",
                f"Cannot sort by '{s.column}'. Available: {', '.join(sorted(allowed))}.",
                f"sort[{idx}]",
            )
    if plan.operation in {"aggregate", "compare_periods"} and plan.limit and not plan.sort:
        issues.warn(
            "LIMIT_WITHOUT_SORT",
            "A limit without an explicit sort makes truncation arbitrary.",
            "sort",
        )


def _validate_cardinality(
    plan: AnalysisPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    if plan.operation not in {"aggregate", "compare_periods"}:
        return
    estimate = estimate_output_cardinality(plan, dv)
    if estimate is None:
        return
    if estimate > settings.max_output_cardinality:
        issues.error(
            "CARDINALITY_TOO_HIGH",
            f"Grouping could produce about {estimate:,} rows, above the "
            f"{settings.max_output_cardinality:,} bound. Add filters or aggregate further.",
            "group_by",
        )
    elif estimate > settings.max_limit:
        issues.warn(
            "HIGH_CARDINALITY",
            f"Grouping could produce about {estimate:,} rows; results will be truncated "
            "to the limit.",
            "group_by",
        )
