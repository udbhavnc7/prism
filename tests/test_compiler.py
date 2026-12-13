"""Safe SQL compilation: identifiers are quoted source names, values are bound."""

from __future__ import annotations

import pytest

from prism.compiler import compile_plan, plan_hash
from prism.errors import PlanValidationError
from prism.schemas import Aggregation, AnalysisPlan, Filter, Sort


def _agg_plan(dv, column, **overrides) -> AnalysisPlan:
    base = dict(
        dataset_version=dv.id,
        operation="aggregate",
        group_by=[column(dv, "region").id],
        aggregations=[Aggregation(column=column(dv, "revenue").id, func="sum")],
        limit=10,
    )
    base.update(overrides)
    return AnalysisPlan(**base)


def test_values_are_bound_not_interpolated(version, settings, column):
    injection = "North' OR 1=1 --"
    plan = _agg_plan(
        version,
        column,
        filters=[Filter(column=column(version, "region").id, op="=", value=injection)],
    )
    compiled = compile_plan(plan, version, settings)
    assert injection not in compiled.sql
    assert injection in compiled.params


def test_identifiers_are_quoted_source_names(version, settings, column):
    compiled = compile_plan(_agg_plan(version, column), version, settings)
    assert '"region"' in compiled.sql
    assert '"revenue"' in compiled.sql
    # The limit travels as a bound placeholder, never inline.
    assert "LIMIT ?" in compiled.sql


def test_plan_hash_is_stable_and_sensitive(version, column):
    plan = _agg_plan(version, column)
    assert plan_hash(plan) == plan_hash(plan.model_copy(deep=True))
    assert plan_hash(plan) != plan_hash(plan.model_copy(update={"limit": 25}))


def test_compile_rejects_dataset_mismatch(version, settings, column):
    plan = _agg_plan(version, column, dataset_version="other:v1")
    with pytest.raises(PlanValidationError):
        compile_plan(plan, version, settings)


def test_order_by_uses_quoted_alias(version, settings, column):
    plan = _agg_plan(version, column, sort=[Sort(column="sum_revenue", direction="asc")])
    compiled = compile_plan(plan, version, settings)
    assert 'ORDER BY "sum_revenue" ASC' in compiled.sql
