"""Time-series forecasting: propose -> validate -> backtest -> forecast.

The fixtures build a small, fully known daily series so every expected number
below is derived by hand rather than by the code under test: each day holds two
rows of 50 * day, so the per-day sum is exactly 100 * day for days 1..20 - a
perfectly linear series. The drift and linear-trend models therefore both
backtest with a mean absolute error of exactly zero, and the tie goes to the
simpler drift model, while the naive "last value" baseline misses by 100, 200,
..., 500 on every fold, i.e. a mean absolute error of exactly 300.
"""

from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from prism.api import build_app
from prism.forecast.schemas import ForecastPlan
from prism.forecast.service import ForecastService
from prism.ml.service import MLStudioService
from prism.schemas import JobState
from prism.service import AnalystService

_DAYS = 20  # two rows per day -> a 20-period daily series
_STEP = 100.0  # the series rises by exactly this much per day


def _linear_rows() -> list[dict]:
    rows: list[dict] = []
    order = 0
    for day in range(1, _DAYS + 1):
        for _ in range(2):
            order += 1
            rows.append(
                {
                    "order_id": f"ORD-{order:04d}",
                    "order_date": f"2026-01-{day:02d}",
                    "revenue": _STEP / 2.0 * day,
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
def linear_version(settings):
    return AnalystService(settings).create_dataset(
        "linear_sales.csv", _csv_bytes(_linear_rows())
    )


@pytest.fixture
def forecasts(settings) -> ForecastService:
    return ForecastService(settings)


@pytest.fixture
def tiny_version(settings):
    """Ten rows - below the forecast minimum row count."""
    return AnalystService(settings).create_dataset(
        "tiny.csv", _csv_bytes(_linear_rows()[:10])
    )


def _no_temporal_version(settings):
    rows = [
        {"item_id": f"IT-{i:03d}", "revenue": float(100 + (i % 7) * 25)}
        for i in range(40)
    ]
    return AnalystService(settings).create_dataset("flat.csv", _csv_bytes(rows))


# -- planning -----------------------------------------------------------


def test_propose_resolves_temporal_and_measure(forecasts, linear_version, column):
    proposal = forecasts.propose(linear_version.id)
    assert proposal.outcome == "plan"
    plan = proposal.plan
    assert plan is not None
    assert plan.temporal_column == column(linear_version, "order_date").id
    assert plan.measure_column == column(linear_version, "revenue").id
    assert plan.time_grain == "day"
    assert plan.aggregation == "sum"
    # The identifier is never the measure.
    assert column(linear_version, "order_id").id != plan.measure_column
    assert proposal.auto_decisions  # automatic choices are explained


def test_propose_abstains_below_the_row_floor(forecasts, tiny_version):
    proposal = forecasts.propose(tiny_version.id)
    assert proposal.outcome == "abstain"
    assert proposal.reason


def test_propose_abstains_without_a_temporal_column(settings):
    dv = _no_temporal_version(settings)
    proposal = ForecastService(settings).propose(dv.id)
    assert proposal.outcome == "abstain"
    assert "date/datetime" in (proposal.reason or "")


def test_propose_reports_an_unknown_model(forecasts, linear_version):
    proposal = forecasts.propose(linear_version.id, candidates=["time_machine"])
    assert proposal.outcome == "abstain"
    assert "time_machine" in (proposal.reason or "")


# -- validation ---------------------------------------------------------


def _plan_for(forecasts, dv, **overrides) -> ForecastPlan:
    proposal = forecasts.propose(dv.id)
    assert proposal.plan is not None
    return proposal.plan.model_copy(update=overrides)


def test_validate_rejects_unknown_measure(forecasts, linear_version):
    plan = _plan_for(forecasts, linear_version, measure_column="col_does_not_exist")
    _, issues = forecasts.validate(linear_version.id, plan)
    assert any(i.is_error and i.code == "UNKNOWN_MEASURE" for i in issues)


def test_validate_rejects_invalid_horizon(forecasts, linear_version):
    plan = _plan_for(forecasts, linear_version, horizon=0)
    _, issues = forecasts.validate(linear_version.id, plan)
    assert any(i.is_error and i.code == "INVALID_HORIZON" for i in issues)


def test_validate_rejects_invalid_interval_level(forecasts, linear_version):
    plan = _plan_for(forecasts, linear_version, interval_level=1.5)
    _, issues = forecasts.validate(linear_version.id, plan)
    assert any(i.is_error and i.code == "INVALID_INTERVAL_LEVEL" for i in issues)


def test_validate_accepts_the_proposed_plan(forecasts, linear_version):
    plan = _plan_for(forecasts, linear_version)
    _, issues = forecasts.validate(linear_version.id, plan)
    assert not [i for i in issues if i.is_error]


def test_explicit_invalid_plan_is_rejected(forecasts, linear_version):
    from prism.errors import PlanValidationError

    plan = _plan_for(forecasts, linear_version, measure_column="col_does_not_exist")
    with pytest.raises(PlanValidationError):
        forecasts.submit(linear_version.id, plan=plan)


# -- forecasting --------------------------------------------------------


@pytest.fixture
def forecast_run(forecasts, linear_version):
    submission = forecasts.submit(linear_version.id)
    assert submission.job is not None
    job = forecasts.run_job(submission.job.id)
    assert job.state is JobState.SUCCEEDED, job.error
    return forecasts.get_run(submission.forecast_run_id)


def test_executed_series_matches_the_construction(forecast_run):
    assert forecast_run.manifest.series_length == _DAYS
    values = [point.value for point in forecast_run.history]
    assert values == [pytest.approx(_STEP * day) for day in range(1, _DAYS + 1)]


def test_best_model_beats_the_naive_baseline(forecast_run):
    manifest = forecast_run.manifest
    # A perfectly linear series is fit exactly by both drift and linear trend;
    # the tie is broken in favour of the simpler drift model.
    assert manifest.selected == "drift"
    assert manifest.selected_mae == pytest.approx(0.0, abs=1e-9)
    # The naive baseline misses by 100..500 on each fold, i.e. 300 on average.
    assert manifest.baseline == "naive"
    assert manifest.baseline_mae == pytest.approx(300.0, abs=1e-6)
    assert manifest.improvement_pct == pytest.approx(100.0, abs=1e-4)


def test_backtest_folds_train_only_on_earlier_periods(forecast_run):
    folds = forecast_run.backtest
    assert len(folds) >= 2
    for fold in folds:
        assert fold.train_size + fold.test_size <= _DAYS
        # The training window ends strictly before the tested window begins.
        assert fold.train_end is not None and fold.test_start is not None
        assert fold.train_end < fold.test_start
    # Rolling origin: later folds train on strictly more periods.
    assert [f.train_size for f in folds] == sorted(f.train_size for f in folds)
    assert folds[0].train_size < folds[-1].train_size


def test_leaderboard_lists_every_candidate_once(forecast_run):
    models = [score.model for score in forecast_run.leaderboard]
    assert models.count("drift") == 1
    assert models.count("naive") == 1
    selected = [s for s in forecast_run.leaderboard if s.selected]
    assert len(selected) == 1 and selected[0].model == "drift"


def test_forecast_points_extend_the_series(forecast_run):
    forecast = forecast_run.forecast
    assert len(forecast) == 5  # the default horizon
    # The next value after 2000 is 2100; the series is exact, so it is exact here.
    assert forecast[0].forecast == pytest.approx(2100.0, abs=1e-6)
    assert forecast[-1].forecast == pytest.approx(2500.0, abs=1e-6)
    assert forecast[0].period is not None and forecast[0].period.startswith("2026-01-21")


def test_records_the_sql_it_ran(forecast_run):
    assert forecast_run.queries
    assert all("SELECT" in query.upper() for query in forecast_run.queries)


def test_explanation_is_grounded_and_states_assumptions(forecast_run):
    explanation = forecast_run.explanation or ""
    assert "not a causal claim" in explanation
    assert "rolling-origin" in explanation
    assert forecast_run.manifest.assumptions


def test_submit_returns_a_queued_job(forecasts, linear_version):
    submission = forecasts.submit(linear_version.id)
    assert submission.job is not None
    assert submission.job.kind == "forecast"
    assert submission.job.state is JobState.QUEUED
    assert submission.forecast_run_id


# -- HTTP ---------------------------------------------------------------


@pytest.fixture
def client(settings, linear_version):
    analyst = AnalystService(settings)
    dv = analyst.create_dataset("linear_sales.csv", _csv_bytes(_linear_rows()))
    app = build_app(
        settings,
        service=analyst,
        ml_service=MLStudioService(settings, store=analyst.store),
        forecast_service=ForecastService(settings, store=analyst.store),
    )
    with TestClient(app) as test_client:
        test_client.version_id = dv.id  # type: ignore[attr-defined]
        yield test_client


def test_http_preview_then_forecast(client):
    version_id = client.version_id  # type: ignore[attr-defined]
    preview = client.post("/forecasts/preview", json={"dataset_version": version_id})
    assert preview.status_code == 200
    assert preview.json()["outcome"] == "plan"

    submitted = client.post("/forecasts", json={"dataset_version": version_id})
    assert submitted.status_code == 200
    payload = submitted.json()
    assert payload["outcome"] == "job"

    job = client.get(f"/jobs/{payload['job_id']}").json()["job"]
    assert job["state"].lower() == "succeeded"

    run = client.get(f"/forecasts/{payload['forecast_run_id']}").json()
    assert run["run"]["forecast"]
    assert run["evidence"]["manifest"]["selected"] == "drift"


def test_http_validate_reports_issues(client):
    version_id = client.version_id  # type: ignore[attr-defined]
    plan = client.post("/forecasts/preview", json={"dataset_version": version_id}).json()["plan"]
    plan["horizon"] = 999
    response = client.post(
        "/forecasts/validate", json={"dataset_version": version_id, "plan": plan}
    )
    assert response.status_code == 200
    assert response.json()["valid"] is False
