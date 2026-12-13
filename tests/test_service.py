"""End-to-end: ingest -> plan -> execute -> chart -> grounded explanation."""

from __future__ import annotations

import pytest

from prism.errors import PlanValidationError
from prism.schemas import (
    DELTA_SUFFIX,
    Aggregation,
    AnalysisPlan,
    JobState,
    PeriodComparison,
    PeriodSpec,
    Sort,
    period_column,
)


def test_ingest_profiles_columns(version, column):
    assert version.rows == 16  # 8 region-months x 2 orders each
    assert column(version, "order_id").role.value == "identifier"
    assert column(version, "order_date").role.value == "temporal"
    assert column(version, "region").role.value == "dimension"
    assert column(version, "revenue").role.value == "measure"


def _compare_plan(dv, column) -> AnalysisPlan:
    agg = Aggregation(column=column(dv, "revenue").id, func="sum")
    return AnalysisPlan(
        dataset_version=dv.id,
        operation="compare_periods",
        group_by=[column(dv, "region").id],
        sort=[Sort(column=period_column(agg, DELTA_SUFFIX), direction="asc")],
        limit=50,
        comparison_period=PeriodComparison(
            temporal_column=column(dv, "order_date").id,
            period_a=PeriodSpec(start="2026-10-01", end="2026-10-31", label="October 2026"),
            period_b=PeriodSpec(start="2026-11-01", end="2026-11-30", label="November 2026"),
            metric_aggregations=[agg],
            group_by=[column(dv, "region").id],
        ),
    )


def test_question_end_to_end(service, version, column):
    submission = service.submit(
        version.id,
        question="Which region contributed most to the October-to-November revenue decline?",
    )
    assert submission.job is not None
    job = service.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED

    bundle = service.get_analysis_bundle(submission.analysis_id)
    result = bundle["result"]
    analysis = bundle["analysis"]
    assert result is not None

    delta_col = period_column(
        Aggregation(column=column(version, "revenue").id, func="sum"), DELTA_SUFFIX
    )
    assert result.dataset_hash == version.content_hash
    region_pos = result.columns.index("region")
    rows = {row[region_pos]: row for row in result.rows}
    # Hand-computed from conftest TARGETS: North -600, South -100, East/West -50.
    assert rows["North"][result.columns.index(delta_col)] == -600
    assert rows["South"][result.columns.index(delta_col)] == -100

    assert analysis.chart is not None
    assert analysis.chart.type == "bar"
    text = analysis.explanation or ""
    assert "North" in text
    assert "revenue" in text          # human column name, not the SQL alias
    assert "sum_revenue" not in text
    assert "decrease of -" not in text  # no double negative
    assert "75.0%" in text             # North is 600 of an 800 total fall


def test_direct_plan_end_to_end(service, version, column):
    submission = service.submit(version.id, plan=_compare_plan(version, column))
    assert submission.job is not None
    job = service.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED


def test_invalid_plan_is_refused(service, version, column):
    plan = AnalysisPlan(
        dataset_version=version.id,
        operation="aggregate",
        group_by=[column(version, "region").id],
        aggregations=[Aggregation(column=column(version, "region").id, func="sum")],
        limit=10,
    )
    with pytest.raises(PlanValidationError):
        service.submit(version.id, plan=plan)


def test_cancel_queued_job(service, version, column):
    submission = service.submit(version.id, plan=_compare_plan(version, column))
    cancelled = service.cancel_job(submission.job.id)
    assert cancelled.state is JobState.CANCELLED
