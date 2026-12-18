"""Grounded explanation for a training run.

The prose is rendered from the executed `TrainRun`: every quantity is formatted
inline from a value that the bounded worker actually recorded, and comparisons
are only made between numbers that came out of the same run. The explanation
never explains *why* the model works - permutation importance is a
predictive-attribution ranking, not a causal statement.
"""

from __future__ import annotations

from ..narrate import format_value
from .schemas import TrainRun

# Metric keys the trainer records, in the order prose should prefer them.
_CLASSIFICATION_ORDER = (
    "f1_macro",
    "balanced_accuracy",
    "accuracy",
    "precision_macro",
    "recall_macro",
    "roc_auc",
    "pr_auc",
    "log_loss",
    "brier_score",
)
_REGRESSION_ORDER = ("r2", "mae", "rmse", "median_ae", "explained_variance", "mape")


def _benchmarks(run: TrainRun) -> list[tuple[str, float, float]]:
    """(metric key, model value, baseline value) for metrics present in both."""
    keys = _CLASSIFICATION_ORDER if run.task == "classification" else _REGRESSION_ORDER
    pairs: list[tuple[str, float, float]] = []
    for key in keys:
        model_value = run.test_metrics.get(key)
        baseline_value = run.baseline_metrics.get(key)
        if model_value is None or baseline_value is None:
            continue
        pairs.append((key, float(model_value), float(baseline_value)))
    return pairs


def _metric_label(key: str) -> str:
    return {
        "f1_macro": "macro F1",
        "balanced_accuracy": "balanced accuracy",
        "accuracy": "accuracy",
        "precision_macro": "macro precision",
        "recall_macro": "macro recall",
        "roc_auc": "ROC AUC",
        "pr_auc": "PR AUC",
        "log_loss": "log loss",
        "brier_score": "Brier score",
        "r2": "R²",
        "mae": "mean absolute error",
        "rmse": "root mean squared error",
        "median_ae": "median absolute error",
        "explained_variance": "explained variance",
        "mape": "mean absolute percentage error",
    }.get(key, key)


def _direction(run: TrainRun) -> str:
    return "higher is better" if run.higher_is_better else "lower is better"


def explain_run(run: TrainRun) -> str:
    """Render a grounded explanation of an executed training run."""
    sentences: list[str] = []

    task_word = "classification" if run.task == "classification" else "regression"
    sentences.append(
        f"A {task_word} model was trained to predict '{run.target_name}' from "
        f"{len(run.feature_columns)} feature column(s) on dataset version "
        f"{run.dataset_version} ({run.dataset_hash})."
    )

    selected_label = run.selected or "no model"
    if run.split is not None:
        sentences.append(
            f"The search cross-validated {len(run.leaderboard)} candidate(s) on the "
            f"training split and selected {selected_label}; the {run.split.strategy} "
            f"split held out {run.split.test_rows:,} of "
            f"{run.split.train_rows + run.split.test_rows:,} usable row(s) for a single "
            "final evaluation."
        )
    else:
        sentences.append(
            f"The search cross-validated {len(run.leaderboard)} candidate(s) on the "
            f"training split and selected {selected_label}."
        )

    pairs = _benchmarks(run)
    primary = next((p for p in pairs if p[0] == run.primary_metric), None)
    if primary is None and pairs:
        primary = pairs[0]
    if primary is not None:
        key, model_value, baseline_value = primary
        verb = "vs" if run.higher_is_better else "vs"
        better = (
            model_value > baseline_value
            if run.higher_is_better
            else model_value < baseline_value
        )
        comparison = "beats" if better else ("ties" if model_value == baseline_value else "trails")
        sentences.append(
            f"On the held-out rows, {_metric_label(key)} is "
            f"{format_value(model_value)} {verb} the dummy baseline's "
            f"{format_value(baseline_value)} ({_direction(run)}), so on this metric the "
            f"model {comparison} the baseline."
        )
    elif run.primary_metric in run.test_metrics and run.test_metrics[run.primary_metric] is not None:
        sentences.append(
            f"On the held-out rows, {_metric_label(run.primary_metric)} is "
            f"{format_value(run.test_metrics[run.primary_metric])} ({_direction(run)}). "
            "No baseline value is available for this metric."
        )

    if run.confusion is not None and run.task == "classification":
        diagonal = sum(run.confusion.matrix[i][i] for i in range(len(run.confusion.matrix)))
        total = sum(sum(row) for row in run.confusion.matrix)
        if total:
            sentences.append(
                f"The confusion matrix covers {len(run.confusion.labels)} classes; "
                f"{diagonal:,} of {total:,} held-out row(s) were classified correctly."
            )

    importances = [imp for imp in run.importances if imp.importance > 0]
    if importances:
        top = importances[0]
        sentences.append(
            f"Permutation importance ranks '{top.name}' highest "
            f"({format_value(top.importance)}); this measures how much shuffling the "
            "column hurts the score, which is predictive, not causal."
        )

    if run.split is not None and run.split.duplicate_overlap:
        sentences.append(
            f"{run.split.duplicate_overlap:,} held-out row(s) duplicate a training row "
            "exactly, so the held-out score is optimistic for those rows."
        )

    if run.calibration is not None and run.calibration.ece is not None:
        sentences.append(
            f"Probability calibration expected calibration error (ECE) is "
            f"{format_value(run.calibration.ece)}."
        )

    if run.selected == "dummy":
        sentences.append(
            "No model beat the dummy baseline, so the features carry little signal for "
            "this target on this dataset version."
        )

    sentences.append(
        "This is one bounded, reproducible run over an immutable dataset version; it is "
        "exploratory evidence, not a production model and not proof of causation."
    )
    return " ".join(sentences)
