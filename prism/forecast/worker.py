"""The bounded forecast worker.

The observed series is produced by one parameterized SQL aggregation run through
the same bounded executor the rest of PRISM uses: a fresh in-memory DuckDB that
holds one immutable dataset version, with external access disabled and memory,
thread, time and output-row caps enforced. Everything the worker reports after
that - backtest errors, the chosen model, the forecast and its prediction
interval - is derived from those executed values, never from a guessed one.

Model selection is honest about its limits. Candidate models are scored with
rolling-origin backtests that train only on periods before the fold they test,
the naive "last value" model always sits in the comparison, and the winner is
whichever candidate has the lowest out-of-sample mean absolute error. Prediction
intervals come from the empirical distribution of the chosen model's backtest
residuals, widened by the square root of the step - an assumption that is stated
out loud rather than hidden.
"""

from __future__ import annotations

import calendar
import math
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ..compiler import CompiledQuery, _Scope, _TIME_GRAINS, _where_clause
from ..config import Settings
from ..executor import ExecutionResult, execute_compiled
from ..schemas import DatasetVersion
from .schemas import (
    BASELINE_MODEL,
    FORECAST_MODELS,
    MODEL_LABELS,
    BacktestFold,
    ForecastManifest,
    ForecastModel,
    ForecastPlan,
    ForecastPoint,
    ForecastRun,
    ModelScore,
    SeriesPoint,
    plan_hash,
)

# The bounded reductions a period can use. All exist in DuckDB and ignore NULLs.
_SERIES_AGG_SQL = {
    "sum": "SUM",
    "mean": "AVG",
    "median": "MEDIAN",
    "min": "MIN",
    "max": "MAX",
    "count": "COUNT",
}

# A prediction interval built from fewer residuals than this is reported as
# unavailable rather than fabricated.
_MIN_INTERVAL_RESIDUALS = 4


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    else:
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
    if math.isnan(result) or math.isinf(result):
        return None
    return result


def _round(value: float | None, places: int = 6) -> float | None:
    return None if value is None else round(value, places)


@dataclass
class ForecastOutcome:
    run: ForecastRun


class _Sink:
    """Collects the SQL that produced the series, for the audit trail."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def run(
        self,
        parquet_path: str,
        sql: str,
        params: list[Any],
        columns: list[str],
        settings: Settings,
    ) -> ExecutionResult:
        self.queries.append(sql)
        compiled = CompiledQuery(
            sql=sql, params=params, output_columns=columns, operation="forecast"
        )
        return execute_compiled(parquet_path, compiled, settings)


# --------------------------------------------------------------------------
# the model family
# --------------------------------------------------------------------------


def _ols(values: list[float]) -> tuple[float | None, float | None]:
    """Ordinary least squares fit of value on its position. (slope, intercept)."""
    n = len(values)
    if n < 2:
        return None, None
    mean_x = (n - 1) / 2.0
    mean_y = sum(values) / n
    sxx = sum((x - mean_x) ** 2 for x in range(n))
    if sxx <= 0:
        return None, None
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(values))
    slope = sxy / sxx
    return slope, mean_y - slope * mean_x


def predict(
    model: ForecastModel,
    train: list[float],
    steps: int,
    season: int | None,
) -> list[float | None]:
    """Predict `steps` values ahead from a training window.

    Returns None for a step a model cannot produce, so a caller never mistakes a
    fallback for a real forecast.
    """
    n = len(train)
    if n == 0 or steps <= 0:
        return [None] * max(0, steps)

    if model == "naive":
        return [train[-1]] * steps
    if model == "mean":
        return [sum(train) / n] * steps
    if model == "drift":
        if n < 2:
            return [train[-1]] * steps
        slope = (train[-1] - train[0]) / (n - 1)
        return [train[-1] + slope * s for s in range(1, steps + 1)]
    if model == "linear_trend":
        slope, intercept = _ols(train)
        if slope is None or intercept is None:
            return [train[-1]] * steps
        return [intercept + slope * (n - 1 + s) for s in range(1, steps + 1)]
    if model == "seasonal_naive":
        if not season or n < season:
            return [None] * steps
        return [train[n - season + ((s - 1) % season)] for s in range(1, steps + 1)]
    return [None] * steps


def model_feasible(model: ForecastModel, train_size: int, season: int | None) -> bool:
    """True when a model can be fit on a training window of `train_size`."""
    if model == "seasonal_naive":
        return bool(season and train_size >= season)
    if model in {"drift", "linear_trend"}:
        return train_size >= 2
    return train_size >= 1


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def forecast(
    plan: ForecastPlan,
    dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str,
) -> ForecastOutcome:
    """Aggregate the series, backtest the candidates, and forecast ahead."""
    scope = _Scope(dv)
    sink = _Sink()
    temporal_column = dv.column(plan.temporal_column)
    measure_column = dv.column(plan.measure_column)
    temporal_name = temporal_column.name if temporal_column else plan.temporal_column
    measure_name = measure_column.name if measure_column else plan.measure_column

    horizon = plan.horizon or settings.forecast_default_horizon
    folds = plan.backtest_folds or settings.forecast_default_folds
    interval_level = (
        plan.interval_level
        if plan.interval_level is not None
        else settings.forecast_default_interval
    )
    season = plan.season_length
    min_train = settings.forecast_min_train_points
    min_points = settings.forecast_min_points
    warnings: list[str] = []
    assumptions: list[str] = [
        "A forecast extrapolates the pattern in the recorded series; it assumes "
        "that pattern continues and is not a causal claim.",
        f"Prediction intervals are the empirical quantiles of the selected "
        f"model's out-of-sample backtest residuals at level {interval_level:g}, "
        "widened by the square root of the step - an assumption about how error "
        "grows with the horizon.",
    ]

    # -- 1. execute the series ------------------------------------------
    points = _load_series(plan, dv, scope, sink, settings)
    history = [SeriesPoint(period=p, value=v) for p, v in points]
    series = [v for _, v in points]

    manifest = ForecastManifest(
        temporal_column=temporal_name,
        measure_column=measure_name,
        aggregation=plan.aggregation,
        time_grain=plan.time_grain,
        series_length=len(series),
        series_start=points[0][0] if points else None,
        series_end=points[-1][0] if points else None,
        horizon=horizon,
        season_length=season,
        backtest_folds=0,
        interval_level=interval_level,
        candidates=[],
        assumptions=assumptions,
        warnings=warnings,
    )

    if len(series) < min_points:
        warnings.append(
            f"The executed series has {len(series)} period(s), below the "
            f"{min_points} needed to backtest a model; no forecast was produced."
        )
        return _build_run(
            plan, dv, job_id, run_id, sink, history, [], [], [], manifest, warnings,
            temporal_name, measure_name,
        )

    # -- 2. keep only the candidates the data can support ---------------
    requested = [m for m in (plan.candidates or list(FORECAST_MODELS))]
    smallest_train = len(series) - folds * horizon
    candidates: list[ForecastModel] = []
    dropped: list[str] = []
    for model in requested:
        if not model_feasible(model, smallest_train, season):
            dropped.append(model)
            continue
        if model not in candidates:
            candidates.append(model)
    if not candidates:
        warnings.append(
            "No candidate model could be fit on the available periods; no "
            "forecast was produced."
        )
        manifest.dropped_candidates = dropped
        return _build_run(
            plan, dv, job_id, run_id, sink, history, [], [], [], manifest, warnings,
            temporal_name, measure_name,
        )
    manifest.candidates = candidates
    manifest.dropped_candidates = dropped

    # -- 3. rolling-origin backtest -------------------------------------
    fold_models, pairs = _backtest(series, points, candidates, horizon, folds, season, min_train)
    manifest.backtest_folds = len(fold_models)
    if not fold_models:
        warnings.append(
            "The series was too short to hold out even one backtest fold; no "
            "forecast was produced."
        )
        return _build_run(
            plan, dv, job_id, run_id, sink, history, fold_models, [], [], manifest,
            warnings, temporal_name, measure_name,
        )

    # -- 4. rank the candidates and pick a winner -----------------------
    leaderboard, selected = _rank(candidates, pairs, len(fold_models))
    for score in leaderboard:
        score.selected = score.model == selected
    if selected is None:
        warnings.append(
            "No candidate produced a finite backtest error; no forecast was produced."
        )
        return _build_run(
            plan, dv, job_id, run_id, sink, history, fold_models, leaderboard, [],
            manifest, warnings, temporal_name, measure_name,
        )

    baseline_score = next((s for s in leaderboard if s.model == BASELINE_MODEL), None)
    selected_score = next((s for s in leaderboard if s.model == selected), None)
    manifest.selected = selected
    manifest.baseline_mae = baseline_score.mae if baseline_score else None
    manifest.selected_mae = selected_score.mae if selected_score else None
    manifest.baseline_rmse = baseline_score.rmse if baseline_score else None
    manifest.selected_rmse = selected_score.rmse if selected_score else None
    manifest.baseline_mape = baseline_score.mape if baseline_score else None
    manifest.selected_mape = selected_score.mape if selected_score else None
    if manifest.baseline_mae not in (None, 0) and manifest.selected_mae is not None:
        manifest.improvement_pct = _round(
            (manifest.baseline_mae - manifest.selected_mae) / manifest.baseline_mae * 100.0, 4
        )

    # -- 5. forecast ahead, with a residual-based interval --------------
    residuals = [actual - pred for actual, pred in pairs.get(selected, [])]
    manifest.residual_count = len(residuals)
    manifest.residual_std = _round(_std(residuals), 6)
    if len(residuals) < _MIN_INTERVAL_RESIDUALS:
        warnings.append(
            f"Only {len(residuals)} out-of-sample residual(s) were available, so "
            "prediction intervals are omitted rather than fabricated."
        )
        quantiles = None
    else:
        alpha = (1.0 - interval_level) / 2.0
        quantiles = (_quantile(residuals, alpha), _quantile(residuals, 1.0 - alpha))
        covered = sum(
            1
            for actual, pred in pairs.get(selected, [])
            if (pred + quantiles[0]) <= actual <= (pred + quantiles[1])
        )
        if pairs.get(selected):
            manifest.interval_coverage = _round(covered / len(pairs[selected]), 4)

    projections = predict(selected, series, horizon, season)
    def _period(step: int) -> str | None:
        last = _parse_period(points[-1][0])
        if last is None:
            return None
        return _advance(last, plan.time_grain, step).isoformat()

    forecast_points: list[ForecastPoint] = []
    for step, value in enumerate(projections, start=1):
        if value is None or math.isnan(value) or math.isinf(value):
            continue
        lower = upper = None
        if quantiles is not None:
            scale = math.sqrt(step)
            lower = _round(value + quantiles[0] * scale, 6)
            upper = _round(value + quantiles[1] * scale, 6)
        forecast_points.append(
            ForecastPoint(
                step=step,
                period=_period(step),
                forecast=_round(value, 6) or 0.0,
                lower=lower,
                upper=upper,
            )
        )

    return _build_run(
        plan, dv, job_id, run_id, sink, history, fold_models, leaderboard,
        forecast_points, manifest, warnings, temporal_name, measure_name,
    )


# --------------------------------------------------------------------------
# series execution
# --------------------------------------------------------------------------


def _load_series(
    plan: ForecastPlan,
    dv: DatasetVersion,
    scope: _Scope,
    sink: _Sink,
    settings: Settings,
) -> list[tuple[str, float]]:
    """Execute one bounded aggregation into an ascending (period, value) series."""
    grain = plan.time_grain if plan.time_grain in _TIME_GRAINS else "day"
    temporal = scope.source(plan.temporal_column)
    measure = scope.source(plan.measure_column)
    where_sql, where_params, _described = _where_clause(plan.filters, scope)
    combined = f"{where_sql} AND {temporal} IS NOT NULL" if where_sql else f"{temporal} IS NOT NULL"
    agg = _SERIES_AGG_SQL.get(plan.aggregation, "SUM")

    # The innermost query keeps only the most recent `max_points` periods; the
    # outer query restores chronological order.
    sql = (
        f"WITH agg AS (SELECT DATE_TRUNC('{grain}', {temporal}) AS period, "
        f"{agg}({measure}) AS value FROM data WHERE {combined} GROUP BY 1) "
        "SELECT period, value FROM agg ORDER BY period DESC LIMIT ?"
    )
    result = sink.run(
        dv.parquet_path, sql, [*where_params, settings.forecast_max_points],
        ["period", "value"], settings,
    )
    position = {name: i for i, name in enumerate(result.columns)}
    points: list[tuple[str, float]] = []
    for row in reversed(result.rows):
        period = _label(row[position["period"]])
        value = _f(row[position["value"]])
        if period is None or value is None:
            continue
        points.append((period, value))
    return points


# --------------------------------------------------------------------------
# backtest / ranking
# --------------------------------------------------------------------------


def _backtest(
    series: list[float],
    points: list[tuple[str, float]],
    candidates: list[ForecastModel],
    horizon: int,
    folds: int,
    season: int | None,
    min_train: int,
) -> tuple[list[BacktestFold], dict[str, list[tuple[float, float]]]]:
    """Rolling-origin backtest; each fold trains only on earlier periods."""
    n = len(series)
    fold_models: list[BacktestFold] = []
    pairs: dict[str, list[tuple[float, float]]] = {m: [] for m in candidates}

    for fold in range(1, folds + 1):
        train_end = n - (folds - fold + 1) * horizon
        test_end = train_end + horizon
        if train_end < min_train or test_end > n:
            continue
        train = series[:train_end]
        test = series[train_end:test_end]
        record = BacktestFold(
            fold=fold,
            train_size=len(train),
            test_size=len(test),
            train_start=points[0][0] if train else None,
            train_end=points[train_end - 1][0] if train_end > 0 else None,
            test_start=points[train_end][0] if test else None,
            test_end=points[test_end - 1][0] if test_end > 0 else None,
        )
        for model in candidates:
            predictions = predict(model, train, horizon, season)
            errors: list[float] = []
            for actual, predicted in zip(test, predictions):
                if predicted is None:
                    continue
                errors.append(abs(actual - predicted))
                pairs[model].append((actual, predicted))
            record.mae[model] = _round(sum(errors) / len(errors), 6) if errors else None
        fold_models.append(record)
    return fold_models, pairs


def _rank(
    candidates: list[ForecastModel],
    pairs: dict[str, list[tuple[float, float]]],
    n_folds: int,
) -> tuple[list[ModelScore], ForecastModel | None]:
    """Score every candidate and choose the lowest out-of-sample MAE."""
    scores: list[ModelScore] = []
    baseline_pairs = pairs.get(BASELINE_MODEL, [])
    baseline_mae = (
        sum(abs(a - p) for a, p in baseline_pairs) / len(baseline_pairs)
        if baseline_pairs
        else None
    )
    for model in candidates:
        observed = pairs.get(model, [])
        if not observed:
            scores.append(ModelScore(model=model, label=MODEL_LABELS.get(model, model)))
            continue
        errors = [actual - predicted for actual, predicted in observed]
        mae = sum(abs(e) for e in errors) / len(errors)
        rmse = math.sqrt(sum(e * e for e in errors) / len(errors))
        percentage = [
            abs(e) / abs(actual) * 100.0
            for (actual, _predicted), e in zip(observed, errors)
            if actual != 0
        ]
        mape = sum(percentage) / len(percentage) if percentage else None
        mase = (mae / baseline_mae) if baseline_mae not in (None, 0) else None
        dir_hits = 0
        dir_total = 0
        for idx in range(1, len(observed)):
            prev_actual = observed[idx - 1][0]
            curr_actual, curr_pred = observed[idx]
            actual_diff = curr_actual - prev_actual
            pred_diff = curr_pred - prev_actual
            if actual_diff != 0 or pred_diff != 0:
                dir_total += 1
                if (
                    (actual_diff > 0 and pred_diff > 0)
                    or (actual_diff < 0 and pred_diff < 0)
                    or (actual_diff == 0 and pred_diff == 0)
                ):
                    dir_hits += 1
        dir_acc = (dir_hits / dir_total) if dir_total else None
        scores.append(
            ModelScore(
                model=model,
                label=MODEL_LABELS.get(model, model),
                mae=_round(mae, 6),
                rmse=_round(rmse, 6),
                mape=_round(mape, 6),
                mase=_round(mase, 6),
                directional_accuracy=_round(dir_acc, 4),
                folds=n_folds,
            )
        )
    # Rank by MAE ascending; ties keep the earlier (simpler) candidate.
    ranked = sorted(
        scores,
        key=lambda s: (s.mae is None, s.mae if s.mae is not None else 0.0),
    )
    selected = ranked[0].model if ranked and ranked[0].mae is not None else None
    return ranked, selected


# --------------------------------------------------------------------------
# small numeric helpers
# --------------------------------------------------------------------------


def _std(values: list[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(variance) if variance >= 0 else None


def _quantile(values: list[float], q: float) -> float:
    """Linear-interpolation quantile (the same definition numpy uses by default)."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    fraction = position - low
    return ordered[low] * (1.0 - fraction) + ordered[high] * fraction


def _label(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _parse_period(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _advance(start: date, grain: str, steps: int) -> date:
    if grain == "day":
        return start + timedelta(days=steps)
    if grain == "week":
        return start + timedelta(weeks=steps)
    if grain == "month":
        return _add_months(start, steps)
    if grain == "quarter":
        return _add_months(start, 3 * steps)
    if grain == "year":
        return _add_months(start, 12 * steps)
    return start + timedelta(days=steps)


def _add_months(start: date, months: int) -> date:
    index = start.month - 1 + months
    year = start.year + index // 12
    month = index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    try:
        import duckdb

        versions["duckdb"] = duckdb.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    return versions


def _build_run(
    plan: ForecastPlan,
    dv: DatasetVersion,
    job_id: str,
    run_id: str,
    sink: _Sink,
    history: list[SeriesPoint],
    backtest: list[BacktestFold],
    leaderboard: list[ModelScore],
    forecast_points: list[ForecastPoint],
    manifest: ForecastManifest,
    warnings: list[str],
    temporal_name: str | None,
    measure_name: str | None,
) -> ForecastOutcome:
    from .narrate import explain_forecast

    run = ForecastRun(
        id=run_id,
        job_id=job_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan=plan,
        plan_hash=plan_hash(plan),
        temporal_name=temporal_name,
        measure_name=measure_name,
        history=history,
        forecast=forecast_points,
        backtest=backtest,
        leaderboard=leaderboard,
        manifest=manifest,
        queries=sink.queries,
        warnings=warnings,
        explanation=explain_forecast(manifest, history, forecast_points, leaderboard),
        library_versions=_library_versions(),
        created_at=_now(),
    )
    return ForecastOutcome(run=run)
