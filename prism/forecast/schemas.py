"""Typed domain models for time-series forecasting.

`ForecastPlan` follows the same contract as the other three modes: it references
*column ids* from the dataset's semantic registry, carries no code and is
independently validated before anything runs. The plan fixes the time grain, the
period aggregation, the forecast horizon, the backtest fold count, the interval
level and the candidate model list, so a forecast is bounded and reproducible.

A `ForecastRun` records the observed series (the bounded execution), the
chronological backtest that ranked the models, the leaderboard against a naive
baseline, and the forecast points with prediction intervals derived from the
selected model's backtest residuals. Every number is either executed or derived
from executed values.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas import Filter, TimeGrain

# How multiple rows inside one period are reduced to a single series value.
SeriesAgg = Literal["sum", "mean", "median", "min", "max", "count"]
SERIES_AGGS: tuple[SeriesAgg, ...] = ("sum", "mean", "median", "min", "max", "count")

# The candidate model family. Every member is simple, explainable and
# deterministic, so a recorded score can be reproduced exactly.
ForecastModel = Literal["naive", "mean", "drift", "linear_trend", "seasonal_naive"]
FORECAST_MODELS: tuple[ForecastModel, ...] = (
    "naive",
    "mean",
    "drift",
    "linear_trend",
    "seasonal_naive",
)

MODEL_LABELS: dict[str, str] = {
    "naive": "Naive (last value)",
    "mean": "Mean of history",
    "drift": "Drift (endpoint slope)",
    "linear_trend": "Linear trend (OLS)",
    "seasonal_naive": "Seasonal naive",
}

# The baseline every candidate is compared against.
BASELINE_MODEL: ForecastModel = "naive"


class ForecastPlan(BaseModel):
    """What to forecast, and how tightly to bound the backtest."""

    dataset_version: str
    temporal_column: str
    measure_column: str
    aggregation: SeriesAgg = "sum"
    time_grain: TimeGrain = "day"
    filters: list[Filter] = Field(default_factory=list)
    # Steps to forecast beyond the observed series.
    horizon: int | None = None
    # Steps per season for the seasonal-naive candidate (e.g. 12 for months).
    season_length: int | None = None
    # Rolling-origin holdout folds used to rank the candidates.
    backtest_folds: int | None = None
    # Nominal coverage of the prediction interval, e.g. 0.8 for 80%.
    interval_level: float | None = None
    # Empty means "the default family the dataset can support".
    candidates: list[ForecastModel] = Field(default_factory=list)
    description: str | None = None


class ForecastProposal(BaseModel):
    """A proposed `ForecastPlan` plus the reasoning for its automatic choices."""

    outcome: Literal["plan", "clarify", "abstain"]
    plan: ForecastPlan | None = None
    question: str | None = None
    reason: str | None = None
    temporal_column: str | None = None
    measure_column: str | None = None
    auto_decisions: list[str] = Field(default_factory=list)
    # Columns or candidates the rules keep out, and why - reported up front.
    withheld: list[str] = Field(default_factory=list)


class SeriesPoint(BaseModel):
    """One observed period of the executed series."""

    period: str
    value: float


class ModelScore(BaseModel):
    """One candidate's aggregate score across the backtest folds."""

    model: ForecastModel
    label: str
    mae: float | None = None
    rmse: float | None = None
    mape: float | None = None
    mase: float | None = None
    directional_accuracy: float | None = None
    folds: int = 0
    selected: bool = False


class BacktestFold(BaseModel):
    """One rolling-origin fold: the model trains only on periods before it."""

    fold: int
    train_size: int
    test_size: int
    train_start: str | None = None
    train_end: str | None = None
    test_start: str | None = None
    test_end: str | None = None
    # Out-of-sample mean absolute error of each candidate on this fold.
    mae: dict[str, float | None] = Field(default_factory=dict)


class ForecastPoint(BaseModel):
    """One forecast step, with its prediction interval when available."""

    step: int
    period: str | None = None
    forecast: float
    lower: float | None = None
    upper: float | None = None


class ForecastManifest(BaseModel):
    """Exactly what the backtest looked at, and how the model was chosen."""

    temporal_column: str
    measure_column: str
    aggregation: SeriesAgg
    time_grain: TimeGrain
    series_length: int = 0
    series_start: str | None = None
    series_end: str | None = None
    horizon: int = 0
    season_length: int | None = None
    backtest_folds: int = 0
    interval_level: float = 0.8
    candidates: list[ForecastModel] = Field(default_factory=list)
    dropped_candidates: list[str] = Field(default_factory=list)
    selected: ForecastModel | None = None
    baseline: ForecastModel = BASELINE_MODEL
    baseline_mae: float | None = None
    selected_mae: float | None = None
    baseline_rmse: float | None = None
    selected_rmse: float | None = None
    baseline_mape: float | None = None
    selected_mape: float | None = None
    improvement_pct: float | None = None
    residual_std: float | None = None
    residual_count: int = 0
    interval_coverage: float | None = None
    # Explicit statements the forecast rests on, surfaced rather than hidden.
    assumptions: list[str] = Field(default_factory=list)
    withheld: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ForecastRun(BaseModel):
    """The record of one bounded forecast.

    Created when the job is queued (the plan and the fields derivable from it)
    and completed when the job executes: the observed series, the backtest, the
    forecast, the SQL that produced the series and the explanation.
    """

    id: str
    job_id: str
    dataset_version: str
    dataset_hash: str
    plan: ForecastPlan | None = None
    plan_hash: str
    temporal_name: str | None = None
    measure_name: str | None = None
    history: list[SeriesPoint] = Field(default_factory=list)
    forecast: list[ForecastPoint] = Field(default_factory=list)
    backtest: list[BacktestFold] = Field(default_factory=list)
    leaderboard: list[ModelScore] = Field(default_factory=list)
    manifest: ForecastManifest | None = None
    # The parameterized SQL the worker actually ran, for auditability.
    queries: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str | None = None
    library_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


def plan_hash(plan: ForecastPlan) -> str:
    """Stable hash over the semantic content of a forecast plan."""
    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
