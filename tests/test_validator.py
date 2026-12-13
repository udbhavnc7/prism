"""Independent plan validation. Execution requires zero errors."""

from __future__ import annotations

from prism.schemas import (
    Aggregation,
    AnalysisPlan,
    PeriodComparison,
    PeriodSpec,
    Sort,
)
from prism.validator import validate_plan


def _codes(issues) -> set[str]:
    return {issue.code for issue in issues}


def _errors(issues) -> list:
    return [issue for issue in issues if issue.is_error]


def _agg_plan(dv, column, **overrides) -> AnalysisPlan:
    base = dict(
        dataset_version=dv.id,
        operation="aggregate",
        group_by=[column(dv, "region").id],
        aggregations=[Aggregation(column=column(dv, "revenue").id, func="sum")],
        limit=10,
        sort=[Sort(column="sum_revenue", direction="desc")],
    )
    base.update(overrides)
    return AnalysisPlan(**base)


def test_valid_plan_has_no_errors(version, settings, column):
    assert not _errors(validate_plan(_agg_plan(version, column), version, settings))


def test_unknown_column_is_rejected(version, settings, column):
    plan = _agg_plan(version, column, group_by=["ghost"])
    assert "UNKNOWN_COLUMN" in _codes(validate_plan(plan, version, settings))


def test_sum_over_text_is_rejected(version, settings, column):
    plan = _agg_plan(
        version,
        column,
        aggregations=[Aggregation(column=column(version, "region").id, func="sum")],
        sort=[Sort(column="sum_region", direction="desc")],
    )
    assert "TYPE_MISMATCH" in _codes(validate_plan(plan, version, settings))


def test_limit_below_one_is_rejected(version, settings, column):
    plan = _agg_plan(version, column, limit=0)
    assert "INVALID_LIMIT" in _codes(validate_plan(plan, version, settings))


def test_limit_above_max_is_rejected(version, settings, column):
    plan = _agg_plan(version, column, limit=settings.max_limit + 1)
    assert "INVALID_LIMIT" in _codes(validate_plan(plan, version, settings))


def test_sort_column_must_be_in_output(version, settings, column):
    plan = _agg_plan(version, column, sort=[Sort(column="not_an_output_column")])
    assert "SORT_COLUMN_NOT_IN_OUTPUT" in _codes(validate_plan(plan, version, settings))


def test_dataset_mismatch_is_rejected(version, settings, column):
    plan = _agg_plan(version, column, dataset_version="other:v1")
    assert "DATASET_MISMATCH" in _codes(validate_plan(plan, version, settings))


def test_distribution_requires_numeric_target(version, settings, column):
    plan = AnalysisPlan(
        dataset_version=version.id,
        operation="distribution",
        target_columns=[column(version, "region").id],
    )
    assert "TYPE_MISMATCH" in _codes(validate_plan(plan, version, settings))


def test_overlapping_periods_warn_but_do_not_block(version, settings, column):
    plan = AnalysisPlan(
        dataset_version=version.id,
        operation="compare_periods",
        comparison_period=PeriodComparison(
            temporal_column=column(version, "order_date").id,
            period_a=PeriodSpec(start="2026-10-01", end="2026-11-15"),
            period_b=PeriodSpec(start="2026-11-01", end="2026-11-30"),
            metric_aggregations=[
                Aggregation(column=column(version, "revenue").id, func="sum")
            ],
            group_by=[column(version, "region").id],
        ),
    )
    issues = validate_plan(plan, version, settings)
    assert "OVERLAPPING_PERIODS" in _codes(issues)
    assert not _errors(issues)
