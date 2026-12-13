"""Planner behaviour: it must plan, ask, or refuse - never guess."""

from __future__ import annotations

import pytest

from prism.planner import DEFAULT_PLANNER
from prism.schemas import PlannerOutcome


def test_plan_period_comparison(version, column):
    result = DEFAULT_PLANNER.plan(
        "Which region contributed most to the October-to-November revenue decline?",
        version,
    )
    assert result.outcome is PlannerOutcome.PLAN
    plan = result.plan
    assert plan is not None
    assert plan.operation == "compare_periods"

    cp = plan.comparison_period
    assert cp is not None
    assert cp.temporal_column == column(version, "order_date").id
    assert cp.group_by == [column(version, "region").id]
    assert cp.metric_aggregations[0].column == column(version, "revenue").id
    assert cp.period_a.start == "2026-10-01" and cp.period_a.end == "2026-10-31"
    assert cp.period_b.start == "2026-11-01" and cp.period_b.end == "2026-11-30"
    # "decline" implies ranking the fallers first.
    assert plan.sort and plan.sort[0].direction == "asc"


def test_plan_distribution(version, column):
    result = DEFAULT_PLANNER.plan("show the distribution of revenue", version)
    assert result.outcome is PlannerOutcome.PLAN
    assert result.plan is not None
    assert result.plan.operation == "distribution"
    assert result.plan.target_columns == [column(version, "revenue").id]


def test_plan_describe(version):
    result = DEFAULT_PLANNER.plan("describe the dataset", version)
    assert result.outcome is PlannerOutcome.PLAN
    assert result.plan is not None
    assert result.plan.operation == "describe"
    assert result.plan.target_columns


def test_plan_clarifies_when_metric_is_ambiguous(version):
    result = DEFAULT_PLANNER.plan("rank by region", version)
    assert result.outcome is PlannerOutcome.CLARIFY
    assert result.question


def test_plan_abstains_when_count_has_no_dimension(version):
    result = DEFAULT_PLANNER.plan("how many orders are there", version)
    assert result.outcome is PlannerOutcome.ABSTAIN
    assert result.reason


def test_plan_abstains_when_named_period_cannot_be_resolved(service):
    # A dataset with a dimension and a measure, but no date column.
    csv = b"product,amount\nWidget,10\nWidget,10\nGadget,30\nGadget,30\n"
    dv = service.create_dataset("nodes.csv", csv)
    result = service.plan_question(dv.id, "revenue decline from October to November")
    assert result.outcome is PlannerOutcome.ABSTAIN
    assert "date" in (result.reason or "").lower()
