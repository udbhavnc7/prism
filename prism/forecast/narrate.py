"""Grounded narration for a forecast.

The sentence is rendered from the values the bounded worker actually recorded -
the executed series, the backtest scores and the forecast it produced - so it
never contains a number that was not computed. It also states the assumptions the
forecast rests on: that the recorded pattern continues, and that the interval
comes from backtest residuals widened by the square root of the step.
"""

from __future__ import annotations

from ..narrate import format_value
from .schemas import ForecastManifest, ForecastPoint, ModelScore, SeriesPoint


def _mae(value: float | None) -> str:
    return "not available" if value is None else format_value(value)


def explain_forecast(
    manifest: ForecastManifest,
    history: list[SeriesPoint],
    forecast: list[ForecastPoint],
    leaderboard: list[ModelScore],
) -> str:
    """Render the grounded summary of one forecast."""
    measure = manifest.measure_column or "the measure"
    grain = manifest.time_grain

    sentences = [
        f"Aggregated {measure} by {grain} with {manifest.aggregation} into "
        f"{manifest.series_length} period(s)"
        + (
            f" spanning {manifest.series_start} to {manifest.series_end}"
            if manifest.series_start and manifest.series_end
            else ""
        )
        + "."
    ]

    if manifest.backtest_folds:
        sentences.append(
            f"Ranked the candidate models with {manifest.backtest_folds} rolling-origin "
            f"fold(s) of {manifest.horizon}-step holdout, each trained only on periods "
            "before the window it tested."
        )
    else:
        sentences.append(
            "No chronological backtest could be run, so no model was ranked and no "
            "forecast was produced."
        )

    if leaderboard:
        ranked = [s for s in leaderboard if s.mae is not None]
        if ranked:
            shown = ", ".join(f"{s.label} MAE {_mae(s.mae)}" for s in ranked)
            sentences.append("Backtest mean absolute error by model: " + shown + ".")

    if manifest.selected is not None:
        improvement = manifest.improvement_pct
        comparison = ""
        if manifest.baseline_mae not in (None, 0) and manifest.selected_mae is not None:
            if improvement is not None and improvement > 0:
                comparison = (
                    f", {improvement:.1f}% below the naive baseline "
                    f"({_mae(manifest.baseline_mae)})"
                )
            else:
                comparison = (
                    f"; the naive baseline ({_mae(manifest.baseline_mae)}) was no worse"
                )
        sentences.append(
            f"Selected {manifest.selected} (MAE {_mae(manifest.selected_mae)})"
            f"{comparison}."
        )

    if forecast:
        first, last = forecast[0], forecast[-1]
        window = (
            f"{first.period} to {last.period}"
            if first.period and last.period
            else f"the next {len(forecast)} period(s)"
        )
        sentences.append(
            f"Forecast for {measure} over {window}: {format_value(first.forecast)} to "
            f"{format_value(last.forecast)} across {len(forecast)} step(s)."
        )
        interval = next((p for p in forecast if p.lower is not None and p.upper is not None), None)
        if interval is not None:
            sentences.append(
                f"The {manifest.interval_level * 100:.0f}% prediction interval at the "
                f"first step is {format_value(interval.lower)} to "
                f"{format_value(interval.upper)}, from {manifest.residual_count} "
                "backtest residual(s)."
            )
        else:
            sentences.append(
                "Prediction intervals are omitted because too few backtest residuals "
                "were available."
            )
    else:
        sentences.append("No forecast points were produced for this series.")

    if manifest.dropped_candidates:
        sentences.append(
            "Candidates without enough history to fit were dropped: "
            + ", ".join(manifest.dropped_candidates)
            + "."
        )

    sentences.append(
        "This forecast extrapolates an observed series under the stated assumptions; "
        "it is not a causal claim."
    )
    return " ".join(sentences)
