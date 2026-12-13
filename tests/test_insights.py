"""Autonomous insight discovery: propose -> validate -> scan, plus the rules.

The scan needs more rows than the analysis fixtures use, so these tests build
their own small, fully known dataset. Period A holds 60 rows of 100-scaled
revenue and period B holds 60 rows of 200-scaled revenue, so the dataset-wide
period change is exactly +100%; region is 80% "North", so its concentration is
known; and two measures are built to be correlated. Every expected number below
is hand-derived from that construction.
"""

from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.insights.schemas import InsightScanPlan
from prism.insights.service import InsightService
from prism.ml.service import MLStudioService
from prism.schemas import JobState
from prism.service import AnalystService

_PERIODS = 60  # rows per period, 120 total


def _rows(periods: int = _PERIODS) -> list[dict]:
    rows: list[dict] = []
    total = periods * 2
    for i in range(total):
        first = i < periods
        region = "North" if i % 5 < 4 else "South"  # 80% North
        channel = ["Online", "Retail"][i % 2]
        units = 10 + (i % 10)
        revenue = (100.0 if first else 200.0) * (units / 10.0)
        month = "01" if first else "07"
        rows.append(
            {
                "order_id": f"ORD-{i:04d}",
                "order_date": f"2026-{month}-{(i % 28) + 1:02d}",
                "region": region,
                "channel": channel,
                "units_sold": units,
                "revenue": round(revenue, 2),
            }
        )
    return rows


def _csv_bytes(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


@pytest.fixture
def scan_csv_bytes() -> bytes:
    return _csv_bytes(_rows())


@pytest.fixture
def scan_version(settings, scan_csv_bytes):
    return AnalystService(settings).create_dataset("scan_sales.csv", scan_csv_bytes)


@pytest.fixture
def insights(settings) -> InsightService:
    return InsightService(settings)


@pytest.fixture
def tiny_version(settings):
    """Ten rows - below the scan's minimum row count."""
    return AnalystService(settings).create_dataset("tiny.csv", _csv_bytes(_rows(periods=5)))


def _no_temporal_version(settings):
    rows = [
        {
            "item_id": f"IT-{i:03d}",
            "region": "North" if i % 5 < 4 else "South",
            "units_sold": 10 + (i % 10),
            "revenue": float(100 + (i % 7) * 25),
        }
        for i in range(80)
    ]
    return AnalystService(settings).create_dataset("flat.csv", _csv_bytes(rows))


# -- planning -----------------------------------------------------------


def test_propose_selects_every_supported_kind(insights, scan_version, column):
    proposal = insights.propose(scan_version.id)
    assert proposal.outcome == "plan"
    plan = proposal.plan
    assert plan is not None
    assert set(plan.kinds) == {
        "period_change",
        "outlier_group",
        "distribution",
        "correlation",
    }
    assert plan.temporal_column == column(scan_version, "order_date").id
    measure_ids = {column(scan_version, "revenue").id, column(scan_version, "units_sold").id}
    assert measure_ids.issubset(set(plan.measure_columns))
    assert column(scan_version, "region").id in plan.dimension_columns
    # The identifier is never a measure or a dimension.
    assert column(scan_version, "order_id").id not in plan.measure_columns
    assert column(scan_version, "order_id").id not in plan.dimension_columns
    assert proposal.auto_decisions  # automatic choices are explained


def test_propose_abstains_below_the_row_floor(insights, tiny_version):
    proposal = insights.propose(tiny_version.id)
    assert proposal.outcome == "abstain"
    assert proposal.reason


def test_propose_withholds_period_change_without_a_temporal_column(settings):
    dv = _no_temporal_version(settings)
    proposal = InsightService(settings).propose(dv.id)
    assert proposal.outcome == "plan"
    assert "period_change" not in (proposal.plan.kinds if proposal.plan else [])
    assert any("period_change" in item for item in proposal.withheld)


def test_propose_reports_unknown_kind(insights, scan_version):
    proposal = insights.propose(scan_version.id, kinds=["time_travel"])
    assert proposal.outcome == "abstain"
    assert "time_travel" in (proposal.reason or "")


# -- validation ---------------------------------------------------------


def _plan_for(insights, dv, **overrides) -> InsightScanPlan:
    proposal = insights.propose(dv.id)
    assert proposal.plan is not None
    return proposal.plan.model_copy(update=overrides)


def test_validate_rejects_unknown_measure(insights, scan_version):
    plan = _plan_for(insights, scan_version, measure_columns=["col_does_not_exist"])
    _, issues = insights.validate(scan_version.id, plan)
    assert any(i.is_error and i.code == "UNKNOWN_MEASURE" for i in issues)


def test_validate_rejects_invalid_alpha(insights, scan_version):
    plan = _plan_for(insights, scan_version, alpha=1.5)
    _, issues = insights.validate(scan_version.id, plan)
    assert any(i.is_error and i.code == "INVALID_ALPHA" for i in issues)


def test_validate_rejects_min_group_below_floor(insights, scan_version):
    plan = _plan_for(insights, scan_version, min_group_size=1)
    _, issues = insights.validate(scan_version.id, plan)
    assert any(i.is_error and i.code == "MIN_GROUP_TOO_SMALL" for i in issues)


def test_validate_accepts_the_proposed_plan(insights, scan_version):
    plan = _plan_for(insights, scan_version)
    _, issues = insights.validate(scan_version.id, plan)
    assert not [i for i in issues if i.is_error]


# -- scanning -----------------------------------------------------------


@pytest.fixture
def scan_run(insights, scan_version):
    submission = insights.submit(scan_version.id)
    assert submission.job is not None
    job = insights.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    return insights.get_run(submission.insight_run_id)


def test_scan_period_change_is_descriptive_and_exact(scan_run, scan_version, column):
    revenue_id = column(scan_version, "revenue").id
    overall = [
        i
        for i in scan_run.insights
        if i.kind == "period_change" and i.measure == revenue_id and i.dimension is None
    ]
    assert overall, "expected a dataset-wide revenue period change"
    insight = overall[0]
    assert insight.evidence_class == "descriptive"
    # Descriptive findings carry no p-value: they are observed, not tested.
    assert insight.p_value is None
    assert insight.q_value is None
    assert insight.value_a == pytest.approx(145.0, abs=0.01)
    assert insight.value_b == pytest.approx(290.0, abs=0.01)
    assert insight.pct_change == pytest.approx(100.0, abs=0.1)
    assert "not a causal claim" in insight.statement


def test_hypotheses_carry_significance_descriptives_do_not(scan_run):
    alpha = scan_run.manifest.alpha
    for insight in scan_run.insights:
        if insight.evidence_class == "hypothesis":
            assert insight.p_value is not None
            assert insight.q_value is not None
            assert insight.q_value <= alpha
            # Benjamini-Hochberg can only raise a p-value, never lower it.
            assert insight.q_value >= insight.p_value - 1e-9
        else:
            assert insight.p_value is None
            assert insight.q_value is None


def test_manifest_counts_are_consistent(scan_run):
    manifest = scan_run.manifest
    assert manifest is not None
    assert manifest.reported == len(scan_run.insights)
    assert manifest.reported <= 12  # the default result cap
    assert manifest.tests_corrected <= manifest.candidates_tested
    # A multiple-testing correction can only shrink the significant set.
    hypotheses = [i for i in scan_run.insights if i.evidence_class == "hypothesis"]
    assert manifest.significant_before >= len(hypotheses)
    assert manifest.periods and len(manifest.periods) == 2


def test_scan_records_the_sql_it_ran(scan_run):
    assert scan_run.queries
    assert all("SELECT" in q.upper() for q in scan_run.queries)


def test_no_finding_presents_association_as_causation(scan_run):
    for insight in scan_run.insights:
        if insight.evidence_class == "hypothesis":
            assert "not evidence" in insight.statement or "causes" in insight.statement
        else:
            assert (
                "not a causal claim" in insight.statement
                or "description" in insight.statement
                or "rather than" in insight.statement
            )


def test_scan_explains_the_correction(scan_run):
    explanation = scan_run.explanation or ""
    assert "Benjamini-Hochberg" in explanation
    assert "bounded execution" in explanation


def test_concentration_finding_matches_the_construction(scan_run, scan_version, column):
    region_id = column(scan_version, "region").id
    concentrated = [
        i
        for i in scan_run.insights
        if i.kind == "distribution" and i.dimension == region_id
    ]
    assert concentrated, "expected the skewed region distribution to be reported"
    insight = concentrated[0]
    assert insight.group_value == "North"
    assert insight.metrics["top_share"] == pytest.approx(0.8, abs=0.01)
    assert insight.metrics["uniform_share"] == pytest.approx(0.5, abs=0.01)


def test_submit_returns_a_queued_job(insights, scan_version):
    submission = insights.submit(scan_version.id)
    assert submission.job is not None
    assert submission.job.kind == "insight"
    assert submission.job.state is JobState.QUEUED
    assert submission.insight_run_id


def test_explicit_invalid_plan_is_rejected(insights, scan_version):
    from prism.errors import PlanValidationError

    plan = _plan_for(insights, scan_version, measure_columns=["col_does_not_exist"])
    with pytest.raises(PlanValidationError):
        insights.submit(scan_version.id, plan=plan)


# -- HTTP ---------------------------------------------------------------


@pytest.fixture
def client(settings, scan_csv_bytes):
    analyst = AnalystService(settings)
    dv = analyst.create_dataset("scan_sales.csv", scan_csv_bytes)
    app = build_app(
        settings,
        service=analyst,
        ml_service=MLStudioService(settings, store=analyst.store),
        insight_service=InsightService(settings, store=analyst.store),
    )
    with TestClient(app) as test_client:
        test_client.version_id = dv.id  # type: ignore[attr-defined]
        yield test_client


def test_http_preview_then_scan(client):
    version_id = client.version_id  # type: ignore[attr-defined]
    preview = client.post("/insights/preview", json={"dataset_version": version_id})
    assert preview.status_code == 200
    body = preview.json()
    assert body["outcome"] == "plan"

    submitted = client.post("/insights", json={"dataset_version": version_id})
    assert submitted.status_code == 200
    payload = submitted.json()
    assert payload["outcome"] == "job"

    job = client.get(f"/jobs/{payload['job_id']}").json()["job"]
    assert job["state"].lower() == "succeeded"

    run = client.get(f"/insights/{payload['insight_run_id']}").json()
    assert run["run"]["insights"]
    assert run["evidence"]["manifest"]["reported"] == len(run["run"]["insights"])


def test_http_validate_reports_issues(client):
    version_id = client.version_id  # type: ignore[attr-defined]
    plan = client.post("/insights/preview", json={"dataset_version": version_id}).json()["plan"]
    plan["alpha"] = 2.0
    response = client.post(
        "/insights/validate", json={"dataset_version": version_id, "plan": plan}
    )
    assert response.status_code == 200
    assert response.json()["valid"] is False
