"""What-if scenario calculator: propose -> validate -> base vs scenario.

The fixtures build a tiny, fully known dataset - region A holds revenue 100 and
200 (sum 300), region B holds revenue 50 and 50 (sum 100) - so every expected
number below is derived by hand rather than by the code under test.
"""

from __future__ import annotations

import csv
import io

import pytest

from prism.scenario.schemas import ScenarioAdjustment, ScenarioPlan
from prism.scenario.service import ScenarioService
from prism.schemas import JobState
from prism.service import AnalystService

_ROWS = [
    {"order_id": "OR-1", "region": "A", "revenue": 100.0},
    {"order_id": "OR-2", "region": "A", "revenue": 200.0},
    {"order_id": "OR-3", "region": "B", "revenue": 50.0},
    {"order_id": "OR-4", "region": "B", "revenue": 50.0},
]


def _csv_bytes(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


@pytest.fixture
def scenario_version(settings):
    return AnalystService(settings).create_dataset("scenario.csv", _csv_bytes(_ROWS))


@pytest.fixture
def scenarios(settings) -> ScenarioService:
    return ScenarioService(settings)


def _column_id(dv, name: str) -> str:
    for column in dv.columns:
        if column.name == name:
            return column.id
    raise AssertionError(
        f"column {name!r} not found; available: {[c.name for c in dv.columns]}"
    )


def _run(scenarios, dv, adjustment) -> object:
    submission = scenarios.submit(
        dv.id,
        measure_column=_column_id(dv, "revenue"),
        group_by=[_column_id(dv, "region")],
        adjustment=adjustment,
    )
    assert submission.job is not None, submission.proposal
    job = scenarios.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    return scenarios.get_run(submission.scenario_run_id)


# -- planning -----------------------------------------------------------


def test_propose_without_adjustment_clarifies(scenarios, scenario_version):
    proposal = scenarios.propose(scenario_version.id)
    assert proposal.outcome == "clarify"
    assert proposal.plan is None
    assert proposal.question and "change" in proposal.question.lower()


def test_propose_fills_in_the_measure_when_the_adjustment_is_blank(scenarios, scenario_version):
    dv = scenario_version
    revenue = _column_id(dv, "revenue")
    proposal = scenarios.propose(
        dv.id,
        measure_column=revenue,
        group_by=[_column_id(dv, "region")],
        adjustment=ScenarioAdjustment(column="", mode="pct", value=0.1),
    )
    assert proposal.outcome == "plan"
    assert proposal.plan is not None
    assert proposal.plan.adjustment is not None
    assert proposal.plan.adjustment.column == revenue


# -- validation ---------------------------------------------------------


def test_validate_rejects_adjustment_off_the_measure(scenarios, scenario_version):
    dv = scenario_version
    revenue = _column_id(dv, "revenue")
    region = _column_id(dv, "region")
    plan = ScenarioPlan(
        dataset_version=dv.id,
        measure_column=revenue,
        group_by=[region],
        adjustment=ScenarioAdjustment(column=region, mode="pct", value=0.1),
    )
    _, issues = scenarios.validate(dv.id, plan)
    assert any(i.is_error and i.code == "ADJUSTMENT_NOT_MEASURE" for i in issues)


def test_validate_rejects_out_of_range_pct(scenarios, scenario_version):
    dv = scenario_version
    revenue = _column_id(dv, "revenue")
    plan = ScenarioPlan(
        dataset_version=dv.id,
        measure_column=revenue,
        adjustment=ScenarioAdjustment(column=revenue, mode="pct", value=25.0),
    )
    _, issues = scenarios.validate(dv.id, plan)
    assert any(i.is_error and i.code == "INVALID_ADJUSTMENT_VALUE" for i in issues)


# -- execution ----------------------------------------------------------


def test_pct_scenario_recomputes_every_group(scenarios, scenario_version):
    run = _run(
        scenarios,
        scenario_version,
        ScenarioAdjustment(column="", mode="pct", value=0.10),
    )
    rows = {row.group[0]: row for row in run.rows}

    assert rows["A"].base == pytest.approx(300.0)
    assert rows["A"].scenario == pytest.approx(330.0)
    assert rows["A"].delta == pytest.approx(30.0)
    assert rows["A"].delta_pct == pytest.approx(10.0)

    assert rows["B"].base == pytest.approx(100.0)
    assert rows["B"].scenario == pytest.approx(110.0)
    assert rows["B"].delta == pytest.approx(10.0)


def test_absolute_scenario_adds_to_every_row(scenarios, scenario_version):
    run = _run(
        scenarios,
        scenario_version,
        ScenarioAdjustment(column="", mode="absolute", value=100.0),
    )
    rows = {row.group[0]: row for row in run.rows}

    # A holds two rows, so +100 per row is +200 on the group sum.
    assert rows["A"].base == pytest.approx(300.0)
    assert rows["A"].scenario == pytest.approx(500.0)
    assert rows["A"].delta == pytest.approx(200.0)

    assert rows["B"].base == pytest.approx(100.0)
    assert rows["B"].scenario == pytest.approx(300.0)
    assert rows["B"].delta == pytest.approx(200.0)


def test_manifest_states_the_uniform_assumption(scenarios, scenario_version):
    run = _run(
        scenarios,
        scenario_version,
        ScenarioAdjustment(column="", mode="pct", value=0.10),
    )
    manifest = run.manifest
    assert manifest is not None
    assert manifest.rows_scanned == 4
    assert manifest.groups == 2
    assert "Assumes a uniform 10% increase applied to every row in scope." in manifest.assumptions
    assert any("no interaction" in a for a in manifest.assumptions)
    assert "not a causal claim" in (run.explanation or "")
    assert run.queries  # the executed SQL is recorded for audit


def test_submit_returns_a_queued_job(scenarios, scenario_version):
    dv = scenario_version
    submission = scenarios.submit(
        dv.id,
        measure_column=_column_id(dv, "revenue"),
        adjustment=ScenarioAdjustment(column="", mode="pct", value=0.10),
    )
    assert submission.job is not None
    assert submission.job.kind == "scenario"
    assert submission.job.state is JobState.QUEUED
    assert submission.scenario_run_id
