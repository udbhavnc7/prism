"""Grounded explanation.

Explanations are rendered from the executed result artifact. Every quantity in
the prose is formatted inline from a value that is present in the artifact, and
claims such as "largest" are only made after sorting the actual values. When
the result was truncated, totals are suppressed instead of being approximated.
"""

from __future__ import annotations

from typing import Any

from .schemas import (
    AnalysisPlan,
    DatasetVersion,
    ResultArtifact,
    aggregation_alias,
    period_column,
    DELTA_SUFFIX,
    PCT_CHANGE_SUFFIX,
    PERIOD_A_SUFFIX,
    PERIOD_B_SUFFIX,
)


def format_value(value: Any) -> str:
    if value is None:
        return "no value"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        magnitude = abs(value)
        if magnitude >= 1000:
            return f"{value:,.0f}"
        if magnitude >= 1:
            return f"{value:,.2f}"
        if magnitude == 0:
            return "0"
        return f"{value:.4f}"
    return str(value)


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_CALC_FUNCS = {"sum", "mean", "median", "min", "max", "stddev"}


def _metric_label(dv: DatasetVersion, agg: Any) -> str:
    """Human-readable name for an aggregation.

    Plans identify columns by id and aggregations get a synthetic alias such as
    ``sum_revenue``. Prose should reference the dataset's own column name so the
    explanation reads like the source data, not like generated SQL.
    """
    column = dv.column(agg.column)
    name = column.name if column else agg.column
    if agg.func in _CALC_FUNCS:
        return name
    return f"{agg.func.replace('_', ' ')} of {name}"


class _Table:
    """Row/column access over the artifact, by column name."""

    def __init__(self, artifact: ResultArtifact) -> None:
        self.columns = list(artifact.columns)
        self.index = {name: i for i, name in enumerate(self.columns)}
        self.rows = artifact.rows

    def has(self, name: str) -> bool:
        return name in self.index

    def value(self, row: list[Any], name: str) -> Any:
        return row[self.index[name]] if name in self.index else None


def _period_label(spec_label: str | None, start: str | None, end: str | None, fallback: str) -> str:
    if spec_label:
        return spec_label
    if start and end:
        return f"{start} to {end}"
    if start:
        return f"from {start}"
    if end:
        return f"up to {end}"
    return fallback


def _explain_compare(plan: AnalysisPlan, dv: DatasetVersion, artifact: ResultArtifact) -> str:
    cp = plan.comparison_period
    assert cp is not None
    table = _Table(artifact)
    group_cols = cp.group_by

    label_a = _period_label(cp.period_a.label, cp.period_a.start, cp.period_a.end, "period A")
    label_b = _period_label(cp.period_b.label, cp.period_b.start, cp.period_b.end, "period B")

    if group_cols:
        group_names = [dv.column(g).name if dv.column(g) else g for g in group_cols]
        grouping = f" grouped by {' + '.join(group_names)}"
    else:
        grouping = " in total"

    sentences: list[str] = []
    for agg in cp.metric_aggregations:
        alias = aggregation_alias(agg)
        metric = _metric_label(dv, agg)
        a_col = period_column(agg, PERIOD_A_SUFFIX)
        b_col = period_column(agg, PERIOD_B_SUFFIX)
        delta_col = period_column(agg, DELTA_SUFFIX)
        pct_col = period_column(agg, PCT_CHANGE_SUFFIX)

        changes: list[tuple[float, list[Any]]] = []
        for row in artifact.rows:
            delta = _as_float(table.value(row, delta_col))
            if delta is not None:
                changes.append((delta, row))

        if not changes:
            sentences.append(
                f"No rows with a computable '{metric}' change were returned for "
                f"{label_a} vs {label_b}{grouping}."
            )
            continue

        total_delta = sum(d for d, _ in changes)
        changes.sort(key=lambda item: abs(item[0]), reverse=True)
        top_delta, top_row = changes[0]

        direction = "decrease" if top_delta < 0 else "increase"
        scope = (
            f"{_label(dv, group_cols, top_row)}"
            if group_cols
            else f"the dataset{grouping}"
        )

        if not artifact.truncated:
            overall = "decrease" if total_delta < 0 else "increase"
            sentences.append(
                f"Between {label_a} and {label_b}, {metric}{grouping} shows an overall "
                f"{overall} of {format_value(abs(total_delta))} across the "
                f"{len(changes)} group(s) shown."
            )

        sentence = (
            f"The largest single {direction} is {scope} at "
            f"{format_value(abs(top_delta))} ({format_value(_as_float(table.value(top_row, pct_col)))}%)."
        )

        if not artifact.truncated and total_delta != 0:
            rises = any(d > 0 for d, _ in changes)
            falls = any(d < 0 for d, _ in changes)
            if rises and falls:
                # Group changes offset in sign, so a percentage of the net total
                # would be misleading (it can exceed 100%). Report the net move
                # instead and note the offsetting explicitly.
                sentence += (
                    f" Group-level moves partly offset one another, so the net change "
                    f"shown is {format_value(abs(total_delta))}."
                )
            else:
                share = top_delta / total_delta * 100.0
                sentence += (
                    f" That group accounts for {share:,.1f}% of the total change"
                    f"{' shown' if len(changes) > 1 else ''}."
                )
        sentences.append(sentence)

        a_value = _as_float(table.value(top_row, a_col))
        b_value = _as_float(table.value(top_row, b_col))
        sentences.append(
            f"For that group, {metric} moved from {format_value(a_value)} to "
            f"{format_value(b_value)}."
        )

    sentences.append(
        "This is a descriptive period comparison over executed rows; it does not "
        "establish why the change happened."
    )
    if artifact.truncated:
        sentences.append(
            f"Results were truncated to {artifact.row_count:,} rows, so totals are not "
            "reported."
        )
    return " ".join(sentences)


def _label(dv: DatasetVersion, group_cols: list[str], row: list[Any]) -> str:
    parts: list[str] = []
    for i, gid in enumerate(group_cols):
        column = dv.column(gid)
        name = column.name if column else gid
        # The value lives at the same position as its group column in the result.
        parts.append(f"{name} = {format_value(row[i]) if i < len(row) else 'n/a'}")
    return ", ".join(parts)


def _explain_aggregate(plan: AnalysisPlan, dv: DatasetVersion, artifact: ResultArtifact) -> str:
    table = _Table(artifact)
    if not artifact.rows:
        return "The aggregation returned no rows."

    sentences: list[str] = []
    group_cols = plan.group_by

    for agg in plan.aggregations:
        alias = aggregation_alias(agg)
        metric = _metric_label(dv, agg)
        if not table.has(alias):
            continue
        numeric_rows = [
            (_as_float(table.value(row, alias)), row)
            for row in artifact.rows
            if _as_float(table.value(row, alias)) is not None
        ]
        if not numeric_rows:
            continue

        if group_cols:
            best_value, best_row = max(numeric_rows, key=lambda item: item[0])
            sentences.append(
                f"The highest {metric} is {_label(dv, group_cols, best_row)} at "
                f"{format_value(best_value)}."
            )
            if not artifact.truncated and agg.func in {"sum", "count"}:
                total = sum(value for value, _ in numeric_rows)
                if total:
                    share = best_value / total * 100.0
                    sentences.append(
                        f"That is {share:,.1f}% of the {format_value(total)} total "
                        "across the rows shown."
                    )
            if artifact.truncated:
                sentences.append(
                    f"Results were truncated to {artifact.row_count:,} rows, so no total "
                    "is reported."
                )
        else:
            sentences.append(f"{metric} = {format_value(numeric_rows[0][0])}.")

    if not sentences:
        return "The aggregation completed but produced no explainable values."
    return " ".join(sentences)


def _explain_distribution(
    plan: AnalysisPlan, dv: DatasetVersion, artifact: ResultArtifact
) -> str:
    table = _Table(artifact)
    if not artifact.rows:
        return "The distribution returned no rows."

    total = 0
    peak_count = -1
    peak_row: list[Any] | None = None
    lows: list[float] = []
    highs: list[float] = []
    for row in artifact.rows:
        count = _as_float(table.value(row, "count")) or 0
        total += int(count)
        low = _as_float(table.value(row, "bin_start"))
        high = _as_float(table.value(row, "bin_end"))
        if low is not None:
            lows.append(low)
        if high is not None:
            highs.append(high)
        if count > peak_count:
            peak_count, peak_row = int(count), row

    target_id = plan.target_columns[0] if plan.target_columns else None
    target = dv.column(target_id).name if target_id and dv.column(target_id) else "the value"

    sentences = [
        f"'{target}' spans {format_value(min(lows) if lows else None)} to "
        f"{format_value(max(highs) if highs else None)} across {total:,} non-null values "
        f"in {len(artifact.rows)} bins."
    ]
    if peak_row is not None and total:
        sentences.append(
            f"The most populated bin is "
            f"{format_value(table.value(peak_row, 'bin_start'))} to "
            f"{format_value(table.value(peak_row, 'bin_end'))} with {peak_count:,} values "
            f"({peak_count / total * 100.0:,.1f}% of the non-null values)."
        )
    return " ".join(sentences)


def _explain_describe(plan: AnalysisPlan, artifact: ResultArtifact) -> str:
    table = _Table(artifact)
    if not artifact.rows:
        return "No numeric columns were available to summarise."
    sentences: list[str] = []
    for row in artifact.rows:
        name = format_value(table.value(row, "column_name"))
        sentences.append(
            f"{name}: mean {format_value(_as_float(table.value(row, 'mean')))}, "
            f"median {format_value(_as_float(table.value(row, 'median')))}, "
            f"stddev {format_value(_as_float(table.value(row, 'stddev')))} over "
            f"{format_value(table.value(row, 'non_null_count'))} non-null values "
            f"(min {format_value(_as_float(table.value(row, 'min')))}, "
            f"max {format_value(_as_float(table.value(row, 'max')))})."
        )
    return " ".join(sentences)


def explain(
    plan: AnalysisPlan, dv: DatasetVersion, artifact: ResultArtifact
) -> str:
    """Render a grounded explanation of an executed plan."""
    if plan.operation == "compare_periods":
        return _explain_compare(plan, dv, artifact)
    if plan.operation == "distribution":
        return _explain_distribution(plan, dv, artifact)
    if plan.operation == "describe":
        return _explain_describe(plan, artifact)
    return _explain_aggregate(plan, dv, artifact)
