"""Time-series forecasting with chronological backtesting.

The fifth PRISM mode. Given a confirmed dataset version, PRISM aggregates one
measure into a bounded time series, scores a family of simple, explainable
candidate models with rolling-origin backtests, reports each candidate's error
next to a naive baseline, and forecasts ahead with a prediction interval derived
from the selected model's backtest residuals.

Two rules carry over unchanged from the other modes: the plan is typed and
independently validated before anything runs, and every number the forecast
reports comes out of a bounded execution or is derived from executed values - it
is never invented. A forecast extrapolates a recorded pattern; it is not a
causal claim.
"""

from __future__ import annotations

from .schemas import (
    BASELINE_MODEL,
    FORECAST_MODELS,
    MODEL_LABELS,
    SERIES_AGGS,
    BacktestFold,
    ForecastManifest,
    ForecastModel,
    ForecastPlan,
    ForecastPoint,
    ForecastProposal,
    ForecastRun,
    ModelScore,
    SeriesAgg,
    SeriesPoint,
    plan_hash,
)
from .service import ForecastService

__all__ = [
    "BASELINE_MODEL",
    "FORECAST_MODELS",
    "MODEL_LABELS",
    "SERIES_AGGS",
    "BacktestFold",
    "ForecastManifest",
    "ForecastModel",
    "ForecastPlan",
    "ForecastPoint",
    "ForecastProposal",
    "ForecastRun",
    "ForecastService",
    "ModelScore",
    "SeriesAgg",
    "SeriesPoint",
    "plan_hash",
]
