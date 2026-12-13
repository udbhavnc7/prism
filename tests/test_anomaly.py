"""Robust univariate anomaly detection: propose -> validate -> scan.

The fixtures build small, fully known datasets so every expected number below is
derived by hand rather than by the code under test. The canonical case is 40
rows where 39 values are exactly 10.0 and a single row is 1000.0: under the IQR
method the quartiles both sit at 10.0, so the collapsed [10, 10] band flags
exactly one value - the 1000 - and its direction is "high".
"""

from __future__ import annotations

import csv
import io

import pytest

from prism.anomaly.schemas import AnomalyPlan
from prism.anomaly.service import AnomalyService
from prism.schemas import JobState
from prism.service import AnalystService

_ROWS = 40


def _csv_bytes(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _spiky_rows() -> list[dict]:
    """39 rows of 10.0 and one row of 1000.0, split across two regions."""
    rows: list[dict] = []
    for i in range(_ROWS):
        rows.append(
            {
                "row_id": f"R-{i:04d}",
                "region": "A" if i < 20 else "B",
                "amount": 1000.0 if i == 0 else 10.0,
            }
        )
    return rows


def _flat_rows() -> list[dict]:
    """40 identical values - nothing can be an outlier."""
    return [
        {"row_id": f"R-{i:04d}", "region": "A" if i < 20 else "B", "amount": 10.0}
        for i in range(_ROWS)
    ]


def _no_numeric_rows() -> list[dict]:
    return [
        {"row_id": f"R-{i:04d}", "label": "alpha" if i % 2 == 0 else "beta"}
        for i in range(_ROWS)
    ]


@pytest.fixture
def anomalies(settings) -> AnomalyService:
    return AnomalyService(settings)


@pytest.fixture
def spiky_version(settings):
    return AnalystService(settings).create_dataset("spiky.csv", _csv_bytes(_spiky_rows()))


@pytest.fixture
def flat_version(settings):
    return AnalystService(settings).create_dataset("flat.csv", _csv_bytes(_flat_rows()))


# -- planning -----------------------------------------------------------


def test_propose_resolves_the_numeric_column(anomalies, spiky_version, column):
    proposal = anomalies.propose(spiky_version.id)
    assert proposal.outcome == "plan"
    plan = proposal.plan
    assert plan is not None
    assert plan.column == column(spiky_version, "amount").id
    assert plan.method == "mad"
    assert plan.threshold == pytest.approx(3.5)
    # The identifier is never chosen as the scanned column.
    assert column(spiky_version, "row_id").id != plan.column
    assert proposal.auto_decisions


def test_propose_abstains_without_a_numeric_column(anomalies, settings):
    dv = AnalystService(settings).create_dataset("text.csv", _csv_bytes(_no_numeric_rows()))
    proposal = AnomalyService(settings).propose(dv.id)
    assert proposal.outcome == "abstain"
    assert proposal.reason
    assert "numeric" in (proposal.reason or "").lower()


# -- validation ---------------------------------------------------------


def test_validate_rejects_unknown_column(anomalies, spiky_version):
    plan = AnomalyPlan(dataset_version=spiky_version.id, column="col_does_not_exist")
    _, issues = anomalies.validate(spiky_version.id, plan)
    assert any(i.is_error and i.code == "UNKNOWN_COLUMN" for i in issues)


def test_validate_rejects_non_numeric_column(anomalies, spiky_version, column):
    plan = AnomalyPlan(dataset_version=spiky_version.id, column=column(spiky_version, "region").id)
    _, issues = anomalies.validate(spiky_version.id, plan)
    assert any(i.is_error and i.code == "COLUMN_NOT_NUMERIC" for i in issues)


def test_validate_rejects_too_few_rows(anomalies, settings):
    rows = [{"row_id": f"R-{i:04d}", "amount": 10.0} for i in range(10)]
    dv = AnalystService(settings).create_dataset("tiny.csv", _csv_bytes(rows))
    plan = AnomalyPlan(dataset_version=dv.id, column="amount", method="iqr")
    _, issues = AnomalyService(settings).validate(dv.id, plan)
    assert any(i.is_error and i.code == "TOO_FEW_ROWS" for i in issues)


def test_validate_accepts_the_proposed_plan(anomalies, spiky_version):
    proposal = anomalies.propose(spiky_version.id)
    assert proposal.plan is not None
    _, issues = anomalies.validate(spiky_version.id, proposal.plan)
    assert not [i for i in issues if i.is_error]


# -- scanning -----------------------------------------------------------


def test_iqr_flags_the_single_extreme_value(anomalies, spiky_version):
    submission = anomalies.submit(spiky_version.id, method="iqr")
    assert submission.job is not None
    assert submission.job.kind == "anomaly"
    assert submission.job.state is JobState.QUEUED
    job = anomalies.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    run = anomalies.get_run(submission.anomaly_run_id)
    assert run.rows_scanned == _ROWS
    assert run.manifest is not None
    assert run.manifest.anomalies_found == 1
    assert run.manifest.anomalies_reported == 1
    assert len(run.anomalies) == 1
    point = run.anomalies[0]
    assert point.value == pytest.approx(1000.0)
    assert point.direction == "high"
    # The SQL it ran is recorded for auditability.
    assert run.queries and all("SELECT" in q.upper() for q in run.queries)


def test_identical_values_flag_nothing(anomalies, flat_version):
    submission = anomalies.submit(flat_version.id, method="mad")
    assert submission.job is not None
    job = anomalies.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    run = anomalies.get_run(submission.anomaly_run_id)
    assert run.rows_scanned == _ROWS
    assert run.manifest is not None
    assert run.manifest.anomalies_found == 0
    assert run.anomalies == []


def test_group_by_scans_each_group(anomalies, spiky_version, column):
    region_id = column(spiky_version, "region").id
    submission = anomalies.submit(spiky_version.id, method="iqr", group_by=[region_id])
    assert submission.job is not None
    job = anomalies.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error

    run = anomalies.get_run(submission.anomaly_run_id)
    assert run.manifest is not None
    assert run.manifest.group_column == "region"
    assert run.manifest.groups_analyzed == 2
    assert run.manifest.anomalies_found == 1
    assert len(run.anomalies) == 1
    assert run.anomalies[0].group == "A"
    assert run.anomalies[0].value == pytest.approx(1000.0)


def test_explanation_is_grounded(anomalies, spiky_version):
    submission = anomalies.submit(spiky_version.id, method="iqr")
    assert submission.job is not None
    anomalies.run_job(submission.job.id)
    run = anomalies.get_run(submission.anomaly_run_id)
    explanation = run.explanation or ""
    assert "not a causal claim" in explanation
    assert run.manifest is not None and run.manifest.assumptions


def test_explicit_invalid_plan_is_rejected(anomalies, spiky_version):
    from prism.errors import PlanValidationError

    plan = AnomalyPlan(dataset_version=spiky_version.id, column="col_does_not_exist")
    with pytest.raises(PlanValidationError):
        anomalies.submit(spiky_version.id, plan=plan)
