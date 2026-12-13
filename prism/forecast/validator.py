"""Independent validation for a `ForecastPlan`.

A forecast only runs when this validator reports zero errors, so a plan -
whether generated or hand-written - cannot smuggle in an unbounded horizon, a
tiny backtest that would flatter every model, an impossible interval level or a
measure that carries no series signal. Issues carry stable codes so the API and
the UI can react to them.
"""

from __future__ import annotations

from ..compiler import _TIME_GRAINS
from ..config import Settings
from ..schemas import NUMERIC_TYPES, TEMPORAL_TYPES, DatasetVersion, ValidationIssue
from .planner import _is_identifier_like
from .schemas import (
    FORECAST_MODELS,
    SERIES_AGGS,
    ForecastPlan,
)

# A season shorter than this is not a season.
_MIN_SEASON = 2
# Longer than this and the seasonal window is meaningless at any real grain.
_MAX_SEASON = 366


class _Issues:
    def __init__(self) -> None:
        self.items: list[ValidationIssue] = []

    def error(self, code: str, message: str, location: str | None = None) -> None:
        self.items.append(
            ValidationIssue(severity="error", code=code, message=message, location=location)
        )

    def warn(self, code: str, message: str, location: str | None = None) -> None:
        self.items.append(
            ValidationIssue(severity="warning", code=code, message=message, location=location)
        )


def validate_forecast_plan(
    plan: ForecastPlan, dv: DatasetVersion, settings: Settings
) -> list[ValidationIssue]:
    """Return all validation issues. Execution requires zero errors."""
    issues = _Issues()

    if plan.dataset_version != dv.id:
        issues.error(
            "DATASET_MISMATCH",
            f"Plan targets dataset version '{plan.dataset_version}' but "
            f"'{dv.id}' was requested.",
            "dataset_version",
        )

    if dv.rows < settings.forecast_min_rows:
        issues.error(
            "TOO_FEW_ROWS",
            f"This dataset version has {dv.rows:,} row(s); a forecast needs at least "
            f"{settings.forecast_min_rows:,} to build and backtest a series.",
            "dataset_version",
        )
    if dv.rows > settings.forecast_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"This dataset version has {dv.rows:,} rows, above the "
            f"{settings.forecast_max_rows:,} row forecasting bound.",
            "dataset_version",
        )

    _validate_temporal(plan, dv, settings, issues)
    _validate_measure(plan, dv, issues)
    _validate_bounds(plan, settings, issues)

    return issues.items


def _validate_temporal(
    plan: ForecastPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    if not plan.temporal_column:
        issues.error(
            "MISSING_TEMPORAL_COLUMN",
            "A forecast requires a date/datetime column.",
            "temporal_column",
        )
        return
    column = dv.column(plan.temporal_column)
    if column is None:
        issues.error(
            "UNKNOWN_TEMPORAL_COLUMN",
            f"Temporal column '{plan.temporal_column}' does not exist in {dv.id}.",
            "temporal_column",
        )
        return
    if column.dtype not in TEMPORAL_TYPES:
        issues.error(
            "TEMPORAL_COLUMN_NOT_TEMPORAL",
            f"Temporal column '{column.name}' is {column.dtype.value}; a date/datetime "
            "column is required.",
            "temporal_column",
        )
        return
    if column.null_count and column.null_count >= dv.rows:
        issues.error(
            "TEMPORAL_COLUMN_ALL_NULL",
            f"Temporal column '{column.name}' is entirely null.",
            "temporal_column",
        )
        return
    distinct = column.distinct_count
    if distinct is not None and distinct < settings.forecast_min_points:
        issues.warn(
            "FEW_PERIODS",
            f"Temporal column '{column.name}' has {distinct} distinct value(s); after "
            "aggregation the series may hold too few periods to backtest.",
            "temporal_column",
        )


def _validate_measure(plan: ForecastPlan, dv: DatasetVersion, issues: _Issues) -> None:
    if not plan.measure_column:
        issues.error("MISSING_MEASURE", "A forecast requires a numeric measure.", "measure_column")
        return
    column = dv.column(plan.measure_column)
    if column is None:
        issues.error(
            "UNKNOWN_MEASURE",
            f"Measure column '{plan.measure_column}' does not exist in {dv.id}.",
            "measure_column",
        )
        return
    if column.dtype not in NUMERIC_TYPES:
        issues.error(
            "MEASURE_NOT_NUMERIC",
            f"Measure '{column.name}' is {column.dtype.value}; a numeric column is required.",
            "measure_column",
        )
        return
    if _is_identifier_like(column, dv.rows):
        issues.error(
            "MEASURE_IS_IDENTIFIER",
            f"Measure '{column.name}' is unique on every row, so it carries no series to "
            "forecast.",
            "measure_column",
        )


def _validate_bounds(plan: ForecastPlan, settings: Settings, issues: _Issues) -> None:
    if plan.aggregation not in SERIES_AGGS:
        issues.error(
            "INVALID_AGGREGATION",
            f"Unsupported period aggregation '{plan.aggregation}'. Available: "
            f"{', '.join(SERIES_AGGS)}.",
            "aggregation",
        )
    if plan.time_grain not in _TIME_GRAINS:
        issues.error(
            "INVALID_TIME_GRAIN",
            f"Unsupported time grain '{plan.time_grain}'. Available: "
            f"{', '.join(sorted(_TIME_GRAINS))}.",
            "time_grain",
        )
    if plan.candidates:
        unknown = [c for c in plan.candidates if c not in FORECAST_MODELS]
        if unknown:
            issues.error(
                "UNKNOWN_MODEL",
                f"Unknown forecast model(s): {', '.join(unknown)}. Available: "
                f"{', '.join(FORECAST_MODELS)}.",
                "candidates",
            )
        if len(plan.candidates) > settings.forecast_max_candidates:
            issues.error(
                "TOO_MANY_CANDIDATES",
                f"A forecast is limited to {settings.forecast_max_candidates} candidate models.",
                "candidates",
            )

    if plan.horizon is not None and not 1 <= plan.horizon <= settings.forecast_max_horizon:
        issues.error(
            "INVALID_HORIZON",
            f"horizon must be between 1 and {settings.forecast_max_horizon}.",
            "horizon",
        )
    if plan.backtest_folds is not None and not (
        settings.forecast_min_folds <= plan.backtest_folds <= settings.forecast_max_folds
    ):
        issues.error(
            "INVALID_BACKTEST_FOLDS",
            f"backtest_folds must be between {settings.forecast_min_folds} and "
            f"{settings.forecast_max_folds}.",
            "backtest_folds",
        )
    if plan.interval_level is not None and not (0.5 <= plan.interval_level < 1.0):
        issues.error(
            "INVALID_INTERVAL_LEVEL",
            "interval_level must be at least 0.5 and less than 1.0.",
            "interval_level",
        )
    if plan.season_length is not None and not (
        _MIN_SEASON <= plan.season_length <= _MAX_SEASON
    ):
        issues.error(
            "INVALID_SEASON_LENGTH",
            f"season_length must be between {_MIN_SEASON} and {_MAX_SEASON}.",
            "season_length",
        )
