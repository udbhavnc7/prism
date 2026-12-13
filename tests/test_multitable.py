"""Multi-table join: propose -> validate -> bounded join.

The fixtures build two fully known versions with the shared dataset service so
every expected number below is derived by hand rather than by the code under
test:

* ``orders``  - (order_id, region, revenue), one row per region, plus a region
  ('Central') that the lookup does not cover, so an inner join drops exactly one
  row.
* ``regions`` - a lookup keyed on a unique ``region`` (one-to-one).
* ``regions_dup`` - the same lookup with ``North`` repeated, so the right key is
  not unique (one-to-many).
"""

from __future__ import annotations

import csv
import io

import pytest

from prism.multitable.schemas import JoinPlan
from prism.multitable.service import MultiTableService
from prism.schemas import JobState
from prism.service import AnalystService

ORDERS = [
    {"order_id": "ORD-1", "region": "North", "revenue": 100.0},
    {"order_id": "ORD-2", "region": "South", "revenue": 200.0},
    {"order_id": "ORD-3", "region": "East", "revenue": 300.0},
    {"order_id": "ORD-4", "region": "Central", "revenue": 400.0},
]

REGIONS_UNIQUE = [
    {"region": "North", "manager": "Alice"},
    {"region": "South", "manager": "Bob"},
    {"region": "East", "manager": "Carol"},
    {"region": "West", "manager": "Dave"},
]

REGIONS_DUP = [
    {"region": "North", "manager": "Alice"},
    {"region": "North", "manager": "Nina"},
    {"region": "South", "manager": "Bob"},
    {"region": "East", "manager": "Carol"},
]


def _csv_bytes(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _column_id(dv, name: str) -> str:
    for c in dv.columns:
        if c.name == name:
            return c.id
    raise AssertionError(f"column {name!r} not found; available: {[c.name for c in dv.columns]}")


@pytest.fixture
def multis(settings):
    analyst = AnalystService(settings)
    left = analyst.create_dataset("orders.csv", _csv_bytes(ORDERS))
    right = analyst.create_dataset("regions.csv", _csv_bytes(REGIONS_UNIQUE))
    right_dup = analyst.create_dataset("regions_dup.csv", _csv_bytes(REGIONS_DUP))
    service = MultiTableService(settings, store=analyst.store)
    return service, left, right, right_dup


# -- planning -----------------------------------------------------------


def test_propose_detects_the_shared_region_key(multis):
    service, left, right, _dup = multis
    proposal = service.propose(left.id, right.id)
    assert proposal.outcome == "plan"
    plan = proposal.plan
    assert plan is not None
    assert plan.left_key == _column_id(left, "region")
    assert plan.right_key == _column_id(right, "region")
    assert plan.how == "inner"
    assert plan.measure is None  # a preview by default
    assert proposal.auto_decisions  # automatic choices are explained


# -- validation ---------------------------------------------------------


def test_validate_rejects_same_version(multis):
    service, left, right, _dup = multis
    plan = service.propose(left.id, right.id).plan
    assert plan is not None
    bad = plan.model_copy(update={"right_version": plan.left_version})
    _, _, issues = service.validate(left.id, right.id, bad)
    assert any(i.is_error and i.code == "SAME_VERSION" for i in issues)


def test_validate_rejects_unknown_left_key(multis):
    service, left, right, _dup = multis
    plan = service.propose(left.id, right.id).plan
    assert plan is not None
    bad = plan.model_copy(update={"left_key": "col_does_not_exist"})
    _, _, issues = service.validate(left.id, right.id, bad)
    assert any(i.is_error and i.code == "UNKNOWN_LEFT_KEY" for i in issues)


# -- execution ----------------------------------------------------------


def test_inner_join_preview_returns_matched_rows(multis):
    service, left, right, _dup = multis
    submission = service.submit(left.id, right.id)
    assert submission.job is not None
    job = service.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    run = service.get_run(submission.join_run_id)
    assert run.mode == "preview"
    # Three matched regions; 'Central' has no lookup row and is dropped.
    assert run.row_count == 3
    assert run.manifest is not None
    assert run.manifest.cardinality == "one-to-one"
    assert run.manifest.joined_rows == 3
    # Columns are side-prefixed so duplicates across sides stay distinguishable.
    assert "left_region" in run.columns
    assert "right_region" in run.columns
    assert "right_manager" in run.columns
    assert "left_revenue" in run.columns


def test_aggregate_join_sums_revenue_per_region(multis):
    service, left, right, _dup = multis
    group_by = [f"left:{_column_id(left, 'region')}"]
    measure = f"left:{_column_id(left, 'revenue')}"
    submission = service.submit(
        left.id, right.id, group_by=group_by, measure=measure, aggregation="sum"
    )
    assert submission.job is not None
    job = service.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    run = service.get_run(submission.join_run_id)
    assert run.mode == "aggregate"
    # One row per matched region, ordered by the summed measure descending.
    totals = {row[0]: row[-1] for row in run.rows}
    assert totals == {"East": 300.0, "South": 200.0, "North": 100.0}
    assert len(run.rows) == 3


def test_one_to_many_right_table_warns(multis):
    service, left, _right, right_dup = multis
    submission = service.submit(left.id, right_dup.id)
    assert submission.job is not None
    job = service.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    run = service.get_run(submission.join_run_id)
    assert run.manifest is not None
    assert run.manifest.cardinality == "one-to-many"
    assert run.manifest.joined_rows == 4  # North matches twice
    assert any("one-to-many" in w for w in run.warnings)
