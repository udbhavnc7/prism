"""Chart selection.

Which chart to draw is a rule over semantic intent, cardinality and data type -
not a free choice by a language model. Every decision records its inputs in the
rationale so the choice itself is auditable.
"""

from __future__ import annotations

from .schemas import (
    AnalysisPlan,
    ChartSpec,
    ColumnRole,
    DatasetVersion,
    PERIOD_A_SUFFIX,
    PERIOD_B_SUFFIX,
    DELTA_SUFFIX,
    aggregation_alias,
    period_column,
)

MAX_BAR_CATEGORIES = 30

_OP_TYPES = {
    "aggregate": {"auto", "bar", "line", "scatter", "table"},
    "compare_periods": {"auto", "bar", "line", "table"},
    "distribution": {"auto", "histogram", "table"},
    "describe": {"auto", "table"},
}


def _role(dv: DatasetVersion, column_id: str) -> ColumnRole | None:
    column = dv.column(column_id)
    return column.role if column else None


def _name(dv: DatasetVersion, column_id: str) -> str:
    column = dv.column(column_id)
    return column.name if column else column_id


def _temporal_ids(dv: DatasetVersion, ids: list[str]) -> list[str]:
    return [c for c in ids if _role(dv, c) is ColumnRole.TEMPORAL]


def _measure_ids(dv: DatasetVersion, ids: list[str]) -> list[str]:
    return [c for c in ids if _role(dv, c) is ColumnRole.MEASURE]


def _series_for(dv: DatasetVersion, group_by: list[str]) -> str | None:
    """Second grouping column becomes the series when there are exactly two."""
    dims = [g for g in group_by if _role(dv, g) is not ColumnRole.TEMPORAL]
    return dims[1] if len(dims) == 2 else None


def _apply_hint(kind: str, hint: str, rationale: str, operation: str) -> tuple[str, str]:
    if hint == "auto" or hint == kind:
        return kind, rationale
    if hint not in _OP_TYPES.get(operation, {"auto"}):
        return kind, rationale + f" Requested '{hint}' is not applicable here."
    return hint, rationale + f" Overridden to '{hint}' by an explicit chart hint."


def _aggregate_chart(
    plan: AnalysisPlan, dv: DatasetVersion, row_count: int
) -> tuple[str, str | None, list[str], str | None, str]:
    group_by = plan.group_by
    agg_aliases = [aggregation_alias(a) for a in plan.aggregations]

    if not group_by:
        return (
            "table",
            None,
            agg_aliases,
            None,
            "A single aggregated row is read directly rather than plotted.",
        )

    temporal = _temporal_ids(dv, group_by)
    if temporal:
        grain = f" ({plan.time_grain})" if plan.time_grain else ""
        return (
            "line",
            group_by[0],
            agg_aliases,
            _series_for(dv, group_by),
            f"'{_name(dv, temporal[0])}' is temporal{grain}, so the intent is change over "
            "time; a line chart preserves the ordering.",
        )

    measures = _measure_ids(dv, group_by)
    if len(plan.aggregations) >= 2 and (measures or plan.chart_hint == "scatter"):
        x_col = measures[0] if measures else agg_aliases[0]
        y_cols = agg_aliases[:2] if measures else [agg_aliases[1]]
        return (
            "scatter",
            x_col,
            y_cols,
            None,
            "Two metrics are aggregated, so the relationship between them is the "
            "question; a scatter plot shows it directly.",
        )

    if row_count <= MAX_BAR_CATEGORIES:
        return (
            "bar",
            group_by[0],
            agg_aliases,
            _series_for(dv, group_by),
            f"'{_name(dv, group_by[0])}' is categorical with {row_count} distinct values, "
            "which compares cleanly as bars.",
        )

    return (
        "table",
        None,
        group_by + agg_aliases,
        None,
        f"{row_count} categories exceed the {MAX_BAR_CATEGORIES}-category bar limit; "
        "a table stays readable.",
    )


def _compare_chart(
    plan: AnalysisPlan, dv: DatasetVersion, row_count: int
) -> tuple[str, str | None, list[str], str | None, str]:
    cp = plan.comparison_period
    assert cp is not None
    delta_cols = [period_column(a, DELTA_SUFFIX) for a in cp.metric_aggregations]
    label_a = cp.period_a.label or cp.period_a.start or "period A"
    label_b = cp.period_b.label or cp.period_b.end or "period B"

    if not cp.group_by:
        return (
            "table",
            None,
            delta_cols,
            None,
            "A single group reduces to one change value, read as a table.",
        )

    temporal = _temporal_ids(dv, cp.group_by)
    if temporal:
        return (
            "line",
            cp.group_by[0],
            delta_cols,
            None,
            f"'{_name(dv, temporal[0])}' is temporal, so the change between {label_a} and "
            f"{label_b} is plotted over time.",
        )

    if row_count <= MAX_BAR_CATEGORIES:
        return (
            "bar",
            cp.group_by[0],
            delta_cols,
            _series_for(dv, cp.group_by),
            f"Comparing {label_a} with {label_b} across {row_count} "
            f"'{_name(dv, cp.group_by[0])}' categories is a category comparison.",
        )

    return (
        "table",
        None,
        cp.group_by + delta_cols,
        None,
        f"{row_count} categories exceed the {MAX_BAR_CATEGORIES}-category bar limit; a "
        "table is used so no change is hidden by overplotting.",
    )


def select_chart(
    plan: AnalysisPlan,
    dv: DatasetVersion,
    columns: list[str],
    row_count: int,
) -> ChartSpec:
    """Choose a chart for an executed result, with a rationale for the choice."""
    if plan.operation == "aggregate":
        kind, x, y, series, rationale = _aggregate_chart(plan, dv, row_count)
    elif plan.operation == "compare_periods":
        kind, x, y, series, rationale = _compare_chart(plan, dv, row_count)
    elif plan.operation == "distribution":
        target = plan.target_columns[0] if plan.target_columns else "value"
        kind, x, y, series, rationale = (
            "histogram",
            "bin_start",
            ["count"],
            None,
            f"'{_name(dv, target)}' is numeric and the question is its shape, so the "
            "values are binned into a histogram.",
        )
    else:
        kind, x, y, series, rationale = (
            "table",
            None,
            columns,
            None,
            "Summary statistics span several measures with different units, which a "
            "single axis cannot represent.",
        )

    kind, rationale = _apply_hint(kind, plan.chart_hint, rationale, plan.operation)

    if kind == "table":
        x, series = None, None
        y = [c for c in (y or columns) if c in columns]

    title = plan.description or _default_title(plan, dv)
    return ChartSpec(type=kind, x=x, y=y, series=series, title=title, rationale=rationale)


def _default_title(plan: AnalysisPlan, dv: DatasetVersion) -> str:
    if plan.operation == "aggregate":
        aggs = ", ".join(aggregation_alias(a) for a in plan.aggregations)
        groups = ", ".join(_name(dv, g) for g in plan.group_by)
        return f"{aggs} by {groups}" if groups else aggs
    if plan.operation == "compare_periods":
        cp = plan.comparison_period
        assert cp is not None
        aggs = ", ".join(aggregation_alias(a) for a in cp.metric_aggregations)
        label_a = cp.period_a.label or cp.period_a.start or "period A"
        label_b = cp.period_b.label or cp.period_b.end or "period B"
        return f"{aggs}: {label_a} vs {label_b}"
    if plan.operation == "distribution":
        target = plan.target_columns[0] if plan.target_columns else "value"
        return f"Distribution of {_name(dv, target)}"
    return "Summary statistics"
