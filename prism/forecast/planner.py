"""Dataset version -> typed `ForecastPlan`.

The forecaster has no free-text interface: PRISM inspects the profiled column
registry and proposes a bounded default plan. Every choice it makes on the user's
behalf is recorded, and the columns it keeps out are named up front. Like the
other planners this one refuses to guess - a dataset with no temporal column or
no usable measure yields an abstention rather than an empty forecast.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import NUMERIC_TYPES, TEMPORAL_TYPES, ColumnRole, DatasetVersion, SemanticColumn
from .schemas import (
    BASELINE_MODEL,
    FORECAST_MODELS,
    ForecastPlan,
    ForecastProposal,
    SeriesAgg,
)

# The natural season length in steps for each grain, when one makes sense.
_DEFAULT_SEASON: dict[str, int | None] = {
    "day": 7,
    "week": 52,
    "month": 12,
    "quarter": 4,
    "year": None,
}

# Names that usually denote a quantity to add up over a period, as opposed to a
# rate or a price that should be averaged.
_FLOW_HINTS = (
    "revenue",
    "sales",
    "amount",
    "total",
    "units",
    "quantity",
    "qty",
    "orders",
    "volume",
    "profit",
    "cost",
    "spend",
    "count",
)


def _resolve(dv: DatasetVersion, reference: str) -> SemanticColumn | None:
    """Match a column reference to exactly one registered column, or None."""
    ref = reference.strip()
    if not ref:
        return None
    for column in dv.columns:
        if column.id == ref:
            return column
    lowered = ref.lower()
    exact = [c for c in dv.columns if c.name.lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    terms = {t for t in lowered.replace("_", " ").replace("-", " ").split() if len(t) >= 3}
    partial = [
        c
        for c in dv.columns
        if lowered in c.name.lower()
        or any(term in c.name.lower().replace("_", " ") for term in terms)
    ]
    return partial[0] if len(partial) == 1 else None


def _is_identifier_like(column: SemanticColumn, rows: int) -> bool:
    if column.role is ColumnRole.IDENTIFIER:
        return True
    return bool(rows and column.dtype in NUMERIC_TYPES and column.distinct_count == rows)


def temporal_columns(dv: DatasetVersion) -> list[SemanticColumn]:
    return [c for c in dv.columns if c.dtype in TEMPORAL_TYPES]


def eligible_measures(dv: DatasetVersion) -> list[SemanticColumn]:
    """Numeric columns a series can be aggregated from."""
    measures: list[SemanticColumn] = []
    for column in dv.columns:
        if column.dtype not in NUMERIC_TYPES:
            continue
        if _is_identifier_like(column, dv.rows):
            continue
        if column.null_count and column.null_count >= dv.rows:
            continue
        measures.append(column)
    return measures


def _prefer_flow_measures(measures: list[SemanticColumn]) -> list[SemanticColumn]:
    """Sort so flow-like names (revenue, units, ...) come first, stably."""

    def rank(column: SemanticColumn) -> int:
        lowered = column.name.lower()
        return 0 if any(hint in lowered for hint in _FLOW_HINTS) else 1

    return sorted(measures, key=rank)


def propose_forecast_plan(
    dv: DatasetVersion,
    *,
    settings: Settings,
    measure_column: str | None = None,
    temporal_column: str | None = None,
    aggregation: str | None = None,
    time_grain: str | None = None,
    filters: list | None = None,
    horizon: int | None = None,
    season_length: int | None = None,
    backtest_folds: int | None = None,
    interval_level: float | None = None,
    candidates: list[str] | None = None,
    description: str | None = None,
) -> ForecastProposal:
    """Propose a bounded default forecast for a dataset version."""
    if dv.rows < settings.forecast_min_rows:
        return ForecastProposal(
            outcome="abstain",
            reason=(
                f"This dataset version has {dv.rows:,} row(s); a forecast needs at least "
                f"{settings.forecast_min_rows:,} to build and backtest a series."
            ),
        )

    auto: list[str] = []
    withheld: list[str] = []

    temporal = temporal_columns(dv)
    if not temporal:
        return ForecastProposal(
            outcome="abstain",
            reason="This dataset version has no date/datetime column to order in time.",
            withheld=["forecast: no temporal column."],
        )

    # --- temporal column ------------------------------------------------
    if temporal_column:
        column = _resolve(dv, temporal_column)
        if column is None or column.dtype not in TEMPORAL_TYPES:
            return ForecastProposal(
                outcome="clarify",
                question=(
                    f"'{temporal_column}' is not a date/datetime column. Which column "
                    "orders the data in time?"
                ),
            )
        resolved_temporal = column
    else:
        resolved_temporal = temporal[0]
        auto.append(f"Temporal column '{resolved_temporal.name}' orders the series.")

    # --- measure --------------------------------------------------------
    measures = eligible_measures(dv)
    if measure_column:
        column = _resolve(dv, measure_column)
        if column is None:
            return ForecastProposal(
                outcome="clarify",
                question=f"No column matches measure '{measure_column}'.",
                withheld=withheld,
            )
        if column.dtype not in NUMERIC_TYPES or _is_identifier_like(column, dv.rows):
            return ForecastProposal(
                outcome="clarify",
                question=(
                    f"'{column.name}' is not a usable numeric measure. Which numeric "
                    "column should be forecast?"
                ),
                withheld=withheld,
            )
        resolved_measure = column
    else:
        if not measures:
            return ForecastProposal(
                outcome="abstain",
                reason="This dataset version has no numeric measure to forecast.",
                withheld=["forecast: no numeric measure."],
            )
        resolved_measure = _prefer_flow_measures(measures)[0]
        auto.append(f"Measure '{resolved_measure.name}' selected from the numeric columns.")

    for column in measures:
        if column.id != resolved_measure.id:
            withheld.append(f"{column.name}: numeric but not the selected measure.")

    # --- aggregation / grain / season ----------------------------------
    grain = time_grain or "day"
    resolved_aggregation: SeriesAgg = (
        aggregation if aggregation in ("sum", "mean", "median", "min", "max", "count") else "sum"
    )  # type: ignore[assignment]
    if aggregation is None:
        lowered = resolved_measure.name.lower()
        if any(token in lowered for token in ("price", "rate", "ratio", "pct", "percent", "avg")):
            resolved_aggregation = "mean"
            auto.append(
                f"'{resolved_measure.name}' looks like a rate, so each period uses the mean."
            )
        else:
            auto.append(f"Each {grain} period is aggregated with {resolved_aggregation}.")

    resolved_season = season_length if season_length is not None else _DEFAULT_SEASON.get(grain)

    # --- candidates -----------------------------------------------------
    if candidates:
        requested = [c for c in FORECAST_MODELS if c in set(candidates)]
        unknown = sorted(set(candidates) - set(FORECAST_MODELS))
        if unknown:
            return ForecastProposal(
                outcome="abstain",
                reason=f"Unknown forecast model(s): {', '.join(unknown)}.",
            )
    else:
        requested = ["naive", "mean", "drift", "linear_trend"]
        if resolved_season:
            requested.append("seasonal_naive")
        requested = [c for c in FORECAST_MODELS if c in requested]
        auto.append("Candidate models: " + ", ".join(requested) + ".")
    if BASELINE_MODEL not in requested:
        requested = [BASELINE_MODEL, *requested]

    resolved_horizon = horizon or settings.forecast_default_horizon
    resolved_folds = backtest_folds or settings.forecast_default_folds
    resolved_interval = (
        interval_level if interval_level is not None else settings.forecast_default_interval
    )

    plan = ForecastPlan(
        dataset_version=dv.id,
        temporal_column=resolved_temporal.id,
        measure_column=resolved_measure.id,
        aggregation=resolved_aggregation,
        time_grain=grain,  # type: ignore[arg-type]
        filters=filters or [],
        horizon=resolved_horizon,
        season_length=resolved_season,
        backtest_folds=resolved_folds,
        interval_level=resolved_interval,
        candidates=requested,
        description=description or "Time-series forecast",
    )

    # Imported here to avoid a planner <-> validator import cycle at import time.
    from .validator import validate_forecast_plan

    issues = validate_forecast_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return ForecastProposal(
            outcome="abstain",
            temporal_column=resolved_temporal.id,
            measure_column=resolved_measure.id,
            auto_decisions=auto,
            withheld=withheld,
            reason=(
                "The proposed forecast is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return ForecastProposal(
        outcome="plan",
        plan=plan,
        temporal_column=resolved_temporal.id,
        measure_column=resolved_measure.id,
        auto_decisions=auto,
        withheld=withheld,
    )
